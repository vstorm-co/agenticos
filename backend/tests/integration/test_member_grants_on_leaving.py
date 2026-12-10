"""Ending a membership takes the grants made to the person in that organization (F-921).

A grant survived its subject's removal, so a widget, page or channel binding a
departed publisher left behind went on lending the grant's level instead of the
Viewer role `PrincipalService.for_public_surface` falls back to - and inviting the person back
restored every old share.
"""

import uuid

import pytest
from sqlalchemy import select

from app.db.models.organization import OrganizationMember, OrgRole
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from tests.integration.authz_world import World

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_TYPES = ["agent", "collection", "artifact", "skill", "workflow", "project"]


async def _grants_to(w: World, principal: str) -> set[tuple[uuid.UUID, str]]:
    rows = await w.db.execute(
        select(ResourceGrant.organization_id, ResourceGrant.resource_type).where(
            ResourceGrant.subject_user_id == w.users[principal].id
        )
    )
    return {(row.organization_id, row.resource_type) for row in rows}


async def test_a_removed_member_keeps_no_direct_grant_in_that_organization(
    authz_world: World,
) -> None:
    w = authz_world
    w.db.add(
        OrganizationMember(
            organization_id=w.org_b.id, user_id=w.users["P-BUILDER"].id, role=OrgRole.MEMBER
        )
    )
    await w.db.flush()
    for resource_type in _TYPES:
        for principal in ("P-BUILDER", "P-MEMBER"):
            await w.grant(resource_type, uuid.uuid4(), principal, GrantLevel.EDIT)
    w.db.add(
        ResourceGrant(
            organization_id=w.org_b.id,
            subject_user_id=w.users["P-BUILDER"].id,
            resource_type="agent",
            resource_id=uuid.uuid4(),
            level=GrantLevel.EDIT.value,
        )
    )
    await w.db.flush()

    await w.remove("P-BUILDER")

    assert await _grants_to(w, "P-BUILDER") == {(w.org_b.id, "agent")}
    assert await _grants_to(w, "P-MEMBER") == {(w.org_a.id, kind) for kind in _TYPES}
