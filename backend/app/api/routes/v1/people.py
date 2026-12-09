"""A member's card, as the console opens it from their face (#3902).

Gated like the member directory: who a person is to the organization is read by
its members, and nobody outside it is ever answered for. Organization keys do not
reach it, since nothing but a person at the console needs a colleague's job
title and time zone.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import Auth, PersonCardSvc, require
from app.core.permissions import Perm
from app.schemas.person import PersonCardRead

router = APIRouter()


@router.get(
    "/{user_id}",
    response_model=PersonCardRead,
    dependencies=[Depends(require(Perm.MEMBERS_VIEW))],
)
async def read_person(user_id: UUID, ctx: Auth, service: PersonCardSvc) -> Any:
    """Who an active member of the caller's organization is, and the projects both take part in.

    A person outside the organization, a deactivated account and an unknown id
    are each a 404, so the answer says nothing about which it was.
    """
    return await service.read(ctx, user_id)
