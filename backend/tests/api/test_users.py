"""Tests for user routes."""
# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

# UserService methods are async for every database, so mock them with AsyncMock.
ServiceMock = AsyncMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import (
    get_auth_context,
    get_current_user,
    get_deployment_settings_service,
    get_user_service,
)
from app.api.deps import get_db_session
from app.api.deps import get_redis
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.main import app
from app.services.authz.types import Principal, Execution, Credential


class MockUser:
    """Mock user for testing."""

    def __init__(
        self,
        id=None,
        email="test@example.com",
        full_name="Test User",
        is_active=True,
        is_app_admin=False,
    ):
        self.id = id or uuid4()
        self.email = email
        self.full_name = full_name
        self.is_active = is_active
        self.is_app_admin = is_app_admin
        self.hashed_password = "hashed"
        self.created_at = datetime.now(UTC)
        self.updated_at = datetime.now(UTC)
        self.notify_budget_alerts = True
        self.notify_approval_requests = True
        self.notify_usage_reports = True


@pytest.fixture
def mock_user() -> MockUser:
    """Create a mock regular user."""
    return MockUser()


@pytest.fixture
def mock_superuser() -> MockUser:
    """Create a mock platform admin. One flag, and it is the only one there is."""
    return MockUser(email="admin@example.com", is_app_admin=True)


@pytest.fixture
def mock_user_service(mock_user: MockUser) -> MagicMock:
    """Create a mock user service."""
    service = MagicMock()
    service.get_by_id = ServiceMock(return_value=mock_user)
    service.get_multi = ServiceMock(return_value=[mock_user])
    service.update = ServiceMock(return_value=mock_user)
    service.update_current = ServiceMock(return_value=(mock_user, None))
    service.delete = ServiceMock(return_value=mock_user)
    service.admin_update = ServiceMock(return_value=mock_user)
    service.admin_delete = ServiceMock(return_value=mock_user)
    return service


