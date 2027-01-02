from app.services.authz import Principal

"""The integrations characterization matrix, `docs/plans/authz/m0/matrices/integrations.yaml`.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module builds the rows a case
needs on the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.

The cases that rebuild a binding author's authority (`run_author`) or re-read a
member's standing (`IntegrationService.accounts`, the account connect flows) record
the person whose authority is asked about as the actor, because no console context
of theirs is used. The provider is never reached: the mailbox login, the Odoo and
Slack identity checks and the vault read of a stored token are replaced at the
boundary, as `tests/test_connected_accounts.py` does, and the Dropbox token
exchange is an `httpx.MockTransport` over `tests/dropbox_fake.DropboxAccount` with
the pending state kept in memory.
"""

import uuid
from collections.abc import AsyncGenerator, Callable, Coroutine, Generator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.clients.redis import RedisClient
from app.core.exceptions import AuthorizationError
from app.core.mail_credential import ImapCredential
from app.core.odoo_credential import OdooCredential
from app.core.permissions import OrgRoleName
from app.core.secret_kinds import SecretKind
from app.core.security import verify_token
from app.db.models.agent import AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import WorkflowRun
from app.repositories import mcp_connection_repo, resource_grant_repo
from app.schemas.routine_sources import RoutineSourcePolicy
from app.services.dropbox_authorization import DropboxAuthorizationService
from app.services.dropbox_oauth import DropboxOAuth
from app.services.impersonation import ImpersonationService
from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService, authority
from app.services.mcp_connection import McpConnectionService
from app.services.organization_secret import OrganizationSecretService
from app.services.watch_sources import approve_sources
from tests.dropbox_fake import APP_KEY, APP_SECRET, DropboxAccount
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome, session_context

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG
IMPERSONATED = "P-IMPERSONATED"
GMAIL_READ = "https://www.googleapis.com/auth/gmail.readonly"
BROWSER = "n" * 43

MATRIX = authz_matrix.load("integrations")
SETUPS, case = authz_matrix.registry()


async def _org_account(
    w: World,
    *,
    owner: str = "P-OWNER",
    visibility: Visibility = PRIVATE,
    catalog_key: str = "google",
    organization_id: uuid.UUID | None = None,
    enabled: bool = True,
    scopes: list[str] | None = None,
) -> McpConnection:
    """An organization-owned connected account created by `owner`."""
    row = await mcp_connection_repo.create_org_scoped(
        w.db,
        organization_id=organization_id or w.org_a.id,
        created_by_user_id=w.users[owner].id,
        name=f"{catalog_key}-account-{uuid.uuid4().hex[:8]}",
        url="https://www.googleapis.com",
        sealed_token=None,
        secret_key_version=1,
        allowed_tools=None,
        catalog_key=catalog_key,
        purpose="account",
        auth_type="oauth",
        is_enabled=enabled,
        visibility=visibility.value,
        account_source_organization_id=organization_id or w.org_a.id,
    )
    await mcp_connection_repo.update(
        w.db,
        db_connection=row,
        update_data={"oauth_payload": "sealed", "granted_scopes": scopes or []},
    )
    return row


async def _personal_account(w: World, owner: str, catalog_key: str = "google") -> McpConnection:
    """A connected account `owner` holds in org A."""
    row = await mcp_connection_repo.create(
        w.db,
        user_id=w.users[owner].id,
        name=f"{catalog_key}-account-{uuid.uuid4().hex[:8]}",
        url="https://www.googleapis.com",
        auth_token=None,
        secret_key_version=1,
        allowed_tools=None,
        auth_type="oauth",
        oauth_payload="sealed",
        catalog_key=catalog_key,
        purpose="account",
        account_source_organization_id=w.org_a.id,
    )
    await mcp_connection_repo.update(
        w.db, db_connection=row, update_data={"granted_scopes": [GMAIL_READ]}
    )
    return row


async def _agent_run(
    w: World, *, version_publisher: str | None, run_user: str, published: bool = True
) -> AgentRun:
    """A run of a published agent whose version `version_publisher` published."""
    agent = await w.agent("P-BUILDER", PRIVATE)
    version_id = None
    if published:
        version = await w.db.get(AgentVersion, agent.current_version_id)
        assert version is not None
        if version_publisher is not None:
            version.published_by_user_id = w.users[version_publisher].id
        version_id = version.id
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=version_id,
        user_id=w.users[run_user].id,
        status=RunStatus.RUNNING.value,
        surface=RunSurface.WEB.value,
        started_at=datetime.now(UTC),
    )
    w.db.add(run)
    await w.db.flush()
    return run


