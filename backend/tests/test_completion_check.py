"""Completion check: a back-office answer is judged against the author's criteria.

Both models are scripted - the agent's and the judge's - so what the judge was
shown, how often it was asked and what the run did with each verdict are read back
exactly. Runs go through `PreparedRun`, as the runner drives them: the capability is
attached there, by the surface the run came from, and not by the agent build.
"""

import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.exceptions import ContentFilterError, UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai_harness.refine_output import ReviewRoundPart

from app.agents.approval import ApprovalGranted
from app.agents.capabilities import get, load_builtins
from app.agents.capabilities.completion_check import (
    COMPLETION_CHECK_CAPABILITY_ID,
    CompletionCheckConfig,
)
from app.agents.deps import AgentDeps
from app.agents.factory import build_agent
from app.agents.run_counts import RUN_COUNTS_RESOURCE, CarriedRunCounts
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.agents.subagent_runtime import DelegationStash
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.agent_run import PartialReason, RunSurface
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import (
    AgentRunnerService,
    ApprovalChannel,
    PausedRunState,
    PreparedRun,
    _classify_output,
    _partial_reason,
)
from tests.test_agent_registry import _ctx, _db, _spec
from tests.test_approval_gate import _model_spec
from tests.test_run_limits import CAP, _registered, ran

pytestmark = pytest.mark.anyio

__all__ = ["_registered"]

OVER = "app.services.agent_registry"
CRITERIA = "Name the customer and quote the total in euros."
SECRET = "sk-live-tool-result-4711"
PROFILE = uuid.UUID("00000000-0000-4000-8000-0000000000a1")


@asynccontextmanager
async def _refused_admission(*_args: object, **_kwargs: object) -> AsyncGenerator[bool]:
    """An ambient admission the budget refuses."""
    yield False


def _call(tool: str, argument: str) -> dict[str, Any]:
    return {"tool": tool, "arg": argument}


@dataclass
class Script:
    """The agent's model across every segment: calls in order, then answers by turn."""

    steps: list[dict[str, Any] | str]
    requests: int = 0
    made: int = 0
    answers: int = 0

    def then(self, *steps: dict[str, Any] | str) -> Script:
        self.steps = list(steps)
        return self

    @property
    def model(self) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.requests += 1
            if (info.model_settings or {}).get("tool_choice") == "none":
                return ModelResponse(parts=[TextPart("Here is what I have.")])
            step = self.steps.pop(0) if self.steps else None
            if step is None:
                self.answers += 1
                return ModelResponse(parts=[TextPart(f"answer {self.answers}")])
            if isinstance(step, str):
                return ModelResponse(parts=[TextPart(step)])
            self.made += 1
            name = {"lookup": "q", "send": "to"}[step["tool"]]
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        step["tool"], {name: step["arg"]}, tool_call_id=f"call-{self.made}"
                    )
                ]
            )

        return FunctionModel(respond)


@dataclass
class Judge:
    """The judge's model: a verdict per call - `None` is met - and what it was shown."""

    verdicts: list[str | None] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    refuses: Exception | None = None

    @property
    def calls(self) -> int:
        return len(self.prompts)

    @property
    def model(self) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            first = messages[0]
            assert isinstance(first, ModelRequest)
            self.prompts.append(
                "\n".join(
                    str(part.content) for part in first.parts if isinstance(part, UserPromptPart)
                )
            )
            if self.refuses is not None:
                raise self.refuses
            remaining = self.verdicts.pop(0) if self.verdicts else None
            args = {"met": remaining is None, "remaining": remaining}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

        return FunctionModel(respond)


def _config(**overrides: Any) -> dict[str, Any]:
    return {
        "criteria": CRITERIA,
        "goal": True,
        "model_profile_id": str(PROFILE),
        "effort": "medium",
        **overrides,
    }


def _agent_spec(
    config: dict[str, Any] | None, *, steps: int = 20, limits: bool = False
) -> AgentSpec:
    bindings = [CapabilityBindingSpec(id=CAP, tool_approval={"send": "required"})]
    if config is not None:
        bindings.append(CapabilityBindingSpec(id=COMPLETION_CHECK_CAPABILITY_ID, config=config))
    if limits:
        bindings.append(CapabilityBindingSpec(id="run_limits", config={}))
    return AgentSpec(name="Back office", max_steps=steps, capabilities=bindings)


