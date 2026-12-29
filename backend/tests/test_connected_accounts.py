"""Connected accounts (#2191): a Google grant a virtual terminal's mount signs in as.

They ride on the MCP connection table's OAuth machinery - the consent staging, the
shared callback, the sealed payload - so what is tested here is what is new: who
owns the account, what it is named once Google says, a re-consent folding into the
grant it replaces, and what a run is handed.
"""

import hashlib
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest

from app.agents.mcp_oauth import McpOAuthPayload
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, Perm, Scope
from app.core.secret_kinds import GoogleOAuthAppSecret
from app.core.vault import seal
from app.db.models.mcp_connection import McpConnection
from app.services import mcp_connection as service_module
from app.services.authz import Decision, PrincipalService
from app.services.authz.types import Credential, Execution, Principal, Reason
from app.services.mcp_connection import McpConnectionService, connection_scope
from app.services.portals import google_oauth, microsoft_oauth

pytestmark = [pytest.mark.anyio, pytest.mark.security]
NONCE = "n" * 43
INITIATOR = uuid4()
SOURCE_ORG = uuid4()
SOURCE_SECRET = uuid4()
SOURCE_GENERATION = uuid4()


@pytest.fixture(autouse=True)
def live_source(monkeypatch):
    monkeypatch.setattr(service_module.settings, "OAUTH_BRIDGE_URL", "")
    from app.repositories import member_repo, organization_secret_repo
    from app.services.authz import principals as principal_mod

    monkeypatch.setattr(
        PrincipalService,
        "for_continuation",
        AsyncMock(
            return_value=Principal(
                user_id=INITIATOR,
                organization_id=SOURCE_ORG,
                active_member_role="owner",
                credential=Credential.SESSION,
                execution=Execution.REQUEST,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
                account_is_app_admin=False,
            )
        ),
    )
    monkeypatch.setattr(
        principal_mod.member_repo,
        "get_active",
        AsyncMock(return_value=MagicMock(role="owner")),
    )
    monkeypatch.setattr(
        principal_mod.user_repo,
        "get_by_id",
        AsyncMock(return_value=MagicMock(is_active=True, is_app_admin=False)),
    )
    monkeypatch.setattr(
        organization_secret_repo,
        "authorization_generation",
        AsyncMock(return_value=SOURCE_GENERATION),
    )
    monkeypatch.setattr(service_module, "record_audit", AsyncMock())
    monkeypatch.setattr(
        "app.services.agent_trigger.AgentTriggerService.release_polled_connection", AsyncMock()
    )
    monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=MagicMock(role="owner")))
    monkeypatch.setattr(
        "app.services.authz.principals.user_repo.get_by_id",
        AsyncMock(return_value=MagicMock(is_active=True, is_app_admin=False)),
    )


@pytest.fixture
def ctx() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )


@pytest.fixture
def repo(monkeypatch) -> MagicMock:
    mock = MagicMock()
    mock.create = AsyncMock()
    mock.create_org_scoped = AsyncMock()
    mock.update = AsyncMock(side_effect=lambda db, *, db_connection, update_data: db_connection)
    mock.delete = AsyncMock()
    mock.list_accounts = AsyncMock(return_value=[])
    mock.get_account = AsyncMock(return_value=None)
    mock.get_pending_account = AsyncMock(return_value=None)
    mock.lock_account_owner = AsyncMock()
    monkeypatch.setattr(service_module, "mcp_connection_repo", mock)
    return mock


@pytest.fixture
def client(monkeypatch) -> GoogleOAuthAppSecret:
    creds = GoogleOAuthAppSecret(client_id="org-client", client_secret="org-secret")
    monkeypatch.setattr(
        service_module.OrganizationSecretService,
        "oauth_app_identity",
        AsyncMock(return_value=(creds, SOURCE_SECRET, SOURCE_GENERATION)),
    )
    return creds


def _account(**overrides) -> McpConnection:
    fields = {
        "id": uuid4(),
        "user_id": uuid4(),
        "organization_id": None,
        "account_source_organization_id": SOURCE_ORG,
        "scope": "user",
        "catalog_key": "google",
        "purpose": "account",
        "name": "google-account-x",
        "label": None,
        "url": "https://www.googleapis.com",
        "secret_key_version": 1,
        "auth_type": "oauth",
        "oauth_payload": None,
        "granted_scopes": None,
        "last_status": None,
        "last_error": None,
        "created_at": datetime.now(UTC),
    }
    fields.update(overrides)
    return McpConnection(**fields)


def _payload(**overrides) -> McpOAuthPayload:
    data = {
        "server_url": "https://www.googleapis.com",
        "started_at": datetime.now(UTC).timestamp(),
        "authorization_endpoint": google_oauth.AUTHORIZE_ENDPOINT,
        "token_endpoint": google_oauth.TOKEN_ENDPOINT,
        "client_id": "org-client",
        "client_secret": "org-secret",
        "resource": "https://www.googleapis.com",
        "redirect_uri": "https://app/api/me/mcp-connections/oauth/callback",
        "provider": "google",
        "browser_nonce_digest": hashlib.sha256(NONCE.encode()).hexdigest(),
        "account_initiator_id": INITIATOR,
        "account_source_organization_id": SOURCE_ORG,
        "account_source_secret_id": SOURCE_SECRET,
        "account_source_generation": SOURCE_GENERATION,
        "access_token": "AT",
        "refresh_token": "RT",
    }
    data.update(overrides)
    return McpOAuthPayload(**data)


def _sealed(account: McpConnection, payload: McpOAuthPayload) -> str:
    return seal(
        payload.model_dump_json(),
        scope=connection_scope(account),
        key_version=account.secret_key_version,
    ).ciphertext


@pytest.mark.parametrize("for_organization", [False, True])
async def test_connecting_asks_google_for_every_service_with_the_orgs_client(
    ctx, repo, client, for_organization
):
    url = await McpConnectionService(AsyncMock()).account_start(
        ctx, for_organization=for_organization, browser_nonce=NONCE
    )
    assert url.startswith(google_oauth.AUTHORIZE_ENDPOINT)
    assert "client_id=org-client" in url and "org-secret" not in url
    assert "drive" in url and "gmail.modify" in url and ("access_type=offline" in url)
    create = repo.create_org_scoped if for_organization else repo.create
    written = create.await_args.kwargs
    assert written["purpose"] == "account" and written["catalog_key"] == "google"
    assert written["name"].startswith("google-account-")
    assert written["account_source_organization_id"] == ctx.organization_id
    if for_organization:
        assert written["organization_id"] == ctx.organization_id
    else:
        assert written["user_id"] == ctx.subject_id


async def test_an_impersonating_administrator_cannot_connect_as_the_member(
    ctx, repo, client, monkeypatch
):
    monkeypatch.setattr(
        service_module,
        "refuse_binding_while_impersonating",
        MagicMock(side_effect=AuthorizationError(message="not while impersonating")),
    )
    with pytest.raises(AuthorizationError):
        await McpConnectionService(AsyncMock()).account_start(
            ctx, for_organization=False, browser_nonce=NONCE
        )
    repo.create.assert_not_called()


@pytest.mark.parametrize("lost_grant", [False, True])
@pytest.mark.parametrize("for_organization", [False, True])
async def test_abandoned_account_consent_can_restart_after_its_master_key_is_removed(
    ctx: Principal,
    repo: MagicMock,
    client: GoogleOAuthAppSecret,
    monkeypatch: pytest.MonkeyPatch,
    for_organization: bool,
    lost_grant: bool,
) -> None:
    from app.core.config import settings
    from app.core.vault import unseal

    pending = _account(
        scope="org" if for_organization else "user",
        user_id=None if for_organization else ctx.subject_id,
        organization_id=ctx.organization_id if for_organization else None,
        secret_key_version=1,
        account_source_organization_id=ctx.organization_id,
        oauth_pending_payload="old-unreadable-consent",
        oauth_payload="grant-sealed-with-removed-key" if lost_grant else None,
    )
    repo.get_pending_account.return_value = pending
    repo.get_by_id_for_update = AsyncMock(return_value=pending)
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: "replacement-test-master-key"})
    url = await McpConnectionService(AsyncMock()).account_start(
        ctx,
        for_organization=for_organization,
        browser_nonce=NONCE,
        connection_id=pending.id if lost_grant else None,
    )
    assert url.startswith(google_oauth.AUTHORIZE_ENDPOINT)
    written = repo.update.await_args.kwargs["update_data"]
    assert written["secret_key_version"] == 2
    payload = McpOAuthPayload.model_validate_json(
        unseal(
            written["oauth_pending_payload"],
            scope=connection_scope(pending),
            key_version=written["secret_key_version"],
        )
    )
    assert payload.client_id == client.client_id
    assert payload.account_initiator_id == ctx.subject_id
    assert payload.browser_nonce_digest == hashlib.sha256(NONCE.encode()).hexdigest()
    assert payload.access_token is None and payload.refresh_token is None
    if lost_grant:
        assert written["oauth_payload"] is None
    else:
        assert "oauth_payload" not in written
    repo.create.assert_not_awaited()
    repo.create_org_scoped.assert_not_awaited()


async def test_a_new_account_is_named_by_its_address(repo, monkeypatch):
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value="ana@acme.com"))
    account = _account()
    named = await McpConnectionService(AsyncMock())._name_account(account, "AT")
    update = repo.update.await_args.kwargs["update_data"]
    assert update == {
        "account_source_organization_id": SOURCE_ORG,
        "account_email": "ana@acme.com",
        "label": "ana@acme.com",
        "name": f"google-account-{account.id.hex}",
    }
    assert named is account


async def test_an_address_google_will_not_say_still_gets_a_name(repo, monkeypatch):
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value=None))
    await McpConnectionService(AsyncMock())._name_account(_account(), "AT")
    assert repo.update.await_args.kwargs["update_data"]["label"] == "Google account"


async def test_a_re_consent_folds_into_the_grant_the_address_already_has(repo, monkeypatch):
    """The same address connected twice is one account with the newer grant, not two
    folders of the same mailbox."""
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value="ana@acme.com"))
    owner = uuid4()
    earlier = _account(user_id=owner, label="ana@acme.com", name="google:ana@acme.com")
    fresh = _account(user_id=owner, granted_scopes=[google_oauth.DRIVE])
    fresh.oauth_payload = _sealed(fresh, _payload(refresh_token="NEW"))
    repo.list_accounts = AsyncMock(return_value=[earlier, fresh])
    kept = await McpConnectionService(AsyncMock())._name_account(fresh, "AT")
    assert kept is earlier
    update = repo.update.await_args.kwargs["update_data"]
    assert update["granted_scopes"] == [google_oauth.DRIVE] and update["last_status"] == "ok"
    assert update["oauth_payload"] != earlier.oauth_payload
    repo.delete.assert_awaited_once()
    assert repo.delete.await_args.kwargs["db_connection"] is fresh
    assert repo.list_accounts.await_args.kwargs["user_id"] == owner


