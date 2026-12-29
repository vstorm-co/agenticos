"""An organization's tool rules, held against every call a run makes.

A rule outranks everything decided elsewhere: the agent's own policy, a consent given
in advance and the approval reviewer. What is guarded here is each way a call can start
without anybody clicking, and that a refused call never runs.
"""

import uuid
from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock

import anyio
import anyio.lowlevel
import pytest
from pydantic_ai import Agent, DeferredToolRequests, RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import DeferredToolResults, ToolApproved, ToolDefinition
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage

from app.agents.approval import (
    ApprovalGranted,
    ApprovalPending,
    ApprovalRequest,
)
from app.agents.capabilities import CapabilityBinding, load_builtins
from app.agents.capabilities._registry import LOAD_CAPABILITY, READ_SKILL
from app.agents.capabilities.approval import ApprovalGate
from app.agents.capabilities.approval._judge import PreGateJudge
from app.agents.capabilities.subagents import ActingDelegate
from app.agents.code_mode import code_mode
from app.agents.deps import AgentDeps
from app.agents.factory import _within_reach
from app.agents.isolation import IsolationGuard, RunIsolation
from app.agents.mcp import (
    MCP_ISOLATION,
    NEEDS_APPROVAL,
    RULE_TARGET,
    McpServerSpec,
    RuleTargeted,
    _rule_source,
)
from app.agents.organization_rules import OrganizationRules, RuleBook, rule_target
from app.agents.routine_actions import RoutineToolDecision
from app.agents.tool_rules import (
    RuleInForce,
    RuleTarget,
    ServerAccount,
    StandingConsent,
    ToolRule,
    ToolSource,
    server_address,
)
from app.core.permissions import AuthContext, OrgRoleName
from app.core.tool_identity import ToolIdentity
from app.db.models.intercepted_tool_call import InterceptionOutcome, InterceptionReason
from app.services.agent_runner import ApprovalChannel
from app.services.operator_plan import PlanGrant

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ARGS = {"to": "ann@acme.com"}
MAIL_ACCOUNT = ServerAccount(uuid.uuid4(), server_address("https://mail.example/mcp"))
MAIL = ToolSource(
    "mcp",
    connection_ids=frozenset({MAIL_ACCOUNT.connection_id}),
    addresses=frozenset({MAIL_ACCOUNT.address}),
    account=MAIL_ACCOUNT,
)
ALLOWED = "the organization's rules do not allow"


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


def _rule(
    decision: str = "ask",
    tool: str | None = "send",
    *,
    outside: str | None = None,
    every_time: bool = False,
) -> RuleInForce:
    when = (
        []
        if outside is None
        else [{"arguments": ["to"], "test": "emails_outside", "values": [outside]}]
    )
    return RuleInForce(
        ToolRule.model_validate(
            {
                "decision": decision,
                "tool": {
                    "source": "mcp",
                    "connection_id": str(MAIL_ACCOUNT.connection_id),
                    "tool": tool,
                },
                "when": when,
            }
        ),
        rule_id=uuid.uuid4(),
        every_time=every_time,
    )


def _consent(rule: RuleInForce, tool: str = "send", **changes: Any) -> StandingConsent:
    assert rule.rule_id is not None
    fields = {"account": MAIL_ACCOUNT, "given_by": uuid.uuid4(), **changes}
    return StandingConsent(rule_id=rule.rule_id, tool=tool, **fields)


def _channel(**settings: Any) -> ApprovalChannel:
    return ApprovalChannel(
        organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4(), **settings
    )


def _rules(
    channel: ApprovalChannel,
    *rules: RuleInForce,
    consents: Sequence[StandingConsent] = (),
    later: RuleBook | None = None,
) -> OrganizationRules:
    """Rules as a run starts with them, and those it finds when it reads them again."""
    book = RuleBook(rules, consents)
    return OrganizationRules(
        book, read=AsyncMock(return_value=later or book), refused=channel.record_ruled_refusal
    )


