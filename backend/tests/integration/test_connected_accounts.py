"""Connected accounts against a real database (#2191).

The two reads a run and the vault page rest on: a person's accounts are theirs
alone and an organization's its own, and a row still waiting at the consent screen
is not an account yet. Also that the purpose the migration admits is one the table
accepts - and that an MCP read never offers an account as a server.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import mcp_connection_repo
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio


async def _person(db: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    return user


async def _organization(db: AsyncSession, owner: User) -> Organization:
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    return organization


async def test_each_owner_reads_only_their_own_consented_accounts(db: AsyncSession) -> None:
    ana, ben = await _person(db), await _person(db)
    acme = await _organization(db, ana)
    anas = await mcp_connection_repo.create(
        db,
        user_id=ana.id,
        name="google:ana@acme.com",
        url="https://www.googleapis.com",
        auth_token=None,
        secret_key_version=1,
        allowed_tools=None,
        auth_type="oauth",
        oauth_payload="sealed",
        catalog_key="google",
        purpose="account",
    )
    await mcp_connection_repo.create(
        db,
        user_id=ana.id,
        name="google-account-pending",
        url="https://www.googleapis.com",
        auth_token=None,
        secret_key_version=1,
        allowed_tools=None,
        auth_type="oauth",
        oauth_pending_payload="pending",
        catalog_key="google",
        purpose="account",
    )
    await mcp_connection_repo.create(
        db,
        user_id=ben.id,
        name="google:ben@acme.com",
        url="https://www.googleapis.com",
        auth_token=None,
        secret_key_version=1,
        allowed_tools=None,
        oauth_payload="sealed",
        catalog_key="google",
        purpose="account",
    )
    acmes = await mcp_connection_repo.create_org_scoped(
        db,
        organization_id=acme.id,
        created_by_user_id=ana.id,
        name="google:ops@acme.com",
        url="https://www.googleapis.com",
        sealed_token=None,
        secret_key_version=1,
        allowed_tools=None,
        catalog_key="google",
        purpose="account",
    )
    await mcp_connection_repo.update(
        db, db_connection=acmes, update_data={"oauth_payload": "sealed"}
    )

    assert [
        row.id
        for row in await mcp_connection_repo.list_accounts(db, provider="google", user_id=ana.id)
    ] == [anas.id]
    assert [
        row.id
        for row in await mcp_connection_repo.list_accounts(
            db, provider="google", organization_id=acme.id
        )
    ] == [acmes.id]
    assert await mcp_connection_repo.list_accounts(db, provider="microsoft", user_id=ana.id) == []
    assert [
        row.id
        for row in await mcp_connection_repo.list_accounts(
            db, provider=None, organization_id=acme.id
        )
    ] == [acmes.id]

    assert (await mcp_connection_repo.get_account(db, anas.id)) is not None
    server = McpConnection(
        user_id=ana.id,
        name="notion",
        url="https://mcp.notion.com",
        secret_key_version=1,
        purpose="mcp",
    )
    db.add(server)
    await db.flush()
    assert await mcp_connection_repo.get_account(db, server.id) is None

    # An MCP read never offers an account as a server to bind.
    servers, _ = await mcp_connection_repo.list_for_user(db, user_id=ana.id)
    assert [row.id for row in servers] == [server.id]


async def test_long_account_identities_and_pending_rows_stay_outside_mcp(db: AsyncSession) -> None:
    user = await _person(db)
    organization = await _organization(db, user)
    email = "a" * 64 + "@workspace.example.com"
    account = McpConnection(
        organization_id=organization.id,
        created_by_user_id=user.id,
        scope="org",
        name="google-account-long",
        url="https://www.googleapis.com",
        purpose="account",
        catalog_key="google",
        label=email[:64],
        account_email=email,
        auth_type="oauth",
        secret_key_version=1,
        oauth_pending_payload="pending",
    )
    db.add(account)
    await db.flush()
    pending = await mcp_connection_repo.get_pending_account(
        db,
        provider="google",
        organization_id=organization.id,
    )
    assert pending is not None and pending.id == account.id and pending.account_email == email
    assert (
        await mcp_connection_repo.get_org_scoped_by_catalog_key(
            db,
            organization_id=organization.id,
            catalog_key="google",
        )
        is None
    )


@pytest.mark.parametrize("scope", ["user", "org"])
async def test_account_identity_is_unique_per_owner(db: AsyncSession, scope: str) -> None:
    from sqlalchemy.exc import IntegrityError

    user, other = await _person(db), await _person(db)
    organization = await _organization(db, user)
    other_organization = await _organization(db, other)

    def account(owner: uuid.UUID) -> McpConnection:
        return McpConnection(
            user_id=owner if scope == "user" else None,
            organization_id=owner if scope == "org" else None,
            created_by_user_id=user.id if scope == "org" else None,
            scope=scope,
            name=f"google-account-{uuid.uuid4().hex}",
            url="https://www.googleapis.com",
            purpose="account",
            catalog_key="google",
            account_email="same@example.com",
            auth_type="oauth",
            secret_key_version=1,
            oauth_payload="sealed",
        )

    owner = user.id if scope == "user" else organization.id
    other_owner = other.id if scope == "user" else other_organization.id
    db.add_all([account(owner), account(other_owner)])
    await db.flush()
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(account(owner))
            await db.flush()


@pytest.mark.security
async def test_same_person_can_connect_one_address_through_two_tenants(db: AsyncSession) -> None:
    from sqlalchemy import delete, select

    user = await _person(db)
    first, second = await _organization(db, user), await _organization(db, user)
    accounts = []
    for organization in (first, second):
        account = McpConnection(
            user_id=user.id,
            account_source_organization_id=organization.id,
            name=f"google:{organization.id}",
            url="https://www.googleapis.com",
            secret_key_version=1,
            purpose="account",
            catalog_key="google",
            account_email="same@example.com",
            oauth_payload="sealed credential must never be exported",
        )
        db.add(account)
        accounts.append(account)
    await db.flush()
    identifiers = [account.id for account in accounts]
    from app.services.personal_data import PersonalDataService

    export = await PersonalDataService(db).export(user.id, actor_user_id=user.id)
    assert {row.id for row in export.connected_accounts} == set(identifiers)
    assert {row.account_source_organization_id for row in export.connected_accounts} == {
        first.id,
        second.id,
    }
    assert "sealed credential" not in export.model_dump_json()
    assert "oauth_payload" not in export.model_dump_json()
    await db.execute(delete(Organization).where(Organization.id == first.id))
    remaining = list(
        (await db.scalars(select(McpConnection.id).where(McpConnection.id.in_(identifiers)))).all()
    )
    assert remaining == [identifiers[1]]


@pytest.mark.security
async def test_removing_and_reinviting_a_member_does_not_restore_google_grants(
    db: AsyncSession,
) -> None:
    from sqlalchemy import select

    from app.db.models.organization import OrganizationMember
    from app.services.member import end_membership

    user = await _person(db)
    first, second = await _organization(db, user), await _organization(db, user)
    member = OrganizationMember(organization_id=first.id, user_id=user.id, role="member")
    db.add(member)
    accounts = []
    for org, pending in ((first, False), (second, False), (first, True)):
        account = McpConnection(
            user_id=user.id,
            account_source_organization_id=org.id,
            name=f"google:{org.id}:{pending}",
            url="https://www.googleapis.com",
            secret_key_version=1,
            purpose="account",
            catalog_key="google",
            account_email=None if pending else "same@example.com",
            oauth_payload=None if pending else "sealed",
            oauth_pending_payload="pending" if pending else None,
        )
        db.add(account)
        accounts.append(account)
    await db.flush()
    identifiers = [row.id for row in accounts]
    await end_membership(db, member)
    db.add(OrganizationMember(organization_id=first.id, user_id=user.id, role="member"))
    await db.flush()
    remaining = list(
        await db.scalars(select(McpConnection.id).where(McpConnection.id.in_(identifiers)))
    )
    assert remaining == [identifiers[1]]


@pytest.mark.security
async def test_reconsented_account_is_fresh_in_an_existing_session(
    db: AsyncSession, engine
) -> None:
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import async_sessionmaker

    user = await _person(db)
    account = McpConnection(
        user_id=user.id,
        name="google:session",
        url="https://www.googleapis.com",
        purpose="account",
        catalog_key="google",
        account_email="session@example.com",
        secret_key_version=1,
        oauth_payload="first",
    )
    db.add(account)
    await db.commit()
    before = (await mcp_connection_repo.get_account(db, account.id)).authorization_generation
    generation = uuid.uuid4()
    async with async_sessionmaker(engine)() as other:
        await other.execute(
            update(McpConnection)
            .where(McpConnection.id == account.id)
            .values(authorization_generation=generation)
        )
        await other.commit()
    assert (
        await mcp_connection_repo.get_account(db, account.id)
    ).authorization_generation == generation
    assert generation != before


@pytest.mark.security
async def test_native_account_names_never_cross_the_current_person_or_organization(
    db: AsyncSession,
) -> None:
    from app.db.models.organization import OrganizationMember
    from app.services.integrations import (
        PRODUCTS,
        AccountSelection,
        IntegrationAccountRequired,
        IntegrationService,
    )

    ana, ben = await _person(db), await _person(db)
    org, other_org = await _organization(db, ana), await _organization(db, ana)
    db.add_all(
        [
            OrganizationMember(organization_id=org.id, user_id=ana.id, role="member"),
            OrganizationMember(organization_id=org.id, user_id=ben.id, role="member"),
            OrganizationMember(organization_id=other_org.id, user_id=ana.id, role="member"),
        ]
    )
    rows = []
    for person, source_org, name in [
        (ana, org, "work-one"),
        (ana, org, "work-two"),
        (ben, org, "colleague"),
        (ana, other_org, "another-org"),
    ]:
        row = McpConnection(
            user_id=person.id,
            scope="user",
            account_source_organization_id=source_org.id,
            name=name,
            purpose="account",
            catalog_key="google",
            url="https://www.googleapis.com",
            oauth_payload="sealed",
            secret_key_version=1,
            is_enabled=True,
        )
        db.add(row)
        rows.append(row)
    await db.flush()
    service = IntegrationService(db)
    own = await service.accounts(
        PRODUCTS["gmail"], AccountSelection(), organization_id=org.id, person_id=ana.id
    )
    assert {row.name for row in own} == {"work-one", "work-two"}
    assert (
        await service.account(
            PRODUCTS["gmail"],
            AccountSelection(),
            organization_id=org.id,
            person_id=ana.id,
            account_name="work-two",
        )
        is rows[1]
    )
    for name in ("colleague", "another-org"):
        with pytest.raises(IntegrationAccountRequired):
            await service.account(
                PRODUCTS["gmail"],
                AccountSelection(),
                organization_id=org.id,
                person_id=ana.id,
                account_name=name,
            )


@pytest.mark.security
async def test_managed_microsoft_consent_refresh_and_graph_read(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the real Vault and Postgres, with only the external HTTP peers simulated."""
    import base64
    import hashlib
    import json
    from urllib.parse import urlencode, urlsplit

    import httpx
    import httpx2
    from pydantic import SecretStr

    from app.agents.mcp_oauth import OAuthError
    from app.core.config import settings
    from app.core.pinned_http import PinnedAsyncClient
    from app.db.models.organization import OrganizationMember
    from app.services.integrations import AccountSelection, IntegrationService, bridge
    from app.services.mcp_connection import McpConnectionService, _decode_payload

    person = await _person(db)
    org = await _organization(db, person)
    db.add(OrganizationMember(organization_id=org.id, user_id=person.id, role="member"))
    await db.commit()
    ctx = Principal(
        user_id=person.id,
        organization_id=org.id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    broker = "https://93.184.216.34"
    callback = broker + "/v1/oauth/callback/microsoft"
    scopes = "openid profile offline_access User.Read Mail.Read"
    browser_nonce = "synthetic-browser-nonce"
    monkeypatch.setattr(settings, "OAUTH_BRIDGE_URL", broker)
    monkeypatch.setattr(settings, "OAUTH_BRIDGE_ACCESS_KEY", SecretStr("test-deployment-key"))
    pending: dict[str, str] = {}
    broker_requests: list[str] = []

    def broker_response(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["X-AgenticOS-Bridge-Key"] == "test-deployment-key"
        path = request.url.path
        broker_requests.append(path)
        body = json.loads(request.content)
        assert body["provider"] == "microsoft"
        if path == "/v1/oauth/start":
            assert body["scopes"] == scopes.split()
            assert body["redirect_uri"].endswith("/api/me/mcp-connections/oauth/callback")
            pending.update(state=body["state"], challenge=body["code_challenge"])
            parameters = urlencode(
                {
                    "client_id": "microsoft-bridge-client",
                    "redirect_uri": callback,
                    "state": "bridge-browser-state",
                    "scope": scopes,
                    "response_type": "code",
                    "code_challenge": pending["challenge"],
                    "code_challenge_method": "S256",
                }
            )
            return httpx2.Response(
                200,
                json={
                    "client_id": "microsoft-bridge-client",
                    "authorization_url": f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?{parameters}",
                },
            )
        if path == "/v1/oauth/token":
            assert body["ticket"] == "provider-ticket"
            challenge = base64.urlsafe_b64encode(
                hashlib.sha256(body["code_verifier"].encode()).digest()
            )
            assert challenge.rstrip(b"=").decode() == pending["challenge"]
            return httpx2.Response(
                200,
                json={
                    "access_token": "consented-access",
                    "refresh_token": "initial-refresh",
                    "receipt": "initial-receipt",
                    "scope": scopes,
                    "expires_in": 1,
                },
            )
        assert path == "/v1/oauth/refresh"
        assert body == {
            "provider": "microsoft",
            "receipt": "initial-receipt",
            "refresh_token": "initial-refresh",
        }
        return httpx2.Response(
            200,
            json={
                "access_token": "renewed-access",
                "refresh_token": "renewed-refresh",
                "receipt": "renewed-receipt",
                "scope": scopes,
                "expires_in": 3600,
            },
        )

    monkeypatch.setattr(
        bridge,
        "PinnedAsyncClient",
        lambda **kwargs: PinnedAsyncClient(
            transport=httpx2.MockTransport(broker_response), **kwargs
        ),
    )
    real_httpx = httpx.AsyncClient
    graph_requests: list[str] = []

    def graph_response(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "graph.microsoft.com"
        assert request.method == "GET"
        path = request.url.path
        graph_requests.append(path)
        if path == "/v1.0/me":
            assert request.headers["Authorization"] == "Bearer consented-access"
            return httpx.Response(200, json={"mail": None, "userPrincipalName": "test@example.com"})
        assert path == "/v1.0/me/messages"
        assert request.headers["Authorization"] == "Bearer renewed-access"
        return httpx.Response(200, json={"value": [{"id": "synthetic-message"}]})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_httpx(transport=httpx.MockTransport(graph_response), **kwargs),
    )
    service = McpConnectionService(db)
    consent = await service.account_start(
        ctx,
        for_organization=False,
        browser_nonce=browser_nonce,
        credentials_source="agenticos",
        provider="microsoft",
        products=["outlook_mail"],
    )
    assert urlsplit(consent).hostname == "login.microsoftonline.com"
    assert await service.list_accounts(ctx, for_organization=False, provider="microsoft") == []
    with pytest.raises(OAuthError, match="browser and account that started it"):
        await service.oauth_callback(
            state=pending["state"],
            code="provider-ticket",
            browser_nonce="other-browser",
            acting_user_id=person.id,
        )
    assert broker_requests == ["/v1/oauth/start"]
    account = await service.oauth_callback(
        state=pending["state"],
        code="provider-ticket",
        browser_nonce=browser_nonce,
        acting_user_id=person.id,
    )
    assert account.account_email == "test@example.com"
    assert account.oauth_state is None and account.oauth_pending_payload is None
    assert account.granted_scopes == scopes.split()
    await db.commit()

    response = await IntegrationService(db).run(
        "outlook_mail",
        "search_messages",
        AccountSelection(),
        organization_id=org.id,
        person_id=person.id,
        parameters={},
        query={"$top": "1"},
        body=None,
    )
    assert response == {"value": [{"id": "synthetic-message"}]}
    assert graph_requests == ["/v1.0/me", "/v1.0/me/messages"]
    assert broker_requests == ["/v1/oauth/start", "/v1/oauth/token", "/v1/oauth/refresh"]
    await db.refresh(account)
    grant = _decode_payload(account, account.oauth_payload)
    assert grant is not None and grant.code_verifier is None and grant.client_secret is None
    assert grant.refresh_token == SecretStr("renewed-refresh")
    assert grant.bridge_receipt == SecretStr("renewed-receipt")
    assert account.oauth_payload is not None and "renewed" not in account.oauth_payload
