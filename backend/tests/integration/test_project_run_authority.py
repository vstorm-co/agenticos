"""A run's project tools act with an app-admin flag that only ever narrows (F-209).

`ProjectRunAuthority.actor` rebuilds the run's person each call. It used to copy
`is_app_admin` off the user row, so a key an app admin issued without the
deployment-admin scope - a key with no app-admin power - got it back in the
run's project tools and reached every project in the organization.
"""

import pytest

from app.agents.audience import RunAudience
from app.core.permissions import Perm
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService
from app.services.authz.types import Principal
from app.services.run_project_workspace import ProjectRunAuthority
from tests.integration.authz_world import World

pytestmark = pytest.mark.anyio

_READ = frozenset({"projects:read"})


def _authority(ctx: Principal) -> ProjectRunAuthority:
    return ProjectRunAuthority(
        ctx=ctx, audience=RunAudience(user_id=ctx.user_id), granted_scopes=_READ
    )


async def test_a_key_without_the_deployment_admin_scope_stays_without_the_flag(
    authz_world: World,
) -> None:
    w = authz_world
    created = await ApiKeyService(w.db).create(
        await w.setup_ctx("P-APP-ADMIN-MEMBER"),
        ApiKeyCreate(name="projects", scopes=[Perm.PROJECTS_USE]),
    )
    keyed = await ApiKeyService(w.db).context_for_key(created.id, organization_id=w.org_a.id)
    assert not keyed.account_is_app_admin

    actor = await _authority(keyed).actor(w.db)

    assert not actor.account_is_app_admin


async def test_an_app_admins_session_keeps_the_flag_until_it_is_revoked(
    authz_world: World,
) -> None:
    w = authz_world
    session = await w.setup_ctx("P-APP-ADMIN-MEMBER")
    assert session.account_is_app_admin

    assert (await _authority(session).actor(w.db)).account_is_app_admin

    w.users["P-APP-ADMIN-MEMBER"].is_app_admin = False
    await w.db.flush()

    assert not (await _authority(session).actor(w.db)).account_is_app_admin
