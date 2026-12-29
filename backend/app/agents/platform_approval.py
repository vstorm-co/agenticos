"""Platform calls whose approval depends on their arguments.

Trusted task writes that may schedule independently approved work, and the waived
tools a person may run unasked only on their own rows (`WAIVED_FOR_OWN`).
"""

from uuid import UUID

from pydantic import TypeAdapter

from app.agents.deps import AgentDeps
from app.core.platform_tool_policy import CONDITIONAL_EXECUTION, WAIVED_FOR_OWN
from app.db.session import get_db_context
from app.repositories import agent_trigger_repo
from app.schemas.task import TaskCopy, TaskCreate, TaskUpdate
from app.schemas.virtual_table import CellValue, RecordUpdate, RecordUpsert
from app.services.authz import PrincipalService
from app.services.tasks import TaskService, task_may_schedule_agent_work

_UUID = TypeAdapter(UUID)
_CELLS = TypeAdapter(dict[str, CellValue])


async def always_asks(condition: str, deps: AgentDeps, args: dict[str, object]) -> bool:
    """Whether this call to a conditionally gated platform tool asks its person."""
    if condition in WAIVED_FOR_OWN:
        return not await _own_routine(deps, args)
    return await may_schedule_agent_work(condition, deps, args)


async def _own_routine(deps: AgentDeps, args: dict[str, object]) -> bool:
    """Whether the routine `delete_routine` names was created by the run's person."""
    if deps.organization_id is None or deps.run_person is None:
        return False
    routine_id = _UUID.validate_python(args.get("routine_id"))
    async with get_db_context() as db:
        routine = await agent_trigger_repo.get(db, routine_id, organization_id=deps.organization_id)
    return routine is not None and routine.created_by_user_id == deps.run_person


async def may_schedule_agent_work(tool_name: str, deps: AgentDeps, args: dict[str, object]) -> bool:
    """A floor, never permission; malformed/failed checks are caught by the gate."""
    if tool_name not in CONDITIONAL_EXECUTION:
        return True
    if tool_name == "create_task":
        return task_may_schedule_agent_work(TaskCreate.model_validate(args.get("task")))
    if tool_name == "update_task":
        return task_may_schedule_agent_work(TaskUpdate.model_validate(args.get("task")))
    if deps.organization_id is None or deps.run_person is None:
        return True
    async with get_db_context() as db:
        principal = await PrincipalService(db).for_member(
            organization_id=deps.organization_id, user_id=deps.run_person
        )
        ctx = principal
        if ctx is None:
            return True
        service = TaskService(db)
        if tool_name == "copy_task":
            # The copy keeps the task's agent and next step, read from the task itself.
            copy = await service.copy_of(
                ctx,
                _UUID.validate_python(args.get("task_id")),
                TaskCopy(external_id=str(args.get("external_id"))),
            )
            return task_may_schedule_agent_work(copy)
        table_id = _UUID.validate_python(args.get("table_id"))
        if tool_name == "add_virtual_table_record":
            return await service.record_may_schedule_agent_work(
                ctx, table_id, _CELLS.validate_python(args.get("values")), operation="add"
            )
        if tool_name == "update_virtual_table_record":
            update = RecordUpdate.model_validate(args.get("update"))
            return await service.record_may_schedule_agent_work(
                ctx,
                table_id,
                update.values,
                operation="update",
                record_id=_UUID.validate_python(args.get("record_id")),
                expected_revision=update.expected_revision,
            )
        record = RecordUpsert.model_validate(args.get("record"))
        return await service.record_may_schedule_agent_work(
            ctx, table_id, record.values, operation="upsert"
        )
