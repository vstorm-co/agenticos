"""Managed Browser admission preserves exact identity and cleanup without paid runs."""

from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import SecretStr
from pydantic_ai_backends.browser import (
    BrowserAuthorizationError,
    BrowserConflictError,
    BrowserGoneError,
    BrowserUnavailableError,
    ManagedBrowserState,
)

from app.agents.capabilities.browser_use._page import BrowserTarget
from app.agents.capabilities.browser_use._route import BrowserRoute
from app.core.exceptions import BadRequestError, ConflictError
from app.services import conversation_environment_browser as browser_guard
from app.services import conversation_environment_managed_browser as managed
from app.services import conversation_environment_runtime as runtime
from app.services.conversation_environment_policy import (
    BrowserEnvironmentSettings,
    EnvironmentNotReady,
)
from app.services.conversation_environment_resources import (
    BrowserEnvironmentResource,
    ManagedBrowserResource,
    StoredBrowserRoute,
)
from app.worker.jobs import ConversationEnvironmentPayload
from tests.test_conversation_environment_runtime import case as case

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def resource(case, *, acknowledged=True):
    handle = ManagedBrowserResource(
        connection_id=uuid4(),
        service_url="http://sandbox:8080",
        credential="session-private-token",
        session_id=f"browser-{case.payload.environment_id.hex}",
        proxy_enforced=acknowledged,
    )
    client = managed.client(handle)
    route = BrowserRoute(
        remote_url=SecretStr(client.websocket_url),
        headers=client.connection_headers,
        managed_proxy_enforced=acknowledged,
    )
    return BrowserEnvironmentResource(
        environment_id=case.payload.environment_id,
        organization_id=case.payload.organization_id,
        cdp_url=client.websocket_url,
        route=StoredBrowserRoute.capture(route),
        managed=handle,
        tabs={"main": BrowserTarget(context_id="first-context", target_id="first-target")},
    )


def configured(case, handle):
    return replace(
        case.browser,
        cdp_url="",
        managed=managed.ManagedBrowserAdmission(
            handle.connection_id, handle.service_url, "service-private-token", "connection-hash"
        ),
    )


def state(handle, status="ready"):
    return ManagedBrowserState(
        environment_id=f"{handle.session_id}:browser",
        kind="browser",
        state=status,
        created_at=1,
        last_activity_at=1,
        expires_at=901,
        lease_owner=None,
    )


async def test_resolve_preserves_tenant_default_and_credential_rotation(case, monkeypatch):
    connection = SimpleNamespace(
        kind="docker",
        row=SimpleNamespace(id=uuid4(), base_url="http://sandbox:8080"),
        token="service-private-token",
    )
    resolve = AsyncMock(return_value=connection)
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve", resolve)
    first = await managed.resolve(case.db, case.ctx)
    resolve.assert_awaited_once_with(case.ctx, None, ensure_default=False)
    assert first.connection_id == connection.row.id
    assert "service-private-token" not in repr(first)
    connection.token = "rotated-private-token"
    assert (await managed.resolve(case.db, case.ctx)).fingerprint != first.fingerprint


@pytest.mark.parametrize("kind", ["daytona", "e2b", "opensandbox"])
async def test_resolve_never_uses_another_provider_for_managed_browser(case, monkeypatch, kind):
    resolve = AsyncMock(
        return_value=SimpleNamespace(kind=kind, row=SimpleNamespace(base_url="http://host"))
    )
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve", resolve)
    with pytest.raises(EnvironmentNotReady) as refused:
        await managed.resolve(case.db, case.ctx)
    assert refused.value.refusal.code == "backend_not_supported"


async def test_missing_default_is_a_controlled_refusal_without_registration(case, monkeypatch):
    resolve = AsyncMock(side_effect=BadRequestError(message="No default"))
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve", resolve)
    with pytest.raises(EnvironmentNotReady) as refused:
        await managed.resolve(case.db, case.ctx)
    assert refused.value.refusal.code == "connection_unavailable"


