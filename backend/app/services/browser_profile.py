"""Owner-sealed keys for logical browser profiles; opening is always explicit."""

import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import anyio
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_ai_backends.browser import (
    BrowserAuthorizationError,
    BrowserConflictError,
    BrowserUnavailableError,
    SandboxdBrowser,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.audience import run_impersonated
from app.agents.capabilities.sandbox._identity import (
    SessionScope,
    WorkspaceIdentity,
    WorkspaceScopeUnavailable,
    retained_scope_key,
    scope_key,
)
from app.core.audit import current_impersonator
from app.core.exceptions import AuthorizationError, BadRequestError, ConfigurationError
from app.core.vault import VaultScope, seal, unseal
from app.db.models.browser_profile import BrowserProfile
from app.repositories import browser_profile as profiles
from app.repositories import conversation_environment as environments
from app.repositories import conversation_share
from app.services.authz.types import Credential, Execution, Principal
from app.services.impersonation import refuse_binding_while_impersonating
from app.services.sandbox_connection import SandboxConnectionService
from app.services.sandbox_workspace import sandbox_config

if TYPE_CHECKING:
    from app.services.conversation_environment_managed_browser import ManagedBrowserAdmission
    from app.services.conversation_environment_policy import BrowserEnvironmentSettings

logger = logging.getLogger(__name__)


class ProfileState(BaseModel):
    """Only this bound envelope may open or purge its named encrypted archive."""

    model_config = ConfigDict(extra="forbid")
    profile_id: UUID
    organization_id: UUID
    user_id: UUID
    connection_id: UUID
    logical_key: str
    session_id: str
    profile_key: str = Field(
        min_length=44, max_length=44, pattern=r"^[A-Za-z0-9_-]{43}=$", repr=False
    )
    service_url: str = Field(repr=False)
    credential: str = Field(repr=False)


@dataclass(frozen=True)
class ProfileAccess:
    id: UUID
    session_id: str
    key: str = field(repr=False)
    created: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class ProfileIdentity:
    scope: SessionScope
    logical_key: str
    user_id: UUID
    admission: ManagedBrowserAdmission = field(repr=False)


def identity(resolved: BrowserEnvironmentSettings) -> ProfileIdentity:
    """Reuse executor sharing policy, with an additional private-person partition."""
    from app.services.conversation_environment_policy import EnvironmentNotReady

    authority = resolved.authority
    refuse_binding_while_impersonating("Using a private browser profile")
    if (
        current_impersonator() is not None
        or run_impersonated()
        or authority.project is not None
        or authority.conversation.project_id is not None
    ):
        raise AuthorizationError(
            message="A private browser profile requires a personal, unimpersonated conversation"
        )
    admitted = resolved.managed
    owner = authority.ctx.user_id
    if (
        admitted is None
        or owner is None
        or authority.ctx.api_key_id is not None
        or authority.ctx.key_scopes is not None
        or authority.ctx.subject_is_publisher_fallback
    ):
        raise AuthorizationError(
            message="A persistent browser profile belongs to a signed-in person"
        )
    config = sandbox_config(authority.spec)
    scope: SessionScope = "conversation" if config is None else config.session_scope
    facts = WorkspaceIdentity(
        organization_id=authority.ctx.organization_id,
        agent_id=authority.agent.id,
        run_id=authority.producer_run_id,
        conversation_id=authority.conversation.id,
        user_id=str(owner),
    )
    try:
        canonical = (
            retained_scope_key(facts, scope, "service", admitted.connection_id, "browser")
            if facts.run_id is None and scope in ("conversation", "user", "agent")
            else scope_key(facts, scope, "service", admitted.connection_id, "browser")
        )
    except WorkspaceScopeUnavailable as error:
        raise EnvironmentNotReady(
            "backend_not_supported", "This browser profile scope needs its original run or channel."
        ) from error
    agent_partition = str(authority.agent.id) if scope == "user" else ""
    logical = hashlib.sha256(
        f"{authority.ctx.organization_id}:{owner}:{admitted.connection_id}:{canonical}:{agent_partition}".encode()
    ).hexdigest()
    return ProfileIdentity(scope, logical, owner, admitted)


def state(row: BrowserProfile) -> ProfileState:
    """Validate immutable owner and logical identity even for an orphan cleanup row."""
    try:
        payload = ProfileState.model_validate_json(
            unseal(
                row.sealed_state,
                scope=VaultScope.user(row.vault_user_id),
                key_version=row.secret_key_version,
            )
        )
    except ValidationError:
        raise ConfigurationError(message="The stored browser profile is unreadable") from None
    if (
        payload.profile_id != row.id
        or payload.user_id != row.vault_user_id
        or payload.organization_id != row.vault_organization_id
        or payload.logical_key != row.logical_key
        or payload.session_id != f"browser-{row.id.hex}"
        or (row.connection_id is not None and payload.connection_id != row.connection_id)
    ):
        raise ConfigurationError(message="The browser profile's sealed identity does not match")
    return payload


async def open_profile(db: AsyncSession, resolved: BrowserEnvironmentSettings) -> ProfileAccess:
    """Obtain a key on Start only; no provider traffic and no GET-based healing."""
    authority = resolved.authority
    bound = identity(resolved)
    if await conversation_share.has_edit_share(
        db, authority.conversation.id, organization_id=authority.ctx.organization_id
    ):
        raise AuthorizationError(
            message="A shared conversation cannot retain personal browser authentication"
        )
    scope, logical, admitted = bound.scope, bound.logical_key, bound.admission
    if not resolved.persistent_profile or scope in ("run", "channel"):
        raise AuthorizationError(message="This browser scope does not retain a personal profile")
    organization_id, user_id = authority.ctx.organization_id, bound.user_id
    await environments.lock_owner(db, organization_id, user_id)
    row = await profiles.active(
        db,
        organization_id=organization_id,
        user_id=user_id,
        connection_id=admitted.connection_id,
        logical_key=logical,
    )
    if row is not None and state(row).service_url != admitted.service_url:
        # A connection redirected to another host must not receive the person's
        # old profile key. Keep its original encrypted erasure receipt instead.
        row.invalidated = True
        await db.flush()
        row = None
    created_profile = row is None
    if row is None:
        profile_id = uuid4()
        payload = ProfileState(
            profile_id=profile_id,
            organization_id=organization_id,
            user_id=user_id,
            connection_id=admitted.connection_id,
            logical_key=logical,
            session_id=f"browser-{profile_id.hex}",
            profile_key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
            service_url=admitted.service_url,
            credential=admitted.credential,
        )
        sealed = seal(payload.model_dump_json(), scope=VaultScope.user(user_id))
        row = BrowserProfile(
            id=profile_id,
            organization_id=organization_id,
            user_id=user_id,
            connection_id=admitted.connection_id,
            agent_id=authority.agent.id,
            conversation_id=authority.conversation.id if scope == "conversation" else None,
            vault_organization_id=organization_id,
            vault_user_id=user_id,
            scope=scope,
            logical_key=logical,
            sealed_state=sealed.ciphertext,
            secret_key_version=sealed.key_version,
            invalidated=False,
        )
        await profiles.add(db, row)
    payload = state(row)
    # Credential rotation must not strand the cleanup receipt with an old key.
    if payload.credential != admitted.credential:
        payload = payload.model_copy(update={"credential": admitted.credential})
        sealed = seal(payload.model_dump_json(), scope=VaultScope.user(user_id))
        row.sealed_state, row.secret_key_version = sealed.ciphertext, sealed.key_version
        await db.flush()
    return ProfileAccess(row.id, payload.session_id, payload.profile_key, created_profile)


async def require_profile(
    db: AsyncSession, resolved: BrowserEnvironmentSettings, profile_id: UUID
) -> None:
    """Reject invalidated, moved or orphan profiles without opening their browser."""
    from app.services.conversation_environment_policy import EnvironmentNotReady

    bound = identity(resolved)
    if await conversation_share.has_edit_share(
        db,
        resolved.authority.conversation.id,
        organization_id=resolved.authority.ctx.organization_id,
    ):
        raise AuthorizationError(
            message="A shared conversation cannot use a private browser profile"
        )
    logical, owner = bound.logical_key, bound.user_id
    row = await profiles.get(
        db, profile_id, organization_id=resolved.authority.ctx.organization_id, user_id=owner
    )
    if not resolved.persistent_profile or row is None or row.logical_key != logical:
        raise EnvironmentNotReady(
            "environment_changed", "The private browser profile is no longer admitted."
        )
    state(row)


async def forget_person(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> None:
    """Revoke all private profiles before forgetting a site; old archives cannot reopen."""
    await environments.lock_owner(db, organization_id, user_id)
    await profiles.invalidate_person(db, organization_id=organization_id, user_id=user_id)
    from app.services.conversation_environments import ConversationEnvironmentService

    for row in await environments.browsers_for_owner(
        db, organization_id=organization_id, user_id=user_id
    ):
        await ConversationEnvironmentService(db).expire(row)


async def sweep(db: AsyncSession) -> None:
    """Retry erasure after owner deletion or Forget; keep receipts on provider outage."""
    for row in await profiles.cleanup_candidates(db, limit=5):
        payload = state(row)
        from app.services.conversation_environment_runtime import resource_key

        key = resource_key("managed-browser", f"{payload.connection_id}:{payload.session_id}")
        driver = await environments.driver(db, key)
        if driver is not None and driver.lease_until > datetime.now(UTC):
            # A provisioning call may not have returned yet. Retain its cleanup
            # identity until the physical owner settles or its lease expires.
            row.updated_at = datetime.now(UTC)
            await db.flush()
            continue
        try:
            with anyio.fail_after(5):
                await _purge(db, row, payload)
        except (
            BadRequestError,
            BrowserUnavailableError,
            BrowserAuthorizationError,
            BrowserConflictError,
            TimeoutError,
        ) as error:
            logger.warning(
                "browser_profile_purge_unavailable",
                extra={"profile_id": str(row.id), "error_type": type(error).__name__},
            )
            row.updated_at = datetime.now(UTC)
            await db.flush()
            continue
        await profiles.delete(db, row)


async def _purge(db: AsyncSession, row: BrowserProfile, payload: ProfileState) -> None:
    """Refresh only an exact host's teardown credential after service-token rotation."""
    try:
        await SandboxdBrowser(payload.service_url, payload.session_id, payload.credential).purge()
    except BrowserAuthorizationError:
        actor = Principal(
            user_id=None,
            organization_id=payload.organization_id,
            active_member_role=None,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        connection = await SandboxConnectionService(db).resolve_for_teardown(
            actor, payload.connection_id
        )
    else:
        return
    if (
        connection.kind != "docker"
        or connection.row.id != payload.connection_id
        or connection.row.organization_id != payload.organization_id
        or connection.row.base_url != payload.service_url
    ):
        raise BrowserAuthorizationError("The browser cleanup connection identity changed")
    # Keep the refreshed erasure receipt even if the provider is temporarily down
    # or this connection is deleted before the next sweep.
    payload = payload.model_copy(update={"credential": connection.token})
    sealed = seal(payload.model_dump_json(), scope=VaultScope.user(payload.user_id))
    row.sealed_state, row.secret_key_version = sealed.ciphertext, sealed.key_version
    await db.flush()
    await SandboxdBrowser(payload.service_url, payload.session_id, payload.credential).purge()
