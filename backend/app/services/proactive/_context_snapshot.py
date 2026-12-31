"""Current authorized personal state, shared by every proactive read and its final fence."""

from collections.abc import Collection, Mapping
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import JsonValue, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import person_owner_key
from app.core.permissions import Perm
from app.db.models.suggestion import Suggestion
from app.db.models.user import User
from app.repositories import (
    agent_repo,
    agent_trigger_repo,
    channel_bot_repo,
    mcp_connection_repo,
    memory_repo,
    suggestion_repo,
)
from app.repositories import memory_claim as claim_repo
from app.repositories import personal_context as context_repo
from app.repositories import task as task_repo
from app.schemas.personal_context import ContextPacket
from app.schemas.task import TaskFields, TaskRead
from app.services.agent_registry import AgentRegistryService
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.conversation import ConversationService
from app.services.proactive._context_pipeline import fingerprint
from app.services.proactive._nightly import _screened
from app.services.project import ProjectService
from app.services.task_columns import from_cells, work_on
from app.services.tasks import TaskService
from app.services.virtual_tables import VirtualTableService

_JSON = TypeAdapter(dict[str, JsonValue])
_ACTIVITY = frozenset({"feature_usage", "last_fired_at", "record_count", "revision", "updated_at"})
"""When or how much something was used: it moves although nobody changed the thing itself."""


def json_record(value: object) -> dict[str, JsonValue]:
    record = _JSON.validate_python(value)
    truncated = False

    def bound(item: JsonValue) -> JsonValue:
        nonlocal truncated
        if isinstance(item, str) and len(item) > 2000:
            truncated = True
            return item[:2000]
        if isinstance(item, list):
            return [bound(child) for child in item]
        if isinstance(item, dict):
            return {key: bound(child) for key, child in item.items()}
        return item

    result = {key: bound(item) for key, item in record.items()}
    if truncated:
        result["text_truncated"] = True
    return result


async def _current_specs(
    db: AsyncSession, organization_id: UUID, agent_ids: Collection[UUID]
) -> dict[UUID, Mapping[str, object]]:
    """What each of these agents would run now; a deleted or unpublished one is left out."""
    agents = await agent_repo.get_many(db, list(agent_ids), organization_id=organization_id)
    versions = await agent_repo.get_versions_by_ids(
        db,
        [agent.current_version_id for agent in agents.values() if agent.current_version_id],
        organization_id=organization_id,
    )
    return {version.agent_id: version.spec for version in versions.values()}


async def _task_specs(
    db: AsyncSession, organization_id: UUID, tasks: list[TaskRead], others: Collection[UUID]
) -> dict[UUID, Mapping[str, object] | None]:
    """The spec each task's text is screened with; `None` when the text must stay out.

    The routine that last gave a task to an agent decides, or else the agent on the task, as
    it would run now. A task without an agent is not in the answer: no guardrail has a say in
    it. `others` are tasks known only by their id, the ones that findings are about. Once such
    a task and its routine are both deleted, nothing tells whether an agent refused its text.
    """
    known: dict[UUID, TaskFields] = {task.id: task for task in tasks}
    known |= {
        record.id: from_cells(board, record.values)
        for board, record in await task_repo.records(
            db, set(others) - known.keys(), organization_id
        )
    }
    routines = await task_repo.latest_routines(db, organization_id, known.keys() | set(others))
    passed = {
        routine.id: routine.spec
        for routine in await agent_trigger_repo.routine_prompts_for_screening(
            db, organization_id=organization_id, trigger_ids=list(routines.values())
        )
        if _screened(routine.spec, routine.prompt) is not None
    }
    assigned = {
        task_id: task.assignee_agent_id
        for task_id, task in known.items()
        if task.assignee_agent_id is not None and task_id not in routines
    }
    current = await _current_specs(db, organization_id, set(assigned.values()))
    specs: dict[UUID, Mapping[str, object] | None] = dict.fromkeys(set(others) - known.keys())
    for task_id, agent_id in assigned.items():
        spec = current.get(agent_id)
        accepted = (
            spec is not None and _screened(spec, work_on(task_id, known[task_id])) is not None
        )
        specs[task_id] = spec if accepted else None
    return specs | {task_id: passed.get(routine_id) for task_id, routine_id in routines.items()}


def _task_text(
    specs: Mapping[UUID, Mapping[str, object] | None], task_id: UUID | None, text: str
) -> str | None:
    """A task's `text` as the task's agent lets a model read it."""
    if task_id is None or task_id not in specs:
        return text
    spec = specs[task_id]
    return None if spec is None else _screened(spec, text)


def _task_record(
    task: TaskRead, specs: Mapping[UUID, Mapping[str, object] | None], owner_user_id: UUID
) -> dict[str, JsonValue]:
    record = {**task.model_dump(mode="json"), "owner_user_id": str(owner_user_id)}
    title = _task_text(specs, task.id, task.title)
    description = _task_text(specs, task.id, task.description)
    if title is None or description is None:
        del record["title"], record["description"]
        return json_record(record | {"text_withheld": True})
    return json_record(record | {"title": title, "description": description})