async def _workflow_run(
    w: World, *, version_publisher: str | None, principal: str, published: bool = True
) -> WorkflowRun:
    """A run of a workflow, started for `principal`, on a version `version_publisher` published."""
    graph: dict[str, object] = {"nodes": [], "edges": []}
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.users["P-BUILDER"].id,
        created_by_user_id=w.users["P-BUILDER"].id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name=f"Flow {uuid.uuid4().hex[:6]}",
        status=WorkflowStatus.PUBLISHED.value,
        visibility=PRIVATE.value,
        draft_graph=graph,
    )
    w.db.add(workflow)
    await w.db.flush()
    version_id = None
    if published:
        version = WorkflowVersion(
            id=uuid.uuid4(),
            workflow_id=workflow.id,
            organization_id=w.org_a.id,
            version=1,
            graph=graph,
            published_by_user_id=w.users[version_publisher].id if version_publisher else None,
        )
        w.db.add(version)
        await w.db.flush()
        version_id = version.id
    run_id = uuid.uuid4()
    run = WorkflowRun(
        id=run_id,
        root_run_id=run_id,
        organization_id=w.org_a.id,
        workflow_id=workflow.id,
        workflow_version_id=version_id,
        draft_graph_snapshot=None if published else graph,
        mode="real" if published else "test",
        status="running",
        triggered_by="api",
        execution_principal_user_id=w.users[principal].id,
    )
    w.db.add(run)
    await w.db.flush()
    return run


async def _binding_author(
    w: World, principal: str, *, agent_run: AgentRun | None, workflow_run: WorkflowRun | None
) -> Principal:
    w.acted_as.add(principal)
    return await authority.run_author(
        w.db,
        organization_id=w.org_a.id,
        person_id=w.users["P-MEMBER"].id,
        agent_run_id=agent_run.id if agent_run else None,
        workflow_run_id=workflow_run.id if workflow_run else None,
    )


@case("M-INT-001")
async def _(w: World) -> Outcome:
    row = await _org_account(w)
    ctx = await w.ctx("P-ADMIN")
    return await outcome(lambda: authority.authorize(w.db, row, ctx))


@case("M-INT-002")
async def _(w: World) -> Outcome:
    row = await _org_account(w)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: authority.authorize(w.db, row, ctx))


@case("M-INT-003")
async def _(w: World) -> Outcome:
    row = await _org_account(w, visibility=ORG)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: authority.authorize(w.db, row, ctx))


@case("M-INT-004")
async def _(w: World) -> Outcome:
    row = await _org_account(w)
    await w.grant("mcp_connection", row.id, "P-BUILDER", GrantLevel.USE)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: authority.authorize(w.db, row, ctx))


@case("M-INT-005")
async def _(w: World) -> Outcome:
    row = await _org_account(w, visibility=ORG)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: authority.authorize(w.db, row, ctx))


@case("M-INT-006")
async def _(w: World) -> Outcome:
    run = await _agent_run(w, version_publisher="P-BUILDER", run_user="P-MEMBER")

    async def rebuilt() -> Principal:
        ctx = await _binding_author(w, "P-BUILDER", agent_run=run, workflow_run=None)
        assert (
            ctx.user_id == w.users["P-BUILDER"].id
            and ctx.active_member_role == OrgRoleName.BUILDER.value
        )
        return ctx

    return await outcome(rebuilt)


@case("M-INT-007")
async def _(w: World) -> Outcome:
    run = await _agent_run(w, version_publisher="P-BUILDER", run_user="P-MEMBER")
    await w.remove("P-BUILDER")
    return await outcome(lambda: _binding_author(w, "P-BUILDER", agent_run=run, workflow_run=None))


@case("M-INT-008")
async def _(w: World) -> Outcome:
    run = await _agent_run(w, version_publisher=None, run_user="P-MEMBER", published=False)

    async def rebuilt() -> Principal:
        ctx = await _binding_author(w, "P-MEMBER", agent_run=run, workflow_run=None)
        assert (
            ctx.user_id == w.users["P-MEMBER"].id
            and ctx.active_member_role == OrgRoleName.MEMBER.value
        )
        return ctx

    return await outcome(rebuilt)


