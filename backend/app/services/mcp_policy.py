"""Deployment-owned limits on remote MCP use, independent of gallery visibility."""

from pathlib import Path
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.blocking import run_blocking_settled
from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.db.models.mcp_connection import McpConnection
from app.repositories import organization_repo
from app.schemas.console_catalogs import CatalogKey, CatalogPolicy
from app.services.mcp_catalog import get_entry

_MAX_BYTES = 1024 * 1024
DENIED = "This MCP server is blocked by the workspace or deployment policy."


class ServerRule(CatalogPolicy):
    """Reuse catalog selection without letting a new account authorize itself."""

    model_config = ConfigDict(extra="forbid", strict=True)
    allow_custom: bool = False
    custom_urls: list[Annotated[str, Field(min_length=1, max_length=2048)]] = Field(
        default_factory=list, max_length=512
    )

    @model_validator(mode="after")
    def explicit_selection(self) -> Self:
        if self.mode == "available":
            raise ValueError("Enforcement requires all or allow-list")
        return self

    def permits(self, key: str | None, url: str | None, pins: dict[str, str]) -> bool:
        if not key:
            return self.allow_custom or (url is not None and url in self.custom_urls)
        if self.mode == "allow-list" and key not in self.keys:
            return False
        if self.mode == "all" and self.allow_custom:
            return True
        # The supplied catalog key alone proves nothing about the destination.
        entry = get_entry(key)
        expected = pins.get(key) or (entry.url if entry else None)
        return bool(expected) and (url is None or url == expected)


class ServerPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    deployment: ServerRule
    personal: ServerRule | None = None
    organizations: dict[UUID, ServerRule] = Field(default_factory=dict)
    endpoints: dict[CatalogKey, Annotated[str, Field(min_length=1, max_length=2048)]] = Field(
        default_factory=dict
    )


def _read(path: str) -> ServerPolicy:
    # Operators replace the mounted file atomically. Never reuse a previous grant
    # on a missing, invalid or partially written replacement.
    try:
        with Path(path).open("rb") as source:
            data = source.read(_MAX_BYTES + 1)
        if len(data) <= _MAX_BYTES:
            return ServerPolicy.model_validate_json(data)
    except OSError, ValueError:
        raise AuthorizationError(
            message="The MCP server policy is unavailable.", details={}
        ) from None
    raise AuthorizationError(message="The MCP server policy exceeds 1 MiB.", details={})


async def allowed(
    db: AsyncSession, organization_id: UUID | None, *, key: str | None, url: str | None = None
) -> bool:
    """A personal agent binding names a key. Its actual URL is checked on account resolution."""
    path = settings.MCP_SERVER_POLICY_FILE
    if path is None:
        return True
    policy = await run_blocking_settled(_read, path)
    if not policy.deployment.permits(key, url, policy.endpoints):
        return False
    rule = policy.organizations.get(organization_id) if organization_id else None
    if rule is None and policy.personal is not None:
        if organization_id is None:
            rule = policy.personal
        else:
            org = await organization_repo.get_by_id(db, organization_id)
            if org is None:
                return False
            if org.is_personal:
                rule = policy.personal
    return rule is None or rule.permits(key, url, policy.endpoints)


async def require_server(
    db: AsyncSession, organization_id: UUID | None, *, key: str | None, url: str
) -> None:
    if not await allowed(db, organization_id, key=key, url=url):
        raise AuthorizationError(message=DENIED, details={})


async def connection_allowed(
    db: AsyncSession, connection: McpConnection, organization_id: UUID | None = None
) -> bool:
    if settings.MCP_SERVER_POLICY_FILE is None or connection.purpose != "mcp":
        return True
    return await allowed(
        db,
        organization_id or connection.organization_id,
        key=connection.catalog_key,
        url=connection.url,
    )


async def require_connection(
    db: AsyncSession, connection: McpConnection, organization_id: UUID | None = None
) -> None:
    if not await connection_allowed(db, connection, organization_id):
        raise AuthorizationError(message=DENIED, details={})
