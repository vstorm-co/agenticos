"""One plan approval for an operator's writes (#3904): what it covers and when."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import anyio
import pytest
from fastmcp import FastMCP

from app.agents.approval import ApprovalGranted, ApprovalPending, ApprovalRequest
from app.core.platform_tool_policy import ALWAYS_ASKS, plan_may_cover
from app.schemas.operator_plan import OperatorPlan
from app.services.agent_runner import ApprovalChannel
from app.services.authz.types import Credential, Execution, Principal
from app.services.operator_plan import PlanGrant, is_next_step, read_plan, step_failed
from app.services.platform_mcp._tools import platform_tools

pytestmark = pytest.mark.anyio

TABLE = "00000000-0000-4000-8000-0000000000e1"
ROUTINE_ARGS = {"agent_id": TABLE, "prompt": "Vendor digest", "cron_expression": "0 9 * * 1"}


def _stored(*steps: dict) -> dict:
    """A plan as `propose_plan`'s approval row stores its arguments."""
    return {"plan": _plan(*steps).model_dump(mode="json")}


def _plan(*steps: dict) -> OperatorPlan:
    return OperatorPlan.model_validate({"title": "Vendor review", "steps": list(steps)})


def _step(tool: str | None, arguments: dict | None, **extra) -> dict:
    return {
        "kind": extra.get("kind", "routine"),
        "name": extra.get("name", "Monday digest"),
        "operation": extra.get("operation", "new"),
        "tool": tool,
        "arguments": arguments,
        "awaits": extra.get("awaits", []),
    }


@pytest.mark.security
@pytest.mark.parametrize(
    ("tool", "covered"),
    [
        ("create_routine", True),
        ("archive_virtual_table", True),
        ("import_virtual_table_records", True),
        ("create_virtual_table_view", True),
        ("publish_agent", False),
        ("delete_task", False),
        ("discard_agent_draft", False),
        ("remove_group_member", False),
        ("decide_approval", False),
        ("change_member_role", False),
        ("invite_member", False),
        ("create_app_public_link", False),
        ("set_resource_visibility", False),
        ("share_resource", False),
        ("unshare_resource", False),
        ("add_group_member", False),
        ("run_agent", False),
        ("propose_plan", False),
    ],
)
def test_a_plan_stands_in_only_for_writes_that_can_be_undone(tool: str, covered: bool) -> None:
    assert plan_may_cover(tool) is covered
    assert read_plan(_plan(_step(tool, {"x": 1}))).steps[0].covered is covered


@pytest.mark.security
@pytest.mark.parametrize(
    ("arguments", "covered"),
    [
        ({"routine_id": "r1", "prompt": "Shorter"}, True),
        ({"routine_id": "r1", "clear_budget": False, "monthly_budget_usd": None}, True),
        ({"routine_id": "r1", "clear_budget": True}, False),
        ({"routine_id": "r1", "monthly_budget_usd": "50"}, False),
    ],
)
def test_a_step_changing_a_routine_s_budget_asks_again(
    arguments: dict[str, object], covered: bool
) -> None:
    """Codex on #3959: a routine's cap changes at once, and spend is never a plan's."""
    assert plan_may_cover("update_routine", arguments) is covered
    assert read_plan(_plan(_step("update_routine", arguments))).steps[0].covered is covered


def test_a_step_without_exact_arguments_or_a_known_write_asks_again() -> None:
    plan = read_plan(
        _plan(
            _step("create_virtual_table_view", {"name": "Board"}, kind="view", awaits=["table_id"]),
            _step(None, None, operation="reuse", kind="table"),
            _step("not_a_tool", {"x": 1}),
        )
    )
    assert [step.covered for step in plan.steps] == [False, False, False]
    assert [step.number for step in plan.steps] == [1, 2, 3]


