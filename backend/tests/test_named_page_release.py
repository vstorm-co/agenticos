"""A page the person wrote is fetched without asking; every other call still asks.

Four parts carry it, and each is tested where it lives: the gate lifts only the
spec's own gate, `web_fetch` releases only an exact address the person wrote and
holds the fetch to its host, the policy binds the check to its binding's
setting, and the runner reads the person's own words and nothing else.
"""

import uuid
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from pydantic_ai import ApprovalRequired, ModelRetry
from pydantic_ai._run_context import RunContext
from pydantic_ai.capabilities import WebFetch
from pydantic_ai.common_tools import web_fetch as web_fetch_module
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import Tool, ToolDefinition
from pydantic_ai.usage import RunUsage

from app.agents.approval import ApprovalPending, ApprovalRejected, released_call
from app.agents.capabilities import CapabilityToolInfo, load_builtins, register
from app.agents.capabilities import get as get_capability
from app.agents.capabilities._registry import CapabilityBinding, build
from app.agents.capabilities.approval import ApprovalGate, released_checks
from app.agents.capabilities.web_fetch import WebFetchConfig, _named_page
from app.agents.code_checkpoint import CodeApprovalPause, CodeContinuations
from app.agents.deps import AgentDeps
from app.agents.durable_code import active_code
from app.agents.routine_actions import RoutineToolDecision
from app.agents.spec import AgentSpec
from app.agents.steering import SteeringInbox
from app.db.models.agent_run import RunSurface
from app.services.agent_runner import _person_pages

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PAGE = "https://example.com/pricing"
ON = WebFetchConfig(named_pages_without_approval=True)


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


def _deps(pages: frozenset[str] | None = frozenset({PAGE}), **fields: Any) -> AgentDeps:
    fields.setdefault("request_approval", AsyncMock(return_value=ApprovalPending()))
    return AgentDeps(run_id=uuid.uuid4(), person_pages=pages, **fields)


def _ctx(deps: AgentDeps, *, replayed: bool = False) -> MagicMock:
    ctx = MagicMock()
    ctx.deps = deps
    ctx.tool_call_approved = replayed
    return ctx


def _fetch_def(capability_id: str | None = "web_fetch") -> ToolDefinition:
    return ToolDefinition(
        name="web_fetch",
        parameters_json_schema={"type": "object", "properties": {}},
        capability_id=capability_id,
    )


async def _run_through(
    gate: ApprovalGate, deps: AgentDeps, url: str = PAGE, *, replayed: bool = False
) -> list[str | None]:
    """The gate around one fetch; what the tool saw of `released_call` if it ran."""
    seen: list[str | None] = []

    async def tool(args: dict[str, Any]) -> str:
        seen.append(released_call.get())
        return "page"

    await gate.wrap_tool_execute(
        _ctx(deps, replayed=replayed),
        call=ToolCallPart(tool_name="web_fetch", args={"url": url}, tool_call_id="fetch-1"),
        tool_def=_fetch_def(),
        args={"url": url},
        handler=tool,
    )
    return seen


def _gate(check: AsyncMock | None = None, **fields: Any) -> ApprovalGate:
    return ApprovalGate(
        required_tool_names=frozenset({"web_fetch"}),
        released_checks={"web_fetch": check or AsyncMock(return_value=True)},
        **fields,
    )


class TestTheGate:
    async def test_a_released_call_runs_unasked_and_knows_it_was_released(self) -> None:
        ask = AsyncMock(return_value=ApprovalPending())

        seen = await _run_through(_gate(), _deps(request_approval=ask))

        assert seen == ["fetch-1"]
        assert released_call.get() is None
        ask.assert_not_awaited()

    async def test_a_call_a_person_already_rejected_is_not_released_on_replay(self) -> None:
        """Naming the page after the call parked does not overturn the decision on it."""
        ask = AsyncMock(return_value=ApprovalRejected(note="not this one"))

        seen = await _run_through(_gate(), _deps(request_approval=ask), replayed=True)

        assert seen == []
        ask.assert_awaited_once()

    async def test_a_call_its_check_does_not_release_still_asks(self) -> None:
        with pytest.raises(ApprovalRequired):
            await _run_through(_gate(AsyncMock(return_value=False)), _deps())

    async def test_a_check_that_fails_asks(self) -> None:
        with pytest.raises(ApprovalRequired):
            await _run_through(_gate(AsyncMock(side_effect=RuntimeError("down"))), _deps())

    async def test_a_tool_that_always_asks_is_never_released(self) -> None:
        gate = _gate(always_asking_tool_names=frozenset({"web_fetch"}))

        with pytest.raises(ApprovalRequired):
            await _run_through(gate, _deps())

    async def test_a_session_that_asks_about_everything_is_asked(self) -> None:
        with pytest.raises(ApprovalRequired):
            await _run_through(_gate(gate_every_tool=True), _deps())

    async def test_a_routine_floor_is_not_lifted(self) -> None:
        gate = _gate(routine_policy=AsyncMock(return_value=RoutineToolDecision(required=True)))

        with pytest.raises(ApprovalRequired):
            await _run_through(gate, _deps())

    async def test_a_code_continuation_waiting_for_its_answer_is_not_lifted(self) -> None:
        continuations = MagicMock(spec=CodeContinuations)
        continuations.requires_approval.return_value = True
        token = active_code.set("fetch-1")
        try:
            with pytest.raises(CodeApprovalPause):
                await _run_through(_gate(), _deps(code_continuations=continuations))
        finally:
            active_code.reset(token)

    async def test_a_tool_the_spec_does_not_gate_is_not_the_checks_to_answer(self) -> None:
        check = AsyncMock(return_value=True)
        gate = ApprovalGate(gate_every_tool=True, released_checks={"web_fetch": check})

        with pytest.raises(ApprovalRequired):
            await _run_through(gate, _deps())
        check.assert_not_awaited()

    async def test_a_server_tool_of_the_same_name_is_not_released(self) -> None:
        check = AsyncMock(return_value=True)
        gate = ApprovalGate(gate_every_tool=True, released_checks={"web_fetch": check})

        with pytest.raises(ApprovalRequired):
            await gate.wrap_tool_execute(
                _ctx(_deps()),
                call=ToolCallPart(tool_name="web_fetch", args={"url": PAGE}, tool_call_id="m"),
                tool_def=_fetch_def(capability_id=None),
                args={"url": PAGE},
                handler=AsyncMock(),
            )
        check.assert_not_awaited()


