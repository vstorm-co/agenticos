"""What can act as a person besides their sessions, and what revoking it all did."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema

CredentialKind = Literal["api_key", "connected_app", "chat_account", "routine_secret"]
"""An API key the person issued, an application they connected, a chat account
linked to them, or the signing secret of a routine that acts as them."""

RevocationReason = Literal["password_changed", "password_reset", "requested"]


class ActingCredential(BaseSchema):
    kind: CredentialKind
    id: UUID
    name: str = Field(description="The key's, application's or routine's name, or the chat account")
    detail: str | None = Field(
        default=None,
        description="The key's prefix, the chat platform, or the routine's agent",
    )
    organization_id: UUID | None = Field(
        default=None, description="Null for a chat account, which belongs to no organization"
    )
    organization_name: str | None = None
    created_at: datetime | None = None
    last_used_at: datetime | None = None


class ActingCredentialList(BaseSchema):
    items: list[ActingCredential]
    total: int


class CredentialsRevoked(BaseSchema):
    """How many of each were revoked: keys and applications stop working, chat
    accounts are disconnected and routine secrets replaced."""

    api_keys: int = 0
    connected_apps: int = 0
    chat_accounts: int = 0
    routine_secrets: int = 0