@pytest.mark.parametrize(
    ("step", "error"),
    [
        (_step(None, None), "names its tool"),
        (_step("create_routine", None), "names its tool"),
        (_step(None, None, operation="change"), "names its tool"),
        (_step(None, None, operation="remove"), "names its tool"),
        (_step("list_virtual_tables", {}, operation="reuse"), "a reuse calls nothing"),
        (_step(None, None, operation="reuse", awaits=["id"]), "a reuse calls nothing"),
        (
            _step("create_virtual_table_view", {"table_id": TABLE}, awaits=["table_id"]),
            "not given yet: table_id",
        ),
    ],
)
def test_a_write_step_names_its_call_and_a_reuse_none(step: dict, error: str) -> None:
    """#3959 review: a `new` step with no tool read as done the moment it was approved."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match=error):
        _plan(step)


def _next(stored: dict, tool: str, arguments: dict, used: int = 0) -> bool:
    return is_next_step(stored, used=used, tool=tool, arguments=arguments)


def test_only_the_exact_call_is_a_covered_step() -> None:
    stored = _stored(_step("create_routine", ROUTINE_ARGS))

    assert _next(stored, "create_routine", dict(ROUTINE_ARGS))
    reordered = dict(reversed(list(ROUTINE_ARGS.items())))
    assert _next(stored, "create_routine", reordered)
    changed = {**ROUTINE_ARGS, "cron_expression": "0 9 * * *"}
    assert not _next(stored, "create_routine", changed)
    added = {**ROUTINE_ARGS, "runs_as_me": True}
    assert not _next(stored, "create_routine", added)
    assert not _next(stored, "create_watch", dict(ROUTINE_ARGS))


def test_a_step_listed_twice_may_run_twice_and_a_broken_plan_covers_nothing() -> None:
    stored = _stored(_step("create_routine", ROUTINE_ARGS), _step("create_routine", ROUTINE_ARGS))
    assert _next(stored, "create_routine", ROUTINE_ARGS, used=1)
    assert not _next(stored, "create_routine", ROUTINE_ARGS, used=2)
    broken = {"plan": {"steps": "all"}}
    assert not _next(broken, "create_routine", ROUTINE_ARGS)


def test_the_steps_run_in_the_approved_order() -> None:
    # #3959 review: a later step called first would land before an earlier step
    # failed and stopped the plan, so it asks again until its turn.
    later = {**ROUTINE_ARGS, "prompt": "Weekly close"}
    stored = _stored(_step("create_routine", ROUTINE_ARGS), _step("create_routine", later))
    assert not _next(stored, "create_routine", later)
    assert _next(stored, "create_routine", ROUTINE_ARGS)
    assert _next(stored, "create_routine", later, used=1)
    assert not _next(stored, "create_routine", ROUTINE_ARGS, used=1)


@pytest.mark.parametrize(
    ("result", "failed"),
    [
        (None, True),
        ("Done.", False),
        ([{"id": "r-1"}], False),
        ({"error": {"message": "No such table"}}, True),
        ({"outcome": "partial"}, True),
        ({"failed": [{"id": "r-2"}]}, True),
        ({"failed": [], "outcome": "completed"}, False),
    ],
)
def test_a_step_failed_when_it_raised_was_refused_or_left_records_as_they_were(
    result: object, failed: bool
) -> None:
    assert step_failed(result) is failed


def test_a_plan_stored_without_its_argument_name_covers_nothing() -> None:
    bare = _plan(_step("create_routine", ROUTINE_ARGS)).model_dump(mode="json")
    assert not _next(bare, "create_routine", ROUTINE_ARGS)


async def test_proposing_a_plan_changes_nothing_and_always_asks() -> None:
    api = MagicMock()
    api.request = AsyncMock()
    server = FastMCP(name="test")
    for tool in platform_tools(api):
        server.tool(tool.function)

    result = await server.call_tool(
        "propose_plan",
        {"plan": {"title": "Vendor review", "steps": [_step("create_routine", ROUTINE_ARGS)]}},
    )

    api.request.assert_not_awaited()
    assert result.structured_content is not None
    assert result.structured_content["steps"][0]["covered"] is True
    assert "propose_plan" in ALWAYS_ASKS


def _request(tool: str = "agenticos_create_routine", **extra) -> ApprovalRequest:
    return ApprovalRequest(
        capability_id=None,
        tool_name=tool,
        tool_call_id=extra.pop("call", "call-1"),
        tool_args=extra.pop("args", dict(ROUTINE_ARGS)),
        platform_call=extra.pop("platform_call", True),
        always_asks=extra.pop("always_asks", True),
    )


class TestTheChannel:
    async def test_an_approved_plan_grants_its_step_and_records_which_plan(self) -> None:
        person, plan = uuid.uuid4(), uuid.uuid4()
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=AsyncMock(return_value=PlanGrant(person, plan)),
        )

        result = await channel(_request())

        assert isinstance(result, ApprovalGranted)
        assert channel.parked == {}
        entry = channel.requested[0]
        assert (entry.standing, entry.tool_consented_by, entry.plan_approval_id) == (
            True,
            person,
            plan,
        )

    async def test_a_call_the_plan_does_not_cover_parks(self) -> None:
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=AsyncMock(return_value=None),
        )
        assert isinstance(await channel(_request()), ApprovalPending)
        assert channel.requested[0].plan_approval_id is None

    async def test_a_tool_that_is_not_the_platform_s_never_asks_the_plan(self) -> None:
        consent = AsyncMock(return_value=PlanGrant(uuid.uuid4(), uuid.uuid4()))
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=consent,
        )
        assert isinstance(
            await channel(_request("send_email", platform_call=False)), ApprovalPending
        )
        consent.assert_not_awaited()

    async def test_the_live_run_s_own_grants_count_against_the_plan(self) -> None:
        person, plan = uuid.uuid4(), uuid.uuid4()
        seen: list[int] = []

        other = {**ROUTINE_ARGS, "prompt": "Other"}
        steps = [ROUTINE_ARGS, other]

        # Steps in order, as `plan_consent` grants them: the run's grants under the
        # plan, whichever step, say which step is next (#3959 review).
        async def consent(request: ApprovalRequest, used_in_run) -> PlanGrant | None:
            used = used_in_run(plan)
            seen.append(used)
            return PlanGrant(person, plan) if request.tool_args == steps[used] else None

        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=consent,
        )

        first = await channel(_request(call="first"))
        assert isinstance(first, ApprovalGranted) and first.on_result is not None
        first.on_result({"id": TABLE})
        assert isinstance(await channel(_request(call="second")), ApprovalPending)
        assert isinstance(await channel(_request(call="third", args=other)), ApprovalGranted)
        assert seen == [0, 1, 1]

    async def test_two_calls_in_flight_together_take_a_one_use_step_once(self) -> None:
        person, plan = uuid.uuid4(), uuid.uuid4()
        both_asking = anyio.Event()
        seen: list[int] = []

        async def consent(request: ApprovalRequest, used_in_run) -> PlanGrant | None:
            seen.append(used_in_run(plan))
            if len(seen) == 2:
                both_asking.set()
            # Without the channel's lock the second call counts its uses here, while
            # the first is still waiting on the database, and sees the step unused.
            with anyio.move_on_after(0.2):
                await both_asking.wait()
            return PlanGrant(person, plan) if seen[-1] == 0 else None

        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=consent,
        )
        decisions: list[object] = []

        async def call(name: str) -> None:
            decisions.append(await channel(_request(call=name)))

        async with anyio.create_task_group() as group:
            group.start_soon(call, "first")
            group.start_soon(call, "second")

        assert sorted(type(decision).__name__ for decision in decisions) == [
            "ApprovalGranted",
            "ApprovalPending",
        ]
        assert seen == [0, 1]


class TestStepsThatNeedNoApproval:
    """#3959 review: a view created without asking left the plan pointing at it, so
    the schema change after it asked again."""

    @pytest.mark.parametrize(
        ("result", "next_step"),
        [
            ({"id": str(TABLE)}, ApprovalGranted),
            ({"error": {"message": "No table"}}, ApprovalPending),
        ],
    )
    async def test_a_listed_call_that_ran_unasked_takes_its_place_and_its_failure_stops_the_plan(
        self, result: dict, next_step: type
    ) -> None:
        person, plan = uuid.uuid4(), uuid.uuid4()
        view = {"table_id": str(TABLE), "name": "Board"}
        steps = [
            ("agenticos_create_virtual_table_view", view),
            ("agenticos_create_routine", ROUTINE_ARGS),
        ]

        async def consent(request: ApprovalRequest, used_in_run) -> PlanGrant | None:
            used = used_in_run(plan)
            listed = used < len(steps) and (request.tool_name, request.tool_args) == steps[used]
            return PlanGrant(person, plan) if listed else None

        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=consent,
        )
        unlisted = _request("agenticos_create_virtual_table_view", call="other", args={})
        assert await channel.ran_unasked(unlisted) is None
        assert channel.requested == []

        settle = await channel.ran_unasked(
            _request("agenticos_create_virtual_table_view", call="view", args=view)
        )
        assert settle is not None
        assert (channel.requested[0].plan_approval_id, channel.requested[0].tool_consented_by) == (
            plan,
            person,
        )
        settle(result)

        # The routine is the plan's next step, unless the view before it failed.
        assert isinstance(await channel(_request(call="routine")), next_step)

    async def test_a_channel_without_plans_or_a_delegate_s_call_counts_nothing(self) -> None:
        bare = ApprovalChannel(
            organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4()
        )
        assert await bare.ran_unasked(_request()) is None

        consent = AsyncMock(return_value=PlanGrant(uuid.uuid4(), uuid.uuid4()))
        planned = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=consent,
        )
        with patch("app.services.agent_runner.acting_delegate", return_value=MagicMock()):
            assert await planned.ran_unasked(_request()) is None
        consent.assert_not_awaited()


class TestOneStepAtATime:
    """#3959 review: a plan's approval assumed each step before the next worked."""

    @staticmethod
    def _channel(consent: AsyncMock | None = None) -> ApprovalChannel:
        person, plan = uuid.uuid4(), uuid.uuid4()
        return ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=consent or AsyncMock(return_value=PlanGrant(person, plan)),
        )

    @pytest.mark.parametrize(
        "result",
        [
            None,
            {"error": {"code": "NOT_FOUND", "message": "No such table"}},
            {"created": 0, "updated": 0, "failed": [{"index": 0}], "outcome": "refused"},
            {"created": 199, "updated": 0, "failed": [{"index": 3}], "outcome": "partial"},
            {"moved": [], "failed": [{"record_id": "r1", "code": "CONFLICT", "message": "x"}]},
        ],
        ids=["raised", "refused", "import-refused", "import-partial", "sprint-moves-failed"],
    )
    async def test_a_step_that_failed_stops_the_plan_and_the_next_asks(self, result) -> None:
        channel = self._channel()
        first = await channel(_request(call="first"))
        assert isinstance(first, ApprovalGranted) and first.on_result is not None
        first.on_result(result)

        assert isinstance(await channel(_request(call="second")), ApprovalPending)
        assert channel.requested[1].plan_approval_id is None

    async def test_a_plan_stopped_before_a_park_stays_stopped_after_it(self) -> None:
        """Approving the step that asked after a failure must not restore the plan for
        the steps after it: the park stores the stopped plan and the resume seeds it."""
        person, plan = uuid.uuid4(), uuid.uuid4()
        before = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            plan_consent=AsyncMock(return_value=PlanGrant(person, plan)),
        )
        first = await before(_request(call="first"))
        assert isinstance(first, ApprovalGranted) and first.on_result is not None
        first.on_result(None)
        assert before.stopped_plans == {plan}

        resumed = ApprovalChannel(
            organization_id=before.organization_id,
            agent_id=before.agent_id,
            run_id=before.run_id,
            plan_consent=AsyncMock(return_value=PlanGrant(person, plan)),
            stopped_plans=set(before.stopped_plans),
        )
        assert isinstance(await resumed(_request(call="third")), ApprovalPending)
        assert resumed.requested[0].plan_approval_id is None

    async def test_a_step_that_worked_lets_the_next_run(self) -> None:
        channel = self._channel()
        first = await channel(_request(call="first"))
        assert isinstance(first, ApprovalGranted) and first.on_result is not None
        first.on_result({"created": 200, "updated": 0, "failed": [], "outcome": "done"})
        assert isinstance(await channel(_request(call="second")), ApprovalGranted)

    async def test_the_next_step_waits_for_the_one_running(self) -> None:
        channel = self._channel()
        first = await channel(_request(call="first"))
        assert isinstance(first, ApprovalGranted) and first.on_result is not None
        decided: list[object] = []

        async def second() -> None:
            decided.append(await channel(_request(call="second")))

        async with anyio.create_task_group() as group:
            group.start_soon(second)
            await anyio.sleep(0.05)
            assert decided == []
            first.on_result({"error": {"code": "CONFLICT", "message": "Changed"}})

        assert len(decided) == 1 and isinstance(decided[0], ApprovalPending)

    async def test_a_call_the_plan_does_not_cover_does_not_wait(self) -> None:
        grant = PlanGrant(uuid.uuid4(), uuid.uuid4())
        channel = self._channel(AsyncMock(side_effect=[grant, None]))
        assert isinstance(await channel(_request(call="first")), ApprovalGranted)
        with anyio.fail_after(1):
            assert isinstance(await channel(_request(call="other")), ApprovalPending)