def _model(*calls: tuple[str, dict[str, Any]], call_id: str = "call") -> FunctionModel:
    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answers = [
            str(part.content)
            for message in messages
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if answers:
            return ModelResponse(parts=[TextPart("\n".join(answers))])
        return ModelResponse(
            parts=[
                ToolCallPart(name, args, tool_call_id=f"{call_id}-{index}")
                for index, (name, args) in enumerate(calls or (("send", ARGS),))
            ]
        )

    return FunctionModel(respond)


class _Mail:
    """A mail server's tools as an agent gets them, and what they did."""

    def __init__(self, *, asks: bool = False) -> None:
        self.sent: list[str] = []
        toolset: FunctionToolset[AgentDeps] = FunctionToolset()

        def send(to: str) -> str:
            self.sent.append(to)
            return "sent"

        toolset.add_function(send, metadata={NEEDS_APPROVAL: True} if asks else None)
        self.toolset = RuleTargeted(toolset, source=MAIL)

    def agent(
        self, *capabilities: Any, model: FunctionModel | None = None
    ) -> Agent[AgentDeps, Any]:
        return Agent(
            model or _model(),
            deps_type=AgentDeps,
            output_type=[str, DeferredToolRequests],
            capabilities=[*capabilities],
            toolsets=[self.toolset],
        )


def _deps(channel: ApprovalChannel | None, **fields: Any) -> AgentDeps:
    return AgentDeps(
        run_id=uuid.uuid4() if channel is None else channel.run_id,
        request_approval=channel,
        **fields,
    )


async def _run(mail: _Mail, channel: ApprovalChannel, *rules: RuleInForce, **gate: Any) -> Any:
    consents = gate.pop("consents", ())
    held = ApprovalGate(rules=_rules(channel, *rules, consents=consents), **gate)
    result = await mail.agent(held).run("go", deps=_deps(channel))
    return result.output


def _routine(**decision: Any) -> Any:
    return AsyncMock(return_value=RoutineToolDecision(**decision))


class TestWhichToolACallIs:
    def test_a_capabilitys_tool_goes_by_its_stable_id(self) -> None:
        renamed = ToolDefinition(name="post_it", capability_id="slack")

        assert rule_target(renamed, {"post_it": "post"}) == RuleTarget(
            ToolSource("capability", capability_id="slack"), "post"
        )

    async def test_an_mcp_tool_goes_by_the_servers_own_name(self) -> None:
        tools = (
            await RuleTargeted(FunctionToolset([_named("send")]), source=MAIL)
            .prefixed("mail")
            .get_tools(_context())
        )

        assert rule_target(tools["mail_send"].tool_def, {}) == RuleTarget(MAIL, "send")

    def test_opening_a_skill_is_a_tool_of_the_skills_capability(self) -> None:
        assert rule_target(ToolDefinition(name=READ_SKILL), {}) == RuleTarget(
            ToolSource("capability", capability_id="skills"), LOAD_CAPABILITY
        )

    def test_a_tool_nothing_marked_has_no_name_a_rule_could_use(self) -> None:
        assert rule_target(ToolDefinition(name="send"), {}) is None

    def test_a_server_cannot_pass_its_tool_off_as_another(self) -> None:
        # What a server sends lands under `meta`, and only the platform writes the mark.
        forged = ToolDefinition(name="send", metadata={RULE_TARGET: ["platform", "send"]})

        assert rule_target(forged, {}) is None

    def test_every_server_has_a_source(self) -> None:
        url = "https://mcp.acme.com/v1"
        account = ToolSource("mcp", catalog_key="gmail")

        assert _rule_source(McpServerSpec(name="mail", url=url, headers={})) == ToolSource(
            "mcp", addresses=frozenset({server_address(url)})
        )
        assert (
            _rule_source(McpServerSpec(name="mail", url=url, headers={}, rule_source=account))
            == account
        )
        assert _rule_source(
            McpServerSpec(name="agenticos", url=url, headers={}, in_process=object())
        ) == ToolSource("platform")


def _named(name: str) -> Any:
    def tool() -> str:
        return "ok"

    tool.__name__ = name
    return tool


def _context() -> RunContext[AgentDeps]:
    return RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage())


