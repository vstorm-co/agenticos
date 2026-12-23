"""Private sandboxd browser provisioning; only explicit preparation creates a runtime."""

import hashlib
import json
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import SecretStr
from pydantic_ai.workspaces import Workspace
from pydantic_ai_backends.browser import (
    BrowserAuthorizationError,
    BrowserConflictError,
    BrowserGoneError,
    BrowserUnavailableError,
    ManagedBrowserState,
    SandboxdBrowser,
)
from pydantic_ai_backends.workspaces import SandboxdWorkspace
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.browser_use._page import BrowserTarget
from app.agents.capabilities.browser_use._route import BrowserRoute
from app.core.exceptions import BadRequestError, ConflictError
from app.services.authz.types import Credential, Execution, Principal
from app.services.conversation_environment_resources import (
    BrowserEnvironmentResource,
    ManagedBrowserResource,
    StoredBrowserRoute,
)
from app.services.sandbox_connection import SandboxConnectionService
from app.worker.jobs import ConversationEnvironmentPayload

if TYPE_CHECKING:
    from app.services.conversation_environment_policy import BrowserEnvironmentSettings


@dataclass(frozen=True)
class ManagedBrowserAdmission:
    connection_id: UUID
    service_url: str
    credential: str = field(repr=False)
    fingerprint: str


async def resolve(
    db: AsyncSession, ctx: Principal, connection_id: UUID | None = None
) -> ManagedBrowserAdmission:
    """Resolve the selected remote host or org default without creating a connection."""
    from app.services.conversation_environment_policy import EnvironmentNotReady

    try:
        connection = await SandboxConnectionService(db).resolve(
            ctx, connection_id, ensure_default=False
        )
    except BadRequestError as error:
        raise EnvironmentNotReady(
            "connection_unavailable", "Configure a sandboxd connection for the managed browser."
        ) from error
    if connection.kind != "docker" or not connection.row.base_url:
        raise EnvironmentNotReady(
            "backend_not_supported", "The managed browser requires a sandboxd connection."
        )
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "connection_id": str(connection.row.id),
                "service_url": connection.row.base_url,
                "credential": connection.token,
                "runtime": "browser",
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return ManagedBrowserAdmission(
        connection.row.id, connection.row.base_url, connection.token, fingerprint
    )


def client(resource: ManagedBrowserResource) -> SandboxdBrowser:
    return SandboxdBrowser(resource.service_url, resource.session_id, resource.credential)


async def purge_ephemeral(resource: BrowserEnvironmentResource) -> None:
    """Erase one owned ephemeral session; restart cleanup may resolve its exact host."""
    from app.db.session import get_worker_db_context
    from app.services.conversation_environment_policy import EnvironmentNotReady

    managed = resource.managed
    if managed is None or managed.profile_id is not None:
        raise EnvironmentNotReady(
            "environment_changed", "This browser is not an ephemeral owned session."
        )
    try:
        await client(managed).purge()
    except BrowserAuthorizationError:
        # Session credentials are intentionally not durable across sandboxd
        # restarts. Teardown can resolve this exact connection, but never open it.
        async with get_worker_db_context() as db:
            actor = Principal(
                user_id=None,
                organization_id=resource.organization_id,
                active_member_role=None,
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            )
            connection = await SandboxConnectionService(db).resolve_for_teardown(
                actor, managed.connection_id
            )
        if (
            connection.kind != "docker"
            or connection.row.id != managed.connection_id
            or connection.row.organization_id != resource.organization_id
            or connection.row.base_url != managed.service_url
        ):
            raise EnvironmentNotReady(
                "environment_changed", "The browser cleanup connection identity changed."
            ) from None
        await SandboxdBrowser(managed.service_url, managed.session_id, connection.token).purge()


async def inspect(resource: ManagedBrowserResource) -> ManagedBrowserState:
    """Read the existing environment, preserving transient failure versus exact loss."""
    from app.services.conversation_environment_policy import EnvironmentNotReady

    try:
        state = await client(resource).inspect()
    except BrowserGoneError as error:
        raise EnvironmentNotReady(
            "environment_expired", "The original managed browser is no longer available."
        ) from error
    except BrowserAuthorizationError as error:
        raise EnvironmentNotReady(
            "environment_changed", "The managed browser connection is no longer authorized."
        ) from error
    except BrowserConflictError as error:
        raise EnvironmentNotReady(
            "environment_changed", "The managed browser connection changed."
        ) from error
    except BrowserUnavailableError as error:
        raise EnvironmentNotReady(
            "connection_unavailable", "The managed browser is temporarily unavailable."
        ) from error
    if state.state == "expired":
        raise EnvironmentNotReady(
            "environment_expired", "The original managed browser is no longer available."
        )
    if state.state != "ready":
        raise EnvironmentNotReady(
            "connection_unavailable", "The managed browser is temporarily unavailable."
        )
    return state