async def test_an_unreadable_new_grant_leaves_the_earlier_one_as_it_was(repo, monkeypatch):
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value="ops@acme.com"))
    org = uuid4()
    earlier = _account(
        user_id=None, scope="org", organization_id=org, label="ops@acme.com", oauth_payload="kept"
    )
    fresh = _account(user_id=None, scope="org", organization_id=org, oauth_payload="garbage")
    repo.list_accounts = AsyncMock(return_value=[earlier, fresh])

    owner = Principal(
        user_id=INITIATOR,
        organization_id=org,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with pytest.raises(service_module.OAuthError, match="cannot be read"):
        await McpConnectionService(AsyncMock())._name_account(fresh, "AT", authority=owner)

    repo.update.assert_not_awaited()
    assert repo.list_accounts.await_args.kwargs["organization_id"] == org


@pytest.mark.parametrize("write", [False, True])
async def test_the_shared_callback_names_an_account_rather_than_probing_it(
    repo, monkeypatch, write
):
    pending = _account(oauth_state="state")
    pending.oauth_pending_payload = _sealed(
        pending, _payload(access_token=None, refresh_token=None, integration_write_enabled=write)
    )
    repo.get_by_oauth_state = AsyncMock(return_value=pending)
    monkeypatch.setattr(
        google_oauth,
        "exchange_code",
        AsyncMock(
            return_value=google_oauth.GoogleToken(
                access_token="AT",
                refresh_token="RT",
                expires_in=3600,
                granted_scopes=[google_oauth.DRIVE],
            )
        ),
    )
    name = AsyncMock(return_value=pending)
    monkeypatch.setattr(McpConnectionService, "_name_account", name)
    probe = AsyncMock()
    monkeypatch.setattr(McpConnectionService, "_probe", probe)
    await McpConnectionService(AsyncMock()).oauth_callback(
        state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
    )
    name.assert_awaited_once()
    assert name.await_args.args[1] == "AT"
    probe.assert_not_called()
    stored = next(
        call.kwargs["update_data"]
        for call in repo.update.await_args_list
        if "oauth_payload" in call.kwargs["update_data"]
    )
    pending.oauth_payload = stored["oauth_payload"]
    pending.granted_scopes = [google_oauth.DRIVE]
    assert McpConnectionService.integration_writes_enabled(pending) is write
    from app.services.integrations import PRODUCTS, IntegrationService

    product = PRODUCTS["google_drive"]
    operation = next(op for op in product.operations if op.side_effecting)
    if write:
        IntegrationService.check_operation_scopes(pending, product, operation)
    else:
        with pytest.raises(AuthorizationError, match="Writes were not enabled"):
            IntegrationService.check_operation_scopes(pending, product, operation)


@pytest.mark.parametrize("for_organization", [False, True])
async def test_the_owner_lists_their_accounts_and_nobody_elses(ctx, repo, for_organization):
    await McpConnectionService(AsyncMock()).list_accounts(ctx, for_organization=for_organization)
    asked = repo.list_accounts.await_args.kwargs
    if for_organization:
        assert asked["organization_id"] == ctx.organization_id and asked["user_id"] is None
    else:
        assert asked["user_id"] == ctx.subject_id and asked["organization_id"] is None


@pytest.fixture
def own_manager() -> Principal:
    return Principal(
        user_id=INITIATOR,
        organization_id=SOURCE_ORG,
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid4(),
        role_perms=((Perm.MCP_MANAGE, Scope.OWN), (Perm.CONNECTIONS_VIEW, Scope.ALL)),
    )


@pytest.mark.security
async def test_disconnect_checks_the_listed_accounts_scope_before_releasing_pollers(
    own_manager: Principal,
    repo: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db.models.resource_grant import GrantLevel
    from app.repositories import resource_grant_repo

    service = McpConnectionService(AsyncMock())
    mine = _account(
        scope="org",
        organization_id=SOURCE_ORG,
        user_id=None,
        created_by_user_id=INITIATOR,
        visibility="org",
    )
    other = _account(
        scope="org",
        organization_id=SOURCE_ORG,
        user_id=None,
        created_by_user_id=uuid4(),
        visibility="org",
    )
    repo.get_account.return_value = other
    monkeypatch.setattr(resource_grant_repo, "list_shared_ids", AsyncMock(return_value=[]))
    level = AsyncMock(return_value=None)
    monkeypatch.setattr(resource_grant_repo, "get_level", level)
    release = AsyncMock()
    monkeypatch.setattr(
        "app.services.agent_trigger.AgentTriggerService.release_polled_connection", release
    )

    assert await service.manageable_connection_ids(own_manager, [mine, other]) == {mine.id}
    with pytest.raises(NotFoundError):
        await service.delete_account(own_manager, other.id, for_organization=True)
    release.assert_not_awaited()
    repo.delete.assert_not_awaited()

    level.return_value = GrantLevel.USE
    await service.delete_account(own_manager, other.id, for_organization=True)
    release.assert_awaited_once_with(organization_id=SOURCE_ORG, connection_id=other.id)
    repo.delete.assert_awaited_once_with(service.db, db_connection=other)


@pytest.mark.security
async def test_start_keeps_another_managers_pending_consent(
    own_manager: Principal,
    repo: MagicMock,
    client: GoogleOAuthAppSecret,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.repositories import resource_grant_repo

    repo.get_pending_account.return_value = _account(
        scope="org", user_id=None, organization_id=SOURCE_ORG, created_by_user_id=uuid4()
    )
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    await McpConnectionService(AsyncMock()).account_start(
        own_manager, for_organization=True, browser_nonce=NONCE
    )
    repo.update.assert_not_awaited()
    assert repo.create_org_scoped.await_args.kwargs["created_by_user_id"] == INITIATOR


@pytest.mark.security
@pytest.mark.parametrize("access", ["missing", "other", "own"])
async def test_repeat_org_consent_checks_the_account_it_would_replace(
    own_manager: Principal, repo: MagicMock, monkeypatch: pytest.MonkeyPatch, access: str
) -> None:
    from app.repositories import resource_grant_repo

    earlier = _account(
        scope="org",
        user_id=None,
        organization_id=SOURCE_ORG,
        account_email="ana@acme.com",
        created_by_user_id=INITIATOR if access == "own" else uuid4(),
    )
    fresh = _account(
        scope="org", user_id=None, organization_id=SOURCE_ORG, created_by_user_id=INITIATOR
    )
    fresh.oauth_payload = _sealed(fresh, _payload())
    repo.list_accounts.return_value = [earlier, fresh]
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value="ana@acme.com"))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    service = McpConnectionService(AsyncMock())
    if access == "own":
        assert await service._name_account(fresh, "AT", authority=own_manager) is earlier
    else:
        with pytest.raises(service_module.OAuthError, match="cannot reconnect"):
            await service._name_account(
                fresh, "AT", authority=None if access == "missing" else own_manager
            )
        repo.update.assert_not_awaited()
    repo.delete.assert_awaited_once_with(service.db, db_connection=fresh)


async def test_an_account_is_disconnected_only_by_its_owner(ctx, repo):
    service = McpConnectionService(AsyncMock())
    mine = _account(user_id=ctx.subject_id)
    orgs = _account(user_id=None, scope="org", organization_id=ctx.organization_id)
    repo.get_account = AsyncMock(return_value=mine)
    await service.delete_account(ctx, mine.id, for_organization=False)
    repo.get_account = AsyncMock(return_value=orgs)
    await service.delete_account(ctx, orgs.id, for_organization=True)
    assert repo.delete.await_count == 2
    for account, for_organization in [
        (_account(), False),
        (mine, True),
        (_account(user_id=None, scope="org", organization_id=uuid4()), True),
        (None, False),
    ]:
        repo.get_account = AsyncMock(return_value=account)
        with pytest.raises(NotFoundError):
            await service.delete_account(ctx, uuid4(), for_organization=for_organization)


async def test_a_run_is_handed_the_refresh_token_and_its_client():
    account = _account(label="ana@acme.com", granted_scopes=[google_oauth.DRIVE])
    account.oauth_payload = _sealed(account, _payload())
    grant = await McpConnectionService(AsyncMock()).account_grant(
        account, organization_id=SOURCE_ORG
    )
    assert grant is not None and grant.email == "ana@acme.com"
    assert grant.client_id == "org-client" and grant.refresh_token.get_secret_value() == "RT"
    assert grant.scopes == frozenset({google_oauth.DRIVE})
    assert "RT" not in repr(grant)


async def test_a_grant_without_a_refresh_token_cannot_be_mounted():
    account = _account()
    account.oauth_payload = _sealed(account, _payload(refresh_token=None))
    assert (
        await McpConnectionService(AsyncMock()).account_grant(account, organization_id=SOURCE_ORG)
        is None
    )
    account.oauth_payload = None
    assert (
        await McpConnectionService(AsyncMock()).account_grant(account, organization_id=SOURCE_ORG)
        is None
    )


def _google(handler) -> None:
    transport = httpx.MockTransport(handler)
    original = httpx.AsyncClient

    def client(*args, **kwargs):
        return original(*args, transport=transport, **kwargs)

    return client


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            httpx.Response(200, json={"email": "ana@acme.com", "email_verified": True}),
            "ana@acme.com",
        ),
        (httpx.Response(200, json={"name": "Ana"}), None),
        (httpx.Response(200, json={"email": "ana@acme.com", "email_verified": False}), None),
        (httpx.Response(200, json={"email": "ana@acme.com"}), None),
        (httpx.Response(200, json={"email": "not-an-email", "email_verified": True}), None),
        (httpx.Response(200, json=["x"]), None),
        (httpx.Response(200, text="not json"), None),
        (httpx.Response(401, json={"error": "invalid"}), None),
    ],
)


async def test_the_address_is_read_from_googles_userinfo(monkeypatch, response, expected):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    monkeypatch.setattr(google_oauth.httpx, "AsyncClient", _google(handler))
    assert await google_oauth.account_email("AT") == expected
    assert seen[0].headers["authorization"] == "Bearer AT"


async def test_an_unreachable_google_has_no_address(monkeypatch):

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(google_oauth.httpx, "AsyncClient", _google(handler))
    assert await google_oauth.account_email("AT") is None


@pytest.mark.parametrize("provider", ["google", "microsoft"])
@pytest.mark.parametrize("subject", ["provider-user", None])
async def test_account_subject_uses_the_authenticated_provider_profile(
    monkeypatch: pytest.MonkeyPatch, provider: str, subject: str | None
) -> None:
    adapter = google_oauth if provider == "google" else microsoft_oauth

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer AT"
        if provider == "google":
            assert str(request.url) == google_oauth.USERINFO_ENDPOINT
            return httpx.Response(200, json={"sub": subject})
        assert request.url.path == "/v1.0/me"
        assert request.url.params["$select"] == "id"
        return httpx.Response(200, json={"id": subject})

    monkeypatch.setattr(adapter.httpx, "AsyncClient", _google(handler))
    assert await adapter.account_subject("AT") == subject


def test_the_read_says_whose_account_it_is_and_never_a_token():
    from app.schemas.connected_account import ConnectedAccountRead

    account = _account(
        label="ana@acme.com", granted_scopes=[google_oauth.GMAIL, google_oauth.DRIVE]
    )
    account.oauth_payload = "sealed"
    read = ConnectedAccountRead.from_model(account)
    assert read.email == "ana@acme.com" and read.owner == "personal"
    assert read.scopes == sorted([google_oauth.GMAIL, google_oauth.DRIVE])
    assert "sealed" not in read.model_dump_json()
    unnamed = ConnectedAccountRead.from_model(
        _account(scope="org", user_id=None, organization_id=uuid4())
    )
    assert unnamed.email == "google-account-x" and unnamed.owner == "organization"


async def test_unidentified_accounts_do_not_overwrite_an_existing_unknown_grant(repo, monkeypatch):
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value=None))
    old = _account(label="Google account", oauth_payload="old-grant")
    fresh = _account(user_id=old.user_id)
    repo.list_accounts.return_value = [old, fresh]
    await McpConnectionService(AsyncMock())._name_account(fresh, "AT")
    repo.delete.assert_not_awaited()
    assert repo.update.await_args.kwargs["db_connection"] is fresh


async def test_a_long_email_has_a_short_label_and_a_complete_identity(repo, monkeypatch):
    email = "a" * 64 + "@a-long-workspace-domain.example.com"
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value=email))
    await McpConnectionService(AsyncMock())._name_account(_account(), "AT")
    update = repo.update.await_args.kwargs["update_data"]
    assert update["account_email"] == email
    assert len(update["label"]) == 64 and len(update["name"]) <= 64


@pytest.mark.parametrize(
    "nonce,actor", [(None, INITIATOR), ("wrong", INITIATOR), (NONCE, None), (NONCE, uuid4())]
)