@case("M-INT-009")
async def _(w: World) -> Outcome:
    run = await _agent_run(w, version_publisher=None, run_user="P-DEACTIVATED", published=False)
    return await outcome(
        lambda: _binding_author(w, "P-DEACTIVATED", agent_run=run, workflow_run=None)
    )


@case("M-INT-010")
async def _(w: World) -> Outcome:
    run = await _workflow_run(w, version_publisher="P-BUILDER", principal="P-MEMBER")

    async def rebuilt() -> Principal:
        ctx = await _binding_author(w, "P-BUILDER", agent_run=None, workflow_run=run)
        assert (
            ctx.user_id == w.users["P-BUILDER"].id
            and ctx.active_member_role == OrgRoleName.BUILDER.value
        )
        return ctx

    return await outcome(rebuilt)


@case("M-INT-011")
async def _(w: World) -> Outcome:
    run = await _workflow_run(w, version_publisher="P-BUILDER", principal="P-MEMBER")
    await w.remove("P-BUILDER")
    return await outcome(lambda: _binding_author(w, "P-BUILDER", agent_run=None, workflow_run=run))


@case("M-INT-012")
async def _(w: World) -> Outcome:
    run = await _workflow_run(w, version_publisher=None, principal="P-BUILDER", published=False)

    async def rebuilt() -> Principal:
        ctx = await _binding_author(w, "P-BUILDER", agent_run=None, workflow_run=run)
        assert (
            ctx.user_id == w.users["P-BUILDER"].id
            and ctx.active_member_role == OrgRoleName.BUILDER.value
        )
        return ctx

    return await outcome(rebuilt)


@case("M-INT-013")
async def _(w: World) -> Outcome:
    run = await _workflow_run(w, version_publisher=None, principal="P-BUILDER", published=False)
    await w.remove("P-BUILDER")
    return await outcome(lambda: _binding_author(w, "P-BUILDER", agent_run=None, workflow_run=run))


async def _routine_run(
    w: World, *, reviewed: dict[uuid.UUID, uuid.UUID], routine: bool = True
) -> AgentRun:
    """A run of P-MEMBER's routine whose saved review holds `reviewed` accounts.

    `routine=False` is an ordinary chat run: the default kind, with no provenance.
    """
    run = await _agent_run(w, version_publisher="P-BUILDER", run_user="P-MEMBER")
    if routine:
        policy = RoutineSourcePolicy(
            id=uuid.uuid4(),
            consented_by=w.users["P-MEMBER"].id,
            reviewed_at=datetime.now(UTC),
            version_id=uuid.uuid4(),
            scope_hash="a" * 64,
            spec_hash="b" * 64,
            mirage_accounts=reviewed,
        )
        run.routine_origin_id = uuid.uuid4()
        run.routine_policy = {"approved_sources": policy.model_dump(mode="json")}
        await w.db.flush()
    return run


async def _reviewed_use(w: World, run: AgentRun, account: McpConnection) -> Outcome:
    w.acted_as.add("P-MEMBER")
    return await outcome(
        lambda: authority.require_reviewed_accounts(
            w.db, [account], organization_id=w.org_a.id, agent_run_id=run.id
        )
    )


@case("M-INT-014")
async def _(w: World) -> Outcome:
    account = await _personal_account(w, "P-MEMBER")
    run = await _routine_run(w, reviewed={account.id: account.authorization_generation})
    return await _reviewed_use(w, run, account)


@case("M-INT-015")
async def _(w: World) -> Outcome:
    account = await _personal_account(w, "P-MEMBER")
    run = await _routine_run(w, reviewed={})
    return await _reviewed_use(w, run, account)


@case("M-INT-016")
async def _(w: World) -> Outcome:
    account = await _personal_account(w, "P-MEMBER")
    run = await _routine_run(w, reviewed={account.id: uuid.uuid4()})
    return await _reviewed_use(w, run, account)


@case("M-INT-017")
async def _(w: World) -> Outcome:
    account = await _personal_account(w, "P-MEMBER")
    run = await _routine_run(w, reviewed={}, routine=False)
    return await _reviewed_use(w, run, account)