@pytest.fixture
async def auth_client(
    mock_user: MockUser,
    mock_user_service: MagicMock,
    mock_redis: MagicMock,
    mock_db_session,
) -> AsyncClient:
    """Client with authenticated regular user."""
    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[get_user_service] = lambda: mock_user_service
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db_session
    # The branding read is a database call this suite has no database for;
    # what it answers is the product name in an email subject.
    branding = MagicMock()
    branding.effective_app_name = AsyncMock(return_value="AgenticOS")
    app.dependency_overrides[get_deployment_settings_service] = lambda: branding
    # A session, which `key_needs` admits: the key half is asserted on its own below.
    app.dependency_overrides[get_auth_context] = lambda: Principal(
        user_id=mock_user.id,
        organization_id=uuid4(),
        active_member_role="member",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
async def superuser_client(
    mock_superuser: MockUser,
    mock_user_service: MagicMock,
    mock_redis: MagicMock,
    mock_db_session,
) -> AsyncClient:
    """Client with an authenticated app admin.

    Only `get_current_user` is overridden. `_require_app_admin` reads the flag
    off whatever that returns, so there is no separate superuser dependency to
    stand in for - which is the point of there being one privilege rather than
    two spellings of it.
    """
    app.dependency_overrides[get_current_user] = lambda: mock_superuser
    app.dependency_overrides[get_user_service] = lambda: mock_user_service
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db_session

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_read_current_user(auth_client: AsyncClient, mock_user: MockUser):
    """Test getting current user."""
    response = await auth_client.get(f"{settings.API_V1_STR}/users/me")
    assert response.status_code == 200
    data = response.json()
    assert data["email"] == mock_user.email


@pytest.mark.anyio
async def test_delete_own_account_targets_the_signed_in_user(
    auth_client: AsyncClient,
    mock_user: MockUser,
    mock_user_service: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proof = AsyncMock()
    monkeypatch.setattr("app.api.routes.v1.users.require_recent_sign_in", proof)

    async def erase(user_id: UUID, *, verify_sign_in: Callable[[], Awaitable[None]]) -> None:
        assert user_id == mock_user.id
        await verify_sign_in()

    mock_user_service.delete_own = AsyncMock(side_effect=erase)
    response = await auth_client.delete(f"{settings.API_V1_STR}/users/me")

    assert response.status_code == 204
    assert response.content == b""
    proof.assert_awaited_once()
    assert proof.await_args.args[0] == mock_user
    mock_user_service.admin_delete.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [True, False])
async def test_calendar_sharing_requires_the_account_holder(
    auth_client: AsyncClient, mock_user_service: MagicMock, enabled: bool
) -> None:
    with patch("app.api.routes.v1.users.current_impersonation", return_value=uuid4()):
        response = await auth_client.patch(
            f"{settings.API_V1_STR}/users/me", json={"calendar_presence": enabled}
        )
    assert response.status_code == 403
    mock_user_service.update_current.assert_not_called()

    response = await auth_client.patch(
        f"{settings.API_V1_STR}/users/me", json={"calendar_presence": enabled}
    )
    assert response.status_code == 200
    assert mock_user_service.update_current.call_args.args[1].calendar_presence is enabled


@pytest.mark.anyio
async def test_update_current_user(auth_client: AsyncClient, mock_user_service: MagicMock):
    """Test updating current user."""
    response = await auth_client.patch(
        f"{settings.API_V1_STR}/users/me",
        json={"full_name": "Updated Name"},
    )
    assert response.status_code == 200
    mock_user_service.update_current.assert_called_once()


@pytest.mark.anyio
@pytest.mark.parametrize("locale", ["en", "tr", "uk"])
async def test_the_console_language_is_kept_on_the_account(
    auth_client: AsyncClient, mock_user: MockUser, mock_user_service: MagicMock, locale: str
):
    """What an agent asked to "switch to English" changes, through the platform's
    MCP server (#2301): the one preference, and nothing else on the account."""
    response = await auth_client.put(
        f"{settings.API_V1_STR}/users/me/locale", json={"locale": locale}
    )

    assert response.status_code == 200
    assert response.json() == {"locale": locale}
    user_id, update = mock_user_service.update.await_args.args
    assert user_id == mock_user.id
    assert update.model_dump(exclude_unset=True) == {"locale": locale}


@pytest.mark.anyio
async def test_what_agents_are_told_is_saved_and_nothing_else(
    auth_client: AsyncClient, mock_user: MockUser, mock_user_service: MagicMock
):
    """AgenticOS's welcome interview saves a role through the platform's MCP server
    (#2301): the two fields named, and only those - an unnamed one stays."""
    mock_user_service.update = ServiceMock(
        return_value=MagicMock(job_title="Head of sales", about="Nordic deals")
    )

    response = await auth_client.patch(
        f"{settings.API_V1_STR}/users/me/agent-context", json={"job_title": "Head of sales"}
    )

    assert response.status_code == 200
    assert response.json() == {"job_title": "Head of sales", "about": "Nordic deals"}
    user_id, update = mock_user_service.update.await_args.args
    assert user_id == mock_user.id
    assert update.model_dump(exclude_unset=True) == {"job_title": "Head of sales"}


@pytest.mark.security
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/users/me/locale"),
        ("GET", "/users/me/preferences"),
        ("PATCH", "/users/me/preferences"),
        ("GET", "/users/me/console-experience"),
        ("PATCH", "/users/me/console-experience"),
        ("PATCH", "/users/me/agent-context"),
        ("GET", "/me/mcp-connections"),
    ],
)
def test_a_key_reaches_the_person_s_own_routes_only_when_issued_for_runs(method, path):
    """Codex on #2324: any key of a person read their connections and set their
    language. Both routes take `key_needs(agents:run)` now - what the credential
    a run is minted holds - which refuses a key issued for anything narrower."""
    from app.api.public_api import is_public_route
    from app.main import app

    def calls(dependant):
        found = {dependant.call}
        for child in dependant.dependencies:
            found |= calls(child)
        return found

    def routes(entries):
        for entry in entries:
            if hasattr(entry, "effective_route_contexts"):
                for context in entry.effective_route_contexts():
                    yield context.original_route, context.path_format
            else:
                yield entry, getattr(entry, "path_format", None)

    full = f"{settings.API_V1_STR}{path}"
    (route,) = [
        route
        for route, template in routes(app.routes)
        if template == full and method in (getattr(route, "methods", None) or ())
    ]
    gates = [
        call
        for call in calls(route.dependant)
        if getattr(call, "__qualname__", "").startswith(("key_needs.", "personal_key_needs."))
    ]

    assert is_public_route(route)
    assert [gate.__closure__[0].cell_contents for gate in gates] == [Perm.AGENTS_RUN]