async def test_account_consent_requires_the_starting_browser_and_identity(
    repo, nonce, actor, monkeypatch
):
    pending = _account(oauth_state="state")
    pending.oauth_pending_payload = _sealed(pending, _payload(access_token=None))
    repo.get_by_oauth_state = AsyncMock(return_value=pending)
    exchange = AsyncMock()
    monkeypatch.setattr(google_oauth, "exchange_code", exchange)
    with pytest.raises(service_module.OAuthError, match="browser and account"):
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="state", code="code", browser_nonce=nonce, acting_user_id=actor
        )
    exchange.assert_not_awaited()


async def test_an_abandoned_consent_is_reused(ctx, repo, client):
    pending = _account(user_id=ctx.subject_id, auth_type="oauth")
    repo.get_pending_account.return_value = pending
    await McpConnectionService(AsyncMock()).account_start(
        ctx, for_organization=False, browser_nonce=NONCE
    )
    repo.create.assert_not_awaited()
    assert repo.update.await_args.kwargs["db_connection"] is pending


async def test_a_connected_account_is_not_editable_through_the_mcp_server_routes(repo):
    account = _account()
    repo.get_by_id_for_update = AsyncMock(return_value=account)
    with pytest.raises(NotFoundError):
        await McpConnectionService(AsyncMock())._get_owned(
            user_id=account.user_id, connection_id=account.id, for_update=True
        )


async def test_a_revoked_grant_is_not_handed_to_a_mount():
    from app.db.models.mcp_connection import AUTHORIZATION_EXPIRED

    account = _account(last_status="error", last_error=AUTHORIZATION_EXPIRED)
    account.oauth_payload = _sealed(account, _payload())
    assert (
        await McpConnectionService(AsyncMock()).account_grant(account, organization_id=SOURCE_ORG)
        is None
    )


async def test_reconnecting_an_unreadable_old_key_rekeys_the_preserved_account(repo, monkeypatch):
    from app.core.config import settings
    from app.core.vault import unseal

    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: "replacement-test-master-key"})
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value="ana@acme.com"))
    owner = uuid4()
    earlier = _account(
        user_id=owner,
        account_email="ana@acme.com",
        secret_key_version=1,
        oauth_payload="unreadable-old-envelope",
    )
    fresh = _account(user_id=owner, secret_key_version=2)
    fresh.oauth_payload = _sealed(fresh, _payload(refresh_token="replacement-refresh-token"))
    repo.list_accounts = AsyncMock(return_value=[earlier, fresh])
    kept = await McpConnectionService(AsyncMock())._name_account(fresh, "AT")
    assert kept is earlier
    update = repo.update.await_args.kwargs["update_data"]
    assert update["secret_key_version"] == 2
    assert update["oauth_pending_payload"] is None and update["auth_token"] is None
    recovered = McpOAuthPayload.model_validate_json(
        unseal(update["oauth_payload"], scope=connection_scope(earlier), key_version=2)
    )
    assert recovered.refresh_token is not None
    assert recovered.refresh_token.get_secret_value() == "replacement-refresh-token"


@pytest.mark.parametrize("role", [None, "viewer", "owner"])
async def test_org_consent_rechecks_current_authority_before_exchanging_a_code(
    repo, monkeypatch, role
):
    org = uuid4()
    pending = _account(scope="org", user_id=None, organization_id=org, oauth_state="state")
    pending.oauth_pending_payload = _sealed(
        pending, _payload(access_token=None, refresh_token=None, account_source_organization_id=org)
    )
    repo.get_by_oauth_state = AsyncMock(return_value=pending)
    context = (
        None
        if role is None
        else Principal(
            user_id=INITIATOR,
            organization_id=org,
            active_member_role=role,
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        )
    )
    authority = AsyncMock(return_value=context)
    monkeypatch.setattr(PrincipalService, "for_continuation", authority)
    exchange = AsyncMock(
        return_value=(_payload(account_source_organization_id=org), [google_oauth.DRIVE])
    )
    monkeypatch.setattr(service_module, "_complete_google_flow", exchange)
    monkeypatch.setattr(McpConnectionService, "_name_account", AsyncMock(return_value=pending))
    if role == "owner":
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
        exchange.assert_awaited_once()
    else:
        with pytest.raises(service_module.OAuthError, match="organization access changed"):
            await McpConnectionService(AsyncMock()).oauth_callback(
                state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
            )
        exchange.assert_not_awaited()
        repo.update.assert_not_awaited()
    assert authority.await_count == 1
    assert authority.await_args.kwargs == {"organization_id": org, "user_id": INITIATOR}


@pytest.mark.parametrize("readable", [True, False])
@pytest.mark.parametrize("provider", ["google", "microsoft"])
async def test_reconsent_without_a_new_refresh_token_preserves_only_a_readable_old_one(
    repo: MagicMock, monkeypatch: pytest.MonkeyPatch, readable: bool, provider: str
) -> None:
    from app.core.vault import unseal

    adapter = google_oauth if provider == "google" else microsoft_oauth
    monkeypatch.setattr(adapter, "account_email", AsyncMock(return_value="ana@acme.com"))
    subject = AsyncMock(return_value="same-provider-user")
    monkeypatch.setattr(adapter, "account_subject", subject)
    owner = uuid4()
    earlier = _account(user_id=owner, catalog_key=provider, account_email="ana@acme.com")
    earlier.oauth_payload = (
        _sealed(earlier, _payload(provider=provider, access_token="OLD-AT", refresh_token="OLD"))
        if readable
        else "unreadable"
    )
    fresh = _account(user_id=owner, catalog_key=provider)
    fresh.oauth_payload = _sealed(
        fresh, _payload(provider=provider, access_token="NEW-AT", refresh_token=None)
    )
    repo.list_accounts.return_value = [earlier, fresh]
    assert await McpConnectionService(AsyncMock())._name_account(fresh, "NEW-AT") is earlier
    update = repo.update.await_args.kwargs["update_data"]
    recovered = McpOAuthPayload.model_validate_json(
        unseal(
            update["oauth_payload"],
            scope=connection_scope(earlier),
            key_version=update["secret_key_version"],
        )
    )
    if readable:
        assert recovered.refresh_token is not None
        assert recovered.refresh_token.get_secret_value() == "OLD"
        assert [call.args[0] for call in subject.await_args_list] == ["OLD-AT", "NEW-AT"]
    else:
        assert recovered.refresh_token is None
        subject.assert_not_awaited()


@pytest.mark.parametrize("old_managed", [False, True])
async def test_duplicate_account_cannot_replace_the_existing_credential_source(
    repo: MagicMock, monkeypatch: pytest.MonkeyPatch, old_managed: bool
) -> None:
    email = "ana@example.com"
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value=email))
    owner = uuid4()
    bridge_url = "https://bridge.example.test"
    earlier = _account(user_id=owner, account_email=email)
    earlier.oauth_payload = _sealed(
        earlier, _payload(bridge_url=bridge_url if old_managed else None)
    )
    fresh = _account(user_id=owner)
    fresh.oauth_payload = _sealed(
        fresh, _payload(bridge_url=None if old_managed else bridge_url, refresh_token="new-refresh")
    )
    repo.list_accounts.return_value = [earlier, fresh]
    with pytest.raises(service_module.OAuthError, match="original credential source"):
        await McpConnectionService(AsyncMock())._name_account(fresh, "AT")
    repo.update.assert_not_awaited()
    assert repo.delete.await_args.kwargs["db_connection"] is fresh


@pytest.mark.parametrize(
    "mismatch",
    ["subject", "unknown", "client", "endpoint", "managed", "slack", "old-token", "new-token"],
)


async def test_duplicate_account_keeps_its_grant_without_proof_of_token_continuity(
    repo: MagicMock, monkeypatch: pytest.MonkeyPatch, mismatch: str
) -> None:
    email = "ana@example.com"
    provider = "slack" if mismatch == "slack" else "google"
    monkeypatch.setattr(
        McpConnectionService, "_native_account_email", AsyncMock(return_value=email)
    )
    subject = AsyncMock(
        side_effect=[None, "same"] if mismatch == "unknown" else ["previous", "replacement"]
    )
    monkeypatch.setattr(google_oauth, "account_subject", subject)
    owner = uuid4()
    bridge_url = "https://bridge.example.test" if mismatch == "managed" else None
    earlier = _account(user_id=owner, catalog_key=provider, account_email=email)
    earlier.oauth_payload = _sealed(
        earlier,
        _payload(
            provider=provider,
            access_token=None if mismatch == "old-token" else "previous-access",
            bridge_url=bridge_url,
        ),
    )
    fresh = _account(user_id=owner, catalog_key=provider)
    fresh.oauth_payload = _sealed(
        fresh,
        _payload(
            provider=provider,
            access_token=None if mismatch == "new-token" else "replacement-access",
            refresh_token=None,
            client_id="different-client" if mismatch == "client" else "org-client",
            token_endpoint="https://accounts.example.test/token"
            if mismatch == "endpoint"
            else google_oauth.TOKEN_ENDPOINT,
            bridge_url=bridge_url,
        ),
    )
    repo.list_accounts.return_value = [earlier, fresh]
    with pytest.raises(service_module.OAuthError, match="did not grant offline access"):
        await McpConnectionService(AsyncMock())._name_account(fresh, "replacement-access")
    repo.update.assert_not_awaited()
    assert repo.delete.await_args.kwargs["db_connection"] is fresh
    assert subject.await_count == {"subject": 2, "unknown": 1}.get(mismatch, 0)


@pytest.mark.parametrize("removed", [True, False])
async def test_callback_rechecks_that_consent_is_pending_after_obtaining_the_owner_lock(
    repo, removed
):
    pending = _account(oauth_state="state")
    pending.oauth_pending_payload = _sealed(pending, _payload(access_token=None))
    completed = _account(oauth_state="state", oauth_pending_payload=None)
    repo.get_by_oauth_state = AsyncMock(side_effect=[pending, None if removed else completed])
    with pytest.raises(NotFoundError, match="already completed"):
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
    repo.lock_account_owner.assert_awaited_once()
    repo.update.assert_not_awaited()


async def test_legacy_pending_personal_consent_cannot_survive_membership_recreation(
    repo, monkeypatch
):
    pending = _account(account_source_organization_id=None, oauth_state="state")
    pending.oauth_pending_payload = _sealed(
        pending, _payload(access_token=None, refresh_token=None)
    )
    repo.get_by_oauth_state = AsyncMock(return_value=pending)
    exchange = AsyncMock()
    monkeypatch.setattr(service_module, "_complete_google_flow", exchange)
    with pytest.raises(service_module.OAuthError, match="start consent again"):
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="state", code="old-code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
    exchange.assert_not_awaited()


async def test_account_start_rechecks_membership_under_the_account_owner_lock(
    ctx, repo, client, monkeypatch
):
    from app.repositories import member_repo

    async def membership(*args, **kwargs):
        repo.lock_account_owner.assert_awaited_once()
        return

    monkeypatch.setattr(member_repo, "get_active", membership)
    with pytest.raises(AuthorizationError, match="current organization membership"):
        await McpConnectionService(AsyncMock()).account_start(
            ctx, for_organization=False, browser_nonce=NONCE
        )
    repo.create.assert_not_awaited()
    repo.get_pending_account.assert_not_awaited()


@pytest.fixture
def native_repo(repo, ctx, monkeypatch):
    monkeypatch.setattr("app.services.integrations.service.mcp_connection_repo", repo)

    async def create(db, **fields):
        organization_id = fields.get("organization_id")
        return _account(
            scope="org" if organization_id else "user",
            organization_id=organization_id,
            user_id=None if organization_id else ctx.user_id,
            catalog_key=fields["catalog_key"],
            name=fields["name"],
            label=fields.get("label"),
            url=fields["url"],
            auth_type=fields.get("auth_type", "bearer"),
            auth_token=fields.get("auth_token") or fields.get("sealed_token"),
            secret_key_version=fields["secret_key_version"],
            account_source_organization_id=ctx.organization_id,
            is_enabled=True,
        )

    async def update(db, *, db_connection, update_data):
        for key, value in update_data.items():
            setattr(db_connection, key, value)
        return db_connection

    repo.create.side_effect = repo.create_org_scoped.side_effect = create
    repo.update.side_effect = update
    return repo