async def _selected(
    w: World, person: str, selection: AccountSelection, organization_id: uuid.UUID | None = None
) -> Outcome:
    w.acted_as.add(person)
    product = PRODUCTS["gmail"]
    return await outcome(
        lambda: IntegrationService(w.db).accounts(
            product,
            selection,
            organization_id=organization_id or w.org_a.id,
            person_id=w.users[person].id,
        )
    )


@case("M-INT-018")
async def _(w: World) -> Outcome:
    await _personal_account(w, "P-MEMBER")
    return await _selected(w, "P-MEMBER", AccountSelection())


@case("M-INT-019")
async def _(w: World) -> Outcome:
    await _personal_account(w, "P-MEMBER")
    await w.remove("P-MEMBER")
    return await _selected(w, "P-MEMBER", AccountSelection())


@case("M-INT-020")
async def _(w: World) -> Outcome:
    row = await _org_account(w)
    return await _selected(
        w, "P-MEMBER", AccountSelection(account="organization", connection_id=row.id)
    )


@case("M-INT-021")
async def _(w: World) -> Outcome:
    row = await _org_account(w, organization_id=w.org_b.id, owner="P-OTHER-ORG-OWNER")
    return await _selected(
        w, "P-OWNER", AccountSelection(account="organization", connection_id=row.id)
    )


@case("M-INT-022")
async def _(w: World) -> Outcome:
    row = await _org_account(w, enabled=False)
    return await _selected(
        w, "P-OWNER", AccountSelection(account="organization", connection_id=row.id)
    )


async def _knowledge_token(w: World, scopes: list[str]) -> Outcome:
    row = await _org_account(w, scopes=scopes)
    w.acted_as.add("P-OWNER")
    token = SecretStr("access-token")
    with patch.object(
        McpConnectionService, "integration_access_token", new=AsyncMock(return_value=token)
    ):
        return await outcome(
            lambda: IntegrationService(w.db).source_token(
                organization_id=w.org_a.id, connection_id=row.id, provider="google"
            )
        )


@case("M-INT-023")
async def _(w: World) -> Outcome:
    return await _knowledge_token(w, ["https://www.googleapis.com/auth/drive.readonly"])


@case("M-INT-024")
async def _(w: World) -> Outcome:
    return await _knowledge_token(w, [])


def _watch_spec(**binding: object) -> AgentSpec:
    config = cast(dict[str, object], binding.pop("config", {}))
    return AgentSpec(
        name="Monitor",
        instructions="Watch the mailbox.",
        model_profile_id=uuid.uuid4(),
        capabilities=[
            CapabilityBindingSpec.model_validate({"id": "gmail", "config": config, **binding})
        ],
    )


def _watched_account(w: World) -> McpConnection:
    return McpConnection(
        id=uuid.uuid4(),
        authorization_generation=uuid.uuid4(),
        user_id=w.users["P-MEMBER"].id,
        scope="user",
        purpose="account",
        name="Work mailbox",
        catalog_key="google",
        url="https://www.googleapis.com",
        auth_type="oauth",
        granted_scopes=[GMAIL_READ],
        is_enabled=True,
    )


async def _approved(w: World, spec: AgentSpec) -> Outcome:
    w.acted_as.add("P-MEMBER")
    account = _watched_account(w)

    async def approve() -> object:
        return approve_sources(spec, account, product_id="gmail")

    return await outcome(approve)


@case("M-INT-025")
async def _(w: World) -> Outcome:
    return await _approved(w, _watch_spec())


@case("M-INT-026")
async def _(w: World) -> Outcome:
    return await _approved(w, _watch_spec(approval="required"))


@case("M-INT-027")
async def _(w: World) -> Outcome:
    return await _approved(w, _watch_spec(config={"disabled_tools": ["gmail_search_threads"]}))


@case("M-INT-028")
async def _(w: World) -> Outcome:
    return await _approved(w, _watch_spec(tool_approval={"gmail_search_threads": "required"}))


@case("M-INT-029")
async def _(w: World) -> Outcome:
    return await _approved(w, _watch_spec(config={"account": "organization"}))


@asynccontextmanager
async def _mailbox_open(_credential: ImapCredential) -> AsyncGenerator[None]:
    yield


