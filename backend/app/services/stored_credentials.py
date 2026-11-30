"""Clearing credentials from text a person wrote that was stored before it was cleared on arrival.

A chat turn, an answer to an agent's question and a decision's note are cleared of
credentials before they are stored. Rows written before that keep the text as it
was typed, and so do the copies made of it: a run's manifest and paused state, a
workflow step's output, a finished job's payload. This sweep reads them a batch at
a time with the detector the live path uses and replaces each credential with its
placeholder, leaving the rest of the text and the shape of a JSON document as they
were. A placeholder is not a credential, so a second pass changes nothing.

The rewrite cannot be undone. Each batch that changes rows records one audit entry
per organization, in the same transaction, naming the store and how many rows -
never a row's id or its text.
"""

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.redaction import scrubbed, scrubbed_json
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation import Message
from app.db.models.workflow_approval import WorkflowApproval
from app.repositories import stored_credentials as repo
from app.repositories.conversation import cleared_parts
from app.repositories.stored_credentials import Clearable, Window
from app.worker.jobs import PROCESS_CHANNEL_MESSAGE, RUN_AGENT

AUDIT_ACTION = "stored_credentials.cleared"

_JOB_TEXT = {PROCESS_CHANNEL_MESSAGE.kind: "text", RUN_AGENT.kind: "prompt"}


class Store(StrEnum):
    """Where text a person wrote is kept, in the order a sweep visits them."""

    MESSAGES = "messages"
    QUESTION_ANSWERS = "question_answers"
    TITLES = "titles"
    RUN_MANIFESTS = "run_manifests"
    PAUSED_RUNS = "paused_runs"
    APPROVAL_NOTES = "approval_notes"
    WORKFLOW_APPROVALS = "workflow_approvals"
    JOBS = "jobs"


@dataclass(frozen=True)
class _Change:
    model: type[Clearable]
    row_id: UUID
    values: dict[str, object]
    counted_as: UUID | None = None


@dataclass
class BatchResult:
    """What one batch read and changed.

    Attributes:
        last_id: The id to carry on after; None when the store had nothing left.
        read: How many rows the batch read.
        cleared: How many rows held a credential, per organization - None for a
            job no organization owns. On a dry run, how many would.
    """

    last_id: UUID | None
    read: int = 0
    cleared: Counter[UUID | None] = field(default_factory=Counter)


def _cleared(text: str | None) -> str | None:
    return None if text is None else scrubbed(text)


def _put(values: dict[str, object], column: str, before: object, after: object) -> None:
    if after != before:
        values[column] = after


