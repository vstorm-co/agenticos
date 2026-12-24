"""Who in the caller's organization is in the console right now (#3902).

Read by every screen that draws a person - the chat, the `@` menu, a table's
record badges - for the faces on that screen, in one request. Gated like the
member directory: a person's presence is part of who they are to the
organization, and nobody outside it is ever answered for.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import Auth, PresenceSvc, require
from app.core.permissions import Perm
from app.schemas.presence import MAX_PEOPLE, PersonPresenceList

router = APIRouter()


@router.get(
    "", response_model=PersonPresenceList, dependencies=[Depends(require(Perm.MEMBERS_VIEW))]
)
async def read_presence(
    ctx: Auth,
    service: PresenceSvc,
    user_ids: Annotated[list[UUID], Query(min_length=1, max_length=MAX_PEOPLE)],
) -> Any:
    """The state of each named member: `available` or `offline`.

    An id that is not an active member of the caller's organization is left out
    of the answer rather than refused, so the answer says nothing about it.
    """
    return PersonPresenceList(items=await service.read(ctx.organization_id, user_ids))
