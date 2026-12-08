"""The API keys characterization matrix, `docs/plans/authz/m0/matrices/api_keys.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the rows the
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.

Every key here is issued the way production issues it: a person's key through
`ApiKeyService.create` (or `POST /api-keys`), a run's internal key through
`ApiKeyService.issue_for_run` over the person's own session context, and both are
presented to the real app over HTTP. An issuer's setup (their session context,
a demotion, a revocation) is not an actor and is not recorded; the key or the
person presenting the request is.

No case reaches a model or an external network.
"""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.audience import RunAudience
from app.core.exceptions import AuthorizationError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.api_key import ApiKey
from app.db.models.project import Project
from app.db.models.resource_grant import Visibility
from app.schemas.api_key import ApiKeyCreate
from app.services import agent_runner
from app.services.access import publisher_context
from app.services.api_key import ApiKeyService, api_key_prefix, job_context
from app.services.oauth_server import OAuthServerService
from app.services.run_project_workspace import ProjectRunAuthority
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    Outcome,
    World,
    outcome,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE = Visibility.PRIVATE

MATRIX = authz_matrix.load("api_keys")
SETUPS, case = authz_matrix.registry()


async def _issue(w: World, principal: str, *scopes: Perm) -> tuple[str, UUID]:
    """A key `principal` issues for `scopes`, through the service the console calls."""
    created = await ApiKeyService(w.db).create(
        await w.setup_ctx(principal), ApiKeyCreate(name=f"{principal} key", scopes=list(scopes))
    )
    return created.key, created.id


async def _row(w: World, raw: str) -> ApiKey:
    found = await w.db.execute(select(ApiKey).where(ApiKey.prefix == api_key_prefix(raw)))
    return found.scalar_one()


async def _expire(w: World, raw: str) -> None:
    row = await _row(w, raw)
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await w.db.flush()


async def _listed(w: World, principal: str, key_id: UUID, control: UUID) -> Outcome:
    """Whether `principal`'s key listing shows `key_id`, against a control it must show."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        answer = await ApiKeyService(w.db).list_keys(ctx)
        listed = {item.id for item in answer.items}
        assert control in listed, "the listing left out its control row"
        return answer if key_id in listed else FILTERED_OUT

    return await outcome(listing)


async def _revoke(w: World, principal: str, key_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: ApiKeyService(w.db).revoke(ctx, key_id))


async def _key_ctx(w: World, principal: str, raw: str) -> AuthContext:
    """The context a run started with key `raw` carries, as `context_for_key` builds it."""
    key = await _row(w, raw)
    w.acted_as.add(principal)
    return await ApiKeyService(w.db).context_for_key(key.id, organization_id=w.org_a.id)


async def _refused_with(call: Callable[[], Awaitable[object]], text: str) -> Outcome:
    """`call`'s outcome; an authorization refusal has to carry `text`, so it is this rule's."""

    async def named() -> object:
        try:
            return await call()
        except AuthorizationError as refusal:
            assert text in refusal.message, f"refused for another reason: {refusal.message}"
            raise

    return await outcome(named)


async def _delegate_check(
    w: World, ctx: AuthContext, agent_id: UUID, refused_text: str | None = None
) -> Outcome:
    """The run's per-call check of a delegate found in the interactive catalog.

    `get_db_context` opens a session of its own that cannot see the test's
    uncommitted rows, so it is pointed at the test's session.
    """

    @asynccontextmanager
    async def same_session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    check = agent_runner._catalog_delegate_access(ctx, agent_id)
    with patch.object(agent_runner, "get_db_context", same_session):
        if refused_text is None:
            return await outcome(check)
        return await _refused_with(check, refused_text)


async def _project(w: World, owner: str) -> Project:
    """A private project `owner` owns in org A."""
    row = Project(
        id=uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.users[owner].id,
        name=f"Project {uuid4().hex[:6]}",
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _project_access(
    w: World,
    ctx: AuthContext,
    project: Project,
    *,
    granted: frozenset[str] = frozenset({"projects:read"}),
    refused_text: str | None = None,
) -> Outcome:
    """A run's project tool reaching `project`, through `ProjectRunAuthority.project`."""
    authority = ProjectRunAuthority(
        ctx=ctx, audience=RunAudience(user_id=ctx.user_id), granted_scopes=granted
    )

    async def reach() -> object:
        return await authority.project(w.db, project.id)

    if refused_text is None:
        return await outcome(reach)
    return await _refused_with(reach, refused_text)


