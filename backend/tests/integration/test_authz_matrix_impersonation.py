"""The impersonation characterization matrix, `docs/plans/authz/m0/matrices/impersonation.yaml`.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module builds the rows a case
needs on the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.

P-IMPERSONATED is P-APP-ADMIN-NON-MEMBER acting as P-MEMBER, built the way
production builds it: `ImpersonationService.start` (the whole body of
`POST /admin/users/{id}/impersonate`) opens the session row and mints its token,
and the token is then presented to the real app, whose auth dependency binds it
to that row through `ImpersonationService.verify`. A service-level case runs the
same dependencies in the test's own context - `verify`, then
`get_active_organization` and `get_auth_context` - so `current_impersonator()`
is set exactly as it is inside an impersonated request.

No case reaches a model or the network: an MCP connection is saved with a
literal public address, which the SSRF check reads without resolving, and nothing
probes it.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from app.core.config import settings
from app.core.permissions import AuthContext, Perm
from app.core.security import verify_token
from app.db.models.agent_run import ApprovalStatus, ToolApproval
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.resource_grant import Visibility
from app.repositories import agent_run_repo
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService
from app.services.impersonation import ImpersonationService
from app.services.session import SessionService
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome, session_context

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ADMIN = "P-APP-ADMIN-NON-MEMBER"
TARGET = "P-MEMBER"
IMPERSONATED = "P-IMPERSONATED"
ORG = Visibility.ORG

MATRIX = authz_matrix.load("impersonation")
SETUPS, case = authz_matrix.registry()


async def _impersonate(w: World) -> str:
    """Open an impersonation of P-MEMBER by the app admin; its access token.

    The admin is not recorded as an actor: starting is the setup, acting under it
    is the case.
    """
    started = await ImpersonationService(w.db).start(
        admin=w.users[ADMIN], target_id=w.users[TARGET].id, ip_address=None, user_agent=None
    )
    return started.access_token


async def _as_impersonated(
    w: World, method: str, path: str, *, json: object | None = None, token: str | None = None
) -> httpx.Response:
    """One request through the real app on an impersonation token, in org A."""
    token = token or await _impersonate(w)
    w.acted_as.add(IMPERSONATED)
    headers = {"Authorization": f"Bearer {token}", "X-Organization-Id": str(w.org_a.id)}
    async with w._http() as http:
        return await http.request(
            method, f"{settings.API_V1_STR}{path}", headers=headers, json=json
        )


async def _impersonated_ctx(w: World) -> AuthContext:
    """P-IMPERSONATED's context from the request dependencies, with the impersonation bound.

    `get_current_user` calls `ImpersonationService.verify` on the token, which
    sets `current_impersonator()` for the rest of the request; the context itself
    then comes from `get_active_organization` and `get_auth_context` over the
    target's rows, as for any session.
    """
    token = await _impersonate(w)
    payload = verify_token(token)
    assert payload is not None
    member = w.users[TARGET]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(member.id))
    w.acted_as.add(IMPERSONATED)
    return await session_context(w.db, member, w.org_a)


async def _member_ctx_for_setup(w: World) -> AuthContext:
    """P-MEMBER's context for building rows, not recorded as an actor."""
    return await session_context(w.db, w.users[TARGET], w.org_a)


async def _own_pending_platform_call(w: World) -> uuid.UUID:
    """A pending platform call that always asks, parked by a run P-MEMBER started."""
    agent = await w.agent(TARGET, ORG)
    run = await agent_run_repo.create_run(
        w.db,
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=w.users[TARGET].id,
        conversation_id=None,
        surface="web",
        model_label=None,
        started_at=datetime.now(UTC),
    )
    approval = ToolApproval(
        organization_id=w.org_a.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id="agenticos_create_agent",
        tool_args={},
        status=ApprovalStatus.PENDING.value,
        always_asks=True,
        platform_call=True,
    )
    w.db.add(approval)
    await w.db.flush()
    return approval.id