def _prepared(
    spec: AgentSpec,
    judge: Judge,
    *,
    surface: RunSurface = RunSurface.API,
    carried: CarriedRunCounts | None = None,
    decided: dict[str, str] | None = None,
) -> PreparedRun:
    stash = DelegationStash()
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        decided={
            call: ApprovalGranted(tool_args={"to": arg}) for call, arg in (decided or {}).items()
        },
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
    prepared = PreparedRun(
        run=MagicMock(
            id=channel.run_id, channel_identity_id=None, conversation_id=None, surface=surface.value
        ),
        agent=built.agent,
        spec=spec,
        built=built,
        approvals=channel,
        stash=stash,
    )
    prepared.completion_judge = SimpleNamespace(build=lambda: judge.model, params={})  # type: ignore[assignment]
    return prepared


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
    def partial(self) -> PartialReason | None:
        return _partial_reason(self.result, self.prepared.stash.live)

    @property
    def reviews(self) -> int:
        return sum(
            isinstance(part, ReviewRoundPart)
            for message in self.result.new_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
        )


async def _segment(
    spec: AgentSpec,
    script: Script,
    judge: Judge,
    *,
    surface: RunSurface = RunSurface.API,
    after: Segment | None = None,
    approving: dict[str, str] | None = None,
    carry: bool = True,
    streamed: bool = False,
) -> Segment:
    carried = after.state.run_counts if after is not None and carry else None
    prepared = _prepared(spec, judge, surface=surface, carried=carried, decided=approving)
    history = None if after is None else after.result.all_messages()
    results = (
        None
        if not approving
        else DeferredToolResults(
            approvals={
                call: ToolApproved(override_args={"to": arg}) for call, arg in approving.items()
            }
        )
    )
    prompt = None if after else "Summarise the invoice for the customer."
    with prepared.agent.override(model=script.model):
        if streamed:
            async with prepared.iterate(
                prompt, message_history=history, deferred_tool_results=results
            ) as run:
                async for _ in run:
                    pass
            result = run.result
        else:
            result = await prepared.execute(
                prompt, message_history=history, deferred_tool_results=results
            )
    return Segment(result, prepared)