class TestWhichFetchIsReleased:
    async def test_the_exact_address_the_person_wrote(self) -> None:
        assert await _named_page(_deps(), {"url": "https://Example.com/pricing/#plans"}, ON)

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/pricing?q=from-the-conversation",
            "https://example.com/pricing/annual",
            "https://example.com/",
            "https://docs.example.com/pricing",
            "http://example.com/pricing",
            "https://example.com:8443/pricing",
        ],
    )
    async def test_another_address_on_the_same_host_asks(self, url: str) -> None:
        assert not await _named_page(_deps(), {"url": url}, ON)

    async def test_a_bare_domain_releases_its_root_page_only(self) -> None:
        deps = _deps(frozenset({"https://example.com/"}))

        assert await _named_page(deps, {"url": "https://example.com"}, ON)
        assert not await _named_page(deps, {"url": "https://example.com/account"}, ON)

    async def test_an_address_the_person_sent_while_the_run_worked_counts(self) -> None:
        inbox = SteeringInbox()
        inbox.delivered.append("also read https://example.com/terms please")

        deps = _deps(steering=inbox)

        assert await _named_page(deps, {"url": "https://example.com/terms"}, ON)
        assert not await _named_page(deps, {"url": "https://example.com/privacy"}, ON)

    def test_a_delegate_is_handed_the_pages_the_person_sent_while_the_run_worked(self) -> None:
        inbox = SteeringInbox()
        inbox.delivered.append("also read https://example.com/terms")

        child = _deps(steering=inbox).clone_for_subagent()

        assert child.person_pages == {PAGE, "https://example.com/terms"}
        assert _deps(None, steering=inbox).clone_for_subagent().person_pages is None

    async def test_a_binding_that_has_not_opted_in_asks(self) -> None:
        assert not await _named_page(_deps(), {"url": PAGE}, WebFetchConfig())
        assert not await _named_page(_deps(), {"url": PAGE}, None)

    async def test_a_run_nobody_typed_into_releases_nothing(self) -> None:
        assert not await _named_page(_deps(None), {"url": PAGE}, ON)

    @pytest.mark.parametrize("args", [{}, {"url": 3}, {"url": "ftp://example.com/pricing"}])
    async def test_a_call_that_names_no_page_asks(self, args: dict[str, Any]) -> None:
        assert not await _named_page(_deps(), args, ON)


class TestTheBindingDecides:
    def test_only_a_binding_that_opted_in_is_released_and_a_rename_keeps_it(self) -> None:
        spec = AgentSpec(
            name="Reader",
            capabilities=[
                {
                    "id": "web_fetch",
                    "config": {"named_pages_without_approval": True},
                    "tool_overrides": {"web_fetch": {"name": "read_page"}},
                },
                {"id": "web_research"},
                {"id": "memory_files", "enabled": False},
            ],
        )

        assert set(released_checks(spec)) == {"read_page"}

    def test_only_the_tools_a_capability_releases_are_checked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        memory = get_capability("memory_files")
        releasing = replace(memory, released_when={"correct_memory": AsyncMock()})
        monkeypatch.setattr(
            "app.agents.capabilities.approval._policy.get_capability", lambda _: releasing
        )
        spec = AgentSpec(name="Remembers", capabilities=[{"id": "memory_files"}])

        assert set(released_checks(spec)) == {"correct_memory"}

    async def test_the_check_is_handed_its_own_bindings_setting(self) -> None:
        spec = AgentSpec(name="Reader", capabilities=[{"id": "web_fetch"}])

        check = released_checks(spec)["web_fetch"]

        assert not await check(_deps(), {"url": PAGE})

    def test_a_release_for_an_undeclared_tool_is_refused(self) -> None:
        with pytest.raises(RuntimeError, match="releases tools it does not declare"):
            register(
                id="test_releases_a_stranger",
                name="Stranger",
                category="test",
                description="Declares one tool and releases another.",
                tools=[CapabilityToolInfo(id="read", description="Reads.")],
                released_when={"write": AsyncMock(return_value=True)},
            )