def _imap() -> ImapCredential:
    return ImapCredential(
        host="imap.example.com", username="person@example.com", password=SecretStr("pw")
    )


async def _impersonated(w: World, target: str = "P-MEMBER") -> Principal:
    """`target`'s context with an app admin's impersonation bound, as the auth dependency leaves it."""
    token = await w.impersonate(target=target)
    payload = verify_token(token)
    assert payload is not None
    member = w.users[target]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(member.id))
    w.acted_as.add(IMPERSONATED)
    return await session_context(w.db, member, w.org_a)


@case("M-INT-030")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    with patch("app.services.integrations.imap.mailbox", _mailbox_open):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_imap_account(
                ctx, credential=_imap(), label="Mail", for_organization=False
            )
        )


@case("M-INT-031")
async def _(w: World) -> Outcome:
    ctx = await w.setup_ctx("P-MEMBER")
    await w.remove("P-MEMBER")
    w.acted_as.add("P-MEMBER")
    with patch("app.services.integrations.imap.mailbox", _mailbox_open):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_imap_account(
                ctx, credential=_imap(), label="Mail", for_organization=False
            )
        )


@case("M-INT-032")
async def _(w: World) -> Outcome:
    ctx = await _impersonated(w)
    with patch("app.services.integrations.imap.mailbox", _mailbox_open):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_imap_account(
                ctx, credential=_imap(), label="Mail", for_organization=False
            )
        )


def _odoo() -> OdooCredential:
    return OdooCredential(
        origin="https://erp.example.com", database="company", api_key=SecretStr("key")
    )


@case("M-INT-033")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    with patch("app.services.integrations.odoo.identify", new=AsyncMock()):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_odoo_account(
                ctx, credential=_odoo(), label="ERP", write=False, for_organization=False
            )
        )


@case("M-INT-034")
async def _(w: World) -> Outcome:
    ctx = await w.setup_ctx("P-MEMBER")
    await w.remove("P-MEMBER")
    w.acted_as.add("P-MEMBER")
    with patch("app.services.integrations.odoo.identify", new=AsyncMock()):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_odoo_account(
                ctx, credential=_odoo(), label="ERP", write=False, for_organization=False
            )
        )


@case("M-INT-035")
async def _(w: World) -> Outcome:
    ctx = await _impersonated(w)
    with patch("app.services.integrations.odoo.identify", new=AsyncMock()):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_odoo_account(
                ctx, credential=_odoo(), label="ERP", write=False, for_organization=False
            )
        )


async def _slack_token(w: World, ctx: Principal) -> Outcome:
    identified = AsyncMock(return_value=("Workspace / Bot", ["channels:history"]))
    with patch("app.services.mcp_connection.slack_oauth.identify", new=identified):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_slack_token(
                ctx, token=SecretStr("xoxb-private"), label="Slack", for_organization=False
            )
        )


@case("M-INT-036")
async def _(w: World) -> Outcome:
    return await _slack_token(w, await w.ctx("P-MEMBER"))


@case("M-INT-037")
async def _(w: World) -> Outcome:
    ctx = await w.setup_ctx("P-MEMBER")
    await w.remove("P-MEMBER")
    w.acted_as.add("P-MEMBER")
    return await _slack_token(w, ctx)


@case("M-INT-038")
async def _(w: World) -> Outcome:
    return await _slack_token(w, await _impersonated(w))


@case("M-INT-039")
async def _(w: World) -> Outcome:
    ctx = await _impersonated(w)
    return await outcome(
        lambda: McpConnectionService(w.db).account_start(
            ctx, for_organization=False, browser_nonce=BROWSER, provider="google"
        )
    )


@case("M-INT-040")
async def _(w: World) -> Outcome:
    ctx = await _impersonated(w)
    return await outcome(
        lambda: McpConnectionService(w.db).connect_application_account(
            ctx,
            provider="google",
            secret_id=uuid.uuid4(),
            subject=None,
            products=["gmail"],
            write=False,
            label="",
            for_organization=False,
        )
    )