def _task_of(finding: Suggestion) -> UUID | None:
    task_id = finding.payload.get("task_id")
    return None if task_id is None else UUID(str(task_id))


def _without_activity(value: JsonValue) -> JsonValue:
    """`value` without `_ACTIVITY`, and with its lists in an order that activity cannot change."""
    if isinstance(value, dict):
        return {key: _without_activity(item) for key, item in value.items() if key not in _ACTIVITY}
    if isinstance(value, list):
        return sorted((_without_activity(item) for item in value), key=fingerprint)
    return value


def still_stands(read: ContextPacket, current: ContextPacket) -> bool:
    """Whether everything a look read is still so.

    A routine that fired or a table that got a record is no reason to pay for the look again.
    """
    before, after = (
        _without_activity(
            packet.model_dump(include={"current_state", "memory", "profile", "available_features"})
        )
        for packet in (read, current)
    )
    return before == after


async def current_packet(
    db: AsyncSession, ctx: Principal, user: User, *, now: datetime, starter_id: UUID
) -> ContextPacket:
    """Read existing resources only. Missing lists remain explicitly incomplete."""
    assert ctx.user_id is not None
    project_page = await ProjectService(db).list_projects(ctx, skip=0, limit=100)
    projects = [
        json_record(
            item.model_dump(
                mode="json", include={"id", "name", "description", "owner_user_id", "updated_at"}
            )
        )
        for item in project_page.items
    ]
    agent_rows, agent_total = await AgentRegistryService(db).list_agents(ctx, skip=0, limit=100)
    agents = [
        json_record(
            item.model_dump(
                mode="json",
                include={"id", "name", "description", "status", "owner_user_id", "updated_at"},
            )
        )
        for item in agent_rows
    ]
    # Routine access is checked by the trigger service, rather than treating all
    # organization triggers as the person's own automation.
    from app.services.agent_trigger import AgentTriggerService

    routine_rows, routine_total = await AgentTriggerService(db).list_for_organization(
        ctx, skip=0, limit=100
    )
    # The proactivity model has no guardrails of its own, so a routine's prompt goes out as its
    # agent lets a model read it. A routine whose prompt stays out is kept, or it is proposed again.
    screened = {
        routine.id: prompt
        for routine in await agent_trigger_repo.routine_prompts_for_screening(
            db,
            organization_id=ctx.organization_id,
            trigger_ids=[row.id for row in routine_rows],
        )
        if (prompt := _screened(routine.spec, routine.prompt)) is not None
    }
    routines = [
        json_record(
            row.model_dump(
                mode="json",
                include={
                    "id",
                    "name",
                    "is_active",
                    "agent_id",
                    "created_by_user_id",
                    "cron_expression",
                    "time_zone",
                    "setup_required",
                    "setup_issues",
                    "paused_for_budget",
                    "auto_stopped_at",
                    "last_fired_at",
                },
            )
            | (
                {"prompt": screened[row.id]}
                if row.id in screened
                else {
                    "prompt_withheld": True,
                    "interval_seconds": row.interval_seconds,
                    "event_source": row.event_source,
                }
            )
        )
        for row in routine_rows
    ]
    routines_complete = len(routine_rows) >= routine_total
    table_page = await VirtualTableService(db).list_tables(ctx, skip=0, limit=100)
    tables = [
        json_record(
            row.model_dump(
                mode="json",
                include={
                    "id",
                    "name",
                    "description",
                    "visibility",
                    "owner_user_id",
                    "record_count",
                    "can_edit",
                    "updated_at",
                },
            )
        )
        for row in table_page.items
    ]
    task_rows: list[TaskRead] = []
    boards: list[dict[str, JsonValue]] = []
    tasks_complete = True
    task_service = TaskService(db)
    visible_boards = await task_service.boards(ctx)
    visible_boards.sort(key=lambda board: board.scope_kind != "private")
    for board in visible_boards[:20]:
        private = board.scope_kind == "private" and board.scope_id == ctx.user_id
        boards.append(json_record(board.model_dump(mode="json")))
        if len(task_rows) >= 100:
            tasks_complete = False
            break
        page = await task_service.list_tasks(ctx, board.table_id, skip=0, limit=100)
        task_rows.extend(
            task for task in page.items if private or task.assignee_user_id == ctx.user_id
        )
        tasks_complete = tasks_complete and not page.has_more and len(task_rows) <= 100
        task_rows = task_rows[:100]
    tasks_complete = tasks_complete and len(visible_boards) <= 20
    history = await suggestion_repo.list_all(
        db, organization_id=ctx.organization_id, user_id=ctx.user_id, limit=200
    )
    task_specs = await _task_specs(
        db,
        ctx.organization_id,
        task_rows,
        {task_id for row in history if (task_id := _task_of(row)) is not None},
    )
    tasks = [_task_record(task, task_specs, ctx.user_id) for task in task_rows]
    local_day = now.astimezone(ZoneInfo(user.time_zone or "UTC")).date()
    due_state = {
        str(task["id"]): (
            "overdue"
            if datetime.fromisoformat(str(task["due_at"]))
            .astimezone(ZoneInfo(user.time_zone or "UTC"))
            .date()
            < local_day
            else "today"
        )
        for task in tasks
        if task.get("due_at")
        and task.get("status") not in {"done", "cancelled"}
        and datetime.fromisoformat(str(task["due_at"]))
        .astimezone(ZoneInfo(user.time_zone or "UTC"))
        .date()
        <= local_day
    }
    owner = person_owner_key(ctx.user_id)
    notes = await memory_repo.list_for_owner(
        db, organization_id=ctx.organization_id, agent_id=starter_id, owner_key=owner, limit=20
    )
    claims = await claim_repo.list_in_scopes(
        db,
        organization_id=ctx.organization_id,
        scopes=[claim_repo.ClaimScope(owner), claim_repo.ClaimScope(owner, starter_id)],
        in_effect=True,
        limit=20,
    )
    memory = [
        json_record(
            {
                "id": str(note.id),
                "name": note.name,
                "statement": note.content[:2000],
                "scope": "person",
            }
        )
        for note in notes
    ]
    memory.extend(
        json_record(
            {
                "id": str(claim.id),
                "statement": claim.statement[:2000],
                "subject": claim.subject,
                "scope": "profile" if claim.agent_id is None else "starter",
            }
        )
        for claim in claims
    )
    connections, _ = await mcp_connection_repo.list_for_user(
        db, user_id=ctx.user_id, enabled_only=True
    )
    bots = await channel_bot_repo.list_for_org(db, organization_id=ctx.organization_id, limit=100)
    services = sorted(
        {connection.name for connection in connections}
        | {bot.platform for bot in bots if bot.is_active}
    )
    questions = await ConversationService(db).list_waiting_questions(ctx, skip=0, limit=100)
    return ContextPacket(
        as_of=now,
        subject_id=str(ctx.user_id),
        audience="private",
        profile=json_record(
            {
                "name": user.full_name,
                "role": user.job_title,
                "about": user.about,
                "language": user.locale,
                "time_zone": user.time_zone,
                "working_hours": user.working_hours,
            }
        ),
        messages=[],
        memory=memory,
        tool_receipts=[],
        changed_source_ids=[],
        current_state=json_record(
            {
                "projects": projects,
                "projects_complete": len(projects) >= project_page.total,
                "agents": agents,
                "agents_complete": len(agents) >= agent_total,
                "routines": routines,
                "deleted_resources": await context_repo.removed_resources(
                    db, organization_id=ctx.organization_id, user_id=ctx.user_id
                ),
                "routines_complete": routines_complete,
                "tasks": tasks,
                "tables": tables,
                "tables_complete": len(tables) >= table_page.total,
                "due_state": due_state,
                "task_boards": boards,
                "tasks_complete": tasks_complete,
                "memory_complete": len(notes) < 20 and len(claims) < 20,
                "text_excerpt_limit": 2000,
                "connected_services": services,
                "feature_usage": await context_repo.usage(
                    db,
                    organization_id=ctx.organization_id,
                    user_id=ctx.user_id,
                    time_zone=user.time_zone or "UTC",
                ),
                # A chat is titled with the first words typed in it, before any guardrail.
                "pending_questions": [
                    question.model_dump(mode="json", exclude={"conversation_title"})
                    for question in questions.items
                ],
                "prior_decisions": [
                    {
                        "identity": row.payload.get("intent"),
                        "title": _task_text(task_specs, _task_of(row), row.title),
                        "status": row.status,
                        "request": row.payload.get("chat_prompt"),
                    }
                    for row in history
                    if row.status != "open"
                ],
                "existing_inbox": [
                    {
                        "id": str(row.id),
                        "title": _task_text(task_specs, _task_of(row), row.title),
                        "detail": row.detail,
                        "intent": row.payload.get("intent"),
                    }
                    for row in history
                    if row.status == "open"
                    and (not row.payload.get("personal_context") or row.outcome_id is not None)
                ],
            }
        ),
        available_features=[
            json_record(
                {"id": key, "available": PrincipalService.holds(ctx, perm), "usage": "unknown"}
            )
            for key, perm in (
                ("projects", Perm.PROJECTS_VIEW),
                ("tasks", Perm.TABLES_VIEW),
                ("tables", Perm.TABLES_VIEW),
                ("evals", Perm.DATASETS_RUN),
                ("agents", Perm.AGENTS_VIEW),
                ("workflows", Perm.WORKFLOWS_VIEW),
                ("skills", Perm.SKILLS_VIEW),
                ("context", Perm.CONTEXT_VIEW),
                ("knowledge", Perm.COLLECTIONS_VIEW),
                ("apps", Perm.ARTIFACTS_VIEW),
                ("mcp", Perm.MCP_MANAGE),
            )
        ],
    )