def _local_fetch(**config: object) -> Tool[object]:
    capability = build([CapabilityBinding(capability_id="web_fetch", config=config)])[0]
    assert isinstance(capability, WebFetch)
    local = capability.local
    assert isinstance(local, Tool)
    return local


def _fetch_ctx() -> RunContext[None]:
    ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage(), tool_call_id="fetch-1")
    ctx.max_retries = 1
    return ctx


class TestAReleasedFetchStaysOnItsHost:
    async def test_it_may_reach_only_the_host_the_person_wrote(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        allowed: list[object] = []

        async def download(url: str, **kwargs: object) -> httpx2.Response:
            allowed.append(kwargs["allowed_domains"])
            return httpx2.Response(200, text="Plans", headers={"content-type": "text/plain"})

        monkeypatch.setattr(web_fetch_module, "safe_download", download)
        token = released_call.set("fetch-1")
        try:
            await _local_fetch().function(_fetch_ctx(), url=PAGE)
        finally:
            released_call.reset(token)
        await _local_fetch().function(_fetch_ctx(), url=PAGE)

        assert allowed == [["example.com"], None]

    async def test_a_redirect_to_another_site_is_not_followed_and_the_model_is_told(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def download(url: str, **kwargs: object) -> httpx2.Response:
            raise ValueError(
                "Domain 'elsewhere.example' is not in the allowed domains list. "
                f"Allowed: {kwargs['allowed_domains']}"
            )

        monkeypatch.setattr(web_fetch_module, "safe_download", download)
        token = released_call.set("fetch-1")
        try:
            with pytest.raises(ModelRetry, match="redirects to another site") as refusal:
                await _local_fetch().function(_fetch_ctx(), url=PAGE)
        finally:
            released_call.reset(token)

        assert "elsewhere.example" in refusal.value.message

    async def test_another_failure_of_a_released_fetch_reads_as_before(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def download(url: str, **_: object) -> httpx2.Response:
            raise ValueError("Domain 'example.com' is blocked.")

        monkeypatch.setattr(web_fetch_module, "safe_download", download)
        token = released_call.set("fetch-1")
        try:
            with pytest.raises(ModelRetry, match="is blocked"):
                await _local_fetch().function(_fetch_ctx(), url=PAGE)
        finally:
            released_call.reset(token)

    async def test_a_host_outside_the_authors_allowlist_is_refused_as_before(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        allowed: list[object] = []

        async def download(url: str, **kwargs: object) -> httpx2.Response:
            allowed.append(kwargs["allowed_domains"])
            raise ValueError("Domain 'example.com' is not in the allowed domains list.")

        monkeypatch.setattr(web_fetch_module, "safe_download", download)
        local = _local_fetch(allowed_domains=["a.test"])
        token = released_call.set("fetch-1")
        try:
            with pytest.raises(ModelRetry) as refusal:
                await local.function(_fetch_ctx(), url=PAGE)
        finally:
            released_call.reset(token)

        assert allowed == [["a.test"]]
        assert "redirects" not in refusal.value.message


class TestThePersonsOwnWords:
    async def test_what_the_person_wrote_now_and_before_in_this_conversation(self) -> None:
        person, conversation = uuid.uuid4(), uuid.uuid4()
        earlier = AsyncMock(return_value=["start with example.com"])

        with patch("app.services.agent_runner.conversation_repo.words_of", new=earlier):
            pages = await _person_pages(
                MagicMock(),
                conversation_id=conversation,
                person=person,
                surface=RunSurface.SLACK,
                said=f"summarise {PAGE}",
            )

        assert pages == {PAGE, "https://example.com/"}
        asked = earlier.await_args
        assert asked is not None
        assert asked.kwargs["author_user_id"] == person

    async def test_a_turn_with_no_conversation_reads_only_what_was_said(self) -> None:
        pages = await _person_pages(
            MagicMock(),
            conversation_id=None,
            person=uuid.uuid4(),
            surface=RunSurface.WEB,
            said=None,
        )

        assert pages == frozenset()

    @pytest.mark.parametrize(
        "surface",
        [
            RunSurface.API,
            RunSurface.SCHEDULE,
            RunSurface.WORKFLOW,
            RunSurface.EMAIL,
            RunSurface.EMBED,
        ],
    )
    async def test_where_nobody_typed_what_the_run_reads_nothing_is_released(
        self, surface: RunSurface
    ) -> None:
        pages = await _person_pages(
            MagicMock(), conversation_id=None, person=uuid.uuid4(), surface=surface, said=PAGE
        )

        assert pages is None

    async def test_a_run_no_person_answers_for_releases_nothing(self) -> None:
        pages = await _person_pages(
            MagicMock(), conversation_id=None, person=None, surface=RunSurface.WEB, said=PAGE
        )

        assert pages is None