class TestThePlansConsent:
    """`ApprovalService.plan_consent`: the run's own person, in the run, each step once."""

    @staticmethod
    def _run(user: uuid.UUID, **overrides) -> MagicMock:
        run = MagicMock(
            user_id=user, surface="web", parent_run_id=None, test_spec=None, organization_id=None
        )
        for key, value in overrides.items():
            setattr(run, key, value)
        return run

    @staticmethod
    def _approved(*steps: dict) -> MagicMock:
        return MagicMock(id=uuid.uuid4(), tool_args=_stored(*steps))

    async def _consent(
        self,
        *,
        run: MagicMock | None,
        plans: list[MagicMock],
        recorded: int = 0,
        member: object = True,
        ctx_overrides: dict | None = None,
        used: int = 0,
        args: dict | None = None,
        person: uuid.UUID | None = None,
    ) -> PlanGrant | None:
        from unittest.mock import patch

        from app.core.permissions import OrgRoleName
        from app.services.approvals import ApprovalService

        user = person or (uuid.uuid4() if run is None else run.user_id)
        facts = {
            "user_id": user,
            "organization_id": uuid.uuid4(),
            "active_member_role": OrgRoleName.MEMBER,
            "account_is_app_admin": False,
            "execution": Execution.REQUEST,
            "credential": Credential.SESSION,
            "impersonator_id": None,
            "key_scopes": None,
            "deployment_admin_granted": False,
        }
        facts.update(ctx_overrides or {})
        ctx = Principal(**facts)
        repo = "app.services.approvals.agent_run_repo"
        with (
            patch(f"{repo}.get_run", AsyncMock(return_value=run)),
            patch(f"{repo}.approved_plans", AsyncMock(return_value=plans)) as approved,
            patch(f"{repo}.plan_uses", AsyncMock(return_value=recorded)),
            patch(
                "app.services.authz.PrincipalService.for_member",
                AsyncMock(return_value=MagicMock() if member else None),
            ),
        ):
            granted = await ApprovalService(MagicMock()).plan_consent(
                ctx,
                uuid.uuid4(),
                tool="create_routine",
                tool_id="agenticos_create_routine",
                tool_args=dict(ROUTINE_ARGS) if args is None else args,
                used_in_run=lambda _plan: used,
            )
        if approved.await_args is not None:
            assert approved.await_args.kwargs["tool_id"] == "agenticos_propose_plan"
        return granted

    async def test_the_exact_listed_call_runs_under_the_plan(self) -> None:
        plan = self._approved(_step("create_routine", ROUTINE_ARGS))
        run = self._run(uuid.uuid4())
        assert await self._consent(run=run, plans=[plan]) == (run.user_id, plan.id)

    async def test_a_changed_argument_asks_again(self) -> None:
        plan = self._approved(_step("create_routine", ROUTINE_ARGS))
        changed = {**ROUTINE_ARGS, "prompt": "Something else"}
        assert await self._consent(run=self._run(uuid.uuid4()), plans=[plan], args=changed) is None

    async def test_a_step_runs_once(self) -> None:
        plan = self._approved(_step("create_routine", ROUTINE_ARGS))
        run = self._run(uuid.uuid4())
        assert await self._consent(run=run, plans=[plan], recorded=1) is None
        assert await self._consent(run=run, plans=[plan], used=1) is None

    async def test_a_later_plan_listing_the_call_again_covers_it(self) -> None:
        spent = self._approved(_step("create_routine", ROUTINE_ARGS))
        other = self._approved(_step("create_watch", {"x": 1}))
        again = self._approved(_step("create_routine", ROUTINE_ARGS))
        run = self._run(uuid.uuid4())
        with_one_used = await self._consent(run=run, plans=[other, again], recorded=0)
        assert with_one_used == (run.user_id, again.id)
        assert await self._consent(run=run, plans=[spent], recorded=1) is None

    @pytest.mark.security
    @pytest.mark.parametrize(
        "change",
        [
            {"run": None},
            {"run": {"user_id": uuid.uuid4()}},
            {"run": {"surface": "slack"}},
            {"run": {"parent_run_id": uuid.uuid4()}},
            {"run": {"test_spec": {"draft": True}}},
            {"member": False},
            {"ctx": {"api_key_id": uuid.uuid4()}},
            {"ctx": {"subject_is_publisher_fallback": True}},
        ],
    )
    async def test_nobody_but_the_run_s_own_person_in_its_own_chat_is_covered(
        self, change: dict
    ) -> None:
        plan = self._approved(_step("create_routine", ROUTINE_ARGS))
        person = uuid.uuid4()
        run = None
        if change.get("run", {}) is not None:
            run = self._run(person, **change.get("run", {}))
        granted = await self._consent(
            run=run,
            plans=[plan],
            member=change.get("member", True),
            ctx_overrides=change.get("ctx"),
            person=person,
        )
        assert granted is None

    async def test_an_impersonated_session_is_never_covered(self) -> None:
        plan = self._approved(_step("create_routine", ROUTINE_ARGS))
        assert (
            await self._consent(
                run=self._run(uuid.uuid4()),
                plans=[plan],
                ctx_overrides={"impersonator_id": uuid.uuid4()},
            )
            is None
        )


