"""Logical browser keys remain private and revocation survives provider outages."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic_ai_backends.browser import BrowserAuthorizationError, BrowserUnavailableError

from app.core.exceptions import AuthorizationError, BadRequestError, ConfigurationError
from app.core.vault import VaultScope, seal, unseal
from app.services import browser_profile as service
from app.services.conversation_environment_managed_browser import ManagedBrowserAdmission
from app.services.conversation_environment_policy import EnvironmentNotReady
from app.services.sandbox_connection import SandboxConnectionService
from tests.test_conversation_environment_runtime import case as case

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def configured(case, monkeypatch):
    resolved = replace(
        case.browser,
        persistent_profile=True,
        managed=ManagedBrowserAdmission(
            uuid4(), "http://sandbox:8080", "private-service-key", "fingerprint"
        ),
    )
    rows = []

    async def add(db, row):
        rows.append(row)

    monkeypatch.setattr(service.profiles, "active", AsyncMock(return_value=None))
    monkeypatch.setattr(service.profiles, "add", add)
    monkeypatch.setattr(service.environments, "lock_owner", AsyncMock())
    monkeypatch.setattr(service.environments, "driver", AsyncMock(return_value=None))
    monkeypatch.setattr(service.conversation_share, "has_edit_share", AsyncMock(return_value=False))
    return SimpleNamespace(resolved=resolved, db=case.db, rows=rows)


async def created(configured):
    access = await service.open_profile(configured.db, configured.resolved)
    return access, configured.rows[-1]


async def test_explicit_start_creates_one_owner_sealed_key_and_reuses_it(configured, monkeypatch):
    first, row = await created(configured)
    monkeypatch.setattr(service.profiles, "active", AsyncMock(return_value=row))
    second = await service.open_profile(configured.db, configured.resolved)
    assert first == second
    assert first.session_id == f"browser-{row.id.hex}"
    assert first.key not in repr(first) and first.key not in repr(row)
    assert len(configured.rows) == 1
    payload = service.state(row)
    assert payload.user_id == configured.resolved.authority.ctx.user_id
    assert payload.profile_key not in row.sealed_state
    with pytest.raises(BadRequestError):
        unseal(row.sealed_state, scope=VaultScope.user(uuid4()), key_version=row.secret_key_version)


async def test_current_service_credential_rotation_keeps_profile_key(configured, monkeypatch):
    access, row = await created(configured)
    monkeypatch.setattr(service.profiles, "active", AsyncMock(return_value=row))
    changed = replace(
        configured.resolved, managed=replace(configured.resolved.managed, credential="rotated-key")
    )
    assert await service.open_profile(configured.db, changed) == access
    assert service.state(row).credential == "rotated-key"
    configured.db.flush.assert_awaited()


@pytest.mark.parametrize(
    "field",
    ["profile_id", "organization_id", "user_id", "connection_id", "logical_key", "session_id"],
)
async def test_copied_or_rebound_envelope_is_refused(configured, field):
    _, row = await created(configured)
    payload = service.state(row)
    changed = payload.model_copy(
        update={
            field: uuid4()
            if field in ("profile_id", "organization_id", "user_id", "connection_id")
            else "foreign"
        }
    )
    sealed = seal(changed.model_dump_json(), scope=VaultScope.user(row.vault_user_id))
    row.sealed_state = sealed.ciphertext
    with pytest.raises(ConfigurationError, match="sealed identity"):
        service.state(row)


def test_shared_executor_scope_still_partitions_private_person(configured):
    resolved = configured.resolved
    resolved.authority.spec.capabilities[0].config["session_scope"] = "agent"
    original = service.identity(resolved)
    another = replace(
        resolved,
        authority=replace(resolved.authority, ctx=replace(resolved.authority.ctx, user_id=uuid4())),
    )
    assert original.logical_key != service.identity(another).logical_key
    assert original.scope == "agent"


@pytest.mark.parametrize("change", ["no-admission", "no-user", "api-key", "publisher"])
def test_non_person_authority_never_obtains_a_profile(configured, change):
    resolved = configured.resolved
    if change == "no-admission":
        resolved = replace(resolved, managed=None)
    else:
        values = (
            {"user_id": None}
            if change == "no-user"
            else {"api_key_id": uuid4()}
            if change == "api-key"
            else {"subject_is_publisher_fallback": True}
        )
        resolved = replace(
            resolved,
            authority=replace(resolved.authority, ctx=replace(resolved.authority.ctx, **values)),
        )
    with pytest.raises(AuthorizationError):
        service.identity(resolved)


async def test_ephemeral_scope_does_not_create_a_key(configured):
    with pytest.raises(AuthorizationError, match="does not retain"):
        await service.open_profile(
            configured.db, replace(configured.resolved, persistent_profile=False)
        )
    assert configured.rows == []


def test_manual_run_scope_refuses_without_broadening(configured):
    configured.resolved.authority.spec.capabilities[0].config["session_scope"] = "run"
    with pytest.raises(EnvironmentNotReady):
        service.identity(configured.resolved)


async def test_passive_requirement_never_creates_or_wakes(configured, monkeypatch):
    access, row = await created(configured)
    get = AsyncMock(return_value=row)
    monkeypatch.setattr(service.profiles, "get", get)
    await service.require_profile(configured.db, configured.resolved, access.id)
    get.return_value = None
    with pytest.raises(EnvironmentNotReady, match="no longer admitted"):
        await service.require_profile(configured.db, configured.resolved, access.id)
    assert len(configured.rows) == 1


async def test_forgetting_revokes_profiles_and_live_admission_in_same_transaction(
    configured, monkeypatch
):
    invalidate = AsyncMock()
    expired = AsyncMock()
    row = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(service.profiles, "invalidate_person", invalidate)
    monkeypatch.setattr(service.environments, "browsers_for_owner", AsyncMock(return_value=[row]))
    from app.services.conversation_environments import ConversationEnvironmentService

    monkeypatch.setattr(ConversationEnvironmentService, "expire", expired)
    ctx = configured.resolved.authority.ctx
    await service.forget_person(
        configured.db, organization_id=ctx.organization_id, user_id=ctx.user_id
    )
    invalidate.assert_awaited_once()
    expired.assert_awaited_once_with(row)


@pytest.mark.parametrize(
    "failure",
    [
        None,
        BrowserUnavailableError("private"),
        BrowserAuthorizationError("private"),
        TimeoutError("private"),
    ],
)
async def test_cleanup_keeps_orphan_receipt_until_remote_erasure_confirmed(
    configured, monkeypatch, caplog, failure
):
    _, row = await created(configured)
    row.organization_id = row.user_id = row.connection_id = row.agent_id = None
    purge = AsyncMock(side_effect=failure)
    monkeypatch.setattr(
        SandboxConnectionService,
        "resolve_for_teardown",
        AsyncMock(side_effect=BadRequestError(message="Connection removed")),
    )
    monkeypatch.setattr(service, "SandboxdBrowser", lambda *args: SimpleNamespace(purge=purge))
    monkeypatch.setattr(service.profiles, "cleanup_candidates", AsyncMock(return_value=[row]))
    deleted = AsyncMock()
    monkeypatch.setattr(service.profiles, "delete", deleted)
    await service.sweep(configured.db)
    if failure is None:
        deleted.assert_awaited_once_with(configured.db, row)
    else:
        deleted.assert_not_awaited()
        assert row.updated_at is not None
        assert "private" not in caplog.text


async def test_cancellation_keeps_receipt_and_propagates(configured, monkeypatch):
    _, row = await created(configured)
    monkeypatch.setattr(
        service,
        "SandboxdBrowser",
        lambda *args: SimpleNamespace(purge=AsyncMock(side_effect=asyncio.CancelledError)),
    )
    monkeypatch.setattr(service.profiles, "cleanup_candidates", AsyncMock(return_value=[row]))
    deleted = AsyncMock()
    monkeypatch.setattr(service.profiles, "delete", deleted)
    with pytest.raises(asyncio.CancelledError):
        await service.sweep(configured.db)
    deleted.assert_not_awaited()


async def test_profile_purge_waits_for_inflight_provision_to_settle(configured, monkeypatch):
    from datetime import UTC, datetime, timedelta

    _, row = await created(configured)
    monkeypatch.setattr(service.profiles, "cleanup_candidates", AsyncMock(return_value=[row]))
    held = SimpleNamespace(lease_until=datetime.now(UTC) + timedelta(minutes=1))
    monkeypatch.setattr(service.environments, "driver", AsyncMock(return_value=held))
    deleted = AsyncMock()
    monkeypatch.setattr(service.profiles, "delete", deleted)
    monkeypatch.setattr(
        service,
        "SandboxdBrowser",
        lambda *args: pytest.fail("An active provisioning owner must retain its cleanup receipt"),
    )
    await service.sweep(configured.db)
    deleted.assert_not_awaited()
    assert row.updated_at is not None


async def test_redirected_connection_never_receives_old_personal_profile_key(
    configured, monkeypatch
):
    first, row = await created(configured)
    monkeypatch.setattr(service.profiles, "active", AsyncMock(return_value=row))
    redirected = replace(
        configured.resolved,
        managed=replace(configured.resolved.managed, service_url="http://another-host:8080"),
    )
    second = await service.open_profile(configured.db, redirected)
    assert second.id != first.id and second.key != first.key
    assert row.invalidated
    assert service.state(row).service_url == "http://sandbox:8080"
    assert service.state(configured.rows[-1]).service_url == "http://another-host:8080"


async def test_user_profile_is_per_agent_and_not_tied_to_initial_conversation(configured):
    configured.resolved.authority.spec.capabilities[0].config["session_scope"] = "user"
    _, row = await created(configured)
    assert row.conversation_id is None
    assert row.agent_id == configured.resolved.authority.agent.id
    another_agent = configured.resolved.authority.agent
    original = service.identity(configured.resolved).logical_key
    another_agent.id = uuid4()
    assert service.identity(configured.resolved).logical_key != original


async def test_invalid_sealed_payload_never_leaks_authentication_material(configured):
    _, row = await created(configured)
    payload = service.state(row).model_copy(update={"profile_key": "sensitive-invalid-profile-key"})
    sealed = seal(payload.model_dump_json(), scope=VaultScope.user(row.vault_user_id))
    row.sealed_state = sealed.ciphertext
    with pytest.raises(ConfigurationError, match="unreadable") as error:
        service.state(row)
    assert "sensitive" not in str(error.value)
    assert error.value.__suppress_context__


@pytest.mark.parametrize("mode", ["request", "audit", "run"])
async def test_impersonation_cannot_create_or_read_a_persons_profile(configured, monkeypatch, mode):
    from app.services import impersonation

    if mode == "request":
        monkeypatch.setattr(impersonation, "current_impersonation", lambda: uuid4())
    elif mode == "audit":
        monkeypatch.setattr(service, "current_impersonator", lambda: uuid4())
    else:
        monkeypatch.setattr(service, "run_impersonated", lambda: True)
    with pytest.raises(AuthorizationError):
        await service.open_profile(configured.db, configured.resolved)
    with pytest.raises(AuthorizationError):
        await service.require_profile(configured.db, configured.resolved, uuid4())
    assert configured.rows == []


@pytest.mark.parametrize("mode", ["project", "shared-edit"])
async def test_profile_boundary_rechecks_actual_shared_audience_even_with_stale_flag(
    configured, monkeypatch, mode
):
    if mode == "project":
        configured.resolved.authority.conversation.project_id = uuid4()
    else:
        monkeypatch.setattr(
            service.conversation_share, "has_edit_share", AsyncMock(return_value=True)
        )
    assert configured.resolved.persistent_profile
    with pytest.raises(AuthorizationError):
        await service.open_profile(configured.db, configured.resolved)
    with pytest.raises(AuthorizationError):
        await service.require_profile(configured.db, configured.resolved, uuid4())
    assert configured.rows == []


async def test_delegated_oauth_authority_cannot_inherit_issuers_private_browser(configured):
    ctx = replace(configured.resolved.authority.ctx, key_scopes=frozenset({"agents:run"}))
    resolved = replace(
        configured.resolved, authority=replace(configured.resolved.authority, ctx=ctx)
    )
    with pytest.raises(AuthorizationError):
        await service.open_profile(configured.db, resolved)


def test_user_scope_never_merges_distinct_agents_with_same_readable_id_prefix(configured):
    from uuid import UUID

    configured.resolved.authority.spec.capabilities[0].config["session_scope"] = "user"
    configured.resolved.authority.agent.id = UUID("12345678-0000-4000-8000-000000000001")
    first = service.identity(configured.resolved).logical_key
    configured.resolved.authority.agent.id = UUID("12345678-0000-4000-8000-000000000002")
    assert service.identity(configured.resolved).logical_key != first


@pytest.mark.parametrize(
    "change", [None, "id", "organization", "url", "kind", "deleted", "refused", "outage"]
)
async def test_rotated_cleanup_credential_is_used_only_for_original_connection(
    configured, monkeypatch, caplog, change
):
    _, row = await created(configured)
    original = service.state(row)
    row.invalidated = True
    row.user_id = row.agent_id = row.conversation_id = None
    monkeypatch.setattr(service.profiles, "cleanup_candidates", AsyncMock(return_value=[row]))
    connection = SimpleNamespace(
        kind="docker",
        token="rotated-service-token",
        row=SimpleNamespace(
            id=original.connection_id,
            organization_id=original.organization_id,
            base_url=original.service_url,
            is_active=False,
        ),
    )
    if change == "id":
        connection.row.id = uuid4()
    elif change == "organization":
        connection.row.organization_id = uuid4()
    elif change == "url":
        connection.row.base_url = "http://foreign-host:8080"
    elif change == "kind":
        connection.kind = "e2b"
    resolve = AsyncMock(
        return_value=connection,
        side_effect=BadRequestError(message="Connection removed") if change == "deleted" else None,
    )
    monkeypatch.setattr(SandboxConnectionService, "resolve_for_teardown", resolve)
    attempts = []

    async def purge(url, session, token):
        attempts.append((url, session, token))
        if token == original.credential or change == "refused":
            raise BrowserAuthorizationError("private remote detail")
        if change == "outage":
            raise BrowserUnavailableError("private remote detail")

    monkeypatch.setattr(
        service,
        "SandboxdBrowser",
        lambda url, session, token: SimpleNamespace(purge=lambda: purge(url, session, token)),
    )
    deleted = AsyncMock()
    monkeypatch.setattr(service.profiles, "delete", deleted)
    await service.sweep(configured.db)
    resolve.assert_awaited_once()
    assert resolve.await_args.args[0].organization_id == original.organization_id
    assert resolve.await_args.args[0].user_id is None
    assert resolve.await_args.args[1] == original.connection_id
    if change in (None, "refused", "outage"):
        assert attempts == [
            (original.service_url, original.session_id, original.credential),
            (original.service_url, original.session_id, connection.token),
        ]
        assert service.state(row).credential == connection.token
    else:
        assert attempts == [(original.service_url, original.session_id, original.credential)]
        assert service.state(row).credential == original.credential
    if change is None:
        deleted.assert_awaited_once_with(configured.db, row)
    else:
        deleted.assert_not_awaited()
        assert row.updated_at is not None
    assert "private remote detail" not in caplog.text
    assert connection.token not in caplog.text
