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
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.core.permissions import AuthContext, Perm
from app.core.security import create_access_token, verify_token
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.resource_grant import Visibility
from app.repositories import session_repo
from app.schemas.api_key import ApiKeyCreate
from app.services.agent_runner import AgentRunnerService
from app.services.api_key import ApiKeyService
from app.services.approvals import ApprovalService
from app.services.impersonation import ImpersonationService
from app.services.parked_runs import ParkedRunService
from app.services.session import SessionService, hash_token
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome, session_context
from tests.integration.test_authz_matrix_runs import (
    _also_parked,
    _continuation_jobs,
    _continued_on_the_server,
    _settled_by,
    _web_chat_parked,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ADMIN = "P-APP-ADMIN-NON-MEMBER"
TARGET = "P-MEMBER"
IMPERSONATED = "P-IMPERSONATED"
NESTED = "P-IMPERSONATED-APP-ADMIN"
ORG = Visibility.ORG

MATRIX = authz_matrix.load("impersonation")
SETUPS, case = authz_matrix.registry()


async def _as_impersonated(
    w: World, method: str, path: str, *, json: object | None = None, token: str | None = None
) -> httpx.Response:
    """One request through the real app on an impersonation token, in org A."""
    return await w.present(IMPERSONATED, token or await w.impersonate(), method, path, json=json)


async def _impersonated_ctx(w: World) -> AuthContext:
    """P-IMPERSONATED's context from the request dependencies, with the impersonation bound.

    `get_current_user` calls `ImpersonationService.verify` on the token, which
    sets `current_impersonator()` for the rest of the request; the context itself
    then comes from `get_active_organization` and `get_auth_context` over the
    target's rows, as for any session.
    """
    token = await w.impersonate()
    payload = verify_token(token)
    assert payload is not None
    member = w.users[TARGET]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(member.id))
    w.acted_as.add(IMPERSONATED)
    return await session_context(w.db, member, w.org_a)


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


@case("M-IMP-040")
async def _(w: World) -> Outcome:
    chain_token = await w.impersonate(target="P-APP-ADMIN-MEMBER")
    member = w.users[TARGET]

    async def nested() -> httpx.Response:
        response = await w.present(
            NESTED, chain_token, "POST", f"/admin/users/{member.id}/impersonate"
        )
        if response.is_success:
            body = response.json()
            first_human = str(w.users[ADMIN].id)
            # The chain keeps naming the human who started it, not the app admin one hop up.
            assert body["impersonated_by"] == first_human
            assert body["impersonated_user_id"] == str(member.id)
            claims = verify_token(body["access_token"])
            assert claims is not None
            assert claims["act"] == first_human
            row = await session_repo.get_by_id(w.db, uuid.UUID(body["session_id"]))
            assert row is not None
            assert row.impersonator_user_id == w.users[ADMIN].id
        return response

    return await outcome(nested)


@case("M-IMP-005")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _as_impersonated(w, "DELETE", "/auth/impersonation"))


@case("M-IMP-006")
async def _(w: World) -> Outcome:
    token = await w.impersonate()
    ended = await _as_impersonated(w, "DELETE", "/auth/impersonation", token=token)
    assert ended.status_code == 204
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-007")
async def _(w: World) -> Outcome:
    token = await w.impersonate()
    w.users[ADMIN].is_app_admin = False
    await w.db.flush()
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-008")
async def _(w: World) -> Outcome:
    token = await w.impersonate()
    w.users[ADMIN].is_active = False
    await w.db.flush()
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=token))


@case("M-IMP-009")
async def _(w: World) -> Outcome:
    token = await w.impersonate()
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
    issuer = await w.setup_ctx(TARGET)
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


async def _owner_checked(request: Awaitable[httpx.Response]) -> httpx.Response:
    """The response, once its refusal is shown to be the access review's own owner check."""
    response = await request
    assert "owner can review its access" in response.text, (
        f"refused for another reason: {response.status_code} {response.text}"
    )
    return response


@case("M-IMP-030")
async def _(w: World) -> Outcome:
    trigger = await _member_routine(w)
    path = f"/agents/{trigger.agent_id}/triggers/{trigger.id}/access"
    return await outcome(lambda: _owner_checked(_as_impersonated(w, "GET", path)))


@case("M-IMP-031")
async def _(w: World) -> Outcome:
    trigger = await _member_routine(w)
    path = f"/agents/{trigger.agent_id}/triggers/{trigger.id}/access"
    # The owner check runs before the review token is read, so any well-formed one will do.
    body = {"review_token": "0" * 64}
    return await outcome(lambda: _owner_checked(_as_impersonated(w, "PUT", path, json=body)))