@pytest.mark.parametrize(
    "change",
    ["admission", "connection", "url", "proxy", "route", "route-proxy", "endpoint", "headers"],
)
async def test_runtime_attachment_requires_the_exact_acknowledged_handle(case, change):
    stored = resource(case)
    resolved = configured(case, stored.managed)
    if change == "admission":
        resolved = replace(resolved, managed=None)
    elif change == "connection":
        stored.managed.connection_id = uuid4()
    elif change == "url":
        stored.managed.service_url = "http://other:8080"
    elif change == "proxy":
        stored.managed.proxy_enforced = False
    elif change == "route":
        stored.route = None
    elif change == "route-proxy":
        stored.route.managed_proxy_enforced = False
    elif change == "endpoint":
        stored.cdp_url = "ws://other/sessions/foreign/browser/cdp"
    else:
        stored.route.headers = {"X-Sandbox-Token": "another-token"}
    with pytest.raises(EnvironmentNotReady) as refused:
        managed.runtime_settings(resolved, stored)
    assert refused.value.refusal.code == "environment_changed"


async def test_runtime_attachment_only_uses_sealed_endpoint_and_headers(case):
    stored = resource(case)
    resolved = configured(case, stored.managed)
    attached = managed.runtime_settings(resolved, stored)
    assert attached.cdp_url == stored.cdp_url
    assert attached.route.headers == {"X-Sandbox-Token": "session-private-token"}
    assert (
        managed.runtime_settings(case.browser, stored.model_copy(update={"managed": None}))
        is case.browser
    )
    assert "session-private-token" not in repr(stored)
    restored = BrowserEnvironmentResource.model_validate_json(stored.model_dump_json())
    assert restored.route.restore().headers == attached.route.headers


@pytest.mark.parametrize(
    "failure,reason",
    [
        (BrowserGoneError("Missing"), "environment_expired"),
        (BrowserAuthorizationError("Revoked"), "environment_changed"),
        (BrowserConflictError("Changed"), "environment_changed"),
        (BrowserUnavailableError("503"), "connection_unavailable"),
    ],
)
async def test_health_classifies_authoritative_loss_separately_from_outage(
    case, monkeypatch, failure, reason
):
    stored = resource(case)
    client = SimpleNamespace(inspect=AsyncMock(side_effect=failure))
    monkeypatch.setattr(managed, "client", lambda _: client)
    with pytest.raises(EnvironmentNotReady) as refused:
        await managed.inspect(stored.managed)
    assert refused.value.refusal.code == reason


@pytest.mark.parametrize(
    "status,reason", [("unavailable", "connection_unavailable"), ("expired", "environment_expired")]
)
async def test_health_honors_provider_state_without_starting(case, monkeypatch, status, reason):
    stored = resource(case)
    client = SimpleNamespace(inspect=AsyncMock(return_value=state(stored.managed, status)))
    monkeypatch.setattr(managed, "client", lambda _: client)
    with pytest.raises(EnvironmentNotReady) as refused:
        await managed.inspect(stored.managed)
    assert refused.value.refusal.code == reason


async def test_health_returns_ready_without_resource_side_effects(case, monkeypatch):
    stored = resource(case)
    ready = state(stored.managed)
    client = SimpleNamespace(inspect=AsyncMock(return_value=ready))
    monkeypatch.setattr(managed, "client", lambda _: client)
    assert await managed.inspect(stored.managed) is ready


@pytest.mark.parametrize("end_after_store", [1, 2, 3, 4, None])
async def test_provision_journals_identity_before_creation_then_scopes_credentials(
    case, monkeypatch, end_after_store
):
    stored = resource(case)
    resolved = configured(case, stored.managed)
    backend = SimpleNamespace(
        session_access=lambda: SimpleNamespace(
            session_id=stored.managed.session_id, token="narrow-session-token"
        )
    )
    provider = MagicMock()
    provider.backend.return_value = backend
    constructor = MagicMock(return_value=provider)
    monkeypatch.setattr(managed, "SandboxdWorkspace", constructor)
    workspace = SimpleNamespace(working_dir=AsyncMock(return_value="/workspace"))
    monkeypatch.setattr(managed, "Workspace", lambda _: workspace)
    snapshots = []
    client = SimpleNamespace(
        websocket_url=stored.cdp_url,
        connection_headers={"X-Sandbox-Token": "narrow-session-token"},
        start=AsyncMock(),
    )
    monkeypatch.setattr(managed, "client", lambda _: client)

    async def store(value, key):
        snapshots.append(value.model_copy(deep=True))
        assert key == runtime.resource_key(
            "managed-browser", f"{stored.managed.connection_id}:{stored.managed.session_id}"
        )
        if len(snapshots) == 1:
            workspace.working_dir.assert_not_awaited()
        if len(snapshots) < 3:
            assert not value.managed.proxy_enforced
        return len(snapshots) != end_after_store

    async def retain(_resolved, _payload, *, start_url, keep):
        assert _resolved.route.managed_proxy_enforced
        await keep(BrowserTarget(context_id="managed-context", target_id="managed-target"))

    monkeypatch.setattr(browser_guard, "retain_tab", retain)
    if end_after_store is None:
        await managed.provision(resolved, case.payload, store, case.drive)
        assert len(snapshots) == 4
        assert snapshots[0].managed.credential == "service-private-token"
        assert snapshots[1].managed.credential == "narrow-session-token"
        assert snapshots[2].managed.proxy_enforced
        assert snapshots[3].tabs["main"].target_id == "managed-target"
        client.start.assert_awaited_once()
    else:
        with pytest.raises(ConflictError):
            await managed.provision(resolved, case.payload, store, case.drive)
        assert len(snapshots) == end_after_store
    assert (
        constructor.call_args.kwargs["tenant"] == str(case.payload.organization_id)
        if end_after_store != 1
        else not constructor.called
    )


