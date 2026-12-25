"""A capability may release a call its binding's own approval gates, and no other gate.

`github_git` is the one that does: with `push_approval: protected_branches`, a push
of an ordinary branch runs unasked while every stricter reason to ask still asks.
"""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai import ApprovalRequired
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from app.agents.approval import ApprovalPending, ApprovalRejected, left_to_a_person
from app.agents.capabilities import CapabilityToolInfo, load_builtins, register
from app.agents.capabilities.approval import ApprovalGate, released_checks
from app.agents.code_checkpoint import CodeApprovalPause, CodeContinuations
from app.agents.deps import AgentDeps
from app.agents.durable_code import active_code
from app.agents.routine_actions import RoutineToolDecision
from app.agents.spec import AgentSpec

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


def _deps(**fields: Any) -> AgentDeps:
    fields.setdefault("request_approval", AsyncMock(return_value=ApprovalPending()))
    return AgentDeps(run_id=uuid.uuid4(), **fields)


async def _push(
    gate: ApprovalGate,
    deps: AgentDeps,
    *,
    replayed: bool = False,
    capability_id: str | None = "github_git",
    **args: Any,
) -> bool:
    """The gate around one push; whether the push ran."""
    ctx = MagicMock()
    ctx.deps = deps
    ctx.tool_call_approved = replayed
    handler = AsyncMock(return_value="pushed")
    args = {"path": "site", "branch": "feat", **args}
    await gate.wrap_tool_execute(
        ctx,
        call=ToolCallPart(tool_name="git_push", args=args, tool_call_id="push-1"),
        tool_def=ToolDefinition(
            name="git_push",
            parameters_json_schema={"type": "object", "properties": {}},
            capability_id=capability_id,
        ),
        args=args,
        handler=handler,
    )
    return handler.await_count == 1


def _gate(check: AsyncMock | None = None, **fields: Any) -> ApprovalGate:
    fields.setdefault("required_tool_names", frozenset({"git_push"}))
    return ApprovalGate(
        released_checks={"git_push": check or AsyncMock(return_value=True)}, **fields
    )


class TestTheGate:
    async def test_a_released_call_runs_unasked(self) -> None:
        deps = _deps()
        assert await _push(_gate(), deps)
        deps.request_approval.assert_not_awaited()

    async def test_a_call_a_person_already_rejected_is_not_released_on_replay(self) -> None:
        ask = AsyncMock(return_value=ApprovalRejected(note="not this one"))
        assert not await _push(_gate(), _deps(request_approval=ask), replayed=True)
        ask.assert_awaited_once()

    @pytest.mark.parametrize(
        "check", [AsyncMock(return_value=False), AsyncMock(side_effect=RuntimeError("down"))]
    )
    async def test_a_check_that_refuses_or_fails_asks(self, check: AsyncMock) -> None:
        with pytest.raises(ApprovalRequired):
            await _push(_gate(check), _deps())

    @pytest.mark.parametrize(
        "stricter",
        [
            {"always_asking_tool_names": frozenset({"git_push"})},
            {"gate_every_tool": True},
            {"routine_policy": AsyncMock(return_value=RoutineToolDecision(required=True))},
            {"escalated": AsyncMock(return_value=False)},
            {"required_tool_names": frozenset(), "gate_every_tool": True},
        ],
        ids=["always-asks", "ask-all", "routine-floor", "voice-call", "not-the-specs-gate"],
    )
    async def test_every_stricter_gate_still_asks(self, stricter: dict[str, Any]) -> None:
        check = AsyncMock(return_value=True)
        with pytest.raises(ApprovalRequired):
            await _push(_gate(check, **stricter), _deps())
        check.assert_not_awaited()

    async def test_a_call_the_judge_left_to_a_person_is_not_released(self) -> None:
        """The judge could not see the call whole, so a capability may not wave it on."""
        check = AsyncMock(return_value=True)
        with left_to_a_person("push-1"), pytest.raises(ApprovalRequired):
            await _push(_gate(check), _deps())
        check.assert_not_awaited()

    async def test_a_code_continuation_waiting_for_its_answer_is_not_released(self) -> None:
        continuations = MagicMock(spec=CodeContinuations)
        continuations.requires_approval.return_value = True
        token = active_code.set("push-1")
        try:
            with pytest.raises(CodeApprovalPause):
                await _push(_gate(), _deps(code_continuations=continuations))
        finally:
            active_code.reset(token)

    async def test_a_server_tool_of_the_same_name_is_not_released(self) -> None:
        check = AsyncMock(return_value=True)
        with pytest.raises(ApprovalRequired):
            await _push(_gate(check, gate_every_tool=True), _deps(), capability_id=None)
        check.assert_not_awaited()


class TestTheBindingDecides:
    async def test_an_ordinary_branch_is_released_and_a_rename_keeps_it(self) -> None:
        spec = AgentSpec(
            name="Coder",
            capabilities=[
                {
                    "id": "github_git",
                    "config": {"push_approval": "protected_branches"},
                    "tool_overrides": {"git_push": {"name": "publish_branch"}},
                },
                {"id": "web_research"},
                {"id": "memory_files", "enabled": False},
            ],
        )
        checks = released_checks(spec)
        assert set(checks) == {"publish_branch"}
        assert await checks["publish_branch"](_deps(), {"branch": "feat"})
        assert not await checks["publish_branch"](_deps(), {"branch": "main"})

    async def test_a_binding_that_has_not_opted_in_asks(self) -> None:
        spec = AgentSpec(name="Coder", capabilities=[{"id": "github_git"}])
        assert not await released_checks(spec)["git_push"](_deps(), {"branch": "feat"})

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
