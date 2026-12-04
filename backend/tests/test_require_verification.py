"""Require verification: an agent that edited code in its sandbox must test it.

The sandbox is real: the console tools, a real shell in a temporary directory and
a `pytest` script that fails until the file holds the fix. The model is scripted,
so what the run was sent back for, and what it was told, is exactly what these
tests read back. The resume tests park on the real approval gate and continue the
run the way the runner does, through `PreparedRun`: a continuation is a new run,
and what it can see of the edits before it is the point of the adapter.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.workspaces import (
    LocalWorkspaceBackend,
    Workspace,
    WorkspaceCommand,
    WorkspaceError,
)
from pydantic_ai_harness import RequireVerification
from pydantic_ai_harness.require_verification import VerificationRequiredPart

from app.agents.approval import ApprovalGranted
from app.agents.capabilities import get, load_builtins
from app.agents.capabilities.require_verification import (
    REQUIRE_VERIFICATION_CAPABILITY_ID,
    RequireVerificationConfig,
    with_exit_code_trailer,
)
from app.agents.factory import build_agent
from app.agents.run_counts import RUN_COUNTS_RESOURCE, CarriedRunCounts
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.agents.subagent_runtime import DelegationStash
from app.core.exceptions import BadRequestError
from app.db.models.agent_run import PartialReason, RunStatus
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import (
    AgentRunnerService,
    ApprovalChannel,
    PausedRunState,
    PreparedRun,
    _classify_output,
    _partial_reason,
    _without_computer_tools,
)
from tests.test_agent_registry import _ctx, _db, _spec
from tests.test_approval_gate import _model_spec

pytestmark = pytest.mark.anyio

BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"
RUNNER = """#!/bin/sh
case "$1" in
  slow) sleep 5 ;;
  big)
    i=0
    while [ $i -lt 600 ]; do echo "line $i of a long failing test report"; i=$((i+1)); done
    echo "1 failed"
    exit 1 ;;
  unreachable) ;;
  explodes) ;;
