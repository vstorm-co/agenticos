"""Leaving an organization is the person's own decision, never an impersonator's (F-931)."""

import pytest

from app.repositories import member_repo
from tests.integration.authz_world import World

pytestmark = pytest.mark.anyio


async def test_an_impersonating_admin_cannot_make_the_person_leave(
    authz_world: World,
) -> None:
    w = authz_world
    token = await w.impersonate(target="P-MEMBER")

    response = await w.present("P-IMPERSONATED", token, "POST", f"/orgs/{w.org_a.id}/leave")

    assert response.status_code == 403
    kept = await member_repo.get(w.db, organization_id=w.org_a.id, user_id=w.users["P-MEMBER"].id)
    assert kept is not None


async def test_a_member_still_leaves_on_their_own_session(authz_world: World) -> None:
    w = authz_world

    response = await w.call("P-MEMBER", "POST", f"/orgs/{w.org_a.id}/leave")

    assert response.status_code == 204
    gone = await member_repo.get(w.db, organization_id=w.org_a.id, user_id=w.users["P-MEMBER"].id)
    assert gone is None