async def test_unadmitted_managed_provision_never_creates_a_provider(case):
    with pytest.raises(EnvironmentNotReady):
        await managed.provision(case.browser, case.payload, case.store, case.drive)
    case.store.assert_not_awaited()


async def test_managed_tab_retirement_keeps_container_and_other_contexts(case, monkeypatch):
    stored = resource(case)
    stored.tabs["other"] = BrowserTarget(context_id="other-context", target_id="other-target")
    dispose = AsyncMock()
    monkeypatch.setattr(runtime, "dispose_browser_target", dispose)
    purge = AsyncMock()
    monkeypatch.setattr(managed, "client", lambda _: SimpleNamespace(purge=purge))
    await runtime.dispose_browser_tabs(
        stored.model_copy(update={"tabs": {"main": stored.tabs["main"]}})
    )
    dispose.assert_awaited_once_with(
        cdp_url=stored.cdp_url, route=stored.route.restore(), target=stored.tabs["main"]
    )
    purge.assert_not_awaited()
    await runtime.dispose(stored)
    purge.assert_awaited_once()


async def test_managed_retain_keeps_saved_personal_sign_ins_without_app_owner_task(
    case, monkeypatch
):
    stored = resource(case)
    resolved = replace(
        configured(case, stored.managed), cdp_url=stored.cdp_url, route=stored.route.restore()
    )
    saved = [object()]
    load = AsyncMock(return_value=saved)
    monkeypatch.setattr(browser_guard.browser_sign_in, "load_for", load)
    target = BrowserTarget(context_id="retained-context", target_id="retained-target")
    seen = []

    @asynccontextmanager
    async def page(**options):
        seen.append(options)
        await options["keep"](target)
        yield object()

    monkeypatch.setattr(browser_guard, "open_page", page)
    spawn = MagicMock(side_effect=AssertionError("Managed session must not bind app owner"))
    monkeypatch.setattr(browser_guard, "spawn", spawn)
    keep = AsyncMock()
    assert (
        await browser_guard.retain_tab(resolved, case.payload, start_url=None, keep=keep) == target
    )
    load.assert_awaited_once_with(case.payload.organization_id, case.ctx.user_id)
    assert seen[0]["sign_ins"] is saved
    keep.assert_awaited_once_with(target)
    spawn.assert_not_called()


async def test_provider_cannot_substitute_another_named_browser_session(case, monkeypatch):
    stored = resource(case)
    resolved = configured(case, stored.managed)
    backend = SimpleNamespace(
        session_access=lambda: SimpleNamespace(session_id="foreign-session", token="foreign-token")
    )
    provider = MagicMock()
    provider.backend.return_value = backend
    monkeypatch.setattr(managed, "SandboxdWorkspace", lambda **_: provider)
    workspace = SimpleNamespace(working_dir=AsyncMock(return_value="/workspace"))
    monkeypatch.setattr(managed, "Workspace", lambda _: workspace)
    client = SimpleNamespace(websocket_url=stored.cdp_url, start=AsyncMock())
    monkeypatch.setattr(managed, "client", lambda _: client)
    saved = []

    async def store(value, _key):
        saved.append(value.model_copy(deep=True))
        return True

    with pytest.raises(EnvironmentNotReady) as refused:
        await managed.provision(resolved, case.payload, store, case.drive)
    assert refused.value.refusal.code == "environment_changed"
    client.start.assert_not_awaited()
    assert len(saved) == 1 and not saved[0].managed.proxy_enforced