async def _reconnect_org_imap(w: World, principal: str) -> Outcome:
    row = await _org_account(w, catalog_key="imap")
    await mcp_connection_repo.update(w.db, db_connection=row, update_data={"auth_type": "imap"})
    ctx = await w.ctx(principal)
    with patch("app.services.integrations.imap.mailbox", _mailbox_open):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_imap_account(
                ctx,
                credential=_imap(),
                label="Mail",
                for_organization=True,
                connection_id=row.id,
            )
        )


@case("M-INT-041")
async def _(w: World) -> Outcome:
    return await _reconnect_org_imap(w, "P-ADMIN")


@case("M-INT-042")
async def _(w: World) -> Outcome:
    return await _reconnect_org_imap(w, "P-BUILDER")


class _PendingStates:
    """The calls the Dropbox flow makes of Redis, kept in memory."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(self, key: str, value: str, ttl: int | None = None, nx: bool = False) -> bool:
        self.values[key] = value
        return True

    async def getdel(self, key: str) -> str | None:
        return self.values.pop(key, None)

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete_if_equals(self, key: str, value: str) -> bool:
        if self.values.get(key) != value:
            return False
        del self.values[key]
        return True


@contextmanager
def _undo_closed() -> Generator[None]:
    """The hold queues an undo that would revoke the grant at Dropbox; close it unrun."""
    undone: list[Coroutine[object, object, None]] = []

    def set_aside(_session: object, coro: Coroutine[object, object, None], *, name: str) -> None:
        undone.append(coro)

    try:
        with patch("app.services.dropbox_authorization.spawn_after_rollback", new=set_aside):
            yield
    finally:
        for coro in undone:
            coro.close()


async def _started(
    w: World,
) -> tuple[DropboxAuthorizationService, DropboxAccount, _PendingStates, str, str]:
    """A new credential P-MEMBER has started: the service, the fake account, state and code."""
    account = DropboxAccount()
    pending = _PendingStates()
    service = DropboxAuthorizationService(
        w.db,
        cast(RedisClient, pending),
        oauth_factory=lambda: DropboxOAuth(httpx.MockTransport(account.handler)),
    )
    url = await service.start_create(
        await w.setup_ctx("P-MEMBER"),
        browser_nonce=BROWSER,
        app_key=APP_KEY,
        app_secret=SecretStr(APP_SECRET),
        name=f"Dropbox {uuid.uuid4().hex[:6]}",
        description=None,
        visibility=PRIVATE,
    )
    query = parse_qs(urlsplit(url).query)
    account.issue_code("the-code", query["code_challenge"][0])
    return service, account, pending, query["state"][0], "the-code"


async def _held(
    w: World,
) -> tuple[DropboxAuthorizationService, DropboxAccount, _PendingStates, str, str]:
    """The grant P-MEMBER's started authorization left on hold: the handle and the hold id."""
    service, account, pending, state, code = await _started(w)
    ctx = await w.setup_ctx("P-MEMBER")
    with _undo_closed():
        result = await service.complete(ctx, state=state, code=code, browser_nonce=BROWSER)
    assert result.hold is not None
    return (
        service,
        account,
        pending,
        result.hold,
        (await service.held(ctx, handle=result.hold)).hold_id,
    )


async def _saved(
    w: World,
    service: DropboxAuthorizationService,
    ctx: Principal,
    *,
    handle: str,
    hold_id: str,
) -> Outcome:
    with _undo_closed():
        return await outcome(
            lambda: service.create_from_hold(
                ctx,
                handle=handle,
                hold_id=hold_id,
                name=f"Saved {uuid.uuid4().hex[:6]}",
                description=None,
                visibility=PRIVATE,
            ),
            refused_by="expired",
        )


@case("M-INT-043")
async def _(w: World) -> Outcome:
    account = DropboxAccount()
    service = DropboxAuthorizationService(
        w.db,
        cast(RedisClient, _PendingStates()),
        oauth_factory=lambda: DropboxOAuth(httpx.MockTransport(account.handler)),
    )
    ctx = await w.ctx("P-MEMBER")
    return await outcome(
        lambda: service.start_create(
            ctx,
            browser_nonce=BROWSER,
            app_key=APP_KEY,
            app_secret=SecretStr(APP_SECRET),
            name=f"Dropbox {uuid.uuid4().hex[:6]}",
            description=None,
            visibility=PRIVATE,
        )
    )


