"""Credentials in text stored before it was cleared on arrival are cleared by the operator's sweep.

Run against a real Postgres: the sweep's keyset batches, its row locks, the writes
that leave `updated_at` alone and the audit entry are all SQL.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import scrubbed
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface, ToolApproval
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization
from app.db.models.run_manifest import RunManifest
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_approval import WorkflowApproval
from app.db.models.workflow_run import (
    NodeAttempt,
    NodeAttemptStatus,
    NodeRun,
    WorkflowRun,
    WorkflowRunMode,
)
from app.repositories.stored_credentials import Clearable, Window
from app.services.stored_credentials import AUDIT_ACTION, Store, StoredCredentialSweep
from tests.integration.workflow_run_support import seed_member

pytestmark = [pytest.mark.anyio, pytest.mark.security]

KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"
CLEARED = scrubbed(f"deploy with {KEY} now")
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class Seeded:
    org: Organization
    conversation: Conversation
    typed: Message
    clean: Message
    already: Message
    answer: Message
    asked: ToolCall
    other_tool: ToolCall
    run: AgentRun
    manifest: RunManifest
    tool_approval: ToolApproval
    workflow_approval: WorkflowApproval
    step: NodeAttempt
    channel_job: BackgroundJob
    queued_job: BackgroundJob
    api_job: BackgroundJob


async def _seed(db: AsyncSession) -> Seeded:
    """One row of every store holding a credential, beside rows the sweep must leave alone."""
    user, org = await seed_member(db)
    conversation = Conversation(
        id=uuid.uuid4(), user_id=user.id, organization_id=org.id, title=f"Use {KEY}"
    )
    conversation.updated_at = LONG_AGO
    db.add(conversation)
    await db.flush()

    def turn(role: str, content: str, **values: object) -> Message:
        return Message(conversation_id=conversation.id, role=role, content=content, **values)

    typed = turn(
        "user",
        f"deploy with {KEY} now",
        model_content=f"deploy with {KEY} now",
        attachment_context=f"\nconfig.env holds {KEY}",
    )
    clean = turn("user", "nothing to hide here")
    already = turn("user", CLEARED)
    answer = turn(
        "assistant",
        f"The agent itself said {KEY}",
        parts=[
            {"type": "ask_user", "answer": f"use {KEY}", "question": "Which key?"},
            {"type": "steer", "text": f"switch to {KEY}"},
            {"type": "text", "content": f"model text {KEY}"},
        ],
    )
    db.add_all([typed, clean, already, answer])
    await db.flush()
    started = datetime.now(UTC)
    asked = ToolCall(
        message_id=answer.id,
        tool_call_id="c1",
        tool_name="ask_user_question",
        result=f"Q: Which key?\nA: {KEY}",
        started_at=started,
    )
    other_tool = ToolCall(
        message_id=answer.id,
        tool_call_id="c2",
        tool_name="web_fetch",
        result=f"page with {KEY}",
        started_at=started,
    )
    db.add_all([asked, other_tool])

    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        slug=f"ops-{uuid.uuid4().hex[:8]}",
        name="Ops",
        draft_spec={},
    )
    db.add(agent)
    await db.flush()
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        user_id=user.id,
        status=RunStatus.AWAITING_APPROVAL.value,
        surface=RunSurface.WEB.value,
        started_at=started,
        paused_state={"messages": [{"content": f"key {KEY}"}], "turns": 1},
    )
    db.add(run)
    await db.flush()
    manifest = RunManifest(
        run_id=run.id,
        organization_id=org.id,
        payload={"model": "m", "messages": [{"parts": [{"content": f"use {KEY}"}]}]},
    )
    tool_approval = ToolApproval(
        organization_id=org.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id="send_email",
        tool_args={"to": "customer@example.com"},
        status="rejected",
        note=f"not with {KEY}",
    )
    db.add_all([manifest, tool_approval])

    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=org.id,
        owner_user_id=user.id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Replies",
        status=WorkflowStatus.DRAFT.value,
        draft_graph={},
    )
    db.add(workflow)
    await db.flush()
    run_id = uuid.uuid4()
    workflow_run = WorkflowRun(
        id=run_id,
        root_run_id=run_id,
        draft_graph_snapshot={},
        organization_id=org.id,
        workflow_id=workflow.id,
        mode=WorkflowRunMode.REAL.value,
        status="succeeded",
        triggered_by="api",
    )
    db.add(workflow_run)
    await db.flush()
    node_run = NodeRun(
        id=uuid.uuid4(),
        organization_id=org.id,
        workflow_run_id=run_id,
        node_instance_id=uuid.uuid4(),
        scope_path=[],
        status="succeeded",
    )
    db.add(node_run)
    await db.flush()
    workflow_approval = WorkflowApproval(
        organization_id=org.id,
        workflow_id=workflow.id,
        workflow_run_id=run_id,
        node_run_id=node_run.id,
        title="Send it?",
        status="approved",
        editable=True,
        note=f"approved, the key is {KEY}",
        proposal="Dear customer",
        final=f"Dear customer, {KEY}",
    )
    step = NodeAttempt(
        organization_id=org.id,
        node_run_id=node_run.id,
        attempt_no=1,
        idempotency_key=f"k-{uuid.uuid4()}",
        retry_guarantee="idempotent",
        status=NodeAttemptStatus.COMPLETED.value,
        result={"output": {"decision": "approved", "note": f"key {KEY}", "final": KEY}},
        cost=Decimal(0),
        started_at=started,
    )
    db.add_all([workflow_approval, step])

    def job(kind: str, status: str, payload: dict[str, object]) -> BackgroundJob:
        return BackgroundJob(
            kind=kind,
            pool="agent",
            status=status,
            max_attempts=1,
            organization_id=org.id,
            payload=payload,
        )

    channel_job = job(
        "process-channel-message", "succeeded", {"text": f"hi {KEY}", "message_id": "m1"}
    )
    queued_job = job("process-channel-message", "queued", {"text": f"hi {KEY}"})
    api_job = job("run-agent", "dead", {"prompt": f"use {KEY}", "agent_id": str(agent.id)})
    without_text = job("run-agent", "succeeded", {"agent_id": str(agent.id)})
    db.add_all([channel_job, queued_job, api_job, without_text])
    await db.flush()
    return Seeded(
        org=org,
        conversation=conversation,
        typed=typed,
        clean=clean,
        already=already,
        answer=answer,
        asked=asked,
        other_tool=other_tool,
        run=run,
        manifest=manifest,
        tool_approval=tool_approval,
        workflow_approval=workflow_approval,
        step=step,
        channel_job=channel_job,
        queued_job=queued_job,
        api_job=api_job,
    )


async def _sweep(db: AsyncSession, window: Window, *, dry_run: bool = False) -> Counter[Store]:
    """Every store, two rows a batch, as the command walks them."""
    cleared: Counter[Store] = Counter()
    sweep = StoredCredentialSweep(db)
    for store in Store:
        after = None
        while True:
            batch = await sweep.clear_batch(store, replace(window, after=after), dry_run=dry_run)
            if batch.last_id is None:
                break
            cleared[store] += sum(batch.cleared.values())
            after = batch.last_id
    return cleared


def _window(org: Organization, **values: object) -> Window:
    return replace(Window(after=None, limit=2, organization_id=org.id), **values)


async def _reloaded[T: Clearable](db: AsyncSession, row: T) -> T:
    found = await db.get(type(row), row.id, populate_existing=True)
    assert found is not None
    return found


ALL_STORES = Counter(
    {
        Store.MESSAGES: 2,
        Store.QUESTION_ANSWERS: 1,
        Store.TITLES: 1,
        Store.RUN_MANIFESTS: 1,
        Store.PAUSED_RUNS: 1,
        Store.APPROVAL_NOTES: 1,
        Store.WORKFLOW_APPROVALS: 1,
        Store.JOBS: 2,
    }
)


async def test_every_store_is_cleared_and_the_rest_of_the_text_kept(db: AsyncSession) -> None:
    seeded = await _seed(db)

    assert await _sweep(db, _window(seeded.org)) == ALL_STORES

    typed = await _reloaded(db, seeded.typed)
    assert typed.content == CLEARED
    assert typed.model_content == CLEARED
    assert typed.attachment_context is not None and KEY not in typed.attachment_context
    assert "config.env holds [redacted" in typed.attachment_context
    assert (await _reloaded(db, seeded.clean)).content == "nothing to hide here"
    assert (await _reloaded(db, seeded.already)).content == CLEARED

    answer = await _reloaded(db, seeded.answer)
    assert answer.content == f"The agent itself said {KEY}"
    assert answer.parts is not None
    asked, steer, said = answer.parts
    assert KEY not in str(asked["answer"]) and asked["question"] == "Which key?"
    assert KEY not in str(steer["text"])
    assert said == {"type": "text", "content": f"model text {KEY}"}
    assert KEY not in str((await _reloaded(db, seeded.asked)).result)
    assert (await _reloaded(db, seeded.other_tool)).result == f"page with {KEY}"

    conversation = await _reloaded(db, seeded.conversation)
    assert conversation.title is not None and KEY not in conversation.title
    assert conversation.updated_at == LONG_AGO

    run = await _reloaded(db, seeded.run)
    assert run.paused_state is not None and run.paused_state["turns"] == 1
    assert KEY not in str(run.paused_state)
    manifest = await _reloaded(db, seeded.manifest)
    assert manifest.payload["model"] == "m" and KEY not in str(manifest.payload)
    assert KEY not in str((await _reloaded(db, seeded.tool_approval)).note)

    decided = await _reloaded(db, seeded.workflow_approval)
    assert decided.final is not None and decided.final.startswith("Dear customer, [redacted")
    assert KEY not in str(decided.note) and decided.proposal == "Dear customer"
    step = await _reloaded(db, seeded.step)
    assert step.result is not None and step.result["output"]["decision"] == "approved"
    assert KEY not in str(step.result)

    channel_job = await _reloaded(db, seeded.channel_job)
    assert channel_job.payload["message_id"] == "m1" and KEY not in str(channel_job.payload)
    assert KEY not in str((await _reloaded(db, seeded.api_job)).payload)
    assert (await _reloaded(db, seeded.queued_job)).payload == {"text": f"hi {KEY}"}


async def test_a_dry_run_counts_what_it_would_clear_and_changes_nothing(db: AsyncSession) -> None:
    seeded = await _seed(db)

    assert await _sweep(db, _window(seeded.org, lock=False), dry_run=True) == ALL_STORES
    everywhere = Window(after=None, limit=2, lock=False)
    assert await _sweep(db, everywhere, dry_run=True) == ALL_STORES

    assert (await _reloaded(db, seeded.typed)).content == f"deploy with {KEY} now"
    assert KEY in str((await _reloaded(db, seeded.step)).result)
    audit = await db.scalars(
        select(AppAdminAuditLog).where(AppAdminAuditLog.action == AUDIT_ACTION)
    )
    assert audit.all() == []


async def test_a_second_run_finds_nothing_left_to_clear(db: AsyncSession) -> None:
    seeded = await _seed(db)
    await _sweep(db, _window(seeded.org))

    assert await _sweep(db, _window(seeded.org)) == Counter()


async def test_another_organization_and_rows_outside_the_dates_are_left(db: AsyncSession) -> None:
    mine, theirs = await _seed(db), await _seed(db)
    tomorrow = datetime.now(UTC) + timedelta(days=1)

    assert await _sweep(db, _window(mine.org, since=tomorrow)) == Counter()
    assert await _sweep(db, _window(mine.org, until=LONG_AGO)) == Counter()
    assert await _sweep(db, _window(mine.org)) == ALL_STORES

    assert (await _reloaded(db, theirs.typed)).content == f"deploy with {KEY} now"
    assert KEY in str((await _reloaded(db, theirs.run)).paused_state)


async def test_the_audit_entry_counts_rows_and_holds_no_text(db: AsyncSession) -> None:
    seeded = await _seed(db)

    await _sweep(db, _window(seeded.org, limit=50))

    entries = (
        await db.scalars(select(AppAdminAuditLog).where(AppAdminAuditLog.action == AUDIT_ACTION))
    ).all()
    assert {entry.organization_id for entry in entries} == {seeded.org.id}
    assert {
        store: count
        for entry in entries
        for store, count in (entry.details or {})["cleared"].items()
    } == {store.value: count for store, count in ALL_STORES.items()}
    assert all(entry.actor_user_id is None for entry in entries)
    assert KEY not in str([entry.details for entry in entries])