async def test_authorization_denial_does_not_become_an_optional_missing_connection(
    case, monkeypatch
):
    from app.core.exceptions import AuthorizationError

    resolve = AsyncMock(side_effect=AuthorizationError(message="Denied"))
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve", resolve)
    with pytest.raises(AuthorizationError):
        await managed.resolve(case.db, case.ctx)


async def test_persistent_profile_closes_only_this_views_targets_even_when_context_shared(
    case, monkeypatch
):
    stored = resource(case)
    stored.managed.profile_id = uuid4()
    stored.route.managed_profile = True
    stored.tabs["second"] = BrowserTarget(context_id="first-context", target_id="second-target")
    sibling = stored.model_copy(deep=True)
    sibling.environment_id = uuid4()
    sibling.tabs = {
        "sibling": BrowserTarget(context_id="first-context", target_id="sibling-target")
    }
    closed = AsyncMock()
    end = AsyncMock()
    monkeypatch.setattr(managed, "inspect", AsyncMock())
    monkeypatch.setattr(managed, "client", lambda _: SimpleNamespace(end=end))
    monkeypatch.setattr(runtime, "dispose_browser_target", closed)
    await runtime.dispose(stored)
    assert [call.kwargs["target"].target_id for call in closed.await_args_list] == [
        "first-target",
        "second-target",
    ]
    assert all(call.kwargs["target_only"] for call in closed.await_args_list)
    assert sibling.tabs["sibling"].target_id == "sibling-target"
    end.assert_not_awaited()


@pytest.mark.parametrize(
    "reason", ["environment_expired", "environment_changed", "connection_unavailable"]
)
async def test_old_persistent_generation_cleanup_cannot_wake_or_close_new_profile(
    case, monkeypatch, reason
):
    stored = resource(case)
    stored.managed.profile_id = uuid4()
    closed = AsyncMock()
    monkeypatch.setattr(
        managed, "inspect", AsyncMock(side_effect=EnvironmentNotReady(reason, "unavailable"))
    )
    monkeypatch.setattr(runtime, "dispose_browser_target", closed)
    if reason == "connection_unavailable":
        with pytest.raises(EnvironmentNotReady):
            await runtime.dispose(stored)
    else:
        await runtime.dispose(stored)
    closed.assert_not_awaited()


@pytest.mark.parametrize(
    "created,restored,seed", [(True, False, True), (False, False, False), (True, True, False)]
)
@pytest.mark.parametrize("forgotten_after_tab", [False, True])
async def test_only_initial_empty_private_profile_can_seed_old_signins(
    case, monkeypatch, created, restored, seed, forgotten_after_tab
):
    from app.db import session as sessions
    from app.services import browser_profile
    from app.services import conversation_environment_browser as retained

    stored = resource(case)
    resolved = replace(configured(case, stored.managed), persistent_profile=True)
    profile = browser_profile.ProfileAccess(
        uuid4(), stored.managed.session_id, "k" * 43 + "=", created
    )
    monkeypatch.setattr(browser_profile, "open_profile", AsyncMock(return_value=profile))

    @asynccontextmanager
    async def db_context():
        yield case.db

    monkeypatch.setattr(sessions, "get_worker_db_context", db_context)
    backend = SimpleNamespace(
        session_access=lambda: SimpleNamespace(session_id=profile.session_id, token="narrow-token")
    )
    monkeypatch.setattr(
        managed,
        "SandboxdWorkspace",
        MagicMock(return_value=MagicMock(backend=MagicMock(return_value=backend))),
    )
    monkeypatch.setattr(
        managed,
        "Workspace",
        lambda _: SimpleNamespace(working_dir=AsyncMock(return_value="/workspace")),
    )
    fake = SimpleNamespace(
        websocket_url=stored.cdp_url,
        connection_headers={"X-Sandbox-Token": "narrow-token"},
        start=AsyncMock(return_value=SimpleNamespace(profile_restored=restored)),
    )
    monkeypatch.setattr(managed, "client", lambda _: fake)

    async def retain(
        _resolved: BrowserEnvironmentSettings,
        _payload: ConversationEnvironmentPayload,
        *,
        start_url: str | None,
        keep: Callable[[BrowserTarget], Awaitable[None]],
    ) -> BrowserTarget:
        assert start_url is None
        target = stored.tabs["main"]
        await keep(target)
        return target

    retained_tab = AsyncMock(side_effect=retain)
    monkeypatch.setattr(retained, "retain_tab", retained_tab)
    # The final write must not resurrect a profile forgotten after tab preparation.
    store = AsyncMock(side_effect=[True, True, True, True, not forgotten_after_tab])
    if forgotten_after_tab:
        with pytest.raises(ConflictError, match="profile was prepared"):
            await managed.provision(resolved, case.payload, store, case.drive)
        assert store.await_count == 5
    else:
        await managed.provision(resolved, case.payload, store, case.drive)
    assert fake.start.await_args.kwargs["profile_key"] == profile.key
    configured_route = retained_tab.await_args.args[0].route
    assert configured_route.managed_profile
    assert configured_route.managed_skip_sign_ins is not seed


