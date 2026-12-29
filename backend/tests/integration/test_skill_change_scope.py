"""Whoever may read a proposed skill change is whoever may decide it.

A Member edits only the skills they own or were granted, so the changes proposed
for anybody else's skill are neither listed nor opened for them - nor discarded
- and a grant on that skill widens all three at once. A change for a skill nobody
has written yet is one anybody who may create skills could accept.
"""

import uuid
from collections.abc import AsyncIterator
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import ROLE_PERMS, OrgRoleName, Perm, Scope
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.skill import Skill
from app.db.models.skill_proposal import SkillProposal
from app.main import app
from app.schemas.resource_usage import ProposalDecision
from app.services.authz import Principal
from app.services.skill_proposal import SkillProposalService
from tests.integration.test_authoring import _member, _owner

pytestmark = pytest.mark.anyio


async def _skill_with_change(db: AsyncSession, owner: Principal, name: str) -> SkillProposal:
    skill = Skill(
        organization_id=owner.organization_id,
        owner_user_id=owner.user_id,
        visibility="private",
        name=name,
        description="d",
        content="c",
    )
    db.add(skill)
    await db.flush()
    proposal = SkillProposal(
        organization_id=owner.organization_id,
        skill_id=skill.id,
        name=name,
        description="d",
        content="Proposed.",
        resources={},
    )
    db.add(proposal)
    await db.flush()
    return proposal


@pytest.mark.security
async def test_each_member_reads_and_decides_only_the_changes_to_skills_they_may_edit(
    db, monkeypatch
):
    # Keep resource grants narrow while allowing access to model-derived run evidence.
    monkeypatch.setitem(
        ROLE_PERMS,
        OrgRoleName.MEMBER,
        {**ROLE_PERMS[OrgRoleName.MEMBER], Perm.RUNS_VIEW: Scope.ALL},
    )
    owner = await _owner(db)
    ann = await _member(db, owner, OrgRoleName.MEMBER)
    bob = await _member(db, owner, OrgRoleName.MEMBER)
    anns = await _skill_with_change(db, ann, "anns-skill")
    bobs = await _skill_with_change(db, bob, "bobs-skill")
    brand_new = SkillProposal(
        organization_id=owner.organization_id,
        skill_id=None,
        name="brand-new",
        description="d",
        content="New.",
        resources={},
    )
    db.add(brand_new)
    await db.flush()
    service = SkillProposalService(db)

    assert sorted(item.name for item in await service.list_read(ann)) == [
        "anns-skill",
        "brand-new",
    ]
    assert (await service.read(ann, anns.id)).name == "anns-skill"
    with pytest.raises(NotFoundError, match="Skill change not found"):
        await service.read(ann, bobs.id)
    with pytest.raises(NotFoundError, match="Skill change not found"):
        await service.discard(ann, bobs.id, ProposalDecision(revision=1))
    with pytest.raises(NotFoundError, match="Skill change not found"):
        await service.read(ann, uuid.uuid4())

    # A grant on Bob's skill lets Ann decide its change, as it lets her edit the skill.
    db.add(
        ResourceGrant(
            organization_id=owner.organization_id,
            subject_user_id=ann.user_id,
            resource_type="skill",
            resource_id=bobs.skill_id,
            level=GrantLevel.EDIT.value,
        )
    )
    await db.flush()

    assert sorted(item.name for item in await service.list_read(ann)) == [
        "anns-skill",
        "bobs-skill",
        "brand-new",
    ]
    discarded = await service.discard(ann, bobs.id, ProposalDecision(revision=1))
    assert discarded.status == "discarded"
    assert sorted(item.name for item in await service.list_read(bob)) == [
        "bobs-skill",
        "brand-new",
    ]


@pytest.mark.security
async def test_an_operator_can_decide_only_the_granted_skill_over_http(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await _owner(db)
    reviewer = await _member(db, owner, OrgRoleName.OPERATOR)
    allowed = await _skill_with_change(db, owner, "allowed")
    hidden = await _skill_with_change(db, owner, "hidden")
    db.add(
        ResourceGrant(
            organization_id=owner.organization_id,
            subject_user_id=reviewer.user_id,
            resource_type="skill",
            resource_id=allowed.skill_id,
            level=GrantLevel.EDIT.value,
        )
    )
    await db.flush()

    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, session)
    monkeypatch.setitem(app.dependency_overrides, deps.get_auth_context, lambda: reviewer)
    monkeypatch.setitem(app.dependency_overrides, deps.get_redis, lambda: MagicMock())
    path = f"{settings.API_V1_STR}/skill-changes"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing = await client.get(path)
        assert [row["id"] for row in listing.json()["items"]] == [str(allowed.id)]
        assert (await client.get(f"{path}/{allowed.id}")).status_code == 200
        assert (await client.get(f"{path}/{hidden.id}")).status_code == 404
        for action in ("apply", "discard"):
            denied = await client.post(f"{path}/{hidden.id}/{action}", json={"revision": 1})
            assert denied.status_code == 404
        result = await client.post(f"{path}/{allowed.id}/discard", json={"revision": 1})
        assert result.status_code == 200 and result.json()["status"] == "discarded"
