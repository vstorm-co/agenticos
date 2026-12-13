"""Bounded evidence for one person's briefing. No tools, external reads or writes."""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.memory_keys import person_owner_key
from app.core.permissions import AuthContext, Perm, Scope
from app.db.models.notification import NotificationEventType
from app.repositories import agent_run_repo, audit_log_repo, conversation_repo, suggestion_repo
from app.repositories import memory_claim as claim_repo
from app.repositories import personal_context as context_repo
from app.schemas.personal_context import ConversationContext, DayReference
from app.schemas.suggestion import BriefingPreferences, DayItem, DayKind, DaySource
from app.services.conversation import ConversationService
from app.services.knowledge_base import KnowledgeBaseService
from app.services.knowledge_gaps import KnowledgeGapService
from app.services.notification_center import NotificationCenterService
from app.services.proactive._context_pipeline import EXTRACTOR_VERSION, fingerprint
from app.services.project import ProjectService
from app.services.tasks import TaskService
from app.services.virtual_tables import VirtualTableService
from app.services.workflow_execution import WorkflowExecutionService


@dataclass
class Evidence:
    items: list[DayItem] = field(default_factory=list)
    incomplete: list[DaySource] = field(default_factory=list)
    findings: list[UUID] = field(default_factory=list)

    def count(self, kind: DayKind, count: int, href: str) -> None:
        if count:
            self.items.append(DayItem(key=kind, kind=kind, count=count, href=href))

    def total(self, *kinds: DayKind) -> int:
        return sum(item.count for item in self.items if not kinds or item.kind in kinds)


async def _work(
    db: AsyncSession,
    ctx: AuthContext,
    evidence: Evidence,
    *,
    muted: set[UUID],
    now: datetime,
    since: datetime,
    zone: ZoneInfo,
) -> None:
    tasks = TaskService(db)
    boards = [board for board in await tasks.boards(ctx) if board.table_id not in muted]
    boards.sort(key=lambda board: board.scope_kind != "private")
    today = now.astimezone(zone).date()
    tomorrow = datetime.combine(today + timedelta(days=1), time(), zone)
    due: dict[UUID, DayItem] = {}
    incomplete = len(boards) > 20
    for board in boards[:20]:
        if len(due) >= 100:
            incomplete = True
            break
        private = board.scope_kind == "private" and board.scope_id == ctx.user_id
        try:
            page = await tasks.due_before(
                ctx,
                board.table_id,
                tomorrow,
                assignee_user_id=None if private else ctx.user_id,
                limit=100 - len(due),
            )
        except NotFoundError, AuthorizationError:
            # A board can be archived or unshared after the audience query.
            incomplete = True
            continue
        incomplete |= page.has_more
        for task in page.items:
            assert task.due_at is not None
            due[task.id] = DayItem(
                key=f"record:{task.id}",
                label=task.title,
                revision=task.revision,
                kind="overdue" if task.due_at.astimezone(zone).date() < today else "today",
                mine=True,
                due_at=task.due_at,
                status=task.status,
                href=f"/tables/{task.table_id}?record={task.id}",
            )
    if incomplete:
        evidence.incomplete.append("tasks")
    activity = await VirtualTableService(db).briefing_activity(
        ctx, since=since, muted=muted, as_of=now
    )
    if not activity.complete:
        evidence.incomplete.append("tables")
    board_ids = {board.table_id for board in boards}
    changed: list[DayItem] = []
    for row in activity.items:
        if row.id in due:
            due[row.id].mentioned = row.mentioned
            continue
        kind: DayKind
        if row.mentioned:
            kind = "mention"
        elif row.discussed and row.mine:
            kind = "discussion"
        elif row.stalled:
            kind = "stalled"
        elif row.assigned:
            kind = "assigned"
        elif row.table_id in board_ids:
            # Other people's board activity must not become a second task feed.
            continue
        else:
            kind = "record"
        changed.append(
            DayItem(
                key=f"record:{row.id}",
                label=f"{row.table} · {row.title}"[:2000] if row.title else row.table,
                kind=kind,
                mine=row.mine,
                mentioned=row.mentioned,
                source=row.source,
                status=row.status,
                revision=row.revision,
                href=f"/tables/{row.table_id}?record={row.id}",
            )
        )
    evidence.items.extend(sorted(due.values(), key=lambda item: item.due_at or now))
    evidence.items.extend(changed)