@pytest.mark.parametrize("change", [None, "id", "org", "url", "kind", "deleted"])
async def test_ephemeral_restart_cleanup_resolves_only_exact_host_without_creating(
    case, monkeypatch, change
):
    from app.db import session as sessions

    stored = resource(case)
    scoped = AsyncMock(side_effect=BrowserAuthorizationError("expired opaque session token"))
    monkeypatch.setattr(managed, "client", lambda _: SimpleNamespace(purge=scoped))
    connection = SimpleNamespace(
        kind="docker",
        row=SimpleNamespace(
            id=stored.managed.connection_id,
            organization_id=stored.organization_id,
            base_url=stored.managed.service_url,
        ),
        token="fresh-service-token",
    )
    if change == "id":
        connection.row.id = uuid4()
    elif change == "org":
        connection.row.organization_id = uuid4()
    elif change == "url":
        connection.row.base_url = "http://foreign:8080"
    elif change == "kind":
        connection.kind = "e2b"
    resolve = AsyncMock(
        return_value=connection,
        side_effect=BadRequestError(message="Deleted") if change == "deleted" else None,
    )
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve_for_teardown", resolve)

    @asynccontextmanager
    async def db_context():
        yield case.db

    monkeypatch.setattr(sessions, "get_worker_db_context", db_context)
    purge = AsyncMock()
    constructor = MagicMock(return_value=SimpleNamespace(purge=purge))
    monkeypatch.setattr(managed, "SandboxdBrowser", constructor)
    if change is None:
        await managed.purge_ephemeral(stored)
        constructor.assert_called_once_with(
            stored.managed.service_url, stored.managed.session_id, "fresh-service-token"
        )
        purge.assert_awaited_once()
    else:
        with pytest.raises((EnvironmentNotReady, BadRequestError)):
            await managed.purge_ephemeral(stored)
        constructor.assert_not_called()
    assert stored.managed.credential == "session-private-token"
    resolve.assert_awaited_once()
    assert resolve.await_args.args[0].organization_id == stored.organization_id


async def test_ephemeral_cleanup_cannot_be_used_to_purge_shared_persistent_profile(case):
    stored = resource(case)
    stored.managed.profile_id = uuid4()
    with pytest.raises(EnvironmentNotReady):
        await managed.purge_ephemeral(stored)
    with pytest.raises(EnvironmentNotReady):
        await managed.purge_ephemeral(stored.model_copy(update={"managed": None}))


async def test_selected_remote_host_is_resolved_with_tenant_authority_without_default_creation(
    case, monkeypatch
):
    selected = uuid4()
    remote = SimpleNamespace(
        kind="docker",
        row=SimpleNamespace(id=selected, base_url="https://sandboxd.remote.example"),
        token="remote-vault-secret",
    )
    resolve = AsyncMock(return_value=remote)
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve", resolve)
    admitted = await managed.resolve(case.db, case.ctx, selected)
    resolve.assert_awaited_once_with(case.ctx, selected, ensure_default=False)
    assert admitted.service_url == "https://sandboxd.remote.example"
    assert admitted.connection_id == selected
    assert "remote-vault-secret" not in repr(admitted)


async def test_selected_remote_host_refusal_never_falls_back_to_org_default(case, monkeypatch):
    selected = uuid4()
    resolve = AsyncMock(side_effect=BadRequestError(message="Selected connection missing"))
    monkeypatch.setattr(managed.SandboxConnectionService, "resolve", resolve)
    with pytest.raises(EnvironmentNotReady):
        await managed.resolve(case.db, case.ctx, selected)
    resolve.assert_awaited_once_with(case.ctx, selected, ensure_default=False)