@pytest.mark.parametrize("provider", ["google", "microsoft", "slack"])
@pytest.mark.parametrize("write", [False, True])
async def test_native_consent_matches_the_setup_scopes_and_provider_client(
    ctx, native_repo, client, monkeypatch, provider, write
):
    from urllib.parse import parse_qs, urlsplit

    from app.core.secret_kinds import MicrosoftOAuthAppSecret, SlackOAuthAppSecret
    from app.services.integrations import setup_for

    credentials = (
        client
        if provider == "google"
        else MicrosoftOAuthAppSecret(
            client_id="00000000-0000-0000-0000-000000000001",
            client_secret="client-secret",
            tenant_id="common",
        )
        if provider == "microsoft"
        else SlackOAuthAppSecret(client_id="client", client_secret="client-secret")
    )
    monkeypatch.setattr(
        service_module.OrganizationSecretService,
        "oauth_app_identity",
        AsyncMock(return_value=(credentials, SOURCE_SECRET, SOURCE_GENERATION)),
    )
    product = {"google": "gmail", "microsoft": "outlook_mail", "slack": "slack"}[provider]
    info = setup_for(provider, write=write)
    selected = next(item for item in info.products if item.id == product)
    result = await McpConnectionService(MagicMock()).account_start(
        ctx,
        for_organization=False,
        browser_nonce=NONCE,
        provider=provider,
        products=[product],
        write=write,
    )
    query = parse_qs(urlsplit(result).query)
    actual = (
        set(query["user_scope"][0].split(","))
        if provider == "slack"
        else set(query["scope"][0].split())
    )
    assert actual == set(
        info.identity_scopes + selected.read_scopes + (selected.write_scopes if write else [])
    )
    assert query["redirect_uri"] == [info.redirect_uri]
    fields = native_repo.create.await_args.kwargs
    pending = _account(
        user_id=ctx.subject_id,
        catalog_key=provider,
        secret_key_version=fields["secret_key_version"],
    )
    pending.oauth_payload = fields["oauth_pending_payload"]
    assert McpConnectionService.integration_writes_enabled(pending) is write
    if provider == "google":
        assert query["access_type"] == ["offline"] and query["prompt"] == ["consent"]


@pytest.mark.parametrize("for_organization", [False, True])
async def test_slack_token_connect_validates_then_seals_a_named_workspace_account(
    ctx, native_repo, monkeypatch, for_organization
):
    from pydantic import SecretStr

    monkeypatch.setattr(
        service_module.slack_oauth,
        "identify",
        AsyncMock(return_value=("Workspace / member", ["chat:write"])),
    )
    service = McpConnectionService(MagicMock())
    row = await service.connect_slack_token(
        ctx,
        token=SecretStr("xoxp-private-token"),
        label="Client workspace",
        for_organization=for_organization,
    )
    assert row.catalog_key == "slack" and row.label == "Client workspace"
    assert row.granted_scopes == ["chat:write"]
    assert row.auth_token != "xoxp-private-token"
    assert (
        await service.integration_access_token(row, organization_id=ctx.organization_id)
    ).get_secret_value() == "xoxp-private-token"
    assert await service.integration_access_token(row, organization_id=uuid4()) is None
    row.is_enabled = False
    assert await service.integration_access_token(row, organization_id=ctx.organization_id) is None


async def test_slack_token_connect_requires_a_real_token_and_current_membership(
    ctx, native_repo, monkeypatch
):
    from pydantic import SecretStr

    from app.core.exceptions import BadRequestError
    from app.repositories import member_repo

    service = McpConnectionService(MagicMock())
    with pytest.raises(BadRequestError):
        await service.connect_slack_token(
            ctx, token=SecretStr("wrong-token"), label="", for_organization=False
        )
    monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=None))
    with pytest.raises(AuthorizationError):
        await service.connect_slack_token(
            ctx, token=SecretStr("xoxb-private-token"), label="", for_organization=True
        )
    native_repo.create_org_scoped.assert_not_awaited()


@pytest.mark.parametrize(
    "provider,products,subject",
    [
        ("google", ["gmail"], "person@example.com"),
        ("microsoft", ["outlook_mail"], "person@example.com"),
        ("microsoft", ["teams"], "00000000-0000-0000-0000-000000000001"),
    ],
)


@pytest.mark.parametrize("reconnect", [False, True])
@pytest.mark.parametrize("for_organization", [False, True])
async def test_application_accounts_revalidate_the_source_credential_before_minting_tokens(
    ctx, native_repo, monkeypatch, provider, products, subject, for_organization, reconnect
):
    from pydantic import SecretStr

    source = MagicMock(
        id=SOURCE_SECRET, name="Automation", authorization_generation=SOURCE_GENERATION
    )
    monkeypatch.setattr(
        service_module.OrganizationSecretService, "get_usable", AsyncMock(return_value=source)
    )
    token = AsyncMock(return_value=SecretStr("provider-access-token"))
    monkeypatch.setattr(service_module.OrganizationSecretService, "integration_token", token)
    from app.services.integrations import ApplicationGrant

    monkeypatch.setattr(
        service_module.OrganizationSecretService,
        "integration_grant",
        AsyncMock(
            return_value=ApplicationGrant(
                access_token=SecretStr("provider-access-token"),
                granted_scopes=frozenset(
                    {
                        "Mail.Read",
                        "Mail.ReadWrite",
                        "Mail.Send",
                        "Chat.ReadBasic.All",
                        "Chat.Read.All",
                        "ChannelMessage.Read.All",
                    }
                ),
            )
        ),
    )
    target = _account(
        user_id=None if for_organization else ctx.user_id,
        organization_id=ctx.organization_id if for_organization else None,
        scope="org" if for_organization else "user",
        catalog_key=provider,
        account_source_organization_id=ctx.organization_id,
        auth_type="application",
        name="stable-account-name",
        poll_cursor={"old": "position"},
    )
    native_repo.get_by_id_for_update = AsyncMock(return_value=target)
    service = McpConnectionService(MagicMock())
    row = await service.connect_application_account(
        ctx,
        provider=provider,
        secret_id=SOURCE_SECRET,
        subject=subject,
        products=products,
        write=True,
        label="Automation",
        for_organization=for_organization,
        connection_id=target.id if reconnect else None,
    )
    if reconnect:
        assert (
            row.id == target.id and row.name == "stable-account-name" and (row.poll_cursor is None)
        )
        native_repo.create.assert_not_awaited()
        native_repo.create_org_scoped.assert_not_awaited()
    assert row.auth_type == "application" and row.account_email == subject
    assert "provider-access-token" not in row.oauth_payload
    assert await service.integration_access_token(
        row, organization_id=ctx.organization_id
    ) == SecretStr("provider-access-token")
    assert (
        token.await_args.kwargs["provider"] == provider
        and token.await_args.kwargs["subject"] == subject
    )
    assert await service.integration_access_token(row, organization_id=uuid4()) is None
    assert not await service.account_needs_reconnect(row, organization_id=ctx.organization_id)
    from app.repositories import organization_secret_repo

    monkeypatch.setattr(
        organization_secret_repo, "authorization_generation", AsyncMock(return_value=uuid4())
    )
    assert await service.account_needs_reconnect(row, organization_id=ctx.organization_id)


@pytest.mark.parametrize(
    "provider,products,subject",
    [
        ("google", [], None),
        ("google", ["gmail"], None),
        ("google", ["unknown"], None),
        ("google", ["teams"], None),
        ("microsoft", ["excel"], None),
        ("microsoft", ["outlook_calendar"], None),
        ("microsoft", ["teams"], "email@example.com"),
    ],
)


async def test_unsupported_application_operations_are_refused_before_a_credential_exchange(
    ctx, native_repo, monkeypatch, provider, products, subject
):
    from app.core.exceptions import BadRequestError

    monkeypatch.setattr(
        service_module.OrganizationSecretService, "get_usable", AsyncMock(return_value=MagicMock())
    )
    token = AsyncMock()
    monkeypatch.setattr(service_module.OrganizationSecretService, "integration_token", token)
    with pytest.raises(BadRequestError):
        await McpConnectionService(MagicMock()).connect_application_account(
            ctx,
            provider=provider,
            secret_id=SOURCE_SECRET,
            subject=subject,
            products=products,
            write=False,
            label="",
        )
    token.assert_not_awaited()
    native_repo.create_org_scoped.assert_not_awaited()


@pytest.mark.parametrize("for_organization", [False, True])
async def test_imap_connection_keeps_the_password_only_in_its_vault_envelope(
    ctx, native_repo, monkeypatch, for_organization
):
    from contextlib import asynccontextmanager

    from app.core.mail_credential import ImapCredential
    from app.services.integrations import imap

    @asynccontextmanager
    async def mailbox(credential):
        yield object()

    monkeypatch.setattr(imap, "mailbox", mailbox)
    credential = ImapCredential(
        host="imap.example.com", username="person@example.com", password="private-password"
    )
    service = McpConnectionService(MagicMock())
    row = await service.connect_imap_account(
        ctx, credential=credential, label="Mail", for_organization=for_organization
    )
    assert row.auth_type == "imap" and row.granted_scopes == ["mail:read"]
    assert "private-password" not in row.oauth_payload
    assert (
        service.integration_mail_credential(row, organization_id=ctx.organization_id) == credential
    )
    with pytest.raises(AuthorizationError):
        service.integration_mail_credential(row, organization_id=uuid4())
    row.oauth_payload = None
    with pytest.raises(AuthorizationError):
        service.integration_mail_credential(row, organization_id=ctx.organization_id)


async def test_imap_connection_does_not_attempt_login_for_a_removed_member(
    ctx, native_repo, monkeypatch
):
    from app.core.mail_credential import ImapCredential
    from app.repositories import member_repo

    monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=None))
    with pytest.raises(AuthorizationError):
        await McpConnectionService(MagicMock()).connect_imap_account(
            ctx,
            credential=ImapCredential(
                host="imap.example.com", username="member", password="password"
            ),
            label="",
            for_organization=False,
        )
    native_repo.create.assert_not_awaited()


@pytest.mark.parametrize("provider", ["google", "microsoft", "slack"])
async def test_service_setup_is_the_same_typed_catalog_the_ui_uses(provider):
    setup = McpConnectionService(AsyncMock()).integration_setup(provider, write=True)
    assert setup.provider == provider and setup.redirect_uri.endswith(
        "/api/me/mcp-connections/oauth/callback"
    )


async def test_service_setup_refuses_an_unknown_provider():
    from app.core.exceptions import BadRequestError

    with pytest.raises(BadRequestError):
        McpConnectionService(AsyncMock()).integration_setup("unknown")


@pytest.mark.parametrize("provider", ["microsoft", "slack"])
async def test_oauth_accounts_are_named_by_the_provider_subject_after_consent(
    ctx, native_repo, monkeypatch, provider
):
    expected = "member@example.com" if provider == "microsoft" else "Client workspace / member"
    monkeypatch.setattr(
        service_module.microsoft_oauth, "account_email", AsyncMock(return_value=expected)
    )
    monkeypatch.setattr(
        service_module.slack_oauth, "identify", AsyncMock(return_value=(expected, []))
    )
    row = _account(catalog_key=provider, account_source_organization_id=ctx.organization_id)
    named = await McpConnectionService(AsyncMock())._name_account(row, "access-token")
    assert named.account_email == expected


