"""A web chat run is continued on the server after its last call is decided.
What has to hold: the continuation runs as the person who decided, once, on its own
session; a run somebody already continued, or that parked again on other calls, is
left alone; a decider who may no longer continue it leaves it parked; and nothing
the background task meets is ever raised.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.failures import ASK_ALL_OWNER_LOST_CONFIGURATION
from app.agents.tool_identity import ask_all_refused
from app.core.audit import current_impersonator, set_impersonator
from app.core.exceptions import AuthorizationError, BadRequestError, RunExecutionError
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus
from app.repositories import agent_run_repo
from app.schemas.agent_run import AgentRunRead
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution
from app.services.web_chat_continuation import continue_in_web_chat, tell_chat_starter
from tests.test_partial_reason import _run as _partial_run

pytestmark = pytest.mark.anyio
_MODULE = "app.services.web_chat_continuation"
ORG = uuid.uuid4()
RUN = uuid.uuid4()
DECIDER = uuid.uuid4()
APPROVAL = uuid.uuid4()


def _run(
    *,
    status: str = RunStatus.AWAITING_APPROVAL.value,
    parked_on: tuple[uuid.UUID, ...] = (APPROVAL,),
    user_id: uuid.UUID | None = None,
) -> Any:
    return MagicMock(
        id=RUN,
        organization_id=ORG,
        user_id=user_id,
        surface="web",
        status=status,
        paused_state={"tool_call_ids": {str(a): f"call-{a}" for a in parked_on}},
    )


def _decider(role: str = OrgRoleName.OWNER) -> Principal:
    return Principal(
        user_id=DECIDER,
        organization_id=ORG,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )


class _Patched:
    """Everything the continuation reaches for, patched; what happened recorded."""

    def __init__(self, *, run: Any | None = None, claimed: Any | None = None) -> None:
        self.run = run if run is not None else _run()
        self.claimed = claimed if claimed is not None else self.run
        self.decider: Principal | None = _decider()
        self.pending: list[Any] = []
        self.own_call = False
        self.past_own_call = False
        self.resume = AsyncMock()
        self.noted = AsyncMock()
        self.enqueue = AsyncMock()
        self.present = AsyncMock(return_value=[])
        self.told = AsyncMock()
        self.agent: Any | None = MagicMock(name="agent")
        self.decider_for = AsyncMock(side_effect=lambda **kw: self.decider)
        self.sessions = 0

        @asynccontextmanager
        async def db_context() -> AsyncIterator[object]:
            self.sessions += 1
            yield object()

        runner = MagicMock()
        runner.return_value.resume = self.resume
        notifications = MagicMock()
        notifications.return_value.answered_while_away = self.told
        self.patches = [
            patch(f"{_MODULE}.get_db_context", new=db_context),
            patch(
                f"{_MODULE}.agent_run_repo.get_run",
                new=AsyncMock(side_effect=lambda *a, **k: self.run),
            ),
            patch(
                f"{_MODULE}.agent_repo.get", new=AsyncMock(side_effect=lambda *a, **k: self.agent)
            ),
            patch(f"{_MODULE}.NotificationService", new=notifications),
            patch(f"{_MODULE}.enqueue", new=self.enqueue),
            patch(f"{_MODULE}.chat_room.present", new=self.present),
            patch(
                f"{_MODULE}.agent_run_repo.claim_parked_run",
                new=AsyncMock(side_effect=lambda *a, **k: self.claimed),
            ),
            patch(
                f"{_MODULE}.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(side_effect=lambda *a, **k: self.pending),
            ),
            patch.object(PrincipalService, "for_continuation", new=self.decider_for),
            patch(f"{_MODULE}.agent_run_repo.note_still_waiting", new=self.noted),
            patch(
                f"{_MODULE}.holds_approved_own_call",
                new=AsyncMock(side_effect=lambda *a: self.own_call),
            ),
            patch(
                f"{_MODULE}.past_own_platform_call",
                new=AsyncMock(side_effect=lambda *a: self.past_own_call),
            ),
            patch(f"{_MODULE}.AgentRunnerService", new=runner),
        ]

    def __enter__(self) -> _Patched:
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for p in reversed(self.patches):
            p.stop()


async def _continue(*, impersonator: uuid.UUID | None = None) -> None:
    await continue_in_web_chat(
        organization_id=ORG,
        run_id=RUN,
        decider_user_id=DECIDER,
        impersonator_id=impersonator,
        approval_id=APPROVAL,
    )


async def test_the_run_is_continued_once_as_the_decider_on_a_session_of_its_own() -> None:
    with _Patched() as p:
        await _continue()
    assert p.sessions == 1
    p.resume.assert_awaited_once()
    ctx, run_id = p.resume.await_args.args
    assert run_id == RUN
    assert ctx.user_id == DECIDER
    assert p.decider_for.await_args.kwargs == {"organization_id": ORG, "user_id": DECIDER}


async def test_the_impersonator_who_decided_is_named_again_in_the_task() -> None:
    impersonator = uuid.uuid4()
    seen: list[uuid.UUID | None] = []
    with _Patched() as p:
        p.resume.side_effect = lambda *a, **k: seen.append(current_impersonator())
        await _continue(impersonator=impersonator)
    set_impersonator(None)
    assert seen == [impersonator]


async def test_a_persons_own_approved_call_is_continued_as_them_whoever_decided_last() -> None:
    person = uuid.uuid4()
    with _Patched(run=_run(user_id=person)) as p:
        p.own_call = True
        await _continue(impersonator=uuid.uuid4())
    assert p.decider_for.await_args.kwargs["user_id"] == person
    assert current_impersonator() is None


@pytest.mark.parametrize(
    "run",
    [
        _run(status=RunStatus.RUNNING.value),
        _run(parked_on=(uuid.uuid4(),)),
        MagicMock(status=RunStatus.AWAITING_APPROVAL.value, paused_state=None),
    ],
    ids=["continued already", "parked again on other calls", "no park recorded"],
)
async def test_a_run_that_moved_on_is_left_alone(run: Any) -> None:
    with _Patched(run=run) as p:
        await _continue()
    p.resume.assert_not_awaited()
    p.decider_for.assert_not_awaited()


async def test_a_run_gone_by_the_time_it_is_read_is_left_alone() -> None:
    with _Patched() as p:
        p.patches[1].stop()
        with patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=None)):
            await _continue()
        p.patches[1].start()
    p.resume.assert_not_awaited()


async def test_a_run_another_continuation_took_at_the_claim_is_left_alone() -> None:
    with _Patched(claimed=_run(status=RunStatus.RUNNING.value)) as p:
        await _continue()
    p.resume.assert_not_awaited()


async def test_a_run_parked_on_a_call_still_pending_is_not_continued() -> None:
    with _Patched() as p:
        p.pending = [MagicMock(status=ApprovalStatus.PENDING.value)]
        await _continue()
    p.resume.assert_not_awaited()


@pytest.mark.security
async def test_a_decider_who_left_the_organization_leaves_the_run_parked() -> None:
    with _Patched() as p:
        p.decider = None
        await _continue()
    p.resume.assert_not_awaited()


@pytest.mark.security
async def test_a_decider_who_may_no_longer_decide_leaves_the_run_parked() -> None:
    with _Patched() as p:
        p.decider = _decider(OrgRoleName.VIEWER)
        await _continue()
    p.resume.assert_not_awaited()


async def test_the_runs_own_person_continues_it_past_their_own_platform_call() -> None:
    with _Patched() as p:
        p.decider = _decider(OrgRoleName.VIEWER)
        p.past_own_call = True
        await _continue()
    p.resume.assert_awaited_once()


async def test_a_run_that_failed_while_continuing_is_left_as_the_runner_recorded_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with _Patched() as p, caplog.at_level(logging.ERROR):
        p.resume.side_effect = RunExecutionError(message="The model failed")
        await _continue()
    assert "web_chat_continuation_failed" not in caplog.text


async def test_an_unexpected_failure_is_raised_so_the_job_tries_again() -> None:
    with _Patched() as p:
        p.resume.side_effect = BadRequestError(message="The run cannot be rebuilt")
        with pytest.raises(BadRequestError):
            await _continue()


async def test_an_owner_who_may_no_longer_ask_about_every_tool_leaves_the_run_parked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with _Patched() as p, caplog.at_level(logging.INFO):
        p.resume.side_effect = ask_all_refused(uuid.uuid4())
        await _continue()
    assert "web_chat_continuation_refused" in caplog.text
    p.noted.assert_awaited_once()
    assert p.noted.await_args.kwargs == {
        "run": p.claimed,
        "reason": ASK_ALL_OWNER_LOST_CONFIGURATION,
    }


async def test_another_refusal_while_continuing_is_raised() -> None:
    with _Patched() as p:
        p.resume.side_effect = AuthorizationError(message="Only the person who approved it")
        with pytest.raises(AuthorizationError):
            await _continue()
    p.noted.assert_not_awaited()


def _ended(status: str, *, error: str | None = None) -> Any:
    run = _run(status=status)
    run.error = error
    run.conversation_id = uuid.uuid4()
    return run


async def test_a_terminal_run_queues_notification_on_the_runs_session() -> None:
    with _Patched() as p:
        await _continue()
        run = _ended(RunStatus.COMPLETED.value)
        await p.resume.await_args.kwargs["on_segment"](MagicMock(run=run))
    p.enqueue.assert_awaited_once()
    _, task, payload = p.enqueue.await_args.args
    assert task.kind == "notify-web-chat-completion"
    assert (payload.organization_id, payload.run_id) == (ORG, RUN)
    assert p.enqueue.await_args.kwargs["idempotency_key"] == f"web-chat-completion:{RUN}"
    p.told.assert_not_awaited()


async def test_a_chat_starter_watching_the_result_is_not_notified() -> None:
    with _Patched() as p:
        run = _ended(RunStatus.COMPLETED.value)
        run.user_id = uuid.uuid4()
        p.present.return_value = [run.user_id]
        await _continue()
        await p.resume.await_args.kwargs["on_segment"](MagicMock(run=run))
    p.enqueue.assert_not_awaited()


async def test_a_run_that_parked_again_does_not_queue_completion() -> None:
    with _Patched() as p:
        await _continue()
        run = _ended(RunStatus.AWAITING_APPROVAL.value)
        await p.resume.await_args.kwargs["on_segment"](MagicMock(run=run))
    p.enqueue.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "error", "expected"),
    [
        (RunStatus.COMPLETED.value, None, None),
        (RunStatus.FAILED.value, "Provider timed out", "Provider timed out"),
        (RunStatus.CANCELLED.value, None, "The run ended cancelled"),
    ],
)
async def test_delivery_reads_the_terminal_run_without_resuming_it(
    status: str, error: str | None, expected: str | None
) -> None:
    run = _ended(status, error=error)
    with _Patched(run=run) as p:
        await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
    p.told.assert_awaited_once()
    assert p.told.await_args.kwargs["error"] == expected
    assert p.told.await_args.kwargs["conversation_id"] == run.conversation_id
    assert p.told.await_args.kwargs["use_savepoint"] is False
    p.resume.assert_not_awaited()


async def test_delivery_can_retry_a_write_failure_without_resuming_the_run() -> None:
    with _Patched(run=_ended(RunStatus.COMPLETED.value)) as p:
        p.told.side_effect = [RuntimeError("write failed"), None]
        with pytest.raises(RuntimeError, match="write failed"):
            await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
        await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
    assert p.told.await_count == 2
    p.resume.assert_not_awaited()


async def test_delivery_ignores_a_deleted_run_or_a_run_that_parked_again() -> None:
    with _Patched(run=_ended(RunStatus.AWAITING_APPROVAL.value)) as p:
        await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
        p.run = None
        await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
    p.told.assert_not_awaited()


async def test_a_run_outside_a_conversation_or_without_its_agent_tells_nobody() -> None:
    run = _ended(RunStatus.COMPLETED.value)
    run.conversation_id = None
    with _Patched(run=run) as p:
        await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
    p.told.assert_not_awaited()
    with _Patched(run=_ended(RunStatus.COMPLETED.value)) as p:
        p.agent = None
        await tell_chat_starter(AsyncMock(), organization_id=ORG, run_id=RUN)
    p.told.assert_not_awaited()


async def test_the_reason_a_run_still_waits_is_recorded_on_it_and_cleared_on_resume() -> None:
    db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())
    run = AgentRun(status=RunStatus.AWAITING_APPROVAL.value)

    await agent_run_repo.note_still_waiting(db, run=run, reason=ASK_ALL_OWNER_LOST_CONFIGURATION)
    assert (run.status, run.error) == (
        RunStatus.AWAITING_APPROVAL.value,
        ASK_ALL_OWNER_LOST_CONFIGURATION,
    )

    await agent_run_repo.mark_running(db, run=run)
    assert run.error is None


@pytest.mark.parametrize(
    ("status", "error", "failure", "waiting"),
    [
        (
            "awaiting_approval",
            ASK_ALL_OWNER_LOST_CONFIGURATION,
            None,
            ASK_ALL_OWNER_LOST_CONFIGURATION,
        ),
        ("failed", "The model failed", "The model failed", None),
        ("awaiting_approval", "Some other note", "Some other note", None),
        ("cancelled", ASK_ALL_OWNER_LOST_CONFIGURATION, ASK_ALL_OWNER_LOST_CONFIGURATION, None),
    ],
)
def test_run_history_lists_a_waiting_reason_apart_from_failures(
    status: str, error: str, failure: str | None, waiting: str | None
) -> None:
    read = AgentRunRead.model_validate(_partial_run(status=status, error=error))

    assert (read.error, read.waiting_reason) == (failure, waiting)