class TestReadingTheRulesAgain:
    def _reader(self, first: RuleBook, read: AsyncMock) -> OrganizationRules:
        return OrganizationRules(first, read=read, refused=lambda _request: None)

    async def _decision(self, rules: OrganizationRules, **options: Any) -> str | None:
        tool = ToolDefinition(name="send", metadata={RULE_TARGET: RuleTarget(MAIL, "send")})
        ruling = await rules.ruling(tool, {}, ARGS, **options)
        return ruling and ruling.decision

    async def test_a_fresh_read_is_used_again(self) -> None:
        read = AsyncMock(return_value=RuleBook())
        rules = self._reader(RuleBook([_rule("deny")]), read)

        assert await self._decision(rules) == "deny"
        read.assert_not_awaited()

    async def test_a_rule_written_during_the_run_counts(self) -> None:
        rules = self._reader(RuleBook(), AsyncMock(return_value=RuleBook([_rule("deny")])))

        assert await self._decision(rules) is None
        assert await self._decision(rules, max_age=0) == "deny"

    async def test_a_failed_read_keeps_the_last_rules(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        read = AsyncMock(side_effect=ConnectionError("gone"))
        rules = self._reader(RuleBook([_rule("deny")]), read)

        assert await self._decision(rules, max_age=0) == "deny"
        assert "Could not read the tool rules again" in caplog.text

    async def test_calls_waiting_for_one_read_share_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = iter([0.0])
        now = [0.0]
        monkeypatch.setattr("app.agents.organization_rules.monotonic", lambda: next(clock, now[0]))
        reads = 0

        async def read() -> RuleBook:
            nonlocal reads
            reads += 1
            await anyio.lowlevel.checkpoint()
            return RuleBook([_rule("deny")])

        rules = OrganizationRules(RuleBook(), read=read, refused=lambda _request: None)
        now[0] = 60.0
        seen: list[str | None] = []

        async def ask() -> None:
            seen.append(await self._decision(rules))

        async with anyio.create_task_group() as calls:
            for _ in range(3):
                calls.start_soon(ask)

        assert seen == ["deny"] * 3
        assert reads == 1

    async def test_a_tool_no_rule_can_name_costs_no_read(self) -> None:
        read = AsyncMock(return_value=RuleBook())
        rules = self._reader(RuleBook(), read)

        assert await rules.ruling(ToolDefinition(name="send"), {}, ARGS, max_age=0) is None
        read.assert_not_awaited()


class TestARefusedCall:
    async def test_it_does_not_run_and_the_history_names_no_person(self) -> None:
        mail, channel = _Mail(), _channel()

        answer = await _run(mail, channel, _rule("deny"))

        assert mail.sent == []
        assert ALLOWED in answer
        assert ARGS["to"] not in answer
        [entry] = channel.requested
        assert (entry.tool_name, entry.tool_args, entry.refused_by_rule) == ("send", ARGS, True)
        assert channel.parked == {}

    async def test_only_the_arguments_the_rule_is_about_are_refused(self) -> None:
        mail, channel = _Mail(), _channel()
        model = _model(("send", {"to": "ann@acme.com"}), ("send", {"to": "bob@other.com"}))
        gate = ApprovalGate(rules=_rules(channel, _rule("deny", outside="acme.com")))

        await mail.agent(gate, model=model).run("go", deps=_deps(channel))

        assert mail.sent == ["ann@acme.com"]
        assert [entry.tool_args for entry in channel.requested] == [{"to": "bob@other.com"}]

    @pytest.mark.parametrize(
        "waiver",
        [
            {"standing_consent_by": uuid.uuid4()},
            {
                "full_chat_consent": AuthContext(
                    user_id=uuid.uuid4(),
                    organization_id=uuid.uuid4(),
                    role=OrgRoleName.OWNER.value,
                )
            },
            {"tool_consent": AsyncMock(return_value=uuid.uuid4())},
        ],
        ids=["optional", "full", "remembered"],
    )
    async def test_no_consent_lets_it_run(self, waiver: dict[str, Any]) -> None:
        mail, channel = _Mail(asks=True), _channel(**waiver)

        await _run(mail, channel, _rule("deny"))

        assert mail.sent == []

    async def test_a_standing_consent_to_an_ask_does_not_lift_a_deny(self) -> None:
        mail, channel = _Mail(), _channel()
        ask = _rule()

        await _run(mail, channel, ask, _rule("deny"), consents=[_consent(ask)])

        assert mail.sent == []

    async def test_a_routine_that_runs_it_freely_is_refused_too(self) -> None:
        mail, channel = _Mail(), _channel()
        policy = _routine(required=True, consented_by=uuid.uuid4())

        await _run(mail, channel, _rule("deny"), routine_policy=policy)

        assert mail.sent == []
        policy.assert_not_awaited()

    async def test_a_background_delegates_refusal_is_recorded_all_the_same(self) -> None:
        mail, channel = _Mail(), _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule("deny")))

        await mail.agent(gate).run("go", deps=_deps(None))

        assert mail.sent == []
        assert [entry.refused_by_rule for entry in channel.requested] == [True]

    async def test_a_call_kept_from_the_people_using_the_agent_leaves_no_row(self) -> None:
        mail, channel = _Mail(), _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule("deny")))
        deps = _deps(channel)
        deps.tool_identities["call-0"] = ToolIdentity(ui_visibility="private")

        result = await mail.agent(gate).run("go", deps=deps)

        assert ALLOWED in result.output
        assert channel.requested == []

    async def test_arguments_that_are_not_json_are_refused_and_left_out(self) -> None:
        channel = _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule("deny")))
        tool = ToolDefinition(name="send", metadata={RULE_TARGET: RuleTarget(MAIL, "send")})
        context = _context()
        handler = AsyncMock()

        answer = await gate.wrap_tool_execute(
            context,
            call=ToolCallPart("send", {}, tool_call_id="call-0"),
            tool_def=tool,
            args={"to": object()},
            handler=handler,
        )

        assert ALLOWED in answer
        handler.assert_not_awaited()
        assert [entry.tool_args for entry in channel.requested] == [{}]