def _approvals_listing(approval_id: uuid.UUID, response: httpx.Response) -> object:
    if not response.is_success:
        return response
    listed = {item["id"] for item in response.json()["items"]}
    return response if str(approval_id) in listed else FILTERED_OUT


async def _member_routine(w: World) -> AgentTrigger:
    """A routine P-MEMBER created on an agent of their own."""
    agent = await w.agent(TARGET, ORG)
    trigger = AgentTrigger(
        organization_id=w.org_a.id,
        agent_id=agent.id,
        created_by_user_id=w.users[TARGET].id,
        prompt="Report",
        interval_seconds=300,
        next_fire_at=datetime.now(UTC),
    )
    w.db.add(trigger)
    await w.db.flush()
    return trigger


@case("M-IMP-001")
async def _(w: World) -> Outcome:
    member = w.users[TARGET]
    return await outcome(
        lambda: w.call(ADMIN, "POST", f"/admin/users/{member.id}/impersonate", org=None)
    )


@case("M-IMP-002")
async def _(w: World) -> Outcome:
    member = w.users[TARGET]
    return await outcome(lambda: w.call("P-OWNER", "POST", f"/admin/users/{member.id}/impersonate"))


@case("M-IMP-003")
async def _(w: World) -> Outcome:
    member = w.users[TARGET]
    return await outcome(
        lambda: w.call("P-APP-ADMIN-MEMBER", "POST", f"/admin/users/{member.id}/impersonate")
    )


@case("M-IMP-004")
async def _(w: World) -> Outcome:
    viewer = w.users["P-VIEWER"]
    return await outcome(
        lambda: _as_impersonated(w, "POST", f"/admin/users/{viewer.id}/impersonate")
    )


@case("M-IMP-005")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "DELETE", "/auth/impersonation"))


@case("M-IMP-006")
async def _(w: World) -> Outcome:
    token = await _impersonate(w)
    ended = await _as_impersonated(w, "DELETE", "/auth/impersonation", token=token)
    assert ended.status_code == 204
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-007")
async def _(w: World) -> Outcome:
    token = await _impersonate(w)
    w.users[ADMIN].is_app_admin = False
    await w.db.flush()
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-008")
async def _(w: World) -> Outcome:
    token = await _impersonate(w)
    w.users[ADMIN].is_active = False
    await w.db.flush()
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-009")
async def _(w: World) -> Outcome:
    token = await _impersonate(w)
    # The member signing out everywhere, as `DELETE /sessions` does it.
    await SessionService(w.db).logout_all_sessions(w.users[TARGET].id)
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-010")
async def _(w: World) -> Outcome:
    async def me() -> httpx.Response:
        response = await _as_impersonated(w, "GET", "/auth/me")
        body = response.json()
        assert body["id"] == str(w.users[TARGET].id)
        assert body["impersonation"]["impersonator"]["id"] == str(w.users[ADMIN].id)
        return response

    return await outcome(me)


@case("M-IMP-011")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", "/api-keys"))


@case("M-IMP-012")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", "/users/me/credentials"))


@case("M-IMP-013")
async def _(w: World) -> Outcome:
    body = {"name": "imp", "scopes": [Perm.AGENTS_VIEW.value]}
    return await outcome(lambda: _as_impersonated(w, "POST", "/api-keys", json=body))


@case("M-IMP-014")
async def _(w: World) -> Outcome:
    body = {"name": "own", "scopes": [Perm.AGENTS_VIEW.value]}
    return await outcome(lambda: w.call(TARGET, "POST", "/api-keys", json=body))


@case("M-IMP-015")
async def _(w: World) -> Outcome:
    ctx = await _impersonated_ctx(w)
    data = ApiKeyCreate(name="delegate", scopes=[Perm.MCP_PERSONAL_USE])
    return await outcome(lambda: ApiKeyService(w.db).create(ctx, data))


@case("M-IMP-016")
async def _(w: World) -> Outcome:
    ctx = await _impersonated_ctx(w)
    data = ApiKeyCreate(name="script", scopes=[Perm.AGENTS_VIEW])
    return await outcome(lambda: ApiKeyService(w.db).create(ctx, data))