async def _consent_request(w: World) -> UUID:
    """A pending consent request, as `/authorize` leaves it for the console page."""
    service = OAuthServerService(w.db)
    client_id = f"client-{uuid4().hex[:8]}"
    await service.register(client_id, {})
    url = await service.start(
        client_id,
        {
            "redirect_uri": "http://localhost/callback",
            "code_challenge": "c" * 43,
            "redirect_uri_provided_explicitly": True,
            "state": "s",
        },
    )
    return UUID(url.rsplit("=", 1)[1])


async def _connect(w: World, principal: str) -> UUID:
    """An application `principal` connected in org A, through consent; the grant's ID."""
    service = OAuthServerService(w.db)
    before = {item.id for item in (await service.list_grants(await w.setup_ctx("P-OWNER"))).items}
    ctx = await w.setup_ctx(principal)
    await service.approve(ctx, await _consent_request(w), [Perm.AGENTS_VIEW])
    after = (await service.list_grants(await w.setup_ctx("P-OWNER"))).items
    return next(item.id for item in after if item.id not in before)


async def _grants_listed(w: World, principal: str, grant_id: UUID, control: UUID) -> Outcome:
    """Whether `principal`'s connected-applications list shows `grant_id`, against a control."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        answer = await OAuthServerService(w.db).list_grants(ctx)
        listed = {item.id for item in answer.items}
        assert control in listed, "the listing left out its control row"
        return answer if grant_id in listed else FILTERED_OUT

    return await outcome(listing)


async def _disconnect(w: World, principal: str, grant_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: OAuthServerService(w.db).disconnect(ctx, grant_id))


_EDIT_BODY = {"categories": ["support"], "tags": []}
_CREATE_BODY = {"name": "script", "scopes": ["agents:view"]}


@case("M-KEY-001")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-MEMBER", "POST", "/api-keys", json=_CREATE_BODY))


@case("M-KEY-002")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-VIEWER", "POST", "/api-keys", json=_CREATE_BODY))


@case("M-KEY-003")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-KEY-FULL", "POST", "/api-keys", json=_CREATE_BODY))


@case("M-KEY-004")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-NON-MEMBER", "POST", "/api-keys", json=_CREATE_BODY))


@case("M-KEY-005")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: w.call("P-APP-ADMIN-NON-MEMBER", "POST", "/api-keys", json=_CREATE_BODY)
    )


@case("M-KEY-006")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-DEACTIVATED", "POST", "/api-keys", json=_CREATE_BODY))


@case("M-KEY-007")
async def _(w: World) -> Outcome:
    token = await w.impersonate()
    return await outcome(
        lambda: w.present("P-IMPERSONATED", token, "POST", "/api-keys", json=_CREATE_BODY)
    )


@case("M-KEY-008")
async def _(w: World) -> Outcome:
    body = {"name": "script", "scopes": [Perm.RUNS_VIEW.value]}
    return await outcome(lambda: w.call("P-APP-ADMIN-MEMBER", "POST", "/api-keys", json=body))


@case("M-KEY-009")
async def _(w: World) -> Outcome:
    raw, _ = await _issue(w, "P-APP-ADMIN-MEMBER", Perm.RUNS_VIEW)
    return await outcome(lambda: w.present("P-KEY-APP-ADMIN", raw, "GET", "/runs", org=None))


@case("M-KEY-010")
async def _(w: World) -> Outcome:
    _, builders = await _issue(w, "P-BUILDER", Perm.AGENTS_VIEW)
    mine = (await _row(w, w.keys["P-KEY-FULL"])).id
    return await _listed(w, "P-MEMBER", builders, control=mine)


@case("M-KEY-011")
async def _(w: World) -> Outcome:
    _, admins = await _issue(w, "P-ADMIN", Perm.AGENTS_VIEW)
    members = (await _row(w, w.keys["P-KEY-FULL"])).id
    return await _listed(w, "P-ADMIN", members, control=admins)


@case("M-KEY-012")
async def _(w: World) -> Outcome:
    _, theirs = await _issue(w, "P-OTHER-ORG-OWNER", Perm.AGENTS_VIEW)
    members = (await _row(w, w.keys["P-KEY-FULL"])).id
    return await _listed(w, "P-OTHER-ORG-OWNER", members, control=theirs)


@case("M-KEY-013")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-KEY-READONLY", "GET", "/api-keys"))


@case("M-KEY-014")
async def _(w: World) -> Outcome:
    raw = await w.run_key()
    return await outcome(lambda: w.present("P-KEY-INTERNAL", raw, "GET", "/api-keys", org=None))


@case("M-KEY-015")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    return await _revoke(w, "P-MEMBER", key.id)


@case("M-KEY-016")
async def _(w: World) -> Outcome:
    _, builders = await _issue(w, "P-BUILDER", Perm.AGENTS_VIEW)
    return await _revoke(w, "P-MEMBER", builders)


@case("M-KEY-017")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    return await _revoke(w, "P-ADMIN", key.id)


@case("M-KEY-018")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    return await _revoke(w, "P-OTHER-ORG-OWNER", key.id)


@case("M-KEY-019")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    return await outcome(lambda: w.call("P-KEY-FULL", "DELETE", f"/api-keys/{key.id}"))


@case("M-KEY-020")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    return await _revoke(w, "P-APP-ADMIN-MEMBER", key.id)


@case("M-KEY-021")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-KEY-READONLY", "GET", f"/orgs/{w.org_a.id}/members"))


@case("M-KEY-022")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-KEY-READONLY", "GET", f"/orgs/{w.org_b.id}/members"))


@case("M-KEY-023")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    await w.set_role("P-MEMBER", OrgRoleName.VIEWER)
    return await outcome(
        lambda: w.call("P-KEY-FULL", "PATCH", f"/agents/{agent.id}/metadata", json=_EDIT_BODY)
    )


@case("M-KEY-024")
async def _(w: World) -> Outcome:
    await w.set_role("P-MEMBER", OrgRoleName.BUILDER)
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/runs"))


@case("M-KEY-025")
async def _(w: World) -> Outcome:
    await w.remove("P-MEMBER")
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/me/permissions"))


@case("M-KEY-026")
async def _(w: World) -> Outcome:
    w.users["P-MEMBER"].is_active = False
    await w.db.flush()
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/me/permissions"))


@case("M-KEY-027")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    await ApiKeyService(w.db).revoke(await w.setup_ctx("P-MEMBER"), key.id)
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/me/permissions"))


@case("M-KEY-028")
async def _(w: World) -> Outcome:
    await _expire(w, w.keys["P-KEY-FULL"])
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/me/permissions"))


@case("M-KEY-029")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", f"/agents/{agent.id}/environments"))


@case("M-KEY-030")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    raw = await w.run_key()
    return await outcome(
        lambda: w.present(
            "P-KEY-INTERNAL", raw, "GET", f"/agents/{agent.id}/environments", org=None
        )
    )


@case("M-KEY-031")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    raw = await w.run_key(reporting_only=True)
    return await outcome(
        lambda: w.present("P-KEY-INTERNAL", raw, "GET", f"/agents/{agent.id}/card", org=None)
    )


@case("M-KEY-032")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    raw = await w.run_key()
    await w.set_role("P-MEMBER", OrgRoleName.VIEWER)
    path = f"/agents/{agent.id}/metadata"
    return await outcome(
        lambda: w.present("P-KEY-INTERNAL", raw, "PATCH", path, json=_EDIT_BODY, org=None)
    )


@case("M-KEY-033")
async def _(w: World) -> Outcome:
    raw = await w.run_key()
    await _expire(w, raw)
    key = await _row(w, raw)
    w.acted_as.add("P-KEY-INTERNAL")
    return await outcome(
        lambda: ApiKeyService(w.db).context_for_key(key.id, organization_id=w.org_a.id)
    )


@case("M-KEY-034")
async def _(w: World) -> Outcome:
    raw = await w.run_key()
    await _expire(w, raw)
    return await outcome(
        lambda: w.present("P-KEY-INTERNAL", raw, "GET", "/me/permissions", org=None)
    )


@case("M-KEY-035")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    await ApiKeyService(w.db).revoke(await w.setup_ctx("P-MEMBER"), key.id)
    w.acted_as.add("P-KEY-FULL")
    return await outcome(
        lambda: job_context(
            w.db, organization_id=w.org_a.id, user_id=key.user_id, api_key_id=key.id
        )
    )


@case("M-KEY-036")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await _delegate_check(w, await w.ctx("P-MEMBER"), agent.id)


@case("M-KEY-037")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    ctx = await w.ctx("P-MEMBER")
    await w.set_role("P-MEMBER", OrgRoleName.ADMIN)
    return await _delegate_check(w, ctx, agent.id, "authority changed")


@case("M-KEY-038")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    ctx = await w.ctx("P-MEMBER")
    await w.remove("P-MEMBER")
    return await _delegate_check(w, ctx, agent.id, "no longer active")


@case("M-KEY-039")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE, published=False)
    return await _delegate_check(w, await w.ctx("P-MEMBER"), agent.id, "no longer published")


@case("M-KEY-040")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    ctx = await _key_ctx(w, "P-KEY-FULL", w.keys["P-KEY-FULL"])
    return await _delegate_check(w, ctx, agent.id)


@case("M-KEY-041")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    raw, _ = await _issue(w, "P-APP-ADMIN-MEMBER", Perm.AGENTS_RUN)
    ctx = await _key_ctx(w, "P-KEY-APP-ADMIN", raw)
    return await _delegate_check(w, ctx, agent.id)


@case("M-KEY-042")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    ctx = await _key_ctx(w, "P-KEY-READONLY", w.keys["P-KEY-READONLY"])
    return await _delegate_check(w, ctx, agent.id)


@case("M-KEY-043")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-MEMBER")
    return await _project_access(w, await w.ctx("P-MEMBER"), project)


@case("M-KEY-044")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-BUILDER")
    ctx = await _key_ctx(w, "P-KEY-FULL", w.keys["P-KEY-FULL"])
    return await _project_access(w, ctx, project)


@case("M-KEY-045")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-MEMBER")
    raw, _ = await _issue(w, "P-APP-ADMIN-MEMBER", Perm.PROJECTS_USE)
    ctx = await _key_ctx(w, "P-KEY-APP-ADMIN", raw)
    return await _project_access(w, ctx, project)


@case("M-KEY-046")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-MEMBER")
    ctx = await w.ctx("P-MEMBER")
    await w.remove("P-MEMBER")
    return await _project_access(w, ctx, project, refused_text="no longer active")


@case("M-KEY-047")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-MEMBER")
    ctx = await _key_ctx(w, "P-KEY-FULL", w.keys["P-KEY-FULL"])
    key = await _row(w, w.keys["P-KEY-FULL"])
    await ApiKeyService(w.db).revoke(await w.setup_ctx("P-MEMBER"), key.id)
    return await _project_access(w, ctx, project)


@case("M-KEY-048")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-BUILDER")
    w.acted_as.add("P-PUBLISHER")
    ctx = await publisher_context(
        w.db, organization_id=w.org_a.id, publisher_user_id=w.users["P-BUILDER"].id
    )
    return await _project_access(w, ctx, project, refused_text="connected organization member")


@case("M-KEY-049")
async def _(w: World) -> Outcome:
    project = await _project(w, "P-MEMBER")
    return await _project_access(
        w,
        await w.ctx("P-MEMBER"),
        project,
        granted=frozenset(),
        refused_text="disabled for this run",
    )


@case("M-KEY-050")
async def _(w: World) -> Outcome:
    theirs = await _connect(w, "P-BUILDER")
    mine = await _connect(w, "P-MEMBER")
    return await _grants_listed(w, "P-MEMBER", theirs, control=mine)


@case("M-KEY-051")
async def _(w: World) -> Outcome:
    members = await _connect(w, "P-MEMBER")
    admins = await _connect(w, "P-ADMIN")
    return await _grants_listed(w, "P-ADMIN", members, control=admins)


@case("M-KEY-052")
async def _(w: World) -> Outcome:
    return await _disconnect(w, "P-MEMBER", await _connect(w, "P-BUILDER"))


@case("M-KEY-053")
async def _(w: World) -> Outcome:
    return await _disconnect(w, "P-ADMIN", await _connect(w, "P-MEMBER"))


@case("M-KEY-054")
async def _(w: World) -> Outcome:
    return await _disconnect(w, "P-MEMBER", await _connect(w, "P-MEMBER"))


@case("M-KEY-055")
async def _(w: World) -> Outcome:
    request = await _consent_request(w)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(
        lambda: OAuthServerService(w.db).approve(ctx, request, [], deployment_admin=True)
    )


@case("M-KEY-056")
async def _(w: World) -> Outcome:
    request = await _consent_request(w)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    return await outcome(
        lambda: OAuthServerService(w.db).approve(ctx, request, [], deployment_admin=True)
    )


@case("M-KEY-057")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-MEMBER", "GET", "/api-keys/scopes"))


@case("M-KEY-058")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-VIEWER", "GET", "/api-keys/scopes"))


@case("M-KEY-059")
async def _(w: World) -> Outcome:
    async def catalog() -> object:
        response = await w.call("P-APP-ADMIN-MEMBER", "GET", "/api-keys/scopes")
        if response.is_success:
            assert Perm.RUNS_VIEW.value in response.json()["scopes"], (
                "the catalog no longer offers an app admin what their role lacks"
            )
        return response

    return await outcome(catalog)


@case("M-KEY-060")
async def _(w: World) -> Outcome:
    raw, _ = await _issue(w, "P-APP-ADMIN-MEMBER", Perm.RUNS_VIEW)
    return await outcome(
        lambda: w.present("P-KEY-APP-ADMIN", raw, "GET", "/users/me/preferences", org=None)
    )


@case("M-KEY-061")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/users/me/preferences"))


@case("M-KEY-062")
async def _(w: World) -> Outcome:
    ctx = await w.setup_ctx("P-VIEWER")
    assert not ctx.has(Perm.AGENTS_RUN), "a Viewer is expected to lack agents:run"
    return await outcome(lambda: w.call("P-VIEWER", "GET", "/users/me/preferences"))


@case("M-KEY-063")
async def _(w: World) -> Outcome:
    raw, _ = await _issue(w, "P-APP-ADMIN-MEMBER", Perm.RUNS_VIEW)
    return await outcome(
        lambda: w.present(
            "P-KEY-APP-ADMIN",
            raw,
            "PATCH",
            "/users/me/agent-context",
            json={"job_title": "Analyst"},
            org=None,
        )
    )


@case("M-KEY-064")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: w.call(
            "P-KEY-FULL", "PATCH", "/users/me/agent-context", json={"job_title": "Analyst"}
        )
    )


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_api_keys_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in api_keys.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