esac
if grep -q "a + b" calc.py; then echo "1 passed"; else echo "1 failed"; exit 1; fi
"""
OVER = "app.services.agent_registry"


class _Faulty(LocalWorkspaceBackend):
    """A shell that fails the way a sandbox service does, not the way a command does."""

    async def run(self, command: WorkspaceCommand, **kwargs: Any) -> Any:
        if "unreachable" in str(command):
            raise WorkspaceError("sandbox service unreachable")
        if "explodes" in str(command):
            raise RuntimeError("boom")
        return await super().run(command, **kwargs)


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    runner = tmp_path / "pytest"
    runner.write_text(RUNNER)
    runner.chmod(0o755)
    return Workspace(_Faulty(tmp_path))


def _write(content: str) -> dict[str, Any]:
    return {"tool": "write_file", "args": {"path": "calc.py", "content": content}}


def _shell(command: str, **extra: Any) -> dict[str, Any]:
    return {"tool": "execute", "args": {"command": command, **extra}}


@dataclass
class Script:
    """One model across every segment of a run: its calls in order, then a plain answer."""

    steps: list[dict[str, Any] | str]
    requests: int = 0
    made: int = 0
    seen: list[list[ModelMessage]] = field(default_factory=list)

    def then(self, *steps: dict[str, Any] | str) -> Script:
        self.steps = list(steps)
        return self

    @property
    def model(self) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.requests += 1
            self.seen.append(messages)
            if (info.model_settings or {}).get("tool_choice") == "none":
                return ModelResponse(parts=[TextPart("Here is what I have.")])
            step = self.steps.pop(0) if self.steps else "done"
            if isinstance(step, str):
                return ModelResponse(parts=[TextPart(step)])
            self.made += 1
            return ModelResponse(
                parts=[ToolCallPart(step["tool"], step["args"], tool_call_id=f"call-{self.made}")]
            )

        return FunctionModel(respond)


def _bindings(
    *,
    approval: str = "never",
    attempts: int = 1,
    rename: dict[str, Any] | None = None,
    limits: bool = False,
    extra: Sequence[CapabilityBindingSpec] = (),
) -> list[CapabilityBindingSpec]:
    bindings = [
        CapabilityBindingSpec(
            id="sandbox",
            config={"backend": "service", "include_execute": True},
            tool_approval={"execute": approval},  # type: ignore[arg-type]
            tool_overrides=rename or {},
        ),
        CapabilityBindingSpec(
            id=REQUIRE_VERIFICATION_CAPABILITY_ID, config={"max_attempts": attempts}
        ),
    ]
    if limits:
        bindings.append(CapabilityBindingSpec(id="run_limits", config={}))
    return [*bindings, *extra]


def _agent_spec(bindings: list[CapabilityBindingSpec], *, steps: int = 20) -> AgentSpec:
    return AgentSpec(name="Coder", max_steps=steps, capabilities=bindings)


def _prepared(
    spec: AgentSpec,
    workspace: Workspace,
    *,
    carried: CarriedRunCounts | None = None,
    decided: dict[str, dict[str, Any]] | None = None,
) -> PreparedRun:
    stash = DelegationStash()
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        decided={call: ApprovalGranted(tool_args=args) for call, args in (decided or {}).items()},
    )
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        run_id=channel.run_id,
        request_approval=channel,
        resources={RUN_COUNTS_RESOURCE: stash.live},
    )
    built.deps.carried_counts = carried
    return PreparedRun(
        run=MagicMock(id=channel.run_id, channel_identity_id=None, conversation_id=None),
        agent=built.agent,
        spec=spec,
        built=built,
        approvals=channel,
        stash=stash,
        workspace=SimpleNamespace(workspace=workspace),  # type: ignore[arg-type]
    )


@dataclass
class Segment:
    result: Any
    prepared: PreparedRun

    @property
    def state(self) -> PausedRunState:
        _, _, _, paused = _classify_output(
            self.result,
            parked=self.prepared.checkpointed_approvals(),
            live=self.prepared.stash.live,
        )
        assert paused is not None
        return PausedRunState.model_validate_json(paused.model_dump_json())

    @property
    def redirects(self) -> int:
        return sum(
            isinstance(part, VerificationRequiredPart)
            for message in self.result.new_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
        )

    @property
    def partial(self) -> PartialReason | None:
        return _partial_reason(self.result, self.prepared.stash.live)

    @property
    def recorded(self) -> frozenset[PartialReason]:
        return self.prepared.stash.live.partial_reasons(self.result.run_id)

    def approve(self, command: str) -> dict[str, dict[str, Any]]:
        """The decision for the one call this segment parked, by the id it carries now."""
        assert isinstance(self.result.output, DeferredToolRequests)
        (call,) = self.result.output.approvals
        return {call.tool_call_id: {"command": command}}

    def returns(self, tool: str) -> list[str]:
        return [
            str(part.content)
            for message in self.result.new_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart) and part.tool_name == tool
        ]


async def _segment(
    spec: AgentSpec,
    script: Script,
    workspace: Workspace,
    *,
    after: Segment | None = None,
    approving: dict[str, dict[str, Any]] | None = None,
    carry: bool = True,
    capabilities: Sequence[AbstractCapability[Any]] = (),
) -> Segment:
    carried = after.state.run_counts if after is not None and carry else None
    prepared = _prepared(spec, workspace, carried=carried, decided=approving)
    results = (
        None
        if not approving
        else DeferredToolResults(approvals={call: ToolApproved() for call in approving})
    )
    history = None if after is None else after.result.all_messages()
    with prepared.agent.override(model=script.model):
        # Runtime capabilities beside the built ones, as the runner adds its own.
        run = prepared.built.agent.run
        result = await run(
            None if after else "fix calc.add so its test passes",
            deps=prepared.built.deps,
            message_history=history,
            deferred_tool_results=results,
            usage_limits=prepared.built.usage_limits,
            workspace=workspace,
            usage=prepared._continuation(),
            capabilities=[*capabilities, *prepared._forced_answer()],
        )
    return Segment(result, prepared)


# What the adapter has to read as a failure: every shape a failed command takes
# in the sandbox, each as the model is shown it.
FAILURES = [
    pytest.param(_shell("./pytest"), id="a failing test run"),
    pytest.param(_shell("./pytest slow", timeout=1), id="a timeout"),
    pytest.param(_shell("./pytest unreachable"), id="a transport error"),
    pytest.param(_shell("./pytest explodes"), id="an error the tool itself reports"),
    pytest.param(_shell("./pytest big"), id="output cut short"),
]


class TestTheAdapterReadsFailures:
    @pytest.mark.parametrize("command", FAILURES)
    async def test_each_failed_command_sends_the_run_back(
        self, workspace: Workspace, command: dict[str, Any]
    ) -> None:
        spec = _agent_spec(_bindings())
        script = Script([_write(BUGGY), command, "done"])

        segment = await _segment(spec, script, workspace)

        assert segment.redirects == 1
        # And the failure reads as one on its last line, which is all RequireVerification reads.
        assert segment.returns("execute")[0].rstrip().splitlines()[-1].startswith("[exit code:")

    async def test_a_timeout_reports_the_code_the_sandbox_gave(self, workspace: Workspace) -> None:
        script = Script([_write(BUGGY), _shell("./pytest slow", timeout=1), "done"])

        segment = await _segment(_agent_spec(_bindings()), script, workspace)

        assert segment.returns("execute")[0].rstrip().endswith("[exit code: 124]")

    async def test_a_passing_run_is_a_pass(self, workspace: Workspace) -> None:
        script = Script([_write(FIXED), _shell("./pytest"), "done"])

        segment = await _segment(_agent_spec(_bindings()), script, workspace)

        assert segment.redirects == 0
        assert segment.recorded == frozenset()
        assert segment.partial is None
        assert segment.returns("execute") == ["1 passed\n"]

    async def test_a_failure_the_model_then_fixes_is_not_unverified(
        self, workspace: Workspace
    ) -> None:
        script = Script(
            [_write(BUGGY), _shell("./pytest"), "done", _write(FIXED), _shell("./pytest"), "ok"]
        )

        segment = await _segment(_agent_spec(_bindings(attempts=2)), script, workspace)

        assert segment.redirects == 1
        assert segment.recorded == frozenset()

    async def test_the_trailer_survives_output_past_the_tool_output_limit(
        self, workspace: Workspace
    ) -> None:
        """The reduction cuts what the model reads, never what verification read first."""
        limits = CapabilityBindingSpec(
            id="tool_output_limits", config={"action": "truncate", "threshold": 500}
        )
        spec = _agent_spec(_bindings(extra=[limits]))
        script = Script([_write(BUGGY), _shell("./pytest big"), "done"])

        segment = await _segment(spec, script, workspace)

        shown = segment.returns("execute")[0]
        assert len(shown) < 3_000
        assert segment.redirects == 1
        assert shown.rstrip().splitlines()[-1].startswith("[exit code:")

    async def test_other_tools_and_other_results_are_left_alone(self, workspace: Workspace) -> None:
        script = Script([{"tool": "ls", "args": {"path": "."}}, _shell("echo all good"), "done"])

        segment = await _segment(_agent_spec(_bindings()), script, workspace)

        assert "[exit code" not in "".join(segment.returns("ls"))
        assert segment.returns("execute") == ["all good\n"]

    async def test_a_tool_is_found_by_its_stable_id_whatever_it_is_called(
        self, workspace: Workspace
    ) -> None:
        rename = {"execute": {"name": "run_shell"}, "write_file": {"name": "save"}}
        spec = _agent_spec(_bindings(rename=rename))
        script = Script(
            [
                {"tool": "save", "args": {"path": "calc.py", "content": BUGGY}},
                {"tool": "run_shell", "args": {"command": "./pytest"}},
                "done",
            ]
        )

        segment = await _segment(spec, script, workspace)

        assert segment.redirects == 1


class TestTheResultTrailer:
    @pytest.mark.parametrize(
        ("result", "last"),
        [
            ("Command failed (exit code 1):\nF\n", "[exit code: 1]"),
            ("Command failed (exit code -9):\n", "[exit code: -9]"),
            ("Command failed (exit code 124):\nError: Command timed out\n", "[exit code: 124]"),
            ("Command failed (exit code 2):\nlots\n\n... (output truncated)", "[exit code: 2]"),
            (
                "Command failed (exit code 1):\nError: This workspace does not support commands",
                "[exit code: 1]",
            ),
            ("Command failed (exit code 1):\nError: [Errno 2] sandbox gone", "[exit code: 1]"),
            ("Error: connection reset", "[exit code: unknown]"),
            ("Error: boom\nwith a second line", "[exit code: unknown]"),
        ],
    )
    def test_a_failure_ends_with_its_code(self, result: str, last: str) -> None:
        assert with_exit_code_trailer(result).splitlines()[-1] == last

    @pytest.mark.parametrize(
        "result",
        [
            "1 passed",
            "",
            "Errors were fixed",
            "done ... (output truncated)",
            "Error: expected, the test checks it\n",
        ],
    )
    def test_anything_else_is_untouched(self, result: str) -> None:
        assert with_exit_code_trailer(result) == result

    def test_a_trailer_is_never_added_twice(self) -> None:
        once = with_exit_code_trailer("Command failed (exit code 1):\nF")

        assert with_exit_code_trailer(once) == once


class TestEditsBeforeAnApprovalResume:
    """`execute` parks for approval by default, so a resume is the normal path."""

    async def test_an_edit_with_the_edit_tool_is_seen_after_the_resume(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(approval="required"))
        script = Script([_write(BUGGY), _shell("./pytest")])
        parked = await _segment(spec, script, workspace)
        assert isinstance(parked.result.output, DeferredToolRequests)

        resumed = await _segment(
            spec,
            script.then("done"),
            workspace,
            after=parked,
            approving=parked.approve("./pytest"),
        )

        assert resumed.redirects == 1
        assert resumed.partial is None or resumed.partial is PartialReason.UNVERIFIED

    async def test_an_edit_by_a_shell_command_is_seen_after_the_resume(
        self, workspace: Workspace, tmp_path: Path
    ) -> None:
        (tmp_path / "calc.py").write_text(BUGGY)
        spec = _agent_spec(_bindings(approval="required"))
        sed = "sed -i 's/a - b/a - b /' calc.py"
        first = await _segment(spec, Script([_shell(sed)]), workspace)
        second = await _segment(
            spec,
            Script([_shell("./pytest")]),
            workspace,
            after=first,
            approving=first.approve(sed),
        )
        assert isinstance(second.result.output, DeferredToolRequests)

        third = await _segment(
            spec,
            Script(["done"]),
            workspace,
            after=second,
            approving=second.approve("./pytest"),
        )

        # The edit was two runs ago, made by a shell command; the check since failed.
        assert third.redirects == 1

    async def test_the_run_is_redirected_to_test_and_then_ends_verified(
        self, workspace: Workspace, tmp_path: Path
    ) -> None:
        spec = _agent_spec(_bindings(approval="required", attempts=2))
        script = Script([_write(BUGGY), _shell("./pytest")])
        parked = await _segment(spec, script, workspace)
        redirected = await _segment(
            spec,
            script.then("done", _shell("./pytest")),
            workspace,
            after=parked,
            approving=parked.approve("./pytest"),
        )
        assert isinstance(redirected.result.output, DeferredToolRequests)

        # The model fixes the file and tests again: the second approval is a pass.
        (tmp_path / "calc.py").write_text(FIXED)
        final = await _segment(
            spec,
            script.then("verified"),
            workspace,
            after=redirected,
            approving=redirected.approve("./pytest"),
        )

        assert final.result.output == "verified"
        assert final.recorded == frozenset()


class TestWhenTheRunGivesUp:
    async def test_a_run_that_ends_untested_is_recorded_unverified(
        self, workspace: Workspace
    ) -> None:
        script = Script([_write(BUGGY), _shell("./pytest"), "done"])

        segment = await _segment(_agent_spec(_bindings(attempts=1)), script, workspace)

        assert segment.redirects == 1
        assert segment.result.output == "done"
        assert segment.recorded == frozenset({PartialReason.UNVERIFIED})
        assert segment.partial is PartialReason.UNVERIFIED

    async def test_the_batch_runner_stores_it_and_the_run_stays_completed(
        self, workspace: Workspace
    ) -> None:
        service = AgentRunnerService(_db())
        service.db.commit = AsyncMock()
        prepared = _prepared(_agent_spec(_bindings(attempts=1)), workspace)
        script = Script([_write(BUGGY), _shell("./pytest"), "done"])

        async def finished(*args: object, **kwargs: object) -> object:
            prepared.run.status = kwargs["status"].value  # type: ignore[attr-defined]
            return prepared.run

        with (
            prepared.agent.override(model=script.model),
            patch.object(service, "finish", new=AsyncMock(side_effect=finished)) as finish,
            patch.object(service.transcript, "record", new=AsyncMock()),
        ):
            await service._run(
                prepared,
                user_prompt="fix it",
                said=None,
                message_history=None,
                deferred_tool_results=None,
            )

        assert finish.await_args.kwargs["status"] is RunStatus.COMPLETED
        assert finish.await_args.kwargs["partial_reason"] is PartialReason.UNVERIFIED

    async def test_a_run_that_edited_nothing_records_nothing(self, workspace: Workspace) -> None:
        script = Script([{"tool": "ls", "args": {"path": "."}}, "done"])

        segment = await _segment(_agent_spec(_bindings()), script, workspace)

        assert segment.recorded == frozenset()
        assert segment.redirects == 0

    async def test_a_later_pass_takes_the_mark_back(self, workspace: Workspace) -> None:
        """Something else continues the run after verification gave up, and it then verifies."""

        class AskAgain(AbstractCapability[Any]):
            asked = False
            ends = 0

            async def after_node_run(self, ctx: RunContext[Any], *, node: Any, result: Any) -> Any:
                from pydantic_graph import End

                if isinstance(result, End):
                    self.ends += 1
                if isinstance(result, End) and self.ends == 2 and not self.asked:
                    self.asked = True
                    ctx.enqueue("Please check it once more.", priority="when_idle")
                return result

        script = Script(
            [
                _write(BUGGY),
                _shell("./pytest"),
                "done",
                "done again",
                _write(FIXED),
                _shell("./pytest"),
                "ok",
            ]
        )

        segment = await _segment(
            _agent_spec(_bindings(attempts=1)), script, workspace, capabilities=[AskAgain()]
        )

        assert segment.result.output == "ok"
        assert segment.recorded == frozenset()


class TestAtTheStepLimit:
    """The run is at its last request: nothing may ask the model for another."""

    async def test_a_wrapped_up_run_is_not_sent_back_and_names_the_limit(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(limits=True), steps=3)
        script = Script([_write(BUGGY), _shell("./pytest")])

        segment = await _segment(spec, script, workspace)

        assert segment.result.output == "Here is what I have."
        assert segment.redirects == 0
        # The cause is what is recorded: the run was not sent back because it could not be.
        assert segment.recorded == frozenset({PartialReason.REQUEST_LIMIT})
        assert segment.partial is PartialReason.REQUEST_LIMIT

    async def test_a_run_with_no_request_left_is_not_sent_back_either(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(), steps=3)
        script = Script([_write(BUGGY), _shell("./pytest"), "done"])

        # Without the stand-down the redirect would ask for a fourth request.
        segment = await _segment(spec, script, workspace)

        assert segment.result.output == "done"
        assert segment.redirects == 0
        assert segment.recorded == frozenset({PartialReason.REQUEST_LIMIT})
        assert segment.partial is PartialReason.REQUEST_LIMIT

    async def test_a_run_that_edited_nothing_is_just_partial_at_the_limit(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(limits=True), steps=2)
        script = Script([{"tool": "ls", "args": {"path": "."}}])

        segment = await _segment(spec, script, workspace)

        assert segment.recorded == frozenset()
        assert segment.partial is PartialReason.REQUEST_LIMIT

    async def test_the_step_limit_still_fails_a_run_nothing_stood_down_for(
        self, workspace: Workspace
    ) -> None:
        """Pinned: without the capability a run past its limit fails as it always did."""
        spec = _agent_spec([_bindings()[0]], steps=2)
        script = Script(
            [{"tool": "ls", "args": {"path": "."}}, {"tool": "ls", "args": {"path": "."}}]
        )

        with pytest.raises(UsageLimitExceeded):
            await _segment(spec, script, workspace)


class TestAttemptsAcrossAResume:
    async def test_the_attempts_used_are_carried_and_not_given_back(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(approval="required", attempts=2))
        script = Script([_write(BUGGY), _shell("./pytest")])
        first = await _segment(spec, script, workspace)
        second = await _segment(
            spec,
            script.then("done", _shell("./pytest")),
            workspace,
            after=first,
            approving=first.approve("./pytest"),
        )
        assert isinstance(second.result.output, DeferredToolRequests)
        assert second.state.run_counts is not None
        assert second.state.run_counts.verification_attempts == 1

        third = await _segment(
            spec,
            script.then("done", "done again"),
            workspace,
            after=second,
            approving=second.approve("./pytest"),
        )

        # One attempt was already spent: one more, not two.
        assert third.redirects == 1
        assert third.partial is PartialReason.UNVERIFIED

    async def test_without_the_carried_attempts_the_run_would_be_sent_back_twice_more(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(approval="required", attempts=2))
        script = Script([_write(BUGGY), _shell("./pytest")])
        first = await _segment(spec, script, workspace)
        second = await _segment(
            spec,
            script.then("done", _shell("./pytest")),
            workspace,
            after=first,
            approving=first.approve("./pytest"),
        )

        third = await _segment(
            spec,
            script.then("done", {"tool": "ls", "args": {"path": "."}}, "done again", "and again"),
            workspace,
            after=second,
            approving=second.approve("./pytest"),
            carry=False,
        )

        assert third.redirects == 2

    async def test_a_test_that_passed_before_the_park_is_not_asked_for_again(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings(approval="required", attempts=2))
        script = Script([_write(FIXED), _shell("./pytest")])
        first = await _segment(spec, script, workspace)
        second = await _segment(
            spec,
            script.then(_shell("ls")),
            workspace,
            after=first,
            approving=first.approve("./pytest"),
        )
        assert isinstance(second.result.output, DeferredToolRequests)
        assert second.state.run_counts is not None
        assert second.state.run_counts.verification_results == {"./pytest": True}

        third = await _segment(
            spec,
            script.then("done", "done again"),
            workspace,
            after=second,
            approving=second.approve("ls"),
        )

        assert third.redirects == 0
        assert third.recorded == frozenset()

    async def test_an_older_payload_carries_no_attempts(self) -> None:
        assert CarriedRunCounts.model_validate({"requests": 2}).verification_attempts == 0

    def test_the_harness_fields_we_carry_still_have_the_shape_we_read(self) -> None:
        """Pinned to the harness release: a change in what these hold fails here, loudly."""
        from dataclasses import fields

        verification = RequireVerification()

        assert {"_attempts", "_results", "_reported"} <= {
            each.name for each in fields(RequireVerification)
        }
        assert verification._attempts == 0 and isinstance(verification._attempts, int)
        assert verification._reported is False
        assert type(verification._results) is dict
        assert verification.max_attempts == 2

    def test_the_private_harness_modules_we_import_still_hold_the_names(self) -> None:
        from pydantic_ai_harness._shell_command import shell_command_arg
        from pydantic_ai_harness.file_system import _tool_kinds

        assert callable(shell_command_arg)
        assert _tool_kinds.EDIT_FILE_KIND is not None
        assert _tool_kinds.WRITE_FILE_KIND is not None


class TestPublishing:
    @staticmethod
    async def _problems(*bindings: CapabilityBindingSpec, field_paths: bool = False) -> list[str]:
        with (
            patch(f"{OVER}.credential_repo.get_profile", new=AsyncMock(return_value=MagicMock())),
            patch(f"{OVER}.credential_repo.get_profiles_by_ids", new=AsyncMock(return_value={})),
            patch(f"{OVER}._sandbox_problems", new=AsyncMock(return_value=[])),
        ):
            try:
                await AgentRegistryService(_db()).validate_spec(
                    _ctx(),
                    _spec(capabilities=list(bindings), model_profile_id=uuid.uuid4()),
                )
            except BadRequestError as refused:
                assert refused.details is not None
                if field_paths:
                    return [problem["field"] for problem in refused.details["fields"]]
                return [
                    problem
                    for problem in refused.details["problems"]
                    if "require_verification" in problem or "Require verification" in problem
                ]
        return []

    @staticmethod
    def _sandbox(**config: Any) -> CapabilityBindingSpec:
        return CapabilityBindingSpec(id="sandbox", config={"backend": "service", **config})

    @staticmethod
    def _verification() -> CapabilityBindingSpec:
        return CapabilityBindingSpec(id=REQUIRE_VERIFICATION_CAPABILITY_ID)

    async def test_it_is_refused_without_a_sandbox(self) -> None:
        problems = await self._problems(self._verification())

        assert len(problems) == 1 and "Sandbox" in problems[0]

    async def test_it_is_refused_when_the_sandbox_has_no_shell(self) -> None:
        problems = await self._problems(self._sandbox(include_execute=False), self._verification())

        assert len(problems) == 1 and "shell" in problems[0]

    async def test_it_is_refused_on_a_files_only_sandbox(self) -> None:
        problems = await self._problems(
            CapabilityBindingSpec(id="sandbox", config={"backend": "state"}), self._verification()
        )

        assert len(problems) == 1

    async def test_it_is_accepted_with_a_sandbox_and_its_shell(self) -> None:
        assert await self._problems(self._sandbox(include_execute=True), self._verification()) == []

    async def test_an_invalid_sandbox_reports_its_own_field_only(self) -> None:
        problems = await self._problems(
            self._sandbox(include_execute="invalid"),
            self._verification(),
            field_paths=True,
        )

        assert problems == ["capabilities.sandbox.config.include_execute"]

    async def test_a_switched_off_capability_checks_nothing(self) -> None:
        off = CapabilityBindingSpec(id=REQUIRE_VERIFICATION_CAPABILITY_ID, enabled=False)

        assert await self._problems(off) == []

    async def test_a_dropped_sandbox_takes_the_capability_with_it(self) -> None:
        spec = _agent_spec(_bindings())

        kept = _without_computer_tools(spec, sandbox_missing=False)
        dropped = _without_computer_tools(spec, sandbox_missing=True)

        assert [binding.id for binding in kept.capabilities] == ["sandbox", "require_verification"]
        assert dropped.capabilities == []

    async def test_without_a_sandbox_at_run_time_nothing_is_built_and_nothing_recorded(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec([CapabilityBindingSpec(id=REQUIRE_VERIFICATION_CAPABILITY_ID)])
        script = Script(["done"])

        segment = await _segment(spec, script, workspace)

        assert segment.result.output == "done"
        assert segment.recorded == frozenset()
        assert segment.redirects == 0


class TestTheCapability:
    def test_the_settings_and_their_defaults(self) -> None:
        properties = RequireVerificationConfig.model_json_schema().get("properties", {})

        assert set(properties) == {"max_attempts"}
        assert RequireVerificationConfig().max_attempts == 2
        assert all(entry.get("title") for entry in properties.values())

    @pytest.mark.parametrize("bad", [{"max_attempts": 0}, {"max_attempts": 6}, {"nope": 1}])
    def test_a_bad_setting_is_refused(self, bad: dict[str, Any]) -> None:
        with pytest.raises(BadRequestError):
            get(REQUIRE_VERIFICATION_CAPABILITY_ID).validate_config(bad)

    def test_it_is_registered_without_tools_or_a_secret(self) -> None:
        load_builtins()
        definition = get(REQUIRE_VERIFICATION_CAPABILITY_ID)

        assert definition.tools == ()
        assert definition.secret is None

    def test_it_has_a_readme(self) -> None:
        readme = (
            Path(__file__).resolve().parents[1]
            / "app"
            / "agents"
            / "capabilities"
            / "require_verification"
            / "README.md"
        )

        assert readme.read_text(encoding="utf-8").startswith("# Require verification")


class TestWithoutALiveRecord:
    async def test_a_run_built_with_nowhere_to_record_still_sends_the_run_back(
        self, workspace: Workspace
    ) -> None:
        spec = _agent_spec(_bindings())
        built = build_agent(
            spec,
            _model_spec(),
            organization_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            request_approval=None,
        )
        script = Script([_write(BUGGY), _shell("./pytest"), "done"])

        with built.agent.override(model=script.model):
            result = await built.agent.run(
                "fix it", deps=built.deps, workspace=workspace, usage_limits=built.usage_limits
            )

        assert any(
            isinstance(part, VerificationRequiredPart)
            for message in result.new_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
        )