@pytest.mark.parametrize(
    "change",
    [
        None,
        "foreign",
        "wrong_source",
        "disabled",
        "wrong_provider",
        "wrong_purpose",
        "unknown_portal",
    ],
)


async def test_native_trigger_connection_cannot_cross_owners_or_providers(ctx, native_repo, change):
    from app.core.exceptions import BadRequestError

    row = _account(
        user_id=ctx.user_id,
        scope="user",
        purpose="account",
        is_enabled=True,
        account_source_organization_id=ctx.organization_id,
    )
    portal = "google"
    if change == "foreign":
        row.user_id = uuid4()
    if change == "wrong_source":
        row.account_source_organization_id = uuid4()
    if change == "disabled":
        row.is_enabled = False
    if change == "wrong_provider":
        row.catalog_key = "slack"
    if change == "wrong_purpose":
        row.purpose = "mcp"
    if change == "unknown_portal":
        portal = "unknown"
    native_repo.get_by_id = AsyncMock(return_value=None if change is None else row)
    with pytest.raises((NotFoundError, BadRequestError)):
        await McpConnectionService(AsyncMock()).get_polled_connection(
            ctx, row.id, portal_key=portal
        )


@pytest.mark.parametrize("scope", ["user", "org", "portal"])
async def test_native_and_legacy_trigger_accounts_resolve_their_own_authority(
    ctx, native_repo, scope, monkeypatch
):
    row = _account(
        granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        user_id=ctx.user_id,
        scope="user",
        purpose="account",
        is_enabled=True,
        account_source_organization_id=ctx.organization_id,
    )
    monkeypatch.setattr(
        "app.services.integrations.authority.AuthorizationService.authorize",
        AsyncMock(return_value=Decision(Reason.ALLOWED)),
    )
    monkeypatch.setattr(
        McpConnectionService, "account_needs_reconnect", AsyncMock(return_value=False)
    )
    service = McpConnectionService(AsyncMock())
    if scope == "portal":
        row.purpose, row.portal_key = ("portal", "google")
        service.get_org_portal_connection = AsyncMock(return_value=row)
    elif scope == "org":
        row.scope, row.organization_id = ("org", ctx.organization_id)
        native_repo.get_account = AsyncMock(return_value=row)
    native_repo.get_by_id = AsyncMock(return_value=row)
    assert await service.get_polled_connection(ctx, row.id, portal_key="google") is row
    if scope == "portal":
        from app.core.exceptions import BadRequestError

        with pytest.raises(BadRequestError):
            await service.get_polled_connection(ctx, row.id, portal_key="microsoft")


@pytest.mark.parametrize("provider,expiry", [("slack", None), ("slack", 3600), ("microsoft", 3600)])
async def test_native_oauth_callback_keeps_browser_binding_and_actual_granted_scopes(
    repo, monkeypatch, provider, expiry
):
    from app.services.integrations.slack_oauth import SlackToken

    pending = _account(oauth_state="state", catalog_key=provider)
    pending.oauth_pending_payload = _sealed(
        pending,
        _payload(
            provider=provider, access_token=None, refresh_token=None, code_verifier="verifier"
        ),
    )
    repo.get_by_oauth_state = AsyncMock(return_value=pending)
    if provider == "slack":
        exchange = AsyncMock(
            return_value=SlackToken(
                access_token="AT",
                refresh_token="RT",
                expires_in=expiry,
                scope="channels:history,chat:write",
            )
        )
        monkeypatch.setattr(service_module.slack_oauth, "exchange_code", exchange)
    else:
        exchange = AsyncMock(
            return_value=service_module.microsoft_oauth.MicrosoftToken(
                access_token="AT", refresh_token="RT", expires_in=3600, granted_scopes=["Mail.Read"]
            )
        )
        monkeypatch.setattr(service_module.microsoft_oauth, "exchange_code", exchange)
    monkeypatch.setattr(McpConnectionService, "_name_account", AsyncMock(return_value=pending))
    await McpConnectionService(AsyncMock()).oauth_callback(
        state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
    )
    assert exchange.await_count == 1
    scopes = next(
        call.kwargs["update_data"]["granted_scopes"]
        for call in repo.update.await_args_list
        if "granted_scopes" in call.kwargs["update_data"]
    )
    assert scopes == (["channels:history", "chat:write"] if provider == "slack" else ["Mail.Read"])


async def test_two_oauth_accounts_keep_their_personal_labels_and_are_selected_by_name(
    ctx, native_repo, monkeypatch
):
    from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService

    monkeypatch.setattr(
        google_oauth,
        "account_email",
        AsyncMock(side_effect=["work@example.com", "personal@example.com"]),
    )
    service = McpConnectionService(AsyncMock())
    first = _account(
        user_id=ctx.user_id,
        account_source_organization_id=ctx.organization_id,
        label="Work",
        is_enabled=True,
    )
    second = _account(
        user_id=ctx.user_id,
        account_source_organization_id=ctx.organization_id,
        label="Private",
        is_enabled=True,
    )
    await service._name_account(first, "token-one")
    await service._name_account(second, "token-two")
    native_repo.list_accounts.return_value = [first, second]
    operations = IntegrationService(AsyncMock())
    assert (
        await operations.account(
            PRODUCTS["gmail"],
            AccountSelection(account_name="Work"),
            organization_id=ctx.organization_id,
            person_id=ctx.user_id,
        )
        is first
    )
    assert (
        await operations.account(
            PRODUCTS["gmail"],
            AccountSelection(account_name="Private"),
            organization_id=ctx.organization_id,
            person_id=ctx.user_id,
        )
        is second
    )


async def test_label_entered_before_consent_is_staged_on_a_reused_pending_row(
    ctx, native_repo, client
):
    pending = _account(
        user_id=ctx.user_id,
        label="Old attempt",
        account_source_organization_id=ctx.organization_id,
        is_enabled=True,
    )
    native_repo.get_pending_account.return_value = pending
    await McpConnectionService(AsyncMock()).account_start(
        ctx, for_organization=False, browser_nonce=NONCE, products=["gmail"], label="Work"
    )
    assert pending.label == "Work"


async def test_revoking_a_personal_application_credentials_grant_stops_future_token_minting(
    ctx, native_repo, monkeypatch
):
    from pydantic import SecretStr

    source = MagicMock(
        id=SOURCE_SECRET, name="Automation", authorization_generation=SOURCE_GENERATION
    )
    usable = AsyncMock(return_value=source)
    monkeypatch.setattr(service_module.OrganizationSecretService, "get_usable", usable)
    exchange = AsyncMock(return_value=SecretStr("provider-access-token"))
    monkeypatch.setattr(service_module.OrganizationSecretService, "integration_token", exchange)
    service = McpConnectionService(AsyncMock())
    row = await service.connect_application_account(
        ctx,
        provider="google",
        secret_id=SOURCE_SECRET,
        subject="person@example.com",
        products=["gmail"],
        write=False,
        label="Work",
        for_organization=False,
    )
    assert usable.await_args.kwargs["perm"] == Perm.SECRETS_EDIT
    usable.side_effect = NotFoundError(message="Secret not found")
    exchange.reset_mock()
    assert await service.integration_access_token(row, organization_id=ctx.organization_id) is None
    exchange.assert_not_awaited()


@pytest.mark.parametrize("for_organization", [False, True])
async def test_odoo_accounts_seal_the_key_and_revalidate_the_database(
    ctx, repo, monkeypatch, for_organization
):
    from app.core.odoo_credential import OdooCredential
    from app.services.integrations import odoo

    identify = AsyncMock()
    monkeypatch.setattr(odoo, "identify", identify)

    async def create(*args, **kwargs):
        values = dict(kwargs)
        values.pop("sealed_token", None)
        values.pop("auth_token", None)
        return McpConnection(
            id=uuid4(), scope="org" if for_organization else "user", is_enabled=True, **values
        )

    repo.create.side_effect = create
    repo.create_org_scoped.side_effect = create

    async def update(db, *, db_connection, update_data):
        for key, value in update_data.items():
            setattr(db_connection, key, value)
        return db_connection

    repo.update.side_effect = update
    secret = OdooCredential(
        origin="https://erp.example.com", database="company", api_key="private-key"
    )
    service = McpConnectionService(MagicMock())
    account = await service.connect_odoo_account(
        ctx, credential=secret, label="ERP", write=True, for_organization=for_organization
    )
    identify.assert_awaited_once_with(secret)
    assert account.granted_scopes == ["odoo:read", "odoo:write"]
    assert "private-key" not in account.oauth_payload
    assert (
        service.integration_odoo_credential(account, organization_id=ctx.organization_id) == secret
    )
    assert service_module.record_audit.await_count == int(for_organization)
    with pytest.raises(AuthorizationError):
        service.integration_odoo_credential(account, organization_id=uuid4())
    account.oauth_payload = None
    with pytest.raises(AuthorizationError):
        service.integration_odoo_credential(account, organization_id=ctx.organization_id)


async def test_odoo_connection_requires_live_membership(ctx, monkeypatch):
    from app.core.odoo_credential import OdooCredential
    from app.repositories import member_repo

    monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=None))
    with pytest.raises(AuthorizationError):
        await McpConnectionService(MagicMock()).connect_odoo_account(
            ctx,
            credential=OdooCredential(
                origin="https://erp.example.com", database="company", api_key="key"
            ),
            label="ERP",
            write=False,
            for_organization=False,
        )


@pytest.mark.parametrize(
    "provider,products",
    [("imap", None), ("google", []), ("google", ["word"]), ("google", ["gmail", "unknown"])],
)


async def test_account_oauth_refuses_unknown_or_mixed_product_selections(ctx, provider, products):
    from app.core.exceptions import BadRequestError

    with pytest.raises(BadRequestError):
        await McpConnectionService(AsyncMock()).account_start(
            ctx, for_organization=False, browser_nonce=NONCE, provider=provider, products=products
        )


@pytest.mark.parametrize(
    "headers",
    [None, {}, {"Authorization": "Basic not-a-bearer"}, {"Authorization": "Bearer user-token"}],
)


async def test_delegated_native_token_resolution_preserves_the_authorization_contract(
    ctx, monkeypatch, headers
):
    row = _account(account_source_organization_id=ctx.organization_id)
    row.oauth_payload = _sealed(row, _payload(account_source_organization_id=ctx.organization_id))
    service = McpConnectionService(AsyncMock())
    monkeypatch.setattr(service, "_account_source_current", AsyncMock(return_value=True))
    monkeypatch.setattr(service_module, "resolve_auth_headers", AsyncMock(return_value=headers))
    token = await service.integration_access_token(row, organization_id=ctx.organization_id)
    assert (token.get_secret_value() if token else None) == (
        "user-token" if headers and headers.get("Authorization", "").startswith("Bearer ") else None
    )


async def test_disconnecting_an_old_account_without_a_source_organization_still_deletes_it(
    ctx, repo
):
    row = _account(user_id=ctx.user_id, account_source_organization_id=None)
    row.oauth_payload = None
    repo.get_account = AsyncMock(return_value=row)
    await McpConnectionService(AsyncMock()).delete_account(ctx, row.id, for_organization=False)
    repo.delete.assert_awaited_once()


@pytest.mark.parametrize(
    "provider,products,subject",
    [
        ("google", ["gmail"], "victim@example.com"),
        ("microsoft", ["outlook_mail"], "victim@example.com"),
        ("microsoft", ["teams"], "00000000-0000-0000-0000-000000000001"),
    ],
)