async def _collaboration(
    db: AsyncSession, ctx: AuthContext, evidence: Evidence, *, since: datetime
) -> None:
    rows, gates, cursor = await NotificationCenterService(db).list_inbox(ctx, after=None, limit=100)
    if cursor and cursor[0] > since:
        evidence.incomplete.append("mentions")
    for row in rows:
        meta = row.render_context or {}
        if (
            row.event_type == NotificationEventType.MENTIONED
            and row.organization_id == ctx.organization_id
            and row.read_at is None
            and row.created_at > since
            and not gates[row.id].strip_context_url
            and meta.get("resource_kind") == "conversation"
            and row.context_url
            and row.context_url.startswith("/chat?")
        ):
            evidence.items.append(
                DayItem(
                    key=f"mention:{row.id}",
                    kind="mention",
                    mentioned=True,
                    href=row.context_url,
                )
            )
    projects, complete = await ProjectService(db).recent_activity(ctx, since=since)
    if not complete:
        evidence.incomplete.append("projects")
    for project in projects:
        evidence.items.append(
            DayItem(
                key=f"project:{project.id}",
                kind="project",
                label=project.name,
                href=f"/projects/{project.id}",
            )
        )
    if ctx.scope_for(Perm.RUNS_VIEW) < Scope.ALL:
        return
    owned = {
        kb.id
        for kb in await KnowledgeBaseService(db).list_accessible(ctx)
        if kb.owner_user_id == ctx.user_id and kb.organization_id == ctx.organization_id
    }
    if not owned:
        return
    topics = await KnowledgeGapService(db).list_for_organization(ctx, status="open", limit=100)
    if topics.total > len(topics.items):
        evidence.incomplete.append("gaps")
    gaps: dict[UUID, DayItem] = {}
    for topic in topics.items:
        key = topic.knowledge_base_id
        if (
            key in owned
            and topic.last_asked_at > since
            and topic.question_count > topic.test_question_count
        ):
            item = gaps.setdefault(
                key,
                DayItem(
                    key=f"gaps:{key}",
                    kind="gaps",
                    label=topic.knowledge_base_name,
                    count=0,
                    href=f"/rag/{key}?tab=gaps",
                ),
            )
            item.count += topic.question_count - topic.test_question_count
    evidence.items.extend(gaps.values())


async def _workflows(
    db: AsyncSession, ctx: AuthContext, evidence: Evidence, *, since: datetime
) -> None:
    service = WorkflowExecutionService(db)
    pending = await service.list_waiting_questions(ctx, skip=0, limit=50)
    if pending.total > len(pending.items):
        evidence.incomplete.append("workflows")
    for question in pending.items:
        evidence.items.append(
            DayItem(
                key=f"question:{question.node_run_id}",
                kind="question",
                source="workflow",
                label=question.workflow_name,
                href=f"/workflows/{question.workflow_id}/runs/{question.workflow_run_id}",
            )
        )
    if not ctx.has(Perm.WORKFLOWS_VIEW):
        return
    runs = await service.list(ctx, personal_outcomes_since=since, limit=50)
    if runs.total > len(runs.items) and "workflows" not in evidence.incomplete:
        evidence.incomplete.append("workflows")
    outcomes: dict[str, DayKind] = {
        "failed": "failed",
        "budget_exceeded": "budget",
        "succeeded": "finished",
    }
    for run in runs.items:
        if kind := outcomes.get(run.status):
            evidence.items.append(
                DayItem(
                    key=f"workflow:{run.id}",
                    kind=kind,
                    source="workflow",
                    href=f"/workflows/{run.workflow_id}/runs/{run.id}",
                )
            )