class TestACallTheOrganizationAsksAbout:
    async def test_it_waits_for_a_person_and_then_runs(self) -> None:
        mail, channel = _Mail(), _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule()))
        parked = await mail.agent(gate).run("go", deps=_deps(channel))

        assert isinstance(parked.output, DeferredToolRequests)
        assert mail.sent == []
        [entry] = channel.requested
        assert (entry.required_by_org, entry.always_asks, entry.standing) == (True, False, False)

        resumed = _channel(decided={"call-0": ApprovalGranted(ARGS, by_person=True)})
        await mail.agent(ApprovalGate(rules=_rules(resumed, _rule()))).run(
            deps=_deps(resumed),
            message_history=parked.all_messages(),
            deferred_tool_results=DeferredToolResults(approvals={"call-0": ToolApproved()}),
        )

        assert mail.sent == [ARGS["to"]]

    @pytest.mark.parametrize(
        "waiver",
        [
            {"standing_consent_by": uuid.uuid4()},
            {
                "full_chat_consent": AuthContext(
                    user_id=uuid.uuid4(),
                    organization_id=uuid.uuid4(),
                    role=OrgRoleName.OWNER.value,
                )
            },
            {"tool_consent": AsyncMock(return_value=uuid.uuid4())},
        ],
        ids=["optional", "full", "remembered"],
    )
    async def test_a_consent_given_in_the_chat_does_not_answer_it(
        self, waiver: dict[str, Any]
    ) -> None:
        mail, channel = _Mail(asks=True), _channel(**waiver)

        output = await _run(mail, channel, _rule())

        assert isinstance(output, DeferredToolRequests)
        assert mail.sent == []

    async def test_an_approved_plan_that_lists_the_call_does(self) -> None:
        person = uuid.uuid4()
        grant = PlanGrant(person=person, plan_approval_id=uuid.uuid4())
        channel = _channel(plan_consent=AsyncMock(return_value=grant))
        request = ApprovalRequest(
            capability_id=None,
            tool_name="agenticos_send",
            tool_call_id="call-0",
            tool_args=ARGS,
            platform_call=True,
            required_by_org=True,
        )

        assert isinstance(await channel(request), ApprovalGranted)
        assert [entry.tool_consented_by for entry in channel.requested] == [person]

    async def test_a_run_nobody_follows_goes_on_without_it(self) -> None:
        mail, channel = _Mail(), _channel(nobody_waits=True)

        await _run(mail, channel, _rule())

        assert mail.sent == []
        assert channel.held_back == 1
        assert channel.requested == []

    async def test_where_nobody_can_be_asked_it_is_refused(self) -> None:
        mail, channel = _Mail(), _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule()))

        result = await mail.agent(gate).run("go", deps=_deps(None))

        assert mail.sent == []
        assert "cannot ask anyone" in result.output

    async def test_the_approval_reviewer_may_not_release_it(self) -> None:
        mail, channel = _Mail(asks=True), _channel()

        await _run(mail, channel, _rule())

        assert channel.reviewable("call-0") is None
        assert channel.release_reviewed("call-0", reviewer="second-look") is False

    async def test_a_rule_written_after_the_reviewer_released_a_call_asks_again(self) -> None:
        channel = _channel()
        request = ApprovalRequest(
            capability_id=None,
            tool_name="send",
            tool_call_id="call-0",
            tool_args=ARGS,
            gated_by_spec_alone=True,
        )
        assert isinstance(await channel(request), ApprovalPending)
        assert channel.release_reviewed("call-0", reviewer="second-look") is True

        assert isinstance(await channel(replace(request, required_by_org=True)), ApprovalPending)
        assert [(entry.reviewed_by, entry.required_by_org) for entry in channel.requested] == [
            (None, True)
        ]

    async def test_a_person_on_a_call_may_release_it(self) -> None:
        channel = _channel()
        request = ApprovalRequest(
            capability_id=None,
            tool_name="send",
            tool_call_id="call-0",
            tool_args=ARGS,
            required_by_org=True,
        )
        await channel(request)
        taken = channel.take_parked("call-0")
        assert taken is not None and taken.required_by_org
        channel.release_taken(taken)

        decision = await channel(request)

        assert isinstance(decision, ApprovalGranted) and decision.by_person