async def test_runtime_provision_uses_managed_admission_without_legacy_provider(
    case: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored = resource(case)
    resolved = configured(case, stored.managed)
    provision = AsyncMock()
    monkeypatch.setattr(managed, "provision", provision)
    await runtime.provision(resolved, case.payload, case.store, case.drive)
    provision.assert_awaited_once_with(resolved, case.payload, case.store, case.drive)
    runtime.SandboxWorkspaceService.open.assert_not_awaited()
    assert case.calls == []


@pytest.mark.parametrize("revoked", [False, True])
async def test_runtime_view_reauthorizes_private_profile_before_attaching_any_page(
    case: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    revoked: bool,
) -> None:
    from app.services import browser_profile

    stored = resource(case)
    stored.managed.profile_id = uuid4()
    stored.route.managed_profile = True
    resolved = configured(case, stored.managed)
    require = AsyncMock(
        side_effect=EnvironmentNotReady("environment_changed", "Profile was forgotten")
        if revoked
        else None
    )
    monkeypatch.setattr(browser_profile, "require_profile", require)
    inspect = AsyncMock(return_value=state(stored.managed))
    monkeypatch.setattr(managed, "inspect", inspect)
    calls: list[dict[str, object]] = []

    @asynccontextmanager
    async def page(**options: object) -> AsyncIterator[SimpleNamespace]:
        calls.append(options)
        yield SimpleNamespace()

    monkeypatch.setattr(runtime, "open_page", page)
    monkeypatch.setattr(runtime, "recheck", AsyncMock(side_effect=lambda route: route))
    if revoked:
        with pytest.raises(EnvironmentNotReady, match="forgotten"):
            async with runtime.open_view(stored, resolved):
                pytest.fail("A forgotten profile may not attach or provision another browser")
        assert calls == []
        inspect.assert_not_awaited()
    else:
        async with runtime.open_view(stored, resolved) as view:
            assert isinstance(view, runtime.BrowserEnvironmentView)
        assert calls[0]["cdp_url"] == stored.cdp_url
        assert calls[0]["retained"] == stored.tabs["main"]
        attached_route = calls[0]["route"]
        assert isinstance(attached_route, BrowserRoute)
        assert attached_route.headers == {"X-Sandbox-Token": "session-private-token"}
        inspect.assert_awaited_once_with(stored.managed)
    require.assert_awaited_once_with(
        case.db, managed.runtime_settings(resolved, stored), stored.managed.profile_id
    )


async def test_runtime_view_attaches_ephemeral_managed_browser_without_private_profile(
    case: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import browser_profile

    stored = resource(case)
    assert stored.managed.profile_id is None
    resolved = configured(case, stored.managed)
    require = AsyncMock()
    monkeypatch.setattr(browser_profile, "require_profile", require)
    db_context = MagicMock(side_effect=AssertionError("Ephemeral browsing needs no profile DB"))
    monkeypatch.setattr(runtime, "get_worker_db_context", db_context)
    inspect = AsyncMock(return_value=state(stored.managed))
    monkeypatch.setattr(managed, "inspect", inspect)
    calls: list[dict[str, object]] = []
    closed = False

    @asynccontextmanager
    async def page(**options: object) -> AsyncGenerator[SimpleNamespace]:
        nonlocal closed
        calls.append(options)
        try:
            yield SimpleNamespace()
        finally:
            closed = True

    monkeypatch.setattr(runtime, "open_page", page)
    recheck = AsyncMock(side_effect=lambda route: route)
    monkeypatch.setattr(runtime, "recheck", recheck)
    async with runtime.open_view(stored, resolved) as view:
        assert isinstance(view, runtime.BrowserEnvironmentView)
        assert not closed
    assert closed
    require.assert_not_awaited()
    db_context.assert_not_called()
    inspect.assert_awaited_once_with(stored.managed)
    assert len(calls) == 1
    assert calls[0]["cdp_url"] == stored.cdp_url
    assert calls[0]["retained"] == stored.tabs["main"]
    attached_route = calls[0]["route"]
    assert isinstance(attached_route, BrowserRoute)
    assert attached_route.headers == {"X-Sandbox-Token": "session-private-token"}
    recheck.assert_awaited_once_with(attached_route)