async def collect(
    db: AsyncSession,
    ctx: AuthContext,
    preferences: BriefingPreferences,
    *,
    since: datetime,
    now: datetime,
    zone: ZoneInfo,
    delivered_at: datetime | None = None,
) -> Evidence:
    scope = {"organization_id": ctx.organization_id, "user_id": ctx.subject_id}
    evidence = Evidence()
    night = await agent_run_repo.overnight(db, **scope, since=since)
    evidence.count(
        "approval", await agent_run_repo.count_pending_approval_runs(db, **scope), "/inbox#waiting"
    )
    evidence.count(
        "question", await agent_run_repo.count_unanswered_runs(db, **scope), "/inbox#waiting"
    )
    evidence.count("manual", night.held_back, "/runs")
    evidence.count("failed", night.failed, "/runs")
    evidence.count("budget", night.budget_stopped, "/runs")
    await _work(
        db,
        ctx,
        evidence,
        muted=preferences.muted_table_ids,
        now=delivered_at or now,
        since=since,
        zone=zone,
    )
    await _workflows(db, ctx, evidence, since=since)
    await _collaboration(db, ctx, evidence, since=since)
    await _conversations(db, ctx, evidence, since=since)
    _, disputed = await claim_repo.list_for_owner(
        db,
        organization_id=ctx.organization_id,
        scope_key=person_owner_key(ctx.subject_id),
        statuses=("disputed",),
        skip=0,
        limit=1,
        in_effect=True,
    )
    evidence.count("dispute", disputed, "/settings/memory")
    findings = await suggestion_repo.unbriefed_findings(db, **scope, delivered_at=delivered_at)
    evidence.findings = [finding.id for finding in findings]
    evidence.count("finding", len(findings), "/inbox#waiting")
    # A heartbeat from a successful hourly routine is context, never a reason to interrupt.
    if evidence.items:
        evidence.count("finished", night.finished, "/runs")
    evidence.items.sort(
        key=lambda row: (
            row.kind == "finished",
            row.kind == "record" and not row.mine,
            not (
                row.mentioned
                or row.kind in ("approval", "question", "manual", "failed", "budget", "overdue")
            ),
        )
    )
    return evidence


_REFERENCES = TypeAdapter(list[DayReference])


async def _conversations(
    db: AsyncSession, ctx: AuthContext, evidence: Evidence, *, since: datetime
) -> None:
    """Revalidate the personal review's short list. A stale digest is never a source."""
    scope = {"organization_id": ctx.organization_id, "user_id": ctx.subject_id}
    reading = (await context_repo.load(db, **scope, keys=["reading"])).get("reading", {})
    refs = [
        ref for ref in _REFERENCES.validate_python(reading.get("open_work", [])) if ref.at > since
    ]
    if not refs:
        return
    ids = await ConversationService(db).visible_conversation_ids(
        ctx, {ref.thread_id for ref in refs}
    )
    rows = await conversation_repo.read_candidates(db, organization_id=ctx.organization_id, ids=ids)
    indexes = await context_repo.load(db, **scope, keys=[f"conversation:{row.id}" for row in rows])
    erased = await audit_log_repo.latest_memory_erasure(db, **scope)
    prior = {
        item.payload.get("intent")
        for item in await suggestion_repo.list_all(db, **scope, limit=200)
        if item.status in ("accepted", "dismissed") and isinstance(item.payload.get("intent"), str)
    }
    verified: dict[UUID, ConversationContext] = {}
    for row in rows:
        key = f"conversation:{row.id}"
        revision = fingerprint(
            [
                EXTRACTOR_VERSION,
                erased,
                row.user_id,
                row.project_id,
                await context_repo.conversation_revision(
                    db, organization_id=ctx.organization_id, conversation_id=row.id
                ),
            ]
        )
        if indexes.get(key, {}).get("revision") == revision:
            verified[row.id] = ConversationContext.model_validate(indexes[key])
    if len(verified) != len(rows):
        evidence.incomplete.append("conversations")
    for ref in refs:
        index = verified.get(ref.thread_id)
        if index is None or index.revision != ref.revision or ref.identity in prior:
            continue
        for turn in index.messages:
            parts = turn.source_fragments or []
            if (
                turn.id == str(ref.message_id)
                and turn.thread_id == str(ref.thread_id)
                and turn.role == "user"
                and turn.speaker_id == str(ctx.subject_id)
                and ref.fragment < len(parts)
            ):
                evidence.items.append(
                    DayItem(
                        key=f"message:{ref.message_id}",
                        kind="conversation",
                        label=parts[ref.fragment][:500],
                        href=f"/chat?id={ref.thread_id}&message={ref.message_id}",
                        mine=True,
                    )
                )
                break