class StoredCredentialSweep:
    """Clears credentials from one batch of one store at a time."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def clear_batch(self, store: Store, window: Window, *, dry_run: bool) -> BatchResult:
        """Clear the credentials in the next batch of `store`.

        A dry run reads the same rows without locking them and writes nothing,
        the audit entry included.
        """
        last_id, read, changes = await self._read(store, window)
        result = BatchResult(last_id=last_id, read=read)
        touched: dict[UUID, UUID | None] = {}
        for owner, change in changes:
            if not dry_run:
                await repo.rewrite(self.db, change.model, change.row_id, change.values)
            touched.setdefault(change.counted_as or change.row_id, owner)
        result.cleared.update(touched.values())
        if not dry_run:
            for organization_id, count in result.cleared.items():
                await record_audit(
                    self.db,
                    actor_user_id=None,
                    organization_id=organization_id,
                    action=AUDIT_ACTION,
                    target_type="organization" if organization_id else None,
                    target_id=str(organization_id) if organization_id else None,
                    details={"cleared": {store.value: count}},
                )
        return result

    async def _read(
        self, store: Store, window: Window
    ) -> tuple[UUID | None, int, list[tuple[UUID | None, _Change]]]:
        match store:
            case Store.MESSAGES:
                rows = await repo.messages(self.db, window)
                changes = [(owner, self._message(row)) for row, owner in rows]
            case Store.QUESTION_ANSWERS:
                rows = await repo.question_answers(self.db, window)
                changes = [
                    (owner, _Change(type(row), row.id, self._text("result", row.result)))
                    for row, owner in rows
                ]
            case Store.TITLES:
                rows = await repo.titles(self.db, window)
                changes = [
                    (owner, _Change(type(row), row.id, self._text("title", row.title)))
                    for row, owner in rows
                ]
            case Store.RUN_MANIFESTS:
                rows = await repo.run_manifests(self.db, window)
                changes = [
                    (owner, _Change(type(row), row.id, self._json("payload", row.payload)))
                    for row, owner in rows
                ]
            case Store.PAUSED_RUNS:
                rows = await repo.paused_runs(self.db, window)
                changes = [
                    (
                        owner,
                        _Change(type(row), row.id, self._json("paused_state", row.paused_state)),
                    )
                    for row, owner in rows
                ]
            case Store.APPROVAL_NOTES:
                rows = await repo.approval_notes(self.db, window)
                changes = [
                    (owner, _Change(type(row), row.id, self._text("note", row.note)))
                    for row, owner in rows
                ]
            case Store.WORKFLOW_APPROVALS:
                rows = await repo.workflow_approvals(self.db, window)
                changes = await self._workflow_approvals(rows, lock=window.lock)
            case _:
                rows = await repo.finished_jobs(self.db, window, kinds=_JOB_TEXT)
                changes = [(owner, self._job(row)) for row, owner in rows]
        return (
            rows[-1][0].id if rows else None,
            len(rows),
            [(owner, change) for owner, change in changes if change.values],
        )

    @staticmethod
    def _text(column: str, before: str | None) -> dict[str, object]:
        values: dict[str, object] = {}
        _put(values, column, before, _cleared(before))
        return values

    @staticmethod
    def _json(column: str, before: object) -> dict[str, object]:
        values: dict[str, object] = {}
        _put(values, column, before, scrubbed_json(before))
        return values

    @staticmethod
    def _message(message: Message) -> _Change:
        values: dict[str, object] = {}
        if message.role == "user":
            _put(values, "content", message.content, scrubbed(message.content))
            for column, before in (
                ("model_content", message.model_content),
                ("attachment_context", message.attachment_context),
            ):
                _put(values, column, before, _cleared(before))
        _put(values, "parts", message.parts, cleared_parts(message.parts))
        return _Change(type(message), message.id, values)

    @staticmethod
    def _job(job: BackgroundJob) -> _Change:
        values: dict[str, object] = {}
        column = _JOB_TEXT[job.kind]
        before = job.payload.get(column)
        after = scrubbed(before) if isinstance(before, str) else before
        if after != before:
            values["payload"] = {**job.payload, column: after}
        return _Change(type(job), job.id, values)

    async def _workflow_approvals(
        self, rows: list[tuple[WorkflowApproval, UUID | None]], *, lock: bool
    ) -> list[tuple[UUID | None, _Change]]:
        """An approval's note and approved version, and the step output that carries both.

        An approval and the attempts of its step count as one row: the decision.
        """
        decisions = {row.node_run_id: (row.id, owner) for row, owner in rows}
        changes: list[tuple[UUID | None, _Change]] = []
        for row, owner in rows:
            values: dict[str, object] = {}
            for column, before in (("note", row.note), ("final", row.final)):
                _put(values, column, before, _cleared(before))
            changes.append((owner, _Change(type(row), row.id, values)))
        for attempt in await repo.step_attempts(self.db, decisions, lock=lock):
            decision, owner = decisions[attempt.node_run_id]
            changes.append(
                (
                    owner,
                    _Change(
                        type(attempt),
                        attempt.id,
                        self._json("result", attempt.result),
                        counted_as=decision,
                    ),
                )
            )
        return changes