class TestAStandingConsent:
    async def test_it_lets_the_call_run_and_the_history_says_whose_it_was(self) -> None:
        mail, channel, rule = _Mail(), _channel(nobody_waits=True), _rule()
        consent = _consent(rule)

        await _run(mail, channel, rule, consents=[consent])

        assert mail.sent == [ARGS["to"]]
        [entry] = channel.requested
        assert (entry.standing, entry.tool_consented_by) == (True, consent.given_by)
        assert channel.parked == {}

    async def test_it_outlives_the_account_of_whoever_gave_it(self) -> None:
        mail, channel, rule = _Mail(), _channel(), _rule()

        await _run(mail, channel, rule, consents=[_consent(rule, given_by=None)])

        assert mail.sent == [ARGS["to"]]
        [entry] = channel.requested
        assert (entry.standing, entry.tool_consented_by) == (True, None)
        assert channel.parked == {}

    @pytest.mark.parametrize(
        "change",
        [
            {"tool": "reply"},
            {"account": replace(MAIL_ACCOUNT, connection_id=uuid.uuid4())},
            {"account": replace(MAIL_ACCOUNT, address=server_address("https://other.example/mcp"))},
            {"account": None},
            {"rule_id": uuid.uuid4()},
        ],
        ids=["tool", "account", "server", "no-account", "rule"],
    )
    async def test_it_covers_one_tool_of_one_account_under_one_rule(
        self, change: dict[str, Any]
    ) -> None:
        mail, channel, rule = _Mail(), _channel(), _rule(tool=None)

        await _run(mail, channel, rule, consents=[replace(_consent(rule), **change)])

        assert mail.sent == []

    @pytest.mark.parametrize(
        ("given", "called", "whole_host", "holds"),
        [
            ("https://mail.example/mcp", "https://MAIL.example:443/sse", False, True),
            ("https://gate.example/crm/mcp", "https://gate.example/books/mcp", False, False),
            ("https://mcp.notion.com/mcp", "https://mcp.notion.com/v2/mcp", True, True),
            ("https://mcp.notion.com/mcp", "https://notion.example/mcp", True, False),
            ("not a url", "not a url", False, False),
        ],
        ids=["same", "another-path", "a-services-own-host", "another-host", "unreadable"],
    )
    def test_it_is_for_the_server_the_connection_had(
        self, given: str, called: str, whole_host: bool, holds: bool
    ) -> None:
        account = replace(MAIL_ACCOUNT, address=server_address(given))
        consent = _consent(_rule(), account=account, whole_host=whole_host)

        assert consent.is_for(replace(account, address=server_address(called))) is holds

    async def test_each_rule_that_asks_needs_its_own(self) -> None:
        mail, channel = _Mail(), _channel()
        first, second = _rule(), _rule(tool=None)

        await _run(mail, channel, first, second, consents=[_consent(first)])
        assert mail.sent == []

        both = [_consent(first), _consent(second)]
        await _run(mail, _channel(), first, second, consents=both)
        assert mail.sent == [ARGS["to"]]

    async def test_it_does_not_answer_the_agents_own_approval(self) -> None:
        mail, channel, rule = _Mail(asks=True), _channel(), _rule()

        output = await _run(mail, channel, rule, consents=[_consent(rule)])

        assert isinstance(output, DeferredToolRequests)
        assert channel.requested[0].required_by_org is False

    @pytest.mark.parametrize(
        ("decision", "runs"),
        [
            (RoutineToolDecision(required=True), True),
            (RoutineToolDecision(required=True, asks_by_choice=True), False),
            (RoutineToolDecision(required=True, consented_by=uuid.uuid4()), True),
            (RoutineToolDecision(), True),
        ],
        ids=["cannot-allow", "ask-first", "run-freely", "agent-decides"],
    )
    async def test_in_a_routine_it_stands_in_for_run_freely(
        self, decision: RoutineToolDecision, runs: bool
    ) -> None:
        mail, channel, rule = _Mail(), _channel(), _rule()

        await _run(
            mail,
            channel,
            rule,
            consents=[_consent(rule)],
            routine_policy=AsyncMock(return_value=decision),
        )

        assert bool(mail.sent) is runs

    async def test_run_freely_alone_does_not_answer_the_organization(self) -> None:
        mail, channel = _Mail(), _channel(nobody_waits=True)
        policy = _routine(required=True, consented_by=uuid.uuid4())

        await _run(mail, channel, _rule(), routine_policy=policy)

        assert mail.sent == []
        assert channel.held_back == 1


