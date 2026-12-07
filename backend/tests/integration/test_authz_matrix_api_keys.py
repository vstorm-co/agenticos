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

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from app.core.audit import set_impersonator
from app.core.config import settings
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.api_key import ApiKey
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import Visibility
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService, api_key_prefix, job_context
from app.services.impersonation import ImpersonationService
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    SEATS,
    Outcome,
    World,
    outcome,
    session_context,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE = Visibility.PRIVATE

MATRIX = authz_matrix.load("api_keys")
SETUPS, case = authz_matrix.registry()


async def _issuer_ctx(w: World, principal: str) -> AuthContext:
    """`principal`'s session context, for issuing or revoking in a case's setup; not an actor."""
    seat = SEATS[principal]
    assert seat.org is not None
    return await session_context(w.db, w.users[principal], w.org(seat.org))


async def _issue(w: World, principal: str, *scopes: Perm) -> tuple[str, UUID]:
    """A key `principal` issues for `scopes`, through the service the console calls."""
    created = await ApiKeyService(w.db).create(
        await _issuer_ctx(w, principal), ApiKeyCreate(name=f"{principal} key", scopes=list(scopes))
    )
    return created.key, created.id


async def _run_key(w: World, *, reporting_only: bool = False) -> str:
    """P-KEY-INTERNAL: the credential a run of P-MEMBER's is minted, as the runner mints it."""
    raw = await ApiKeyService(w.db).issue_for_run(
        await _issuer_ctx(w, "P-MEMBER"), run_id=uuid.uuid4(), reporting_only=reporting_only
    )
    assert raw is not None
    return raw


async def _row(w: World, raw: str) -> ApiKey:
    found = await w.db.execute(select(ApiKey).where(ApiKey.prefix == api_key_prefix(raw)))
    return found.scalar_one()


async def _present(
    w: World, principal: str, raw: str, method: str, path: str, *, json: object | None = None
) -> httpx.Response:
    """A request through the real app with a key `World.call` does not hold.

    `World.call` presents only the world's own two keys; the internal key and an
    app admin's key are minted per case.
    """
    w.acted_as.add(principal)
    async with w._http() as http:
        return await http.request(
            method,
            f"{settings.API_V1_STR}{path}",
            headers={"Authorization": f"Bearer {raw}"},
            json=json,
        )


async def _impersonated(w: World, method: str, path: str, *, json: object) -> httpx.Response:
    """P-IMPERSONATED: P-APP-ADMIN-NON-MEMBER's impersonation of P-MEMBER, over HTTP.

    The token comes from `ImpersonationService.start`, as the admin console starts
    one. The request binds the impersonator on the audit context; it is cleared
    afterwards so it cannot reach another case's direct service calls.
    """
    started = await ImpersonationService(w.db).start(
        admin=w.users["P-APP-ADMIN-NON-MEMBER"],
        target_id=w.users["P-MEMBER"].id,
        ip_address=None,
        user_agent=None,
    )
    w.acted_as.add("P-IMPERSONATED")
    headers = {
        "Authorization": f"Bearer {started.access_token}",
        "X-Organization-Id": str(w.org_a.id),
    }
    try:
        async with w._http() as http:
            return await http.request(
                method, f"{settings.API_V1_STR}{path}", headers=headers, json=json
            )
    finally:
        set_impersonator(None)


async def _membership(w: World, principal: str) -> OrganizationMember:
    found = await w.db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == w.users[principal].id,
            OrganizationMember.organization_id == w.org_a.id,
        )
    )
    return found.scalar_one()


async def _set_role(w: World, principal: str, role: OrgRoleName) -> None:
    membership = await _membership(w, principal)
    membership.role = role.value
    await w.db.flush()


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
    return await outcome(lambda: _impersonated(w, "POST", "/api-keys", json=_CREATE_BODY))


@case("M-KEY-008")
async def _(w: World) -> Outcome:
    body = {"name": "script", "scopes": [Perm.RUNS_VIEW.value]}
    return await outcome(lambda: w.call("P-APP-ADMIN-MEMBER", "POST", "/api-keys", json=body))


@case("M-KEY-009")
async def _(w: World) -> Outcome:
    raw, _ = await _issue(w, "P-APP-ADMIN-MEMBER", Perm.RUNS_VIEW)
    return await outcome(lambda: _present(w, "P-KEY-APP-ADMIN", raw, "GET", "/runs"))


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
    raw = await _run_key(w)
    return await outcome(lambda: _present(w, "P-KEY-INTERNAL", raw, "GET", "/api-keys"))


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
    await _set_role(w, "P-MEMBER", OrgRoleName.VIEWER)
    return await outcome(
        lambda: w.call("P-KEY-FULL", "PATCH", f"/agents/{agent.id}/metadata", json=_EDIT_BODY)
    )


@case("M-KEY-024")
async def _(w: World) -> Outcome:
    await _set_role(w, "P-MEMBER", OrgRoleName.BUILDER)
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/runs"))


@case("M-KEY-025")
async def _(w: World) -> Outcome:
    await w.db.delete(await _membership(w, "P-MEMBER"))
    await w.db.flush()
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/me/permissions"))


@case("M-KEY-026")
async def _(w: World) -> Outcome:
    w.users["P-MEMBER"].is_active = False
    await w.db.flush()
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", "/me/permissions"))


@case("M-KEY-027")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    await ApiKeyService(w.db).revoke(await _issuer_ctx(w, "P-MEMBER"), key.id)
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
    raw = await _run_key(w)
    return await outcome(
        lambda: _present(w, "P-KEY-INTERNAL", raw, "GET", f"/agents/{agent.id}/environments")
    )


@case("M-KEY-031")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    raw = await _run_key(w, reporting_only=True)
    return await outcome(
        lambda: _present(w, "P-KEY-INTERNAL", raw, "GET", f"/agents/{agent.id}/card")
    )


@case("M-KEY-032")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    raw = await _run_key(w)
    await _set_role(w, "P-MEMBER", OrgRoleName.VIEWER)
    path = f"/agents/{agent.id}/metadata"
    return await outcome(lambda: _present(w, "P-KEY-INTERNAL", raw, "PATCH", path, json=_EDIT_BODY))


@case("M-KEY-033")
async def _(w: World) -> Outcome:
    raw = await _run_key(w)
    await _expire(w, raw)
    key = await _row(w, raw)
    w.acted_as.add("P-KEY-INTERNAL")
    return await outcome(
        lambda: ApiKeyService(w.db).context_for_key(key.id, organization_id=w.org_a.id)
    )


@case("M-KEY-034")
async def _(w: World) -> Outcome:
    raw = await _run_key(w)
    await _expire(w, raw)
    return await outcome(lambda: _present(w, "P-KEY-INTERNAL", raw, "GET", "/me/permissions"))


@case("M-KEY-035")
async def _(w: World) -> Outcome:
    key = await _row(w, w.keys["P-KEY-FULL"])
    await ApiKeyService(w.db).revoke(await _issuer_ctx(w, "P-MEMBER"), key.id)
    w.acted_as.add("P-KEY-FULL")
    return await outcome(
        lambda: job_context(
            w.db, organization_id=w.org_a.id, user_id=key.user_id, api_key_id=key.id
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