class TestTheGateTellsThePlan:
    """The approval gate hands a platform call that needs no approval to the plan."""

    @staticmethod
    def _ctx(channel: object) -> MagicMock:
        from app.agents.deps import AgentDeps

        ctx = MagicMock()
        ctx.deps = AgentDeps(run_id=uuid.uuid4(), request_approval=channel)
        return ctx

    @staticmethod
    def _tool(**metadata: object):
        from pydantic_ai.tools import ToolDefinition

        return ToolDefinition(
            name="agenticos_create_virtual_table_view",
            parameters_json_schema={"type": "object", "properties": {}},
            metadata=metadata,
        )

    async def test_a_platform_call_run_unasked_settles_the_step_it_took(self) -> None:
        from app.agents.capabilities.approval import ApprovalGate
        from app.agents.mcp import PLATFORM_TOOL

        settled: list[object | None] = []

        class Planned:
            async def __call__(self, request: ApprovalRequest) -> ApprovalPending:
                raise AssertionError("a call that needs no approval is never asked about")

            async def ran_unasked(self, request: ApprovalRequest):
                assert (request.platform_call, request.tool_args) == (True, {"name": "Board"})
                return settled.append

        handler = AsyncMock(side_effect=[{"id": "v1"}, RuntimeError("down")])
        gate = ApprovalGate()
        ctx = self._ctx(Planned())

        result = await gate.wrap_tool_execute(
            ctx,
            call=MagicMock(tool_call_id="c1"),
            tool_def=self._tool(**{PLATFORM_TOOL: True}),
            args={"name": "Board"},
            handler=handler,
        )
        with pytest.raises(RuntimeError):
            await gate.wrap_tool_execute(
                ctx,
                call=MagicMock(tool_call_id="c2"),
                tool_def=self._tool(**{PLATFORM_TOOL: True}),
                args={"name": "Board"},
                handler=handler,
            )

        assert result == {"id": "v1"}
        assert settled == [{"id": "v1"}, None]

    async def test_a_call_no_plan_can_list_runs_without_telling_one(self) -> None:
        from app.agents.capabilities.approval import ApprovalGate
        from app.agents.mcp import PLATFORM_TOOL

        class Planned:
            ran_unasked = AsyncMock(return_value=None)

            async def __call__(self, request: ApprovalRequest) -> ApprovalPending:
                return ApprovalPending()

        channel = Planned()
        handler = AsyncMock(return_value="done")
        gate = ApprovalGate()

        # An MCP server's tool, then a platform call no plan lists next.
        assert (
            await gate.wrap_tool_execute(
                self._ctx(channel),
                call=MagicMock(tool_call_id="c1"),
                tool_def=self._tool(),
                args={},
                handler=handler,
            )
            == "done"
        )
        channel.ran_unasked.assert_not_awaited()
        assert (
            await gate.wrap_tool_execute(
                self._ctx(channel),
                call=MagicMock(tool_call_id="c2"),
                tool_def=self._tool(**{PLATFORM_TOOL: True}),
                args={},
                handler=handler,
            )
            == "done"
        )
        channel.ran_unasked.assert_awaited_once()

        # A channel that keeps no plan - a plain callback - is not asked at all.
        async def plain(request: ApprovalRequest) -> ApprovalPending:
            return ApprovalPending()

        assert (
            await gate.wrap_tool_execute(
                self._ctx(plain),
                call=MagicMock(tool_call_id="c3"),
                tool_def=self._tool(**{PLATFORM_TOOL: True}),
                args={},
                handler=handler,
            )
            == "done"
        )

    async def test_arguments_no_plan_could_show_run_without_asking_the_plan(self) -> None:
        from app.agents.capabilities.approval import ApprovalGate
        from app.agents.mcp import PLATFORM_TOOL

        class Planned:
            ran_unasked = AsyncMock(return_value=None)

            async def __call__(self, request: ApprovalRequest) -> ApprovalPending:
                return ApprovalPending()

        channel = Planned()
        result = await ApprovalGate().wrap_tool_execute(
            self._ctx(channel),
            call=MagicMock(tool_call_id="c1"),
            tool_def=self._tool(**{PLATFORM_TOOL: True}),
            args={"blob": b"\xff"},
            handler=AsyncMock(return_value="done"),
        )

        assert result == "done"
        channel.ran_unasked.assert_not_awaited()