@pytest.mark.parametrize("for_organization", [False, True])
async def test_viewing_an_application_credential_cannot_authorize_an_arbitrary_subject(
    ctx, native_repo, monkeypatch, provider, products, subject, for_organization
):
    from app.core.secret_kinds import SecretKind
    from app.db.models.organization_secret import OrganizationSecret
    from app.services import organization_secret as secrets_module

    member = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role="member",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    credential = OrganizationSecret(
        id=SOURCE_SECRET,
        organization_id=ctx.organization_id,
        created_by_user_id=uuid4(),
        name="Shared automation",
        visibility="org",
        kind=(
            SecretKind.GCP_SERVICE_ACCOUNT if provider == "google" else SecretKind.ENTRA_APP
        ).value,
    )
    monkeypatch.setattr(
        secrets_module.organization_secret_repo, "get", AsyncMock(return_value=credential)
    )
    permission = AsyncMock(return_value=False)
    monkeypatch.setattr(secrets_module, "_authorized", permission)
    exchange = AsyncMock()
    monkeypatch.setattr(secrets_module.OrganizationSecretService, "integration_token", exchange)
    with pytest.raises(NotFoundError):
        await McpConnectionService(AsyncMock()).connect_application_account(
            member,
            provider=provider,
            secret_id=SOURCE_SECRET,
            subject=subject,
            products=products,
            write=True,
            label="Victim",
            for_organization=for_organization,
        )
    assert permission.await_args.args[3] == Perm.SECRETS_EDIT
    exchange.assert_not_awaited()
    native_repo.create.assert_not_awaited()
    native_repo.create_org_scoped.assert_not_awaited()


async def test_slack_user_refresh_keeps_the_rotated_user_token_and_optional_refresh_token(
    ctx, repo, monkeypatch
):
    from app.services.integrations.slack_oauth import SlackToken

    row = _account(catalog_key="slack")
    row.oauth_payload = _sealed(row, _payload(provider="slack", expires_at=1))
    refresh = AsyncMock(
        return_value=SlackToken(
            access_token="new-user-token",
            refresh_token="new-user-refresh",
            expires_in=3600,
            scope="channels:history",
        )
    )
    monkeypatch.setattr(service_module.slack_oauth, "refresh_user_token", refresh)
    monkeypatch.setattr(
        McpConnectionService, "_account_source_current", AsyncMock(return_value=True)
    )
    assert await service_module._rotate_token(AsyncMock(), row) == "new-user-token"
    saved = service_module._decode_payload(
        row, repo.update.await_args.kwargs["update_data"]["oauth_payload"]
    )
    assert saved.refresh_token.get_secret_value() == "new-user-refresh"
    refresh.assert_awaited_once()


@pytest.mark.parametrize(
    "authorized,auth_type", [(False, "oauth"), (True, "bearer"), (True, "oauth")]
)


async def test_account_reconnect_state_checks_authorization_and_unreadable_payload(
    ctx, authorized, auth_type
):
    row = _account(auth_type=auth_type, oauth_payload="unreadable" if authorized else None)
    assert await McpConnectionService(AsyncMock()).account_needs_reconnect(
        row, organization_id=ctx.organization_id
    ) is (auth_type != "bearer")


async def test_binding_a_rotated_application_account_is_refused_before_any_provider_call(
    ctx, native_repo, monkeypatch
):
    from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService

    row = _account(
        user_id=ctx.user_id, account_source_organization_id=ctx.organization_id, is_enabled=True
    )
    monkeypatch.setattr(IntegrationService, "account", AsyncMock(return_value=row))
    monkeypatch.setattr(
        McpConnectionService, "account_needs_reconnect", AsyncMock(return_value=True)
    )
    with pytest.raises(AuthorizationError, match="Reconnect"):
        await IntegrationService(AsyncMock()).binding_account(
            PRODUCTS["gmail"], AccountSelection(), ctx
        )


@pytest.mark.parametrize("stale", [False, True])
async def test_a_native_trigger_account_requires_current_credentials_and_product_scopes(
    ctx, native_repo, monkeypatch, stale
):
    row = _account(
        user_id=ctx.user_id,
        account_source_organization_id=ctx.organization_id,
        is_enabled=True,
        granted_scopes=[],
    )
    native_repo.get_by_id = AsyncMock(return_value=row)
    monkeypatch.setattr(
        McpConnectionService, "account_needs_reconnect", AsyncMock(return_value=stale)
    )
    with pytest.raises(
        service_module.BadRequestError, match="Reconnect" if stale else "read permissions"
    ):
        await McpConnectionService(AsyncMock()).get_polled_connection(
            ctx, row.id, portal_key="google"
        )


@pytest.mark.parametrize("owner", ["organization", "personal", "foreign", "missing"])
async def test_org_account_reference_rejects_other_owners(
    ctx: Principal, native_repo: MagicMock, owner: str
) -> None:
    account = McpConnection(
        id=uuid4(),
        scope="user" if owner == "personal" else "org",
        organization_id=uuid4() if owner == "foreign" else ctx.organization_id,
        purpose="account",
        name="work",
    )
    native_repo.get_account = AsyncMock(return_value=None if owner == "missing" else account)
    service = McpConnectionService(MagicMock())
    if owner == "organization":
        assert await service.get_org_account(ctx, account.id) is account
    else:
        with pytest.raises(NotFoundError, match="Connected account not found"):
            await service.get_org_account(ctx, account.id)


@pytest.mark.parametrize("write", [False, True])
@pytest.mark.parametrize("role", ["Files.ReadWrite.All", "Sites.Selected"])
async def test_entra_actual_roles_do_not_override_the_local_read_only_choice(
    ctx, native_repo, monkeypatch, write, role
):
    from pydantic import SecretStr

    from app.services.integrations import ApplicationGrant
    from app.services.integrations.catalog import PRODUCTS
    from app.services.integrations.service import IntegrationService

    source = MagicMock(
        id=SOURCE_SECRET, name="Automation", authorization_generation=SOURCE_GENERATION
    )
    monkeypatch.setattr(
        service_module.OrganizationSecretService, "get_usable", AsyncMock(return_value=source)
    )
    monkeypatch.setattr(
        service_module.OrganizationSecretService,
        "integration_grant",
        AsyncMock(
            return_value=ApplicationGrant(
                access_token=SecretStr("private-token"),
                granted_scopes=frozenset({role, "Mail.Send"}),
                application_id="00000000-0000-0000-0000-000000000001",
            )
        ),
    )
    row = await McpConnectionService(MagicMock()).connect_application_account(
        ctx,
        provider="microsoft",
        secret_id=SOURCE_SECRET,
        subject=None,
        products=["microsoft_files"],
        write=write,
        label="Files",
        for_organization=False,
    )
    assert row.granted_scopes == [role]
    assert (
        McpConnectionService.integration_application_id(row)
        == "00000000-0000-0000-0000-000000000001"
    )
    product = PRODUCTS["microsoft_files"]
    read = next(op for op in product.operations if not op.side_effecting)
    change = next(op for op in product.operations if op.side_effecting)
    IntegrationService.check_operation_scopes(row, product, read)
    search = next(op for op in product.operations if op.id == "search_files")
    if role == "Sites.Selected":
        with pytest.raises(AuthorizationError, match="permissions this operation requires"):
            IntegrationService.check_operation_scopes(row, product, search)
    else:
        IntegrationService.check_operation_scopes(row, product, search)
    if write:
        IntegrationService.check_operation_scopes(row, product, change)
    else:
        with pytest.raises(AuthorizationError, match="Writes were not enabled"):
            IntegrationService.check_operation_scopes(row, product, change)


@pytest.mark.parametrize("roles", [{"Mail.Read"}, {"Files.ReadWrite.All"}])
async def test_entra_account_records_only_roles_actually_granted_for_the_selected_products(
    ctx, native_repo, monkeypatch, roles
):
    from pydantic import SecretStr

    from app.services.integrations import ApplicationGrant

    source = MagicMock(
        id=SOURCE_SECRET, name="Automation", authorization_generation=SOURCE_GENERATION
    )
    monkeypatch.setattr(
        service_module.OrganizationSecretService, "get_usable", AsyncMock(return_value=source)
    )
    monkeypatch.setattr(
        service_module.OrganizationSecretService,
        "integration_grant",
        AsyncMock(
            return_value=ApplicationGrant(
                access_token=SecretStr("private-token"), granted_scopes=frozenset(roles)
            )
        ),
    )
    kwargs = {
        "provider": "microsoft",
        "secret_id": SOURCE_SECRET,
        "subject": "mailbox@example.com",
        "products": ["outlook_mail"],
        "write": True,
        "label": "Mail",
        "for_organization": False,
    }
    service = McpConnectionService(MagicMock())
    if "Mail.Read" in roles:
        row = await service.connect_application_account(ctx, **kwargs)
        assert row.granted_scopes == ["Mail.Read"]
    else:
        with pytest.raises(AuthorizationError, match="granted none"):
            await service.connect_application_account(ctx, **kwargs)
        native_repo.create.assert_not_awaited()


@pytest.mark.parametrize("auth_type", ["application", "oauth", "bearer"])
@pytest.mark.parametrize("payload", [None, "invalid", "legacy", "read-only"])
async def test_application_write_setting_is_sealed_and_legacy_grants_remain_readable(
    payload, auth_type
):
    account = _account(auth_type=auth_type)
    if payload in {"legacy", "read-only"}:
        data = _payload(integration_write_enabled=payload == "legacy").model_dump(mode="json")
        if payload == "legacy":
            data.pop("integration_write_enabled")
        account.oauth_payload = _sealed(account, McpOAuthPayload.model_validate(data))
    else:
        account.oauth_payload = payload
    assert McpConnectionService.integration_writes_enabled(account) == (
        payload == "legacy" or (auth_type == "bearer" and payload is None)
    )


@pytest.mark.parametrize("for_organization", [False, True])
async def test_invalid_pasted_slack_tokens_are_expected_setup_failures(
    ctx, native_repo, monkeypatch, for_organization
):
    from pydantic import SecretStr

    from app.core.exceptions import BadRequestError

    monkeypatch.setattr(
        service_module.slack_oauth,
        "identify",
        AsyncMock(side_effect=service_module.OAuthError("Slack refused this token")),
    )
    with pytest.raises(BadRequestError, match="Slack refused this token"):
        await McpConnectionService(AsyncMock()).connect_slack_token(
            ctx, token=SecretStr("xoxb-invalid-token"), label="", for_organization=for_organization
        )
    native_repo.create.assert_not_awaited()
    native_repo.create_org_scoped.assert_not_awaited()


