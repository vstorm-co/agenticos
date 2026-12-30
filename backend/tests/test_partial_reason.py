"""`partial_reason`: a completed run that says its answer is only part of the ask.

Storage and plumbing only - nothing in production sets a reason yet. What matters
here is what can go wrong in the plumbing: a reason stored on a run that did not
complete, a resumed run keeping the reason of an earlier segment, and the check
constraint drifting from the enum.
"""

import itertools
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.models.agent_run import (
    AgentRun,
    PartialReason,
    RunStatus,
    RunSurface,
    winning_partial_reason,
)
from app.repositories import agent_run_repo
from app.schemas.agent_run import AgentRunRead
from app.services.agent_runner import AgentRunnerService
from app.services.sandbox_workspace import WorkspaceFlushFailure
from tests.test_agent_runner import _db, _prepared

pytestmark = pytest.mark.anyio

ORDER = [
    PartialReason.REQUEST_LIMIT,
    PartialReason.TOOL_CALLS_LIMIT,
    PartialReason.GOAL_UNMET,
    PartialReason.UNVERIFIED,
]


def test_the_values_are_the_four_reasons_in_precedence_order() -> None:
    assert list(PartialReason) == ORDER
    assert [reason.value for reason in ORDER] == [
        "request_limit",
        "tool_calls_limit",
        "goal_unmet",
        "unverified",
    ]


@pytest.mark.parametrize(("earlier", "later"), list(itertools.combinations(ORDER, 2)))
def test_the_earlier_reason_wins_every_pair(earlier: PartialReason, later: PartialReason) -> None:
    assert winning_partial_reason({earlier, later}) is earlier
    assert winning_partial_reason({later, earlier}) is earlier


def test_one_reason_is_itself_and_none_is_none() -> None:
    assert winning_partial_reason({PartialReason.GOAL_UNMET}) is PartialReason.GOAL_UNMET
    assert winning_partial_reason(set()) is None
    assert winning_partial_reason(set(ORDER)) is PartialReason.REQUEST_LIMIT


def test_the_check_constraint_lists_exactly_the_enum_values() -> None:
    constraint = next(
        item
        for item in AgentRun.__table__.constraints
        if "ck_agent_runs_partial_reason" in str(getattr(item, "name", ""))
    )
    text = str(constraint.sqltext)
    listed = {part.strip(" ')") for part in text.split("IN (")[1].split(",")}
    assert listed == {reason.value for reason in PartialReason}


def _run(**overrides: object) -> AgentRun:
    return AgentRun(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        surface=RunSurface.WEB.value,
        surface_name=RunSurface.WEB.value,
        found_nothing=False,
        input_tokens=0,
        output_tokens=0,
        tool_args_repaired=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        cache_busts=0,
        cache_expiries=0,
        cache_missed_tokens=0,
        held_back_calls=0,
        cost_usd=Decimal(0),
        cost_is_partial=False,
        modality="text",
        is_test=False,
        **{"status": RunStatus.RUNNING.value, **overrides},
    )


async def _finish(run: AgentRun, reason: PartialReason | None) -> AgentRun:
    db = MagicMock(add=MagicMock(), flush=AsyncMock(), refresh=AsyncMock())
    return await agent_run_repo.finish_run(
        db,
        run=run,
        status=RunStatus.COMPLETED.value,
        input_tokens=1,
        output_tokens=1,
        cost_usd=Decimal(0),
        cost_is_partial=False,
        ended_at=datetime.now(UTC),
        partial_reason=reason,
    )


async def test_finish_run_writes_the_reason() -> None:
    run = await _finish(_run(), PartialReason.TOOL_CALLS_LIMIT)

    assert run.partial_reason == "tool_calls_limit"


async def test_a_later_segment_that_passes_nothing_clears_the_earlier_reason() -> None:
    run = _run(partial_reason="request_limit")

    await _finish(run, None)

    assert run.partial_reason is None


async def _finish_via_service(
    status: RunStatus, reason: PartialReason | None, *, flush_fails: bool = False
) -> object:
    service = AgentRunnerService(_db())
    prepared = _prepared()
    with (
        patch("app.services.agent_runner.agent_run_repo.finish_run", new=AsyncMock()) as finish_run,
        patch.object(
            service.workspaces,
            "close",
            new=AsyncMock(
                return_value=WorkspaceFlushFailure(MagicMock(message="flush failed"))
                if flush_fails
                else None
            ),
        ),
    ):
        await service.finish(prepared, status=status, partial_reason=reason)
    return finish_run.await_args.kwargs["partial_reason"]


async def test_a_completed_run_stores_its_reason() -> None:
    stored = await _finish_via_service(RunStatus.COMPLETED, PartialReason.UNVERIFIED)

    assert stored is PartialReason.UNVERIFIED


@pytest.mark.parametrize(
    "status",
    [
        RunStatus.FAILED,
        RunStatus.CANCELLED,
        RunStatus.BUDGET_EXCEEDED,
        RunStatus.AWAITING_APPROVAL,
        RunStatus.LOOP_STOPPED,
    ],
)
async def test_a_run_that_did_not_complete_stores_no_reason(status: RunStatus) -> None:
    assert await _finish_via_service(status, PartialReason.REQUEST_LIMIT) is None


async def test_a_completed_run_downgraded_to_failed_stores_no_reason() -> None:
    stored = await _finish_via_service(
        RunStatus.COMPLETED, PartialReason.REQUEST_LIMIT, flush_fails=True
    )

    assert stored is None


def test_the_run_read_serializes_the_reason() -> None:
    read = AgentRunRead.model_validate(_run(partial_reason="goal_unmet", status="completed"))

    assert read.partial_reason is PartialReason.GOAL_UNMET
    assert read.model_dump(mode="json")["partial_reason"] == "goal_unmet"