def runtime_settings(
    resolved: BrowserEnvironmentSettings, resource: BrowserEnvironmentResource
) -> BrowserEnvironmentSettings:
    """Use the sealed exact managed endpoint; no provision, substitution or fallback."""
    from app.services.conversation_environment_policy import EnvironmentNotReady

    if resource.managed is None:
        return resolved
    if (
        resolved.managed is None
        or resource.managed.connection_id != resolved.managed.connection_id
        or resource.managed.service_url != resolved.managed.service_url
        or not resource.managed.proxy_enforced
        or resource.route is None
        or not resource.route.managed_proxy_enforced
        or resource.cdp_url != client(resource.managed).websocket_url
        or resource.route.remote_url != resource.cdp_url
        or resource.route.headers != client(resource.managed).connection_headers
    ):
        raise EnvironmentNotReady("environment_changed", "The managed browser identity changed.")
    return replace(resolved, cdp_url=resource.cdp_url, route=resource.route.restore())


async def provision(
    resolved: BrowserEnvironmentSettings,
    payload: ConversationEnvironmentPayload,
    store: Callable[[BrowserEnvironmentResource, str], Awaitable[bool]],
    drive: Callable[[str], AbstractAsyncContextManager[None]],
) -> None:
    """Journal a named dedicated session before any provider creation can happen."""
    from app.services.conversation_environment_browser import retain_tab
    from app.services.conversation_environment_policy import EnvironmentNotReady
    from app.services.conversation_environment_runtime import resource_key

    admitted = resolved.managed
    if admitted is None:
        raise EnvironmentNotReady("connection_unavailable", "The managed browser is not admitted.")
    managed = ManagedBrowserResource(
        connection_id=admitted.connection_id,
        service_url=admitted.service_url,
        credential=admitted.credential,
        session_id=f"browser-{payload.environment_id.hex}",
    )
    profile = None
    if resolved.persistent_profile:
        from app.db.session import get_worker_db_context
        from app.services.browser_profile import open_profile

        async with get_worker_db_context() as db:
            profile = await open_profile(db, resolved)
        managed.session_id, managed.profile_id = profile.session_id, profile.id
    browser = client(managed)
    resource = BrowserEnvironmentResource(
        environment_id=payload.environment_id,
        organization_id=payload.organization_id,
        cdp_url=browser.websocket_url,
        managed=managed,
    )
    key = resource_key("managed-browser", f"{admitted.connection_id}:{managed.session_id}")
    if not await store(resource, key):
        raise ConflictError(message="The browser was ended before its runtime was prepared")
    provider = SandboxdWorkspace(
        service_url=admitted.service_url,
        token=admitted.credential,
        runtime="browser",
        tenant=str(payload.organization_id),
        session_name=managed.session_id,
        opening_timeout=120,
    )
    async with drive(key), provider:
        backend = provider.backend()
        workspace = Workspace(backend)
        await workspace.working_dir()
        access = backend.session_access()
        if access.session_id != managed.session_id:
            raise EnvironmentNotReady(
                "environment_changed", "The managed browser returned another session identity."
            )
        managed.credential = access.token
        browser = client(managed)
        if not await store(resource, key):
            raise ConflictError(message="The browser was ended while its session was prepared")
        if profile is None:
            await browser.start(
                idle_seconds=min(resolved.config.session_idle_seconds, 900),
                lifetime_seconds=3600,
                width=max(640, min(resolved.config.preview_width, 1920)),
            )
            profile_restored = False
        else:
            started = await browser.start(
                idle_seconds=min(resolved.config.session_idle_seconds, 900),
                lifetime_seconds=3600,
                width=max(640, min(resolved.config.preview_width, 1920)),
                profile_key=profile.key,
            )
            profile_restored = started.profile_restored or not profile.created
        # The managed server refuses Start unless the runtime has an enforced
        # proxy. Only that acknowledgement permits detaching the app-side guard.
        managed.proxy_enforced = True
        route = BrowserRoute(
            remote_url=SecretStr(browser.websocket_url),
            headers=browser.connection_headers,
            managed_proxy_enforced=True,
            managed_skip_sign_ins=profile_restored,
            managed_profile=profile is not None,
            timezone=resolved.config.timezone,
            locale=resolved.config.locale,
        )
        resource.route = StoredBrowserRoute.capture(route)
        if not await store(resource, key):
            raise ConflictError(message="The browser was ended while its runtime was prepared")

        async def keep(target: BrowserTarget) -> None:
            resource.tabs = {"main": target}
            if not await store(resource, key):
                raise ConflictError(message="The browser was ended while its tab was prepared")

        await retain_tab(
            replace(resolved, cdp_url=browser.websocket_url, route=route),
            payload,
            start_url=None,
            keep=keep,
        )
        if profile is not None:
            resource.route = StoredBrowserRoute.capture(replace(route, managed_skip_sign_ins=True))
            if not await store(resource, key):
                raise ConflictError(message="The browser was ended while its profile was prepared")
