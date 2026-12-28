"""A run's project tools cannot regain the deployment-admin bypass (F-209).

`ProjectRunAuthority.actor` rebuilds the run's person each call. It used to copy
`is_app_admin` off the user row, so a key an app admin issued without the
deployment-admin scope - a key with no app-admin power - got it back in the
run's project tools and reached every project in the organization.
"""

import pytest

from app.agents.audience import RunAudience
from app.core.permissions import AuthContext, Perm
from app.schemas.api_key import ApiKeyCreate
from app.services.access import PROJECT, resolve_access
from app.services.api_key import ApiKeyService
from app.services.authz import PrincipalService
from app.services.run_project_workspace import ProjectRunAuthority
from tests.integration.authz_world import World

pytestmark = pytest.mark.anyio

_READ = frozenset({"projects:read"})


def _authority(ctx: AuthContext) -> ProjectRunAuthority:
    return ProjectRunAuthority(
        ctx=ctx, audience=RunAudience(user_id=ctx.user_id), granted_scopes=_READ
    )


async def test_a_key_without_the_deployment_admin_scope_cannot_read_private_projects(
    authz_world: World,
) -> None:
    w = authz_world
    created = await ApiKeyService(w.db).create(
        await w.setup_ctx("P-APP-ADMIN-MEMBER"),
        ApiKeyCreate(name="projects", scopes=[Perm.PROJECTS_VIEW]),
    )
    keyed = await ApiKeyService(w.db).context_for_key(created.id, organization_id=w.org_a.id)
    # The account remains an app admin. Only an authorized credential can use that fact.
    assert keyed.is_app_admin
    assert not PrincipalService.app_admin_bypass_for(keyed)

    actor = await _authority(keyed).actor(w.db)

    assert not PrincipalService.app_admin_bypass_for(actor)
    assert actor.key_scopes == frozenset({Perm.PROJECTS_VIEW})
    private = await w.project("P-MEMBER")
    assert not await resolve_access(w.db, actor, private, Perm.PROJECTS_VIEW, resource_type=PROJECT)


async def test_an_app_admin_session_keeps_the_bypass_until_it_is_revoked(
    authz_world: World,
) -> None:
    w = authz_world
    session = await w.setup_ctx("P-APP-ADMIN-MEMBER")
    assert session.is_app_admin

    assert PrincipalService.app_admin_bypass_for(await _authority(session).actor(w.db))

    w.users["P-APP-ADMIN-MEMBER"].is_app_admin = False
    await w.db.flush()

    assert not PrincipalService.app_admin_bypass_for(await _authority(session).actor(w.db))