class TestTheJudgesVerdict:
    async def test_a_rejected_answer_is_revised_and_the_accepted_one_is_the_run_s(self) -> None:
        judge = Judge(["The total is missing"])

        segment = await _segment(_agent_spec(_config()), Script(["first draft"]), judge)

        assert segment.result.output == "answer 1"
        assert judge.calls == 2
        assert segment.partial is None

    async def test_the_judge_is_told_what_remains_and_reads_with_the_chosen_effort(self) -> None:
        judge = Judge(["The total is missing"])
        script = Script(["first draft"])

        segment = await _segment(_agent_spec(_config(effort="high")), script, judge)

        retries = [
            str(part.content)
            for message in segment.result.new_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
            if "The total is missing" in str(getattr(part, "content", ""))
        ]
        assert retries

    async def test_the_judge_is_given_the_effort_the_author_chose_beside_the_profile_s_own(
        self,
    ) -> None:
        prepared = _prepared(_agent_spec(_config(effort="high")), Judge())
        prepared.completion_judge = SimpleNamespace(  # type: ignore[assignment]
            build=lambda: Judge().model, params={"temperature": 0.2}
        )

        (goal,) = prepared._completion_checks()

        assert goal.judge_settings == {"temperature": 0.2, "thinking": "high"}  # type: ignore[attr-defined]

    async def test_it_sees_the_criteria_the_request_the_tool_results_and_the_answer(self) -> None:
        judge = Judge()
        spec = _agent_spec(_config())

        await _segment(
            spec, Script([_call("lookup", "invoice 42"), "the total is 40 euros"]), judge
        )

        shown = judge.prompts[0]
        assert CRITERIA in shown
        assert "Summarise the invoice for the customer." in shown
        assert "found invoice 42" in shown
        assert "the total is 40 euros" in shown

    async def test_a_rejection_through_the_last_retry_is_accepted_and_recorded_unmet(self) -> None:
        judge = Judge(["still no total"] * 10)

        segment = await _segment(_agent_spec(_config()), Script([]), judge)

        assert segment.result.output == "answer 3"
        assert segment.partial is PartialReason.GOAL_UNMET

    async def test_a_judge_that_refuses_on_moderation_grounds_never_blocks_the_run(self) -> None:
        judge = Judge(refuses=ContentFilterError("flagged"))

        segment = await _segment(_agent_spec(_config()), Script([]), judge)

        assert segment.result.output == "answer 1"
        assert segment.partial is PartialReason.UNVERIFIED

    @pytest.mark.security
    async def test_a_judge_the_budget_refuses_is_never_asked_and_never_blocks(self) -> None:
        judge = Judge(["never asked"])

        with patch(
            "app.agents.capabilities._ambient.ambient_call_admission", new=_refused_admission
        ):
            segment = await _segment(_agent_spec(_config()), Script([]), judge)

        assert judge.calls == 0
        assert segment.result.output == "answer 1"
        assert segment.partial is PartialReason.UNVERIFIED

    async def test_a_judge_that_did_not_resolve_leaves_the_run_unverified(self) -> None:
        spec = _agent_spec(_config())
        prepared = _prepared(spec, Judge())
        prepared.completion_judge = None
        script = Script([])

        with prepared.agent.override(model=script.model):
            result = await prepared.execute("go", message_history=None, deferred_tool_results=None)

        assert result.output == "answer 1"
        assert _partial_reason(result, prepared.stash.live) is PartialReason.UNVERIFIED

    async def test_the_runner_ends_such_a_run_completed_and_unverified(self) -> None:
        """The judge profile did not resolve: the row is COMPLETED and says why it is partial."""
        from app.db.models.agent_run import RunStatus

        service = AgentRunnerService(_db())
        service.db.commit = AsyncMock()
        prepared = _prepared(_agent_spec(_config()), Judge())
        prepared.completion_judge = None

        async def finished(*args: object, **kwargs: object) -> object:
            prepared.run.status = kwargs["status"].value  # type: ignore[attr-defined]
            return prepared.run

        with (
            prepared.agent.override(model=Script([]).model),
            patch.object(service, "finish", new=AsyncMock(side_effect=finished)) as finish,
            patch.object(service.transcript, "record", new=AsyncMock()),
        ):
            await service._run(
                prepared,
                user_prompt="go",
                said=None,
                message_history=None,
                deferred_tool_results=None,
            )

        assert finish.await_args.kwargs["status"] is RunStatus.COMPLETED
        assert finish.await_args.kwargs["partial_reason"] is PartialReason.UNVERIFIED

    async def test_nothing_the_judge_read_or_said_reaches_the_log(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        judge = Judge([f"remove {SECRET} from the answer"] * 10)
        script = Script([_call("lookup", SECRET)])

        with caplog.at_level(logging.DEBUG):
            await _segment(_agent_spec(_config()), script, judge)

        assert judge.calls == 3
        assert SECRET not in caplog.text

    async def test_the_criteria_alone_without_the_judge_only_reviews(self) -> None:
        judge = Judge()

        segment = await _segment(
            _agent_spec(_config(goal=False, refine_rounds=1, model_profile_id=None, effort=None)),
            Script([]),
            judge,
        )

        assert judge.calls == 0
        assert segment.reviews == 1
        assert segment.result.output == "answer 2"


class TestWhereItIsAttached:
    """By the run's surface, so every segment of one run is decided the same way."""

    @pytest.mark.parametrize(
        "surface",
        [RunSurface.API, RunSurface.SCHEDULE, RunSurface.WORKFLOW, RunSurface.A2A, RunSurface.EVAL],
    )
    async def test_a_run_nobody_watches_is_checked(self, surface: RunSurface) -> None:
        judge = Judge()

        await _segment(_agent_spec(_config()), Script([]), judge, surface=surface)

        assert judge.calls == 1

    @pytest.mark.parametrize(
        "surface",
        [RunSurface.WEB, RunSurface.EMBED, RunSurface.SLACK, RunSurface.SMS, RunSurface.EMAIL],
    )
    @pytest.mark.parametrize("streamed", [False, True])
    async def test_a_chat_is_never_checked_however_it_is_driven(
        self, surface: RunSurface, streamed: bool
    ) -> None:
        judge = Judge(["no"])

        segment = await _segment(
            _agent_spec(_config(refine_rounds=2)),
            Script([]),
            judge,
            surface=surface,
            streamed=streamed,
        )

        assert judge.calls == 0
        assert segment.result.output == "answer 1"
        assert segment.reviews == 0

    async def test_a_channel_run_is_decided_the_same_on_the_segment_it_resumes_in(self) -> None:
        judge = Judge(["no"] * 5)
        spec = _agent_spec(_config())
        script = Script([_call("send", "a")])
        # Streamed live as a channel does, then resumed with nothing streaming.
        parked = await _segment(spec, script, judge, surface=RunSurface.SLACK, streamed=True)

        resumed = await _segment(
            spec,
            script.then(),
            judge,
            surface=RunSurface.SLACK,
            after=parked,
            approving={"call-1": "a"},
        )

        assert judge.calls == 0
        assert resumed.partial is None

    async def test_a_delegate_built_from_the_same_spec_is_not_checked(self) -> None:
        built = build_agent(
            _agent_spec(_config(refine_rounds=2)),
            _model_spec(),
            organization_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
        )
        script = Script([])

        with built.agent.override(model=script.model):
            result = await built.agent.run("go", deps=built.deps)

        assert result.output == "answer 1"
        assert script.requests == 1


class TestAParkedApproval:
    async def test_a_run_that_parks_is_judged_once_at_the_end(self) -> None:
        judge = Judge()
        spec = _agent_spec(_config())
        script = Script([_call("lookup", "invoice"), _call("send", "customer")])
        parked = await _segment(spec, script, judge)
        assert isinstance(parked.result.output, DeferredToolRequests)
        assert judge.calls == 0

        resumed = await _segment(
            spec, script.then(), judge, after=parked, approving={"call-2": "customer"}
        )

        assert resumed.result.output == "answer 1"
        assert judge.calls == 1
        assert ("send", "customer") in ran


class TestStandingDownAtTheLastRequest:
    """Nothing may ask for a request the run does not have: it would fail the run."""

    async def test_a_wrapped_up_run_is_not_reviewed(self) -> None:
        spec = _agent_spec(_config(goal=False, refine_rounds=1), steps=3, limits=True)

        segment = await _segment(
            spec, Script([_call("lookup", "a"), _call("lookup", "b")]), Judge()
        )

        assert segment.result.output == "Here is what I have."
        assert segment.reviews == 0
        assert segment.partial is PartialReason.REQUEST_LIMIT

    async def test_a_wrapped_up_run_is_not_judged_and_records_its_limit_not_unverified(
        self,
    ) -> None:
        judge = Judge(["not enough"] * 5)
        spec = _agent_spec(_config(), steps=3, limits=True)

        segment = await _segment(spec, Script([_call("lookup", "a"), _call("lookup", "b")]), judge)

        assert segment.result.output == "Here is what I have."
        assert judge.calls == 0
        assert segment.prepared.stash.live.partial_reasons(segment.result.run_id) == {
            PartialReason.REQUEST_LIMIT
        }
        assert segment.partial is PartialReason.REQUEST_LIMIT

    async def test_a_review_at_the_limit_with_no_wrap_up_ends_instead_of_failing(self) -> None:
        spec = _agent_spec(_config(goal=False, refine_rounds=1), steps=2)

        segment = await _segment(spec, Script([_call("lookup", "a"), "done"]), Judge())

        assert segment.result.output == "done"
        assert segment.reviews == 0
        assert segment.partial is PartialReason.REQUEST_LIMIT

    async def test_a_judge_at_the_limit_with_no_wrap_up_ends_instead_of_failing(self) -> None:
        judge = Judge(["not enough"] * 5)
        spec = _agent_spec(_config(), steps=2)

        segment = await _segment(spec, Script([_call("lookup", "a"), "done"]), judge)

        assert segment.result.output == "done"
        assert judge.calls == 0
        assert segment.partial is PartialReason.REQUEST_LIMIT
        live = segment.prepared.stash.live
        assert live.partial_reasons(segment.result.run_id) == {PartialReason.REQUEST_LIMIT}

    async def test_without_the_capability_a_run_past_its_limit_still_fails(self) -> None:
        """Pinned: nothing changes for an agent that did not ask for a check."""
        spec = _agent_spec(None, steps=1)

        with pytest.raises(UsageLimitExceeded):
            await _segment(spec, Script([_call("lookup", "a"), "done"]), Judge())


class TestCountsAcrossAResume:
    async def test_the_review_rounds_used_are_carried_and_not_given_back(self) -> None:
        spec = _agent_spec(_config(goal=False, refine_rounds=2))
        script = Script(["first", _call("send", "a")])
        first = await _segment(spec, script, Judge())
        assert isinstance(first.result.output, DeferredToolRequests)
        assert first.state.run_counts is not None
        assert first.state.run_counts.refine_rounds == 1

        resumed = await _segment(
            spec, script.then("second", "third"), Judge(), after=first, approving={"call-1": "a"}
        )

        # One round was spent before the park: one more, not two.
        assert resumed.reviews == 1

    async def test_without_the_carried_rounds_the_run_would_be_reviewed_twice_more(self) -> None:
        spec = _agent_spec(_config(goal=False, refine_rounds=2))
        script = Script(["first", _call("send", "a")])
        first = await _segment(spec, script, Judge())

        resumed = await _segment(
            spec,
            script.then("second", "third", "fourth"),
            Judge(),
            after=first,
            approving={"call-1": "a"},
            carry=False,
        )

        assert resumed.reviews == 2

    async def test_the_rejections_used_are_carried_so_the_last_retry_comes_on_time(self) -> None:
        spec = _agent_spec(_config())
        judge = Judge(["no total"] * 10)
        script = Script(["first", _call("send", "a")])
        first = await _segment(spec, script, judge)
        assert first.state.run_counts is not None
        assert first.state.run_counts.goal_rejections == 1
        before = judge.calls

        resumed = await _segment(spec, script.then(), judge, after=first, approving={"call-1": "a"})

        # One rejection already: one more is allowed, and the next verdict is accepted unmet.
        assert judge.calls - before == 2
        assert resumed.partial is PartialReason.GOAL_UNMET

    async def test_an_older_payload_carries_neither(self) -> None:
        counts = CarriedRunCounts.model_validate({"requests": 3})

        assert (counts.refine_rounds, counts.goal_rejections) == (0, 0)


class TestPublishing:
    @staticmethod
    async def _problems(config: dict[str, Any], *, enabled: bool = True) -> list[str]:
        binding = CapabilityBindingSpec(
            id=COMPLETION_CHECK_CAPABILITY_ID, config=config, enabled=enabled
        )
        with (
            patch(f"{OVER}.credential_repo.get_profile", new=AsyncMock(return_value=MagicMock())),
            patch(f"{OVER}.credential_repo.get_profiles_by_ids", new=AsyncMock(return_value={})),
            patch(
                f"{OVER}.AgentRegistryService.model_profile_problems",
                new=AsyncMock(return_value=[]),
            ),
        ):
            try:
                await AgentRegistryService(_db()).validate_spec(
                    _ctx(), _spec(capabilities=[binding], model_profile_id=uuid.uuid4())
                )
            except BadRequestError as refused:
                assert refused.details is not None
                return [
                    problem
                    for problem in refused.details["problems"]
                    if "completion_check" in problem
                ]
        return []

    async def test_a_goal_without_a_judge_model_is_refused(self) -> None:
        problems = await self._problems(_config(model_profile_id=None))

        assert len(problems) == 1 and "judge model" in problems[0]

    async def test_a_goal_without_a_judge_effort_is_refused(self) -> None:
        problems = await self._problems(_config(effort=None))

        assert len(problems) == 1 and "effort" in problems[0]

    async def test_a_check_without_criteria_is_refused(self) -> None:
        problems = await self._problems(_config(criteria="  "))

        assert len(problems) == 1 and "criteria" in problems[0]

    async def test_a_check_that_only_reviews_needs_no_criteria(self) -> None:
        config = _config(
            goal=False, refine_rounds=1, criteria="", model_profile_id=None, effort=None
        )

        assert await self._problems(config) == []

    async def test_a_check_that_only_reviews_needs_no_judge(self) -> None:
        config = _config(goal=False, refine_rounds=1, model_profile_id=None, effort=None)

        assert await self._problems(config) == []

    async def test_a_complete_goal_publishes(self) -> None:
        assert await self._problems(_config()) == []

    async def test_a_switched_off_check_asks_nothing(self) -> None:
        assert await self._problems({}, enabled=False) == []

    async def test_the_judge_profile_is_checked_like_any_model(self) -> None:
        binding = CapabilityBindingSpec(id=COMPLETION_CHECK_CAPABILITY_ID, config=_config())
        with (
            patch(f"{OVER}.credential_repo.get_profile", new=AsyncMock(return_value=MagicMock())),
            patch(f"{OVER}.credential_repo.get_profiles_by_ids", new=AsyncMock(return_value={})),
            patch(
                f"{OVER}.AgentRegistryService.model_profile_problems",
                new=AsyncMock(return_value=["The selected model profile no longer exists"]),
            ),
            pytest.raises(BadRequestError) as refused,
        ):
            await AgentRegistryService(_db()).validate_spec(
                _ctx(), _spec(capabilities=[binding], model_profile_id=uuid.uuid4())
            )

        assert refused.value.details is not None
        assert "The selected model profile no longer exists" in refused.value.details["problems"]


class TestTheJudgeIsAModelTheRunReaches:
    def test_it_is_held_to_the_spend_rule_like_every_other_model(self) -> None:
        from app.services.agent_registry import models_a_run_reaches

        assert PROFILE in models_a_run_reaches(_agent_spec(_config()))
        assert PROFILE not in models_a_run_reaches(_agent_spec(None))


class TestTheJudgeModel:
    async def test_it_resolves_the_profile_the_binding_names(self) -> None:
        service = AgentRunnerService(_db())
        resolved = MagicMock()

        with patch.object(
            service.models, "resolve", new=AsyncMock(return_value=resolved)
        ) as resolve:
            found = await service._completion_judge(
                MagicMock(), _agent_spec(_config()), surface=RunSurface.API
            )

        assert found is resolved
        assert resolve.await_args.kwargs == {"profile_id": PROFILE}

    @pytest.mark.parametrize(
        "config",
        [None, _config(goal=False), _config(model_profile_id=None)],
        ids=["no-config", "goal-off", "no-profile"],
    )
    async def test_it_resolves_nothing_when_nothing_is_to_be_judged(
        self, config: dict[str, Any] | None
    ) -> None:
        service = AgentRunnerService(_db())

        with patch.object(service.models, "resolve", new=AsyncMock()) as resolve:
            found = await service._completion_judge(
                MagicMock(), _agent_spec(config), surface=RunSurface.API
            )

        assert found is None
        resolve.assert_not_awaited()

    @pytest.mark.parametrize("surface", [RunSurface.WEB, RunSurface.TELEGRAM])
    async def test_a_surface_that_is_not_checked_resolves_no_judge(
        self, surface: RunSurface
    ) -> None:
        service = AgentRunnerService(_db())

        with patch.object(service.models, "resolve", new=AsyncMock()) as resolve:
            found = await service._completion_judge(
                MagicMock(), _agent_spec(_config()), surface=surface
            )

        assert found is None
        resolve.assert_not_awaited()

    async def test_a_profile_that_no_longer_resolves_leaves_the_run_going(self) -> None:
        service = AgentRunnerService(_db())

        with patch.object(
            service.models, "resolve", new=AsyncMock(side_effect=NotFoundError(message="gone"))
        ):
            found = await service._completion_judge(
                MagicMock(), _agent_spec(_config()), surface=RunSurface.API
            )

        assert found is None


class TestWithoutALiveRecord:
    async def test_a_run_with_nowhere_to_record_is_still_checked_and_never_blocked(self) -> None:
        from pydantic_ai import Agent

        from app.agents.capabilities.completion_check import completion_check_parts

        judge = Judge(refuses=ContentFilterError("flagged"))
        config = CompletionCheckConfig.model_validate(_config(refine_rounds=1))
        parts = completion_check_parts(config, judge=judge.model, judge_settings=None, live=None)
        script = Script([])
        agent = Agent[AgentDeps, str](script.model, capabilities=parts)

        result = await agent.run("go", deps=AgentDeps())

        assert result.output == "answer 2"
        assert judge.calls == 2


class TestWhatTheJudgeReads:
    def test_a_request_with_an_attachment_is_named_and_a_missing_one_said(self) -> None:
        from pydantic_ai.messages import BinaryContent

        from app.agents.capabilities.completion_check._capability import judge_prompt

        file = ModelRequest(
            parts=[UserPromptPart(content=["see", BinaryContent(b"x", media_type="image/png")])]
        )

        assert "[attachment]" in judge_prompt("c", [file], "a")
        assert "not in the history" in judge_prompt("c", [], "a")

    def test_a_long_answer_reaches_the_judge_at_both_ends_with_what_was_left_out_said(
        self,
    ) -> None:
        from app.agents.capabilities.completion_check._capability import judge_prompt

        answer = "Intro. " + "x" * 30_000 + " Total: 4,210"

        prompt = judge_prompt("c", [], answer)

        read = prompt.split("The agent's answer:\n", 1)[1]
        assert read.startswith("Intro. ")
        assert read.endswith("Total: 4,210")
        marker = f"[… {len(answer) - 8_000} characters omitted …]"
        assert marker in read
        assert len(read) - len(marker) <= 8_000 + 2

    def test_an_answer_within_the_budget_is_read_whole(self) -> None:
        from app.agents.capabilities.completion_check._capability import judge_prompt

        answer = "y" * 8_000

        assert judge_prompt("c", [], answer).endswith(f"The agent's answer:\n{answer}")


class TestTheCapability:
    def test_the_settings_and_their_defaults(self) -> None:
        properties = CompletionCheckConfig.model_json_schema().get("properties", {})

        assert set(properties) == {
            "criteria",
            "refine_rounds",
            "goal",
            "model_profile_id",
            "effort",
        }
        config = CompletionCheckConfig()
        assert (config.refine_rounds, config.goal, config.effort) == (0, False, None)
        assert all(entry.get("title") for entry in properties.values())

    @pytest.mark.parametrize(
        "bad", [{"refine_rounds": 3}, {"refine_rounds": -1}, {"effort": "extreme"}, {"nope": 1}]
    )
    def test_a_bad_setting_is_refused(self, bad: dict[str, Any]) -> None:
        with pytest.raises(BadRequestError):
            get(COMPLETION_CHECK_CAPABILITY_ID).validate_config(bad)

    def test_it_is_registered_without_tools_or_a_secret(self) -> None:
        load_builtins()
        definition = get(COMPLETION_CHECK_CAPABILITY_ID)

        assert definition.tools == ()
        assert definition.secret is None

    def test_it_has_a_readme(self) -> None:
        from pathlib import Path

        readme = (
            Path(__file__).resolve().parents[1]
            / "app"
            / "agents"
            / "capabilities"
            / "completion_check"
            / "README.md"
        )

        assert readme.read_text(encoding="utf-8").startswith("# Completion check")


def test_the_harness_field_refine_rounds_are_carried_in_still_has_its_shape() -> None:
    """Pinned to the harness release: a change in what it holds fails here, loudly."""
    from pydantic_ai_harness.refine_output import RefineOutput
    from pydantic_ai_harness.refine_output._capability import _Rounds

    assert RefineOutput._rounds.factory is _Rounds
    rounds = _Rounds()
    assert rounds.started == 0 and isinstance(rounds.started, int)


class TestTheCauseAStandDownRecords:
    @pytest.mark.parametrize(
        ("limit", "reason"),
        [
            ("request_limit", PartialReason.REQUEST_LIMIT),
            ("tool_calls_limit", PartialReason.TOOL_CALLS_LIMIT),
        ],
    )
    def test_a_wrap_up_names_its_own_limit(self, limit: str, reason: PartialReason) -> None:
        from pydantic_ai.messages import OperatorSource, OperatorText
        from pydantic_ai_harness.wrap_up_at_limits import WrapUpPart

        from app.agents.capabilities.run_limits import stand_down_reason

        part = WrapUpPart(
            content=OperatorText("last answer"),
            source=OperatorSource(),
            scope="request",
            limit=limit,  # type: ignore[arg-type]
        )
        ctx = MagicMock()
        ctx.run_id = "run"
        ctx.usage_limits = None
        ctx.messages = [ModelRequest(parts=[part], run_id="run")]

        assert stand_down_reason(ctx) is reason

    def test_a_run_with_requests_left_is_standing_down_for_nothing(self) -> None:
        from app.agents.capabilities.run_limits import stand_down_reason

        ctx = MagicMock()
        ctx.run_id = "run"
        ctx.usage_limits = None
        ctx.messages = []

        assert stand_down_reason(ctx) is None