def test_a_whole_answer_reads_null() -> None:
    assert AgentRunRead.model_validate(_run()).partial_reason is None


class _Savepoint:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> None:
        return None


async def test_a_delegation_row_keeps_its_reason_only_when_it_completed() -> None:
    from app.services.agent_runner import RecordedDelegation

    def delegation(status: RunStatus) -> RecordedDelegation:
        now = datetime.now(UTC)
        return RecordedDelegation(
            id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_version_id=uuid.uuid4(),
            task_id="t",
            status=status,
            model_label=None,
            provider=None,
            secret_id=None,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal(0),
            cost_is_partial=False,
            started_at=now,
            ended_at=now,
            partial_reason=PartialReason.REQUEST_LIMIT,
        )

    written: list[dict[str, object]] = []

    async def record(_db: object, **kwargs: object) -> None:
        written.append(kwargs)

    service = AgentRunnerService(_db())
    service.db.begin_nested = MagicMock(return_value=_Savepoint())
    prepared = _prepared()
    prepared.run.configure_mock(
        organization_id=uuid.uuid4(),
        user_id=None,
        parent_run_id=None,
        surface="web",
        initiated_by_publisher_fallback=False,
        channel_identity_id=None,
        conversation_id=None,
        exposure_id=None,
        id=uuid.uuid4(),
    )
    prepared.delegations = [delegation(RunStatus.COMPLETED), delegation(RunStatus.FAILED)]
    with patch("app.services.agent_runner.agent_run_repo.record_delegated_run", new=record):
        await service._write_delegations(prepared)

    assert [row["partial_reason"] for row in written] == [PartialReason.REQUEST_LIMIT, None]


async def test_a_resumed_segment_result_carries_the_reason() -> None:
    from types import SimpleNamespace

    from app.services import parked_runs

    run = _run(partial_reason="goal_unmet", status="completed")
    run.conversation_id = None
    segment = SimpleNamespace(
        run=run, output="x", structured=None, tool_calls=[], settled={}, delegations=[]
    )
    service = MagicMock(
        parked_calls=AsyncMock(return_value=[]), parked_questions=AsyncMock(return_value=[])
    )

    result = await parked_runs.run_result(service, MagicMock(), segment)  # type: ignore[arg-type]

    assert result.partial_reason is PartialReason.GOAL_UNMET


@pytest.mark.parametrize(
    ("status", "loop_stopped", "kept"),
    [("completed", False, True), ("failed", False, False), ("failed", True, False)],
)
async def test_the_recorder_keeps_a_delegates_reason_only_when_it_completed(
    status: str, loop_stopped: bool, kept: bool
) -> None:
    from tests.test_subagent_resolution import _model, _outcome, _record

    agent_id, version_id = uuid.uuid4(), uuid.uuid4()
    outcome = _outcome(
        status=status,
        loop_stopped=loop_stopped,
        partial_reason=PartialReason.REQUEST_LIMIT,
        agent_id=agent_id,
        agent_version_id=version_id,
    )

    recorded = await _record(outcome, attribution={version_id: _model()})

    assert recorded.only.partial_reason is (PartialReason.REQUEST_LIMIT if kept else None)


async def test_a_queued_api_run_result_carries_the_reason() -> None:
    from app.schemas.agent import AgentRunResult
    from app.services.api_runs import ApiRunService

    run = _run(partial_reason="tool_calls_limit", status="completed")
    service = ApiRunService(MagicMock())
    job = MagicMock(conversation_id=None, file_ids=[], execution_token=None, app_task_id=None)
    runner = MagicMock(
        execute=AsyncMock(return_value=("Half", run)),
        parked_calls=AsyncMock(return_value=[]),
        parked_questions=AsyncMock(return_value=[]),
    )
    with (
        patch.object(service, "_context", new=AsyncMock(return_value=MagicMock())),
        patch("app.services.api_runs.ConversationService") as conversations,
        patch("app.services.api_runs.load_attached_files", new=AsyncMock(return_value=[])),
        patch("app.services.api_runs.AgentRunnerService", return_value=runner),
    ):
        conversations.return_value.for_api_run = AsyncMock(return_value=(None, []))
        result: AgentRunResult = await service.run(job)

    assert result.partial_reason is PartialReason.TOOL_CALLS_LIMIT


async def test_the_usage_report_and_its_frame_carry_the_runs_reason() -> None:
    from app.services.usage_report import UsageReportService, usage_frame

    run = _run(status=RunStatus.COMPLETED.value, partial_reason="goal_unmet")
    service = UsageReportService(MagicMock())

    report = await service.for_run(MagicMock(), run)

    assert report.partial_reason == "goal_unmet"
    frame = usage_frame(report)
    assert frame is not None and frame["partial_reason"] == "goal_unmet"
    whole = await service.for_run(MagicMock(), _run(status=RunStatus.FAILED.value))
    whole_frame = usage_frame(whole)
    assert whole.partial_reason is None
    assert whole_frame is not None and whole_frame["partial_reason"] is None


def test_the_message_check_constraint_lists_exactly_the_enum_values() -> None:
    from app.db.models.conversation import Message

    constraint = next(
        (
            item
            for item in Message.__table__.constraints
            if "ck_messages_partial_reason" in str(getattr(item, "name", ""))
        ),
        None,
    )
    assert constraint is not None
    listed = {part.strip(" ')") for part in str(constraint.sqltext).split("IN (")[1].split(",")}
    assert listed == {reason.value for reason in PartialReason}


def test_the_message_read_serializes_the_reason() -> None:
    from app.schemas.conversation import MessageRead

    assert "partial_reason" in MessageRead.model_fields