async def test_native_slack_trigger_cannot_bind_an_unreadable_selected_history(
    ctx, native_repo, monkeypatch
):
    from pydantic import SecretStr

    from app.core.exceptions import BadRequestError
    from app.services.integrations import IntegrationService

    row = _account(
        user_id=ctx.user_id,
        catalog_key="slack",
        account_source_organization_id=ctx.organization_id,
        auth_type="bearer",
        granted_scopes=["channels:history"],
        is_enabled=True,
    )
    native_repo.get_by_id = AsyncMock(return_value=row)
    monkeypatch.setattr(
        McpConnectionService, "account_needs_reconnect", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(
        McpConnectionService,
        "integration_access_token",
        AsyncMock(return_value=SecretStr("private-token")),
    )
    check = AsyncMock(
        side_effect=BadRequestError(message="Slack cannot read a selected conversation")
    )
    monkeypatch.setattr(service_module.slack_oauth, "validate_conversations", check)
    with pytest.raises(BadRequestError, match="selected conversation"):
        await McpConnectionService(AsyncMock()).get_polled_connection(
            ctx, row.id, portal_key="slack", channels=("D-direct",)
        )
    check.assert_awaited_once_with(SecretStr("private-token"), ("D-direct",))
    monkeypatch.setattr(
        McpConnectionService, "integration_access_token", AsyncMock(return_value=None)
    )
    with pytest.raises(AuthorizationError, match="Reconnect"):
        await IntegrationService(AsyncMock()).validate_feed_selection(
            row, ("D-direct",), organization_id=ctx.organization_id
        )
    await IntegrationService(AsyncMock()).validate_feed_selection(
        row, (), organization_id=ctx.organization_id
    )


@pytest.mark.parametrize("application_id", [None, "application-client-id"])
async def test_file_trigger_application_identity_is_sealed_and_requires_reconnect_when_absent(
    application_id,
):
    from app.core.exceptions import BadRequestError

    row = _account(auth_type="application")
    row.oauth_payload = _sealed(row, _payload(integration_application_id=application_id))
    if application_id:
        assert McpConnectionService.integration_application_id(row) == application_id
    else:
        with pytest.raises(BadRequestError, match="Reconnect"):
            McpConnectionService.integration_application_id(row)
    row.oauth_payload = None
    with pytest.raises(BadRequestError, match="Reconnect"):
        McpConnectionService.integration_application_id(row)


@pytest.mark.parametrize("for_organization", [False, True])
@pytest.mark.parametrize("method", ["slack", "imap", "odoo"])
async def test_reconnecting_direct_accounts_keeps_the_id_and_name_and_invalidates_source_consent(
    ctx, native_repo, monkeypatch, method, for_organization
):
    from contextlib import asynccontextmanager

    from pydantic import SecretStr

    from app.core.mail_credential import ImapCredential
    from app.core.odoo_credential import OdooCredential
    from app.services.integrations import imap, odoo

    auth = "bearer" if method == "slack" else method
    row = _account(
        user_id=None if for_organization else ctx.user_id,
        organization_id=ctx.organization_id if for_organization else None,
        scope="org" if for_organization else "user",
        account_source_organization_id=ctx.organization_id,
        catalog_key=method,
        auth_type=auth,
        name="stable-alias",
        poll_cursor={"old": "cursor"},
        authorization_generation=uuid4(),
    )
    generation = row.authorization_generation
    native_repo.get_by_id_for_update = AsyncMock(return_value=row)
    service = McpConnectionService(AsyncMock())
    kwargs = {"label": "Reconnected", "for_organization": for_organization, "connection_id": row.id}
    if method == "slack":
        monkeypatch.setattr(
            service_module.slack_oauth,
            "identify",
            AsyncMock(return_value=("Workspace / Bot", ["channels:history", "chat:write"])),
        )
        saved = await service.connect_slack_token(
            ctx, token=SecretStr("xoxb-new-private-token"), **kwargs
        )
        assert await service.integration_access_token(
            saved, organization_id=ctx.organization_id
        ) == SecretStr("xoxb-new-private-token")
        assert not service.integration_writes_enabled(saved)
    elif method == "imap":

        @asynccontextmanager
        async def mailbox(credential):
            yield object()

        monkeypatch.setattr(imap, "mailbox", mailbox)
        credential = ImapCredential(
            host="imap.example.com", username="person@example.com", password="private-password"
        )
        saved = await service.connect_imap_account(ctx, credential=credential, **kwargs)
        assert (
            service.integration_mail_credential(saved, organization_id=ctx.organization_id)
            == credential
        )
    else:
        credential = OdooCredential(
            origin="https://erp.example.com", database="company", api_key="private-key"
        )
        monkeypatch.setattr(odoo, "identify", AsyncMock())
        saved = await service.connect_odoo_account(
            ctx, credential=credential, write=False, **kwargs
        )
        assert (
            service.integration_odoo_credential(saved, organization_id=ctx.organization_id)
            == credential
        )
    assert saved is row and saved.name == "stable-alias" and (saved.poll_cursor is None)
    assert (
        saved.authorization_generation != generation
        and saved.last_status == "ok"
        and (saved.last_error is None)
    )
    native_repo.create.assert_not_awaited()
    native_repo.create_org_scoped.assert_not_awaited()


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "purpose",
        "provider",
        "personal-owner",
        "personal-tenant",
        "personal-scope",
        "org-tenant",
        "org-scope",
        "org-grant",
        "method",
    ],
)


async def test_reconnect_refuses_foreign_accounts_and_method_changes_before_opening_a_credential(
    ctx, native_repo, monkeypatch, case
):
    from app.core.exceptions import BadRequestError

    org = case.startswith("org-")
    row = _account(
        user_id=None if org else ctx.user_id,
        organization_id=ctx.organization_id if org else None,
        scope="org" if org else "user",
        account_source_organization_id=ctx.organization_id,
        auth_type="application",
    )
    match case:
        case "purpose":
            row.purpose = "mcp"
        case "provider":
            row.catalog_key = "microsoft"
        case "personal-owner":
            row.user_id = uuid4()
        case "personal-tenant":
            row.account_source_organization_id = uuid4()
        case "personal-scope":
            row.scope = "org"
        case "org-tenant":
            row.organization_id = uuid4()
        case "org-scope":
            row.scope = "user"
        case "method":
            row.auth_type = "oauth"
    native_repo.get_by_id_for_update = AsyncMock(return_value=None if case == "missing" else row)
    monkeypatch.setattr(
        service_module, "_mcp_authorized", AsyncMock(return_value=case != "org-grant")
    )
    opened = AsyncMock()
    monkeypatch.setattr(service_module.OrganizationSecretService, "get_usable", opened)
    with pytest.raises(BadRequestError if case == "method" else NotFoundError):
        await McpConnectionService(AsyncMock()).connect_application_account(
            ctx,
            provider="google",
            secret_id=SOURCE_SECRET,
            products=["google_drive"],
            subject=None,
            write=False,
            label="",
            for_organization=org,
            connection_id=row.id,
        )
    opened.assert_not_awaited()