@case("M-INT-044")
async def _(w: World) -> Outcome:
    account = DropboxAccount()
    service = DropboxAuthorizationService(
        w.db,
        cast(RedisClient, _PendingStates()),
        oauth_factory=lambda: DropboxOAuth(httpx.MockTransport(account.handler)),
    )
    ctx = await _impersonated(w)
    return await outcome(
        lambda: service.start_create(
            ctx,
            browser_nonce=BROWSER,
            app_key=APP_KEY,
            app_secret=SecretStr(APP_SECRET),
            name=f"Dropbox {uuid.uuid4().hex[:6]}",
            description=None,
            visibility=PRIVATE,
        )
    )


@case("M-INT-045")
async def _(w: World) -> Outcome:
    service, _, _, handle, hold_id = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    return await _saved(w, service, ctx, handle=handle, hold_id=hold_id)


@case("M-INT-046")
async def _(w: World) -> Outcome:
    service, _, _, handle, _hold_id = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    return await _saved(w, service, ctx, handle=handle, hold_id="x" * 16)


@case("M-INT-047")
async def _(w: World) -> Outcome:
    service, _, _, handle, hold_id = await _held(w)
    ctx = await w.ctx("P-OWNER")
    return await _saved(w, service, ctx, handle=handle, hold_id=hold_id)


@case("M-INT-048")
async def _(w: World) -> Outcome:
    service, _, _, handle, hold_id = await _held(w)
    ctx = await _impersonated(w)
    return await _saved(w, service, ctx, handle=handle, hold_id=hold_id)


@case("M-INT-049")
async def _(w: World) -> Outcome:
    service, _, _, handle, _ = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: service.held(ctx, handle=handle))


@case("M-INT-050")
async def _(w: World) -> Outcome:
    service, _, _, _, _ = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: service.held(ctx, handle="w" * 43))


@case("M-INT-051")
async def _(w: World) -> Outcome:
    service, account, pending, handle, hold_id = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    await service.discard_hold(ctx, handle=handle, hold_id="x" * 16)
    kept = bool(pending.values) and not any(
        r.url.path.endswith("token/revoke") for r in account.requests
    )
    return await outcome(lambda: _left_in_place(kept))


async def _left_in_place(kept: bool) -> object:
    return FILTERED_OUT if kept else object()


@case("M-INT-052")
async def _(w: World) -> Outcome:
    service, account, pending, handle, hold_id = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    await service.discard_hold(ctx, handle=handle, hold_id=hold_id)
    assert not pending.values
    assert any(r.url.path.endswith("token/revoke") for r in account.requests)
    return await outcome(lambda: _left_in_place(False))


async def _managed_account_start(w: World, ctx: Principal) -> Outcome:
    from app.services.integrations import bridge

    started = AsyncMock(
        return_value=bridge.BridgeStart(
            authorization_url="https://accounts.google.com/o/oauth2/v2/auth?state=bridged",
            client_id="shared-app",
        )
    )
    with (
        patch.object(bridge, "start", new=started),
        patch("app.services.mcp_connection.settings.OAUTH_BRIDGE_URL", "https://bridge.example"),
    ):
        return await outcome(
            lambda: McpConnectionService(w.db).account_start(
                ctx,
                for_organization=False,
                browser_nonce=BROWSER,
                credentials_source="agenticos",
                provider="google",
                products=["gmail"],
            )
        )


@case("M-INT-053")
async def _(w: World) -> Outcome:
    return await _managed_account_start(w, await w.ctx("P-MEMBER"))


@case("M-INT-054")
async def _(w: World) -> Outcome:
    ctx = await w.setup_ctx("P-MEMBER")
    await w.remove("P-MEMBER")
    w.acted_as.add("P-MEMBER")
    return await _managed_account_start(w, ctx)