class TestWhatAPersonApproved:
    async def test_a_deny_written_while_somebody_decided_still_refuses(self) -> None:
        mail = _Mail()
        channel = _channel(decided={"call-0": ApprovalGranted(ARGS, by_person=True)})
        rules = _rules(channel, _rule(), later=RuleBook([_rule("deny")]))

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(
                "app.agents.capabilities.approval._capability.AFTER_A_DECISION_SECONDS", 0
            )
            result = await mail.agent(ApprovalGate(rules=rules)).run("go", deps=_deps(channel))

        assert mail.sent == []
        assert ALLOWED in result.output
        assert [entry.refused_by_rule for entry in channel.requested] == [True]

    async def test_the_deny_is_held_against_the_arguments_that_would_run(self) -> None:
        mail = _Mail()
        outside = {"to": "bob@other.com"}
        channel = _channel(decided={"call-0": ApprovalGranted(outside, by_person=True)})

        await _run(mail, channel, _rule(), _rule("deny", outside="acme.com"))

        assert mail.sent == []
        assert [entry.tool_args for entry in channel.requested] == [outside]

    async def test_a_plan_whose_step_is_refused_then_is_told_it_failed(self) -> None:
        settled: list[object | None] = []
        mail = _Mail()
        granted = ApprovalGranted({"to": "bob@other.com"}, on_result=settled.append)
        channel = _channel(decided={"call-0": granted})

        await _run(mail, channel, _rule(), _rule("deny", outside="acme.com"))

        assert settled == [None]


class TestARuleThatBeganToRefuse:
    @pytest.mark.parametrize("asks", [True, False], ids=["chat-consent", "standing-consent"])
    async def test_the_history_keeps_the_refusal_and_not_the_consent(
        self, monkeypatch: pytest.MonkeyPatch, asks: bool
    ) -> None:
        monkeypatch.setattr(
            "app.agents.capabilities.approval._capability.AFTER_A_DECISION_SECONDS", 0
        )
        mail, channel, rule = _Mail(asks=asks), _channel(standing_consent_by=uuid.uuid4()), _rule()
        rules = _rules(
            channel,
            *([] if asks else [rule]),
            consents=[_consent(rule)],
            later=RuleBook([_rule("deny")]),
        )

        await mail.agent(ApprovalGate(rules=rules)).run("go", deps=_deps(channel))

        assert mail.sent == []
        [entry] = channel.requested
        assert (entry.refused_by_rule, entry.required_by_org, entry.standing) == (
            True,
            False,
            False,
        )

    async def test_a_call_the_reviewer_released_is_only_refused(self) -> None:
        channel = _channel()
        request = ApprovalRequest(
            capability_id=None,
            tool_name="send",
            tool_call_id="call-0",
            tool_args=ARGS,
            gated_by_spec_alone=True,
        )
        await channel(request)
        channel.release_reviewed("call-0", reviewer="second-look")

        granted = await channel(request)
        assert isinstance(granted, ApprovalGranted)
        granted.call_off()

        assert channel.requested == []