@case("M-IMP-032")
async def _(w: World) -> Outcome:
    approval_id = (await w.parked(TARGET, "platform")).id

    async def listing() -> object:
        return _approvals_listing(approval_id, await w.call(TARGET, "GET", "/approvals"))

    return await outcome(listing)


@case("M-IMP-033")
async def _(w: World) -> Outcome:
    approval_id = (await w.parked(TARGET, "platform")).id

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


@case("M-IMP-041")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "GET", "/users/me/sidebar-promotions"))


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


@case("M-IMP-042")
async def _(w: World) -> Outcome:
    viewer = w.users["P-VIEWER"]
    path = f"/orgs/{w.org_a.id}/members/{viewer.id}"
    return await outcome(lambda: w.call(TARGET, "PATCH", path, json={"role": "builder"}))


@case("M-IMP-043")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call(TARGET, "GET", "/admin/users"))


async def _forged(w: World, *, act: str | None, sid: bool, expires: timedelta | None) -> str:
    """A signed access token for P-MEMBER that claims an impersonation the world never opened.

    Its `sid` is a real impersonation row (the one `World.impersonate` opens for
    P-APP-ADMIN-NON-MEMBER and P-MEMBER) unless `sid` is false; `act` and the
    expiry decide which one claim differs from the row's own token.
    """
    token = await w.impersonate()
    payload = verify_token(token)
    assert payload is not None
    return create_access_token(
        str(w.users[TARGET].id),
        expires,
        act=act,
        sid=payload["sid"] if sid else None,
    )


async def _bind_row_to(w: World, forged: str) -> None:
    """Make the row hold the forged token's hash, so the hash check cannot be what refuses it."""
    payload = verify_token(forged)
    assert payload is not None
    row = await session_repo.get_by_id(w.db, uuid.UUID(payload["sid"]))
    assert row is not None
    row.refresh_token_hash = hash_token(forged)
    await w.db.flush()


@case("M-IMP-044")
async def _(w: World) -> Outcome:
    # Another app admin named as the actor: active, an app admin, and the row
    # holds this token's hash, so only the row's own impersonator check can refuse.
    forged = await _forged(w, act=str(w.users["P-APP-ADMIN-MEMBER"].id), sid=True, expires=None)
    await _bind_row_to(w, forged)
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=forged))


@case("M-IMP-045")
async def _(w: World) -> Outcome:
    # Every claim the row holds, but a different expiry: a different token.
    forged = await _forged(w, act=str(w.users[ADMIN].id), sid=True, expires=timedelta(minutes=5))
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=forged))


@case("M-IMP-046")
async def _(w: World) -> Outcome:
    forged = await _forged(w, act=str(w.users[ADMIN].id), sid=False, expires=None)
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=forged))


@case("M-IMP-047")
async def _(w: World) -> Outcome:
    # The row names P-MEMBER and holds this token's hash; the token's subject is P-VIEWER.
    token = await w.impersonate()
    payload = verify_token(token)
    assert payload is not None
    forged = create_access_token(
        str(w.users["P-VIEWER"].id), act=str(w.users[ADMIN].id), sid=payload["sid"]
    )
    await _bind_row_to(w, forged)
    return await outcome(lambda: _as_impersonated(w, "GET", "/auth/me", token=forged))


@case("M-IMP-048")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    token = await w.impersonate(target="P-OPERATOR")
    payload = verify_token(token)
    assert payload is not None
    operator = w.users["P-OPERATOR"]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(operator.id))
    w.acted_as.add(IMPERSONATED)
    ctx = await session_context(w.db, operator, w.org_a)
    await ParkedRunService(
        w.db, runner=AgentRunnerService(w.db), approvals=ApprovalService(w.db)
    ).decide(ctx, parked.id, approved=True, note=None)
    (job,) = await _continuation_jobs(w, parked)
    assert job.payload["decider_user_id"] == str(operator.id)
    assert job.payload["impersonator_id"] == str(w.users[ADMIN].id), (
        "the queued continuation does not name the impersonator"
    )
    return "allowed"


@case("M-IMP-049")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    await _settled_by(w, "P-OPERATOR", parked)
    got, seen = await _continued_on_the_server(
        w, IMPERSONATED, parked, decider="P-OPERATOR", impersonator=ADMIN
    )
    assert seen.impersonators == [w.users[ADMIN].id], "the impersonator was not carried"
    return got


@case("M-IMP-050")
async def _(w: World) -> Outcome:
    own = await _web_chat_parked(w, "P-MEMBER", "platform")
    other = await _also_parked(w, own, "ordinary")
    await _settled_by(w, "P-MEMBER", own)
    await _settled_by(w, "P-OPERATOR", other)
    got, seen = await _continued_on_the_server(
        w, IMPERSONATED, other, decider="P-OPERATOR", impersonator=ADMIN
    )
    assert seen.impersonators == [None], "the impersonator was carried past the person's own call"
    return got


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
