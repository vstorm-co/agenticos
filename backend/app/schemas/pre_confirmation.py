"""What an account set up before its address was confirmed, as its owner reviews it."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from app.schemas.base import BaseSchema

PreConfirmationKind = Literal[
    "routine",
    "workflow_trigger",
    "table_trigger",
    "watch",
    "mcp_connection",
    "agent",
    "organization",
]
"""What a listed item is. The first five run on their own and were paused."""

PreConfirmationAction = Literal["resume", "delete"]


class PreConfirmationItem(BaseSchema):
    """One thing the account set up before its address was confirmed."""

    kind: PreConfirmationKind
    id: UUID
    name: str
    organization_id: UUID | None = None
    organization_name: str | None = None
    parent_id: UUID | None = None
    """The agent a routine belongs to, or the workflow a trigger starts."""
    created_at: datetime
    is_active: bool | None = None
    """Whether it runs now; null for something that does not run on its own."""
    actions: list[PreConfirmationAction]


class PreConfirmationList(BaseSchema):
    """The review the first confirmation of the address left, if any.

    `confirmed_at` is null when there is nothing to review: the address was
    confirmed by the person holding the password, by an administrator, or the
    review was finished.
    """

    confirmed_at: datetime | None = None
    items: list[PreConfirmationItem]