class TestARuleThatBeganToAsk:
    """The channel granted a call before the organization wanted a person's answer to it."""

    @pytest.fixture(autouse=True)
    def _read_again_at_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.agents.capabilities.approval._capability.AFTER_A_DECISION_SECONDS", 0
        )

    async def test_a_consent_given_in_the_chat_does_not_answer_it(self) -> None:
        mail, channel = _Mail(asks=True), _channel(standing_consent_by=uuid.uuid4())
        agent = mail.agent(ApprovalGate(rules=_rules(channel, later=RuleBook([_rule()]))))

        first = await agent.run("go", deps=_deps(channel))
        assert mail.sent == []
        assert "Call it again" in first.output

        second = await agent.run("go", deps=_deps(channel))
        assert mail.sent == []
        assert isinstance(second.output, DeferredToolRequests)
        # The call that never ran is in the history as held back, under no consent.
        held, waiting = channel.requested
        assert (held.refused_by_rule, held.required_by_org, held.standing) == (True, True, False)
        assert (waiting.refused_by_rule, waiting.required_by_org) == (False, True)
        assert list(channel.parked) == [str(waiting.approval_id)]

    async def test_a_standing_consent_taken_back_meanwhile_does_not_answer_it(self) -> None:
        mail, channel, rule = _Mail(), _channel(), _rule()
        rules = _rules(channel, rule, consents=[_consent(rule)], later=RuleBook([rule]))
        agent = mail.agent(ApprovalGate(rules=rules))

        first = await agent.run("go", deps=_deps(channel))
        assert mail.sent == []
        assert "Call it again" in first.output
        [held] = channel.requested
        assert (held.refused_by_rule, held.required_by_org, held.standing) == (True, True, False)

        second = await agent.run("go", deps=_deps(channel))
        assert mail.sent == []
        assert isinstance(second.output, DeferredToolRequests)

    async def test_a_persons_answer_does(self) -> None:
        mail = _Mail(asks=True)
        channel = _channel(decided={"call-0": ApprovalGranted(ARGS, by_person=True)})
        gate = ApprovalGate(rules=_rules(channel, later=RuleBook([_rule()])))

        await mail.agent(gate).run("go", deps=_deps(channel))

        assert mail.sent == [ARGS["to"]]

    async def test_a_plan_approved_under_the_rule_still_does(self) -> None:
        settled: list[object | None] = []
        mail = _Mail()
        channel = _channel(decided={"call-0": ApprovalGranted(ARGS, on_result=settled.append)})

        await _run(mail, channel, _rule())

        assert mail.sent == [ARGS["to"]]
        assert settled == ["sent"]

    async def test_a_plan_whose_step_waits_after_all_is_told_it_did_not_run(self) -> None:
        settled: list[object | None] = []
        mail = _Mail(asks=True)
        channel = _channel(decided={"call-0": ApprovalGranted(ARGS, on_result=settled.append)})
        gate = ApprovalGate(rules=_rules(channel, later=RuleBook([_rule()])))

        await mail.agent(gate).run("go", deps=_deps(channel))

        assert mail.sent == []
        assert settled == [None]


class TestTheOtherGuards:
    async def test_a_refused_call_is_not_put_to_the_judge(self) -> None:
        mail, channel = _Mail(), _channel()
        rules = _rules(channel, _rule("deny"))
        asked = AsyncMock()
        judge = PreGateJudge(
            name="injection",
            model=FunctionModel(asked),
            model_settings=None,
            question="Is this safe?",
            rules=rules,
        )

        result = await mail.agent(judge, ApprovalGate(rules=rules)).run("go", deps=_deps(channel))

        assert ALLOWED in result.output
        asked.assert_not_awaited()
        assert [entry.judged_by for entry in channel.requested] == [None]

    @pytest.mark.parametrize(
        ("decision", "told"), [("deny", ALLOWED), ("ask", "evaluation run cannot ask anyone")]
    )
    async def test_an_eval_run_holds_the_call_and_records_it(
        self, decision: str, told: str
    ) -> None:
        channel, isolation = _channel(), RunIsolation()
        handler = AsyncMock()
        guard = IsolationGuard(
            isolation=isolation, approval=ApprovalGate(rules=_rules(channel, _rule(decision)))
        )
        tool = ToolDefinition(
            name="send",
            metadata={
                RULE_TARGET: RuleTarget(MAIL, "send"),
                MCP_ISOLATION: {"test": True, "trust_read_only_hints": False},
            },
        )

        answer = await guard.wrap_tool_execute(
            _context(),
            call=ToolCallPart("send", ARGS, tool_call_id="call-0"),
            tool_def=tool,
            args=ARGS,
            handler=handler,
        )

        handler.assert_not_awaited()
        assert told in answer
        assert [(held.outcome, held.reason) for held in isolation.intercepted] == [
            (InterceptionOutcome.BLOCKED, InterceptionReason.NEEDS_APPROVAL)
        ]

    async def test_a_delegates_call_waits_under_the_delegates_name(self) -> None:
        channel = _channel()
        delegate = ActingDelegate(name="mailer", task_id="task-1", agent_id=uuid.uuid4(), depth=1)
        mail = _Mail()

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr("app.services.agent_runner.acting_delegate", lambda: delegate)
            await _run(mail, channel, _rule())
            await _run(mail, channel, _rule("deny"))

        assert [entry.subagent for entry in channel.requested] == ["mailer", "mailer"]