@case("M-INT-055")
async def _(w: World) -> Outcome:
    row = await _org_account(w, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    w.acted_as.add("P-OWNER")
    with patch.object(
        McpConnectionService, "integration_access_token", new=AsyncMock(return_value=None)
    ):
        return await outcome(
            lambda: IntegrationService(w.db).source_token(
                organization_id=w.org_a.id, connection_id=row.id, provider="google"
            )
        )


@case("M-INT-056")
async def _(w: World) -> Outcome:
    account = DropboxAccount()
    service = DropboxAuthorizationService(
        w.db,
        cast(RedisClient, _PendingStates()),
        oauth_factory=lambda: DropboxOAuth(httpx.MockTransport(account.handler)),
    )
    ctx = await _impersonated(w)
    return await outcome(lambda: service.start_reconnect(ctx, uuid.uuid4(), BROWSER))


@case("M-INT-057")
async def _(w: World) -> Outcome:
    service, _, _, _handle, hold_id = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    return await _saved(w, service, ctx, handle="w" * 43, hold_id=hold_id)


@case("M-INT-058")
async def _(w: World) -> Outcome:
    service, account, pending, _handle, hold_id = await _held(w)
    ctx = await w.ctx("P-MEMBER")
    await service.discard_hold(ctx, handle="w" * 43, hold_id=hold_id)
    kept = bool(pending.values) and not any(
        r.url.path.endswith("token/revoke") for r in account.requests
    )
    return await outcome(lambda: _left_in_place(kept))


@case("M-INT-059")
async def _(w: World) -> Outcome:
    row = await _org_account(w, catalog_key="microsoft")
    return await _selected(
        w, "P-OWNER", AccountSelection(account="organization", connection_id=row.id)
    )


@case("M-INT-060")
async def _(w: World) -> Outcome:
    row = await _org_account(
        w, scopes=["https://www.googleapis.com/auth/drive.readonly"], visibility=PRIVATE
    )
    await w.grant("mcp_connection", row.id, "P-BUILDER", GrantLevel.USE)
    # What saving the source asks, once: the builder may bind the account.
    await authority.authorize(w.db, row, await w.setup_ctx("P-BUILDER"))
    revoked = await resource_grant_repo.revoke(
        w.db,
        organization_id=w.org_a.id,
        subject_user_id=w.users["P-BUILDER"].id,
        resource_type="mcp_connection",
        resource_id=row.id,
    )
    assert revoked, "the grant was not there to remove"
    # The same question asked now is refused, so what follows runs on authority nobody holds.
    with pytest.raises(AuthorizationError):
        await authority.authorize(w.db, row, await w.setup_ctx("P-BUILDER"))
    w.acted_as.add("P-BUILDER")
    token = SecretStr("access-token")
    with patch.object(
        McpConnectionService, "integration_access_token", new=AsyncMock(return_value=token)
    ):
        # F-971: sync acts as the source's creator and re-asks authorize.
        return await outcome(
            lambda: IntegrationService(w.db).source_token(
                organization_id=w.org_a.id,
                connection_id=row.id,
                provider="google",
                person_id=w.users["P-BUILDER"].id,
            )
        )


async def _gcp_secret(w: World, owner: str) -> OrganizationSecret:
    """`owner`'s own service-account credential in the vault, private to them."""
    row = OrganizationSecret(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        name=f"service account {uuid.uuid4().hex[:6]}",
        purpose=SecretKind.GCP_SERVICE_ACCOUNT.value,
        visibility="private",
        owner_user_id=w.users[owner].id,
        created_by_user_id=w.users[owner].id,
        kind=SecretKind.GCP_SERVICE_ACCOUNT.value,
        sealed_secret="sealed",
    )
    w.db.add(row)
    await w.db.flush()
    return row


@case("M-INT-061")
async def _(w: World) -> Outcome:
    secret = await _gcp_secret(w, "P-ADMIN")
    ctx = await w.setup_ctx("P-ADMIN")
    await w.remove("P-ADMIN")
    w.acted_as.add("P-ADMIN")
    grant = AsyncMock(return_value=SecretStr("provider-access-token"))
    with patch.object(OrganizationSecretService, "integration_token", new=grant):
        return await outcome(
            lambda: McpConnectionService(w.db).connect_application_account(
                ctx,
                provider="google",
                secret_id=secret.id,
                subject="mailbox@example.com",
                products=["gmail"],
                write=False,
                label="Mail",
                for_organization=False,
            )
        )


@case("M-INT-062")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    return await outcome(
        lambda: McpConnectionService(w.db).publish_template(ctx, "desk", None, "missing")
    )


@case("M-INT-063")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-BUILDER")
    return await outcome(
        lambda: McpConnectionService(w.db).publish_template(ctx, "desk", None, "missing")
    )


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_integrations_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in integrations.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