@pytest.mark.anyio
@pytest.mark.security
async def test_key_needs_refuses_a_key_issued_for_less_and_admits_a_session():
    from app.api.deps import key_needs
    from app.core.exceptions import AuthorizationError
    from app.core.permissions import OrgRoleName
    from app.services.authz.types import Principal

    def caller(scopes):
        return Principal(
            user_id=uuid4(),
            organization_id=uuid4(),
            active_member_role=OrgRoleName.MEMBER,
            key_scopes=scopes,
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        )

    gate = key_needs(Perm.AGENTS_RUN)

    with pytest.raises(AuthorizationError, match="agents:run"):
        await gate(caller(frozenset({Perm.AGENTS_VIEW})))
    assert await gate(caller(frozenset({Perm.AGENTS_RUN}))) is None
    assert await gate(caller(None)) is None


@pytest.mark.anyio
@pytest.mark.security
async def test_personal_settings_hold_a_key_to_its_issue_and_admit_a_session():
    from app.api.deps import personal_key_needs
    from app.core.exceptions import AuthorizationError
    from app.core.permissions import OrgRoleName
    from app.services.authz.types import Principal
    from app.services.api_key import KeyCaller

    def request(scopes=None, *, key=True):
        state = SimpleNamespace()
        if key:
            context = Principal(
                user_id=uuid4(),
                organization_id=uuid4(),
                active_member_role=OrgRoleName.MEMBER,
                key_scopes=scopes,
                credential=Credential.SESSION,
                execution=Execution.REQUEST,
                impersonator_id=None,
                deployment_admin_granted=False,
                account_is_app_admin=False,
            )
            state.api_key_caller = KeyCaller(
                user=MagicMock(),
                organization=MagicMock(),
                context=context,
                api_key_id=uuid4(),
                prefix="sk_test",
            )
        return SimpleNamespace(state=state)

    gate = personal_key_needs(Perm.AGENTS_RUN)

    with pytest.raises(AuthorizationError, match="agents:run"):
        await gate(request(frozenset({Perm.AGENTS_VIEW})), object())
    assert await gate(request(frozenset({Perm.AGENTS_RUN})), object()) is None
    assert await gate(request(key=False), object()) is None


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/users/me/preferences"),
        ("PATCH", "/users/me/preferences"),
        ("PUT", "/users/me/locale"),
    ],
)
def test_a_person_s_display_settings_resolve_no_organization(method, path):
    """An organization requiring two-step verification refused a member's own theme
    and language on the very screen that asks them to set it up: the key gate
    resolved the active organization, and with it the organization's policy."""
    from app.api.deps import get_auth_context
    from app.main import app

    def calls(dependant):
        found = {dependant.call}
        for child in dependant.dependencies:
            found |= calls(child)
        return found

    def routes(entries):
        for entry in entries:
            if hasattr(entry, "effective_route_contexts"):
                for context in entry.effective_route_contexts():
                    yield context.original_route, context.path_format
            else:
                yield entry, getattr(entry, "path_format", None)

    full = f"{settings.API_V1_STR}{path}"
    (route,) = [
        route
        for route, template in routes(app.routes)
        if template == full and method in (getattr(route, "methods", None) or ())
    ]
    assert get_auth_context not in calls(route.dependant)


@pytest.mark.anyio
async def test_a_language_the_console_is_not_translated_into_is_refused(
    auth_client: AsyncClient, mock_user_service: MagicMock
):
    response = await auth_client.put(
        f"{settings.API_V1_STR}/users/me/locale", json={"locale": "es"}
    )

    assert response.status_code == 422
    mock_user_service.update.assert_not_awaited()


@pytest.mark.anyio
async def test_a_staged_email_change_mails_the_new_address_and_the_old_one(
    auth_client: AsyncClient, mock_user: MockUser, mock_user_service: MagicMock
):
    """The proof goes to the address being claimed; the notice goes to the one
    being moved away from, which is what makes a takeover visible to the person
    losing the account (#1772)."""
    mock_user.pending_email = "new@example.com"
    mock_user_service.update_current = ServiceMock(return_value=(mock_user, "a-token"))
    mock_user_service.email_change_cancel_token = MagicMock(return_value="a-cancel-token")
    emails = MagicMock()
    emails.send_email_change_verification = AsyncMock()
    emails.send_email_change_notice = AsyncMock()
    with (
        patch("app.api.routes.v1.users.get_email_service", return_value=emails),
        patch("app.api.routes.v1.users.require_recent_sign_in", AsyncMock()),
    ):
        response = await auth_client.patch(
            f"{settings.API_V1_STR}/users/me",
            json={"email": "new@example.com"},
        )

    assert response.status_code == 200
    verification = emails.send_email_change_verification.await_args.kwargs
    assert verification["to"] == "new@example.com"
    assert "a-token" in verification["confirm_url"]
    notice = emails.send_email_change_notice.await_args.kwargs
    assert notice["to"] == mock_user.email
    assert notice["new_email"] == "new@example.com"
    assert notice["cancel_url"].endswith("/auth/email-change/cancel?token=a-cancel-token")


