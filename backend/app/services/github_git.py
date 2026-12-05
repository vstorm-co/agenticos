"""The running person's own GitHub credential, for git in their sandbox.

Read from the GitHub connection they made for themselves on the MCP servers page,
so one connection serves both the GitHub tools and git, and revoking it there
stops both. Unsealed at the moment a git call needs it and never kept.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from pydantic import SecretStr

from app.db.session import get_db_context
from app.repositories import mcp_connection as mcp_connection_repo
from app.services.mcp_connection import resolve_auth_headers

logger = logging.getLogger(__name__)

GITHUB_CATALOG_KEY = "github"
_BEARER = "Bearer "


@dataclass(frozen=True)
class PersonalGithubToken:
    """One person's GitHub token, found when asked for and only for them."""

    user_id: UUID
    authority: Callable[[], Awaitable[None]] | None = field(default=None, compare=False, repr=False)
    """Rechecks a delegated API key before every token read, as a personal MCP
    binding is rechecked before every call; raises once the key or its
    `mcp:personal:use` scope is revoked. None for a person talking in the console."""

    async def token(self) -> SecretStr | None:
        """The token of their default GitHub connection, else the first that works.

        Raises whatever :attr:`authority` raises, before any connection is read.
        A connection whose credential cannot be used right now - an OAuth grant
        that expired, a token sealed by a master key that is gone - is passed over
        for the next, the way a personal MCP binding passes over it.
        """
        if self.authority is not None:
            await self.authority()
        async with get_db_context() as db:
            owned = await mcp_connection_repo.list_user_scoped_by_catalog_key(
                db, user_id=self.user_id, catalog_key=GITHUB_CATALOG_KEY
            )
            for connection in sorted(owned, key=lambda row: not row.is_default):
                headers = await resolve_auth_headers(connection)
                bearer = (headers or {}).get("Authorization", "")
                if bearer.startswith(_BEARER) and len(bearer) > len(_BEARER):
                    return SecretStr(bearer.removeprefix(_BEARER))
                logger.info("Skipping a GitHub connection with no usable token for git")
        return None