@case("M-IMP-017")
async def _(w: World) -> Outcome:
    issuer = await _member_ctx_for_setup(w)
    created = await ApiKeyService(w.db).create(
        issuer, ApiKeyCreate(name="kept", scopes=[Perm.AGENTS_VIEW])
    )
    return await outcome(lambda: _as_impersonated(w, "DELETE", f"/api-keys/{created.id}"))


@case("M-IMP-018")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "POST", "/users/me/credentials/revoke"))


@case("M-IMP-019")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "POST", "/users/me/credentials/revoke"))


@case("M-IMP-020")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "POST", "/auth/pairing-codes"))


@case("M-IMP-021")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", "/personal-model-keys"))


@case("M-IMP-022")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "GET", "/personal-model-keys"))


@case("M-IMP-023")
async def _(w: World) -> Outcome:
    body = {"name": "tracker", "url": "https://8.8.8.8/mcp", "auth_token": "admin-own-token"}
    return await outcome(lambda: _as_impersonated(w, "POST", "/me/mcp-connections", json=body))


@case("M-IMP-024")
async def _(w: World) -> Outcome:
    body = {"name": "tracker", "url": "https://8.8.8.8/mcp"}
    return await outcome(lambda: _as_impersonated(w, "POST", "/me/mcp-connections", json=body))


@case("M-IMP-025")
async def _(w: World) -> Outcome:
    body = {"name": "tracker", "url": "https://8.8.8.8/mcp", "auth_token": "own-token"}
    return await outcome(lambda: w.call(TARGET, "POST", "/me/mcp-connections", json=body))


@case("M-IMP-026")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", "/notifications/destinations"))


@case("M-IMP-027")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "GET", "/notifications/destinations"))


@case("M-IMP-028")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "DELETE", f"/me/watches/{uuid.uuid4()}"))


@case("M-IMP-029")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "DELETE", f"/me/watches/{uuid.uuid4()}"))


@case("M-IMP-030")
async def _(w: World) -> Outcome:
    trigger = await _member_routine(w)
    path = f"/agents/{trigger.agent_id}/triggers/{trigger.id}/action-consents"
    return await outcome(lambda: _as_impersonated(w, "GET", path))


@case("M-IMP-031")
async def _(w: World) -> Outcome:
    trigger = await _member_routine(w)
    path = f"/agents/{trigger.agent_id}/triggers/{trigger.id}/sources"
    return await outcome(lambda: _as_impersonated(w, "GET", path))


@case("M-IMP-032")
async def _(w: World) -> Outcome:
    approval_id = await _own_pending_platform_call(w)

    async def listing() -> object:
        return _approvals_listing(approval_id, await w.call(TARGET, "GET", "/approvals"))

    return await outcome(listing)


@case("M-IMP-033")
async def _(w: World) -> Outcome:
    approval_id = await _own_pending_platform_call(w)

    async def listing() -> object:
        return _approvals_listing(approval_id, await _as_impersonated(w, "GET", "/approvals"))

    return await outcome(listing)


@case("M-IMP-034")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", f"/mcp-oauth/requests/{uuid.uuid4()}"))


@case("M-IMP-035")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "GET", f"/mcp-oauth/requests/{uuid.uuid4()}"))


@case("M-IMP-036")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", "/users/me/sidebar-promotions"))


@case("M-IMP-037")
async def _(w: World) -> Outcome:
    viewer = w.users["P-VIEWER"]
    path = f"/orgs/{w.org_a.id}/members/{viewer.id}"
    return await outcome(lambda: _as_impersonated(w, "PATCH", path, json={"role": "builder"}))


@case("M-IMP-038")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "POST", f"/orgs/{w.org_a.id}/leave"))


@case("M-IMP-039")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "GET", "/admin/users"))


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_impersonation_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    try:
        await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)
    finally:
        # A service-level case binds the impersonation in the test's own context,
        # as the auth dependency does in a request's; an ordinary token clears it.
        await ImpersonationService(authz_world.db).verify(payload={}, token="", subject="")


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in impersonation.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