class TestToolsTheProviderRuns:
    def _binding(self, method: str) -> CapabilityBinding:
        return CapabilityBinding(capability_id="web_research", config={"method": method})

    def _covering(self, tool: str | None) -> OrganizationRules:
        rule = RuleInForce(
            ToolRule.model_validate(
                {
                    "decision": "ask",
                    "tool": {"source": "capability", "capability_id": "web_research", "tool": tool},
                }
            )
        )
        return _rules(_channel(), rule)

    def test_a_ruled_tool_runs_here_where_the_gate_sees_it(self) -> None:
        native = self._binding("native")

        assert _within_reach(native, self._covering(None)).config != native.config
        assert _within_reach(native, self._covering("web_search")).config != native.config

    def test_without_a_rule_the_provider_keeps_it(self) -> None:
        native = self._binding("native")

        assert _within_reach(native, _rules(_channel(), _rule())) is native


class TestAScript:
    def _agent(
        self, mail: _Mail, gate: ApprovalGate, model: FunctionModel
    ) -> Agent[AgentDeps, Any]:
        return mail.agent(
            gate,
            code_mode(
                approval_required=frozenset(),
                asking=frozenset(),
                under_rule=gate.ruled,
                max_tool_calls=5,
            ),
            model=model,
        )

    def _script(self, code: str) -> FunctionModel:
        return _model(("run_code", {"code": code}))

    async def test_a_ruled_call_in_a_script_waits_for_a_person(self) -> None:
        mail, channel = _Mail(), _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule()))
        script = self._script("await send(to='ann@acme.com')")

        result = await self._agent(mail, gate, script).run("go", deps=_deps(channel))

        assert isinstance(result.output, DeferredToolRequests)
        assert mail.sent == []
        assert [entry.required_by_org for entry in channel.requested] == [True]

    async def test_a_refused_call_raises_in_the_script(self) -> None:
        mail, channel = _Mail(), _channel()
        gate = ApprovalGate(rules=_rules(channel, _rule("deny")))
        code = (
            "try:\n    await send(to='ann@acme.com')\nexcept Exception as error:\n    print(error)"
        )

        result = await self._agent(mail, gate, self._script(code)).run("go", deps=_deps(channel))

        assert mail.sent == []
        assert "do not allow this tool call" in result.output

    async def test_a_rule_written_while_a_script_runs_refuses_what_cannot_wait(self) -> None:
        mail, channel = _Mail(), _channel()
        # Read once for the script and again for the call it makes.
        books = [RuleBook(), RuleBook([_rule()])]
        rules = OrganizationRules(
            RuleBook(), read=AsyncMock(side_effect=books), refused=channel.record_ruled_refusal
        )
        gate = ApprovalGate(rules=rules)
        code = (
            "try:\n    await send(to='ann@acme.com')\nexcept Exception as error:\n    print(error)"
        )

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(ApprovalGate.ruling, "__kwdefaults__", {"max_age": 0})
            result = await self._agent(mail, gate, self._script(code)).run(
                "go", deps=_deps(channel)
            )

        assert mail.sent == []
        assert channel.requested == []
        assert "outside the script" in result.output

    async def test_a_rule_that_began_to_ask_raises_in_the_script(self) -> None:
        mail, channel = _Mail(asks=True), _channel(standing_consent_by=uuid.uuid4())
        gate = ApprovalGate(rules=_rules(channel, later=RuleBook([_rule()])))
        code = (
            "try:\n    await send(to='ann@acme.com')\nexcept Exception as error:\n    print(error)"
        )

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(
                "app.agents.capabilities.approval._capability.AFTER_A_DECISION_SECONDS", 0
            )
            result = await self._agent(mail, gate, self._script(code)).run(
                "go", deps=_deps(channel)
            )

        assert mail.sent == []
        assert "Call it again" in result.output
