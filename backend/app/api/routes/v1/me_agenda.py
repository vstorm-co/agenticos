"""A person's agenda: their tasks and the agent work scheduled for a day or a week.

Only the platform's own tools call it, so an agent can plan a person's day in one
read; the console draws the same readings as a calendar view's layers.
"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query

from app.api.deps import Auth, TableViewSvc
from app.api.public_api import ASSISTANT
from app.schemas.table_view import AgendaRead

router = APIRouter(dependencies=[ASSISTANT])


@router.get("", response_model=AgendaRead)
async def read_agenda(
    service: TableViewSvc,
    ctx: Auth,
    start: datetime = Query(alias="from", description="Where the range starts, with an offset"),
    end: datetime = Query(alias="to", description="Where it ends, exclusive; at most 7 days on"),
) -> Any:
    """The caller's open tasks due in the range and the agent runs scheduled in it.

    Tasks are the caller's own and those assigned to them; runs are the routine fires
    and scheduled task work the caller may see. Each part says `available: false`
    when the caller may not read it, and `capped` when it holds more than it lists.
    """
    return await service.read_agenda(ctx, start=start, end=end)