@pytest.mark.parametrize("for_organization", [False, True])
@pytest.mark.parametrize("siblings", ["none", "self", "foreign", "collision", "wrong-target"])
async def test_oauth_reconnect_preserves_the_selected_row_and_checks_identity_collisions_before_replacing_it(
    ctx, native_repo, client, monkeypatch, siblings, for_organization
):
    caller = Principal(
        user_id=INITIATOR,
        organization_id=SOURCE_ORG,
        active_member_role="owner",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    row = _account(
        user_id=None if for_organization else INITIATOR,
        organization_id=SOURCE_ORG if for_organization else None,
        scope="org" if for_organization else "user",
        name="stable-alias",
        oauth_payload="old-live-credential",
        poll_cursor={"old": "position"},
        authorization_generation=uuid4(),
    )
    old_generation = row.authorization_generation
    native_repo.get_by_id_for_update = AsyncMock(return_value=row)
    native_repo.get_by_oauth_state = AsyncMock(return_value=row)
    service = McpConnectionService(AsyncMock())
    await service.account_start(
        caller,
        for_organization=for_organization,
        browser_nonce=NONCE,
        products=["gmail"],
        connection_id=row.id,
    )
    assert row.oauth_pending_payload and row.name == "stable-alias"
    if siblings == "wrong-target":
        payload = service_module._decode_payload(row, row.oauth_pending_payload)
        row.oauth_pending_payload = _sealed(
            row, payload.model_copy(update={"account_reconnect_id": uuid4()})
        )
    other = _account(
        user_id=None if for_organization else INITIATOR,
        scope="org" if for_organization else "user",
        organization_id=(uuid4() if siblings == "foreign" else SOURCE_ORG)
        if for_organization
        else None,
        account_email="new@example.com",
        account_source_organization_id=uuid4() if siblings == "foreign" else SOURCE_ORG,
    )
    native_repo.list_accounts.return_value = (
        [row] if siblings == "self" else [other] if siblings in {"foreign", "collision"} else []
    )
    monkeypatch.setattr(
        google_oauth,
        "exchange_code",
        AsyncMock(
            return_value=google_oauth.GoogleToken(
                access_token="new-token",
                refresh_token="refresh",
                expires_in=3600,
                granted_scopes=[google_oauth.DRIVE],
            )
        ),
    )
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value="new@example.com"))
    if siblings in {"collision", "wrong-target"}:
        with pytest.raises(service_module.OAuthError):
            await service.oauth_callback(
                state=row.oauth_state, code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
            )
        assert row.authorization_generation == old_generation
    else:
        saved = await service.oauth_callback(
            state=row.oauth_state, code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
        assert (
            saved is row
            and saved.name == "stable-alias"
            and (saved.account_email == "new@example.com")
        )
        assert saved.poll_cursor is None and saved.authorization_generation != old_generation
        assert not service.integration_writes_enabled(saved)
    native_repo.create.assert_not_awaited()
    native_repo.delete.assert_not_awaited()


@pytest.mark.parametrize("provider", ["google", "microsoft"])
async def test_oauth_reconnect_without_offline_access_keeps_the_existing_grant(
    native_repo: MagicMock, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    row = _account(
        user_id=INITIATOR,
        catalog_key=provider,
        account_email="previous@example.com",
        oauth_state="reconnect",
        authorization_generation=uuid4(),
    )
    live = _payload(provider=provider, refresh_token="existing-refresh")
    row.oauth_payload = previous_grant = _sealed(row, live)
    row.oauth_pending_payload = _sealed(
        row,
        _payload(
            provider=provider,
            access_token=None,
            refresh_token=None,
            code_verifier="verifier",
            account_reconnect_id=row.id,
        ),
    )
    previous_generation = row.authorization_generation
    native_repo.get_by_oauth_state = AsyncMock(return_value=row)
    provider_adapter, token_type = (
        (google_oauth, google_oauth.GoogleToken)
        if provider == "google"
        else (microsoft_oauth, microsoft_oauth.MicrosoftToken)
    )
    monkeypatch.setattr(
        provider_adapter,
        "exchange_code",
        AsyncMock(
            return_value=token_type(
                access_token="new-access", refresh_token=None, expires_in=3600, granted_scopes=[]
            )
        ),
    )
    monkeypatch.setattr(
        provider_adapter, "account_email", AsyncMock(return_value="replacement@example.com")
    )
    with pytest.raises(service_module.OAuthError, match="did not grant offline access"):
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="reconnect", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
    assert row.oauth_payload == previous_grant
    assert row.account_email == "previous@example.com"
    assert row.authorization_generation == previous_generation
    native_repo.update.assert_not_awaited()


@pytest.mark.parametrize("write", [False, True])
async def test_pasted_slack_token_write_policy_is_local_even_when_the_token_has_chat_write(
    ctx, native_repo, monkeypatch, write
):
    from pydantic import SecretStr

    from app.services.integrations import PRODUCTS, IntegrationService

    monkeypatch.setattr(
        service_module.slack_oauth,
        "identify",
        AsyncMock(return_value=("Workspace / Bot", ["channels:history", "chat:write"])),
    )
    row = await McpConnectionService(AsyncMock()).connect_slack_token(
        ctx, token=SecretStr("xoxb-private-token"), label="", for_organization=False, write=write
    )
    product = PRODUCTS["slack"]
    operation = next(op for op in product.operations if op.side_effecting)
    if write:
        IntegrationService.check_operation_scopes(row, product, operation)
    else:
        with pytest.raises(AuthorizationError, match="Writes were not enabled"):
            IntegrationService.check_operation_scopes(row, product, operation)


async def test_native_poll_failure_does_not_hide_a_revoked_oauth_grant(native_repo):
    from app.db.models.mcp_connection import AUTHORIZATION_EXPIRED
    from app.schemas.connected_account import ConnectedAccountRead

    row = _account(last_status="error", last_error=AUTHORIZATION_EXPIRED)
    await McpConnectionService(AsyncMock()).record_native_poll_status(row, failed=True)
    assert row.authorization_expired and row.last_error == AUTHORIZATION_EXPIRED
    assert ConnectedAccountRead.from_model(row).polling_failed
    await McpConnectionService(AsyncMock()).record_native_poll_status(row, failed=False)
    assert row.last_status == "ok" and row.last_error is None


async def test_org_reconnect_rechecks_the_resource_grant_after_browser_consent(
    ctx, native_repo, client, monkeypatch
):
    row = _account(scope="org", organization_id=SOURCE_ORG, user_id=None, oauth_state="state")
    row.oauth_pending_payload = _sealed(
        row, _payload(access_token=None, account_reconnect_id=row.id)
    )
    native_repo.get_by_oauth_state = AsyncMock(return_value=row)
    monkeypatch.setattr(service_module, "_mcp_authorized", AsyncMock(return_value=False))
    exchange = AsyncMock()
    monkeypatch.setattr(google_oauth, "exchange_code", exchange)
    with pytest.raises(service_module.OAuthError, match="organization access changed"):
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
    exchange.assert_not_awaited()
    native_repo.update.assert_not_awaited()


@pytest.mark.parametrize("identity", [None, "other@example.com", "same@example.com"])
async def test_new_oauth_consent_cannot_replace_a_non_oauth_identity(
    ctx, native_repo, monkeypatch, identity
):
    row = _account(oauth_state="state")
    row.oauth_pending_payload = _sealed(row, _payload(access_token=None))
    old = _account(auth_type="application", account_email="same@example.com")
    native_repo.get_by_oauth_state = AsyncMock(return_value=row)
    native_repo.list_accounts.return_value = [old]
    monkeypatch.setattr(
        google_oauth,
        "exchange_code",
        AsyncMock(
            return_value=google_oauth.GoogleToken(
                access_token="new-token",
                refresh_token="refresh",
                expires_in=3600,
                granted_scopes=[google_oauth.DRIVE],
            )
        ),
    )
    monkeypatch.setattr(google_oauth, "account_email", AsyncMock(return_value=identity))
    monkeypatch.setattr(McpConnectionService, "_name_account", AsyncMock(return_value=row))
    if identity == "same@example.com":
        with pytest.raises(service_module.OAuthError, match="another authentication method"):
            await McpConnectionService(AsyncMock()).oauth_callback(
                state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
            )
        native_repo.update.assert_not_awaited()
    else:
        await McpConnectionService(AsyncMock()).oauth_callback(
            state="state", code="code", browser_nonce=NONCE, acting_user_id=INITIATOR
        )
    assert old.auth_type == "application" and old.oauth_payload is None


@pytest.mark.parametrize("count,status", [(0, "missing"), (1, "ready"), (2, "ambiguous")])
async def test_setup_reports_only_current_organization_client_readiness(
    monkeypatch, ctx, count, status
):
    member = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role="member",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    lookup = AsyncMock(return_value=[MagicMock() for _ in range(count)])
    monkeypatch.setattr(service_module.organization_secret_repo, "list_org_visible_by_kind", lookup)
    db = AsyncMock()
    setup = await McpConnectionService(db).integration_setup_for(member, "google", write=True)
    assert setup.oauth_client_status == status
    lookup.assert_awaited_once_with(
        db, organization_id=ctx.organization_id, kind="google_oauth_app"
    )
    assert set(setup.model_dump()) == {
        "provider",
        "identity_scopes",
        "redirect_uri",
        "console_url",
        "secret_kind",
        "products",
        "enable_apis_command",
        "manifest_url",
        "oauth_client_status",
        "bridge_status",
    }


async def test_setup_does_not_hide_database_failures(monkeypatch, ctx):
    monkeypatch.setattr(
        service_module.organization_secret_repo,
        "list_org_visible_by_kind",
        AsyncMock(side_effect=RuntimeError("database unavailable")),
    )
    with pytest.raises(RuntimeError, match="database unavailable"):
        await McpConnectionService(AsyncMock()).integration_setup_for(ctx, "google")


@pytest.mark.parametrize("for_organization", [False, True])
@pytest.mark.parametrize("reconnecting", [False, True])
async def test_managed_account_stages_pkce_without_any_organization_client(
    ctx, repo, monkeypatch, for_organization, reconnecting
):
    from app.services.integrations import bridge

    monkeypatch.setattr(service_module.settings, "OAUTH_BRIDGE_URL", "https://bridge.example")
    start = AsyncMock(
        return_value=bridge.BridgeStart(
            authorization_url="https://accounts.google.com/o/oauth2/v2/auth?state=encrypted",
            client_id="shared-app",
        )
    )
    monkeypatch.setattr(bridge, "start", start)
    local = AsyncMock(side_effect=AssertionError("Managed consent opened an organization secret"))
    monkeypatch.setattr(service_module.OrganizationSecretService, "oauth_app_identity", local)
    staged = AsyncMock()
    service = McpConnectionService(AsyncMock())
    row = _account(user_id=ctx.user_id, account_source_organization_id=ctx.organization_id)
    row.oauth_payload = _sealed(
        row,
        _payload(
            bridge_url="https://bridge.example",
            client_secret=None,
            account_source_secret_id=None,
            account_source_generation=None,
        ),
    )
    monkeypatch.setattr(
        service, "_reconnect_account", AsyncMock(return_value=row if reconnecting else None)
    )
    monkeypatch.setattr(service, "_stage_pending_oauth", staged)
    result = await service.account_start(
        ctx,
        browser_nonce=NONCE,
        connection_id=row.id if reconnecting else None,
        credentials_source="agenticos",
        for_organization=for_organization,
        products=["gmail"],
    )
    assert staged.await_args.kwargs["existing"] is (row if reconnecting else None)
    payload = staged.await_args.kwargs["payload"]
    assert payload.bridge_url == "https://bridge.example"
    assert payload.client_id == "shared-app" and payload.client_secret is None
    assert payload.account_source_secret_id is None and payload.account_source_generation is None
    assert payload.account_source_organization_id == ctx.organization_id
    assert payload.code_verifier and len(payload.code_verifier) >= 43
    assert start.await_args.kwargs["challenge"] == bridge_challenge(payload.code_verifier)
    assert payload.browser_nonce_digest == hashlib.sha256(NONCE.encode()).hexdigest()
    assert result == start.return_value.authorization_url
    local.assert_not_awaited()


def bridge_challenge(verifier: str) -> str:
    import base64

    return (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )


@pytest.mark.parametrize(
    "change", ["valid", "wrong_org", "left_org", "bridge_changed", "secret_mix", "not_native"]
)


async def test_bridge_source_still_requires_the_original_tenant_and_owner_membership(
    monkeypatch, change
):
    monkeypatch.setattr(service_module.settings, "OAUTH_BRIDGE_URL", "https://bridge.example")
    row = _account(purpose="mcp" if change == "not_native" else "account")
    payload = _payload(
        bridge_url="https://other.example"
        if change == "bridge_changed"
        else "https://bridge.example",
        client_secret="forbidden" if change == "secret_mix" else None,
        account_source_secret_id=None,
        account_source_generation=None,
    )
    if change == "left_org":
        monkeypatch.setattr(PrincipalService, "for_deferred_member", AsyncMock(return_value=None))
    assert await McpConnectionService(AsyncMock())._account_source_current(
        row, payload, uuid4() if change == "wrong_org" else SOURCE_ORG
    ) is (change == "valid")


async def test_bridge_callback_keeps_tokens_and_receipt_in_owner_bound_vault(repo, monkeypatch):
    from app.services.integrations import bridge

    monkeypatch.setattr(service_module.settings, "OAUTH_BRIDGE_URL", "https://bridge.example")
    row = _account(user_id=INITIATOR)
    pending = _payload(
        bridge_url="https://bridge.example",
        client_secret=None,
        account_source_secret_id=None,
        account_source_generation=None,
        access_token=None,
        refresh_token=None,
        code_verifier="v" * 64,
    )
    row.oauth_pending_payload = _sealed(row, pending)
    repo.get_by_oauth_state = AsyncMock(return_value=row)

    async def update(db, *, db_connection, update_data):
        for key, value in update_data.items():
            setattr(db_connection, key, value)
        return db_connection

    repo.update.side_effect = update
    grant = bridge.BridgeGrant(
        access_token="fresh-secret",
        refresh_token="refresh-secret",
        receipt="receipt-secret",
        scope="openid email",
        expires_in=3600,
    )
    exchange = AsyncMock(return_value=grant)
    monkeypatch.setattr(bridge, "token", exchange)
    service = McpConnectionService(AsyncMock())
    monkeypatch.setattr(service, "_name_account", AsyncMock(return_value=row))
    await service.oauth_callback(
        state="opaque-state", code="encrypted-ticket", browser_nonce=NONCE, acting_user_id=INITIATOR
    )
    stored = service_module._decode_payload(row, row.oauth_payload)
    assert stored.access_token.get_secret_value() == "fresh-secret"
    assert stored.bridge_receipt.get_secret_value() == "receipt-secret"
    assert stored.code_verifier is None and stored.client_secret is None
    assert "fresh-secret" not in row.oauth_payload and "receipt-secret" not in repr(stored)
    assert row.oauth_pending_payload is None and row.granted_scopes == ["openid", "email"]
    exchange.assert_awaited_once_with(pending, code="encrypted-ticket")


async def test_bridge_refresh_persists_rotated_receipt_with_rotated_token(monkeypatch):
    from app.services.integrations import bridge

    row = _account()
    payload = _payload(
        bridge_url="https://bridge.example",
        client_secret=None,
        bridge_receipt="old-receipt",
        expires_at=0,
    )
    row.oauth_payload = _sealed(row, payload)
    monkeypatch.setattr(
        McpConnectionService, "_account_source_current", AsyncMock(return_value=True)
    )
    refresh = AsyncMock(
        return_value=bridge.BridgeGrant(
            access_token="new-access",
            refresh_token="new-refresh",
            receipt="new-receipt",
            expires_in=3600,
        )
    )
    monkeypatch.setattr(bridge, "token", refresh)
    direct = AsyncMock(side_effect=AssertionError("Managed refresh went directly to provider"))
    monkeypatch.setattr(service_module.mcp_oauth, "refresh_tokens", direct)
    update = AsyncMock()
    monkeypatch.setattr(service_module.mcp_connection_repo, "update", update)
    assert await service_module._rotate_token(AsyncMock(), row) == "new-access"
    sealed = update.await_args.kwargs["update_data"]["oauth_payload"]
    stored = service_module._decode_payload(row, sealed)
    assert stored.refresh_token.get_secret_value() == "new-refresh"
    assert stored.bridge_receipt.get_secret_value() == "new-receipt"
    direct.assert_not_awaited()


@pytest.mark.parametrize(
    "original,requested", [("own", "agenticos"), ("missing", "agenticos"), ("agenticos", "own")]
)


async def test_reconnect_refuses_silent_credential_source_changes(
    ctx, repo, client, monkeypatch, original, requested
):
    from app.core.exceptions import BadRequestError
    from app.services.integrations import bridge

    row = _account()
    payload = _payload(bridge_url="https://bridge.example" if original == "agenticos" else None)
    row.oauth_payload = None if original == "missing" else _sealed(row, payload)
    service = McpConnectionService(AsyncMock())
    monkeypatch.setattr(service, "_reconnect_account", AsyncMock(return_value=row))
    start = AsyncMock()
    monkeypatch.setattr(bridge, "start", start)
    with pytest.raises(BadRequestError):
        await service.account_start(
            ctx,
            for_organization=False,
            browser_nonce=NONCE,
            credentials_source=requested,
            connection_id=row.id,
            products=["gmail"],
        )
    start.assert_not_awaited()


@pytest.mark.parametrize("mode", ["own", "agenticos", "pending", "missing"])
def test_account_listing_reports_credential_source_without_exposing_its_payload(mode):
    row = _account()
    payload = _payload(
        bridge_url="https://bridge.example" if mode in {"agenticos", "pending"} else None
    )
    if mode == "pending":
        row.oauth_pending_payload = _sealed(row, payload)
    elif mode != "missing":
        row.oauth_payload = _sealed(row, payload)
    assert McpConnectionService.account_credentials_source(row) == (
        "agenticos" if mode in {"agenticos", "pending"} else "own"
    )


async def test_local_source_without_credential_identity_is_refused():
    row = _account()
    assert not await McpConnectionService(AsyncMock())._account_source_current(
        row, _payload(account_source_secret_id=None), SOURCE_ORG
    )