@pytest.mark.anyio
async def test_a_new_address_is_not_staged_until_the_person_confirms_it_is_them(
    auth_client: AsyncClient, mock_user_service: MagicMock
):
    """The refusal comes before the service is asked, so nothing is staged or mailed."""
    from app.core.exceptions import StepUpRequiredError

    with patch(
        "app.api.routes.v1.users.require_recent_sign_in",
        AsyncMock(side_effect=StepUpRequiredError(details={"method": "password"})),
    ):
        response = await auth_client.patch(
            f"{settings.API_V1_STR}/users/me", json={"email": "new@example.com"}
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "STEP_UP_REQUIRED"
    mock_user_service.update_current.assert_not_awaited()


@pytest.mark.anyio
async def test_a_patch_with_no_email_mails_nothing(
    auth_client: AsyncClient, mock_user_service: MagicMock
):
    emails = MagicMock()
    emails.send_email_change_verification = AsyncMock()
    with patch("app.api.routes.v1.users.get_email_service", return_value=emails):
        response = await auth_client.patch(
            f"{settings.API_V1_STR}/users/me",
            json={"full_name": "Updated Name"},
        )

    assert response.status_code == 200
    emails.send_email_change_verification.assert_not_awaited()


@pytest.mark.anyio
async def test_a_provider_that_cannot_send_does_not_undo_the_staging(
    auth_client: AsyncClient, mock_user: MockUser, mock_user_service: MagicMock
):
    """Best-effort, like every other send on this surface: the address simply
    stays unconfirmed, which is the safe end of the two."""
    mock_user.pending_email = "new@example.com"
    mock_user_service.update_current = ServiceMock(return_value=(mock_user, "a-token"))
    emails = MagicMock()
    emails.send_email_change_verification = AsyncMock(side_effect=RuntimeError("smtp is down"))
    with (
        patch("app.api.routes.v1.users.get_email_service", return_value=emails),
        patch("app.api.routes.v1.users.require_recent_sign_in", AsyncMock()),
    ):
        response = await auth_client.patch(
            f"{settings.API_V1_STR}/users/me",
            json={"email": "new@example.com"},
        )

    assert response.status_code == 200
    assert response.json()["pending_email"] == "new@example.com"


@pytest.mark.anyio
async def test_update_current_user_notification_preferences_reach_the_service(
    auth_client: AsyncClient, mock_user_service: MagicMock
):
    """The settings page saves through PATCH /users/me; a preference that the
    route drops on the floor is the old lying toggle with extra steps."""
    response = await auth_client.patch(
        f"{settings.API_V1_STR}/users/me",
        json={"notify_usage_reports": False, "notify_budget_alerts": False},
    )
    assert response.status_code == 200
    user_in = mock_user_service.update_current.call_args.args[1]
    assert user_in.notify_usage_reports is False
    assert user_in.notify_budget_alerts is False
    assert user_in.notify_approval_requests is None  # untouched, not defaulted


@pytest.mark.anyio
async def test_choosing_an_avatar_colour_reaches_the_service(
    auth_client: AsyncClient, mock_user_service: MagicMock
):
    """The profile page saves the picked colour through PATCH /users/me; an
    explicit null is the reset to auto and must survive as a null, not vanish."""
    response = await auth_client.patch(
        f"{settings.API_V1_STR}/users/me",
        json={"avatar_color": 4},
    )
    assert response.status_code == 200
    assert mock_user_service.update_current.call_args.args[1].avatar_color == 4

    reset = await auth_client.patch(
        f"{settings.API_V1_STR}/users/me",
        json={"avatar_color": None},
    )
    assert reset.status_code == 200
    user_in = mock_user_service.update_current.call_args.args[1]
    assert user_in.avatar_color is None
    assert "avatar_color" in user_in.model_fields_set


@pytest.mark.anyio
async def test_an_avatar_colour_out_of_range_is_refused(auth_client: AsyncClient):
    """Slot 0 and 11 are not colours; the schema turns them into a 422 that names
    the field rather than a row the frontend cannot render."""
    for bad in (0, 11):
        response = await auth_client.patch(
            f"{settings.API_V1_STR}/users/me",
            json={"avatar_color": bad},
        )
        assert response.status_code == 422


@pytest.mark.anyio
async def test_read_current_user_reports_notification_preferences(
    auth_client: AsyncClient,
):
    """The page renders what GET /users/me says: the stored preferences must
    survive serialization, or every switch shows the schema default instead."""
    response = await auth_client.get(f"{settings.API_V1_STR}/users/me")
    assert response.status_code == 200
    data = response.json()
    assert data["notify_budget_alerts"] is True
    assert data["notify_approval_requests"] is True
    assert data["notify_usage_reports"] is True


@pytest.mark.anyio
async def test_read_user_by_id(
    superuser_client: AsyncClient,
    mock_user: MockUser,
    mock_user_service: MagicMock,
):
    """Test getting user by ID as superuser."""
    response = await superuser_client.get(f"{settings.API_V1_STR}/users/{mock_user.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["email"] == mock_user.email


@pytest.mark.anyio
async def test_read_user_by_id_not_found(
    superuser_client: AsyncClient,
    mock_user_service: MagicMock,
):
    """Test getting non-existent user."""
    mock_user_service.get_by_id = ServiceMock(side_effect=NotFoundError(message="User not found"))

    response = await superuser_client.get(f"{settings.API_V1_STR}/users/{uuid4()}")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_update_user_by_id(
    superuser_client: AsyncClient,
    mock_user: MockUser,
    mock_user_service: MagicMock,
    monkeypatch,
):
    """Test updating user by ID as superuser."""
    # This legacy route now delegates to `admin_users.update_user` (#1598),
    # which also records an audit entry and sends a `security_event`
    # notification - resolving its audience against `mock_db_session` here
    # the same way `test_an_admin_password_change_is_audited_by_field_not_by_value`
    # avoids doing against `/admin/users/{id}` directly.
    monkeypatch.setattr(
        "app.api.routes.v1.admin_users.NotificationService", MagicMock(return_value=AsyncMock())
    )
    response = await superuser_client.patch(
        f"{settings.API_V1_STR}/users/{mock_user.id}",
        json={"full_name": "Admin Updated"},
    )
    assert response.status_code == 200
    # The admin-by-id route goes through the self-action guard, not the bare update.
    mock_user_service.admin_update.assert_called_once()


@pytest.mark.anyio
async def test_delete_user_by_id(
    superuser_client: AsyncClient,
    mock_user: MockUser,
    mock_user_service: MagicMock,
    monkeypatch,
):
    """Test deleting user by ID as superuser."""
    monkeypatch.setattr(
        "app.api.routes.v1.admin_users.NotificationService", MagicMock(return_value=AsyncMock())
    )
    response = await superuser_client.delete(f"{settings.API_V1_STR}/users/{mock_user.id}")
    assert response.status_code == 204
    mock_user_service.admin_delete.assert_called_once()


@pytest.mark.anyio
async def test_the_legacy_route_audits_and_notifies_like_the_admin_one(
    superuser_client: AsyncClient,
    mock_user: MockUser,
    mock_db_session,
    monkeypatch,
):
    """`PATCH/DELETE /users/{id}` used to reach `admin_update`/`admin_delete`
    directly, with no `record_audit` or `security_event` call at all - a live,
    unaudited bypass of everything `/admin/users/{id}` records for the exact
    same action. Both routes now go through one place."""
    notify = MagicMock(return_value=AsyncMock())
    monkeypatch.setattr("app.api.routes.v1.admin_users.NotificationService", notify)

    response = await superuser_client.patch(
        f"{settings.API_V1_STR}/users/{mock_user.id}", json={"full_name": "Renamed"}
    )

    assert response.status_code == 200
    entry = mock_db_session.add.call_args.args[0]
    assert entry.action == "admin.user.update"
    notify.return_value.security_event.assert_awaited_once_with(
        entry, recipients=notify.return_value.hold_security_audience.return_value
    )


@pytest.mark.anyio
async def test_delete_user_by_id_not_found(
    superuser_client: AsyncClient,
    mock_user_service: MagicMock,
):
    """Test deleting non-existent user."""

    mock_user_service.admin_delete = ServiceMock(
        side_effect=NotFoundError(message="User not found")
    )

    response = await superuser_client.delete(f"{settings.API_V1_STR}/users/{uuid4()}")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_an_admin_password_change_is_audited_by_field_not_by_value(
    superuser_client: AsyncClient,
    mock_user: MockUser,
    mock_db_session,
    monkeypatch,
):
    """The trail records what an administrator changed, never what they typed.

    `UserUpdate` carries `password`, and the audit entry used to be the request
    body dumped whole - so resetting a password for somebody wrote their new
    plaintext into `app_admin_audit_logs.details`, a JSONB column that outlives
    the session and is readable by anything that can read the trail (#342).
    """
    # This test is about the audit entry's own fields (#1598), not the
    # `security_event` notification the route now also sends - covered
    # separately in `tests/test_notifications.py`. Left real, it would
    # resolve an app-admin audience against `mock_db_session`.
    monkeypatch.setattr(
        "app.api.routes.v1.admin_users.NotificationService", MagicMock(return_value=AsyncMock())
    )
    response = await superuser_client.patch(
        f"{settings.API_V1_STR}/admin/users/{mock_user.id}",
        json={"password": "correct-horse-battery", "full_name": "Renamed"},
    )

    assert response.status_code == 200
    entry = mock_db_session.add.call_args.args[0]
    assert entry.action == "admin.user.update"
    assert entry.details == {"fields": ["full_name", "password"]}


@pytest.mark.anyio
async def test_only_app_admin_can_issue_user_password_reset(
    auth_client: AsyncClient, mock_user: MockUser, mock_user_service: MagicMock
) -> None:
    response = await auth_client.post(
        f"{settings.API_V1_STR}/admin/users/{mock_user.id}/password-reset",
        json={"delivery": "link"},
    )

    assert response.status_code == 403
    mock_user_service.admin_password_reset.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("delivery", ["email", "link"])
async def test_app_admin_password_reset_response_is_not_cacheable(
    superuser_client: AsyncClient,
    mock_user: MockUser,
    mock_user_service: MagicMock,
    delivery: str,
) -> None:
    url = "https://console.example.test/reset-password?token=test" if delivery == "link" else None
    mock_user_service.admin_password_reset = AsyncMock(return_value=url)
    response = await superuser_client.post(
        f"{settings.API_V1_STR}/admin/users/{mock_user.id}/password-reset",
        json={"delivery": delivery},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"reset_url": url}
    assert mock_user_service.admin_password_reset.await_args.kwargs["delivery"] == delivery


@pytest.mark.anyio
async def test_read_my_preferences_exposes_only_console_choices(auth_client, mock_user):
    mock_user.theme = "system"
    mock_user.look = "glass"
    mock_user.locale = "pl"
    response = await auth_client.get(f"{settings.API_V1_STR}/users/me/preferences")
    assert response.status_code == 200
    assert response.json() == {"theme": "system", "look": "glass", "locale": "pl"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "changes", [{"theme": "dark"}, {"look": "glass", "locale": "de"}, {"theme": None}]
)
async def test_update_preferences_preserves_omissions_and_identity(
    auth_client, mock_user, mock_user_service, changes
):
    mock_user_service.update.return_value = {"theme": "dark", "look": "glass", "locale": "de"}
    response = await auth_client.patch(f"{settings.API_V1_STR}/users/me/preferences", json=changes)
    assert response.status_code == 200
    user_id, update = mock_user_service.update.await_args.args
    assert user_id == mock_user.id
    assert update.model_dump(exclude_unset=True) == changes


@pytest.mark.security
@pytest.mark.anyio
@pytest.mark.parametrize(
    "changes",
    [
        {"theme": "neon"},
        {"look": "unknown"},
        {"locale": "es"},
        {"user_id": "other"},
        {"is_app_admin": True},
        {"about": "inject"},
    ],
)
async def test_preferences_refuse_unsupported_choices_and_unrelated_account_writes(
    auth_client, mock_user_service, changes
):
    response = await auth_client.patch(f"{settings.API_V1_STR}/users/me/preferences", json=changes)
    assert response.status_code == 422
    mock_user_service.update.assert_not_awaited()
