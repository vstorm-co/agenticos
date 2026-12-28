"""The caller's own Focus or Away in the active organization (#3902).

Scoped to the current user and their active organization on every verb: there is
no route that sets somebody else's status, and no permission gates this. A status
is the person's own word about themselves, so any member may set and clear
**their own**. Colleagues read it through `GET /presence`.
"""

from typing import Any

from fastapi import APIRouter, status

from app.api.deps import ActiveOrg, CurrentUser, PresenceSvc
from app.schemas.presence import PersonPresence, PersonPresenceList, StatusUpdate

router = APIRouter()


@router.get("", response_model=PersonPresenceList)
async def read_my_status(service: PresenceSvc, user: CurrentUser, org: ActiveOrg) -> Any:
    """Read only the caller's own presence, even without directory access."""
    return PersonPresenceList(items=await service.read(org.id, [user.id]))


@router.put("", response_model=PersonPresence)
async def set_my_status(
    data: StatusUpdate, service: PresenceSvc, user: CurrentUser, org: ActiveOrg
) -> Any:
    """Set Focus or Away until a moment, replacing the status the caller had.

    Focus ends within 24 hours and Away within 30 days; an end outside that, in
    the past or without a time zone is a 422 naming `until`.
    """
    return await service.set_status(org.id, user.id, data)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def clear_my_status(service: PresenceSvc, user: CurrentUser, org: ActiveOrg) -> Any:
    """End the caller's status now. A caller with no status gets 204 too."""
    await service.clear_status(org.id, user.id)
