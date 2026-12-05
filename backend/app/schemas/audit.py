"""Schemas for audit log entries."""

from datetime import datetime
from typing import Any
from uuid import UUID

from app.schemas.base import BaseSchema


class AuditEntryRead(BaseSchema):
    """One recorded action."""

    id: UUID
    actor_user_id: UUID | None = None
    """Who did it, or `None` where the platform did - see `record_audit`."""
    impersonator_user_id: UUID | None = None
    """The administrator acting behind `actor_user_id`, or `None` when the actor
    was acting as themselves - an impersonated action names both (#943)."""
    action: str
    target_type: str | None = None
    target_id: str | None = None
    details: dict[str, Any] | None = None
    created_at: datetime | None = None


class AuditEntryList(BaseSchema):
    items: list[AuditEntryRead]
    total: int


class AccountActivityRead(BaseSchema):
    """One thing that happened to an account: a sign-in, a password change, a revocation."""

    id: UUID
    user_id: UUID
    """The account it happened to."""
    user_email: str | None = None
    action: str
    method: str | None = None
    """How: the sign-in method, how the address was confirmed, or the chat platform."""
    by_administrator: bool = False
    """An administrator did it while acting as the person."""
    ip_address: str | None = None
    """Where a sign-in came from. Only in the person's own list."""
    created_at: datetime | None = None


class AccountActivityList(BaseSchema):
    items: list[AccountActivityRead]
    total: int
