"""Handing an agent, workflow, knowledge base, skill or dataset to another member.

Against a real database: the owner column moves on the locked row, the recipient's own grant
goes, the previous owner keeps an edit grant only when asked and only while a member, and
every refusal - the caller, the recipient, the kind, another organization - leaves the row
as it was.
"""

import uuid
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.v1._sharing_loaders import load_agent
from app.core.audit import set_impersonator
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.dataset import Dataset
from app.db.models.notification import Notification
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.user import User
from app.repositories import resource_grant_repo
from app.services.access import (
    AGENT,
    COLLECTION,
    DATASET,
    SECRET,
    SKILL,
    WORKFLOW,
    OwnedResource,
    ResourceType,
)
from app.services.sharing import SharingService
from tests.integration.test_housekeeping import Tenant
from tests.integration.test_housekeeping_member_estate import _base, _skill

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


@contextmanager
def impersonated() -> Generator[None]:
    set_impersonator(uuid.uuid4())
    try:
        yield
    finally:
        set_impersonator(None)


async def _dataset(tenant: Tenant, owner: AuthContext) -> Dataset:
    dataset = Dataset(
        organization_id=tenant.org.id,
        name=f"d-{uuid.uuid4().hex[:6]}",
        owner_user_id=owner.user_id,
        visibility="private",
    )
    tenant.db.add(dataset)
    await tenant.db.flush()
    return dataset


async def _row(tenant: Tenant, kind: ResourceType, owner: AuthContext) -> OwnedResource:
    if kind is AGENT:
        return await tenant.agent(owner=owner)
    if kind is WORKFLOW:
        workflow = await tenant.workflow()
        workflow.owner_user_id = owner.user_id
        await tenant.db.flush()
        return workflow
    if kind is COLLECTION:
        return await _base(tenant, owner)
    if kind is SKILL:
        return await _skill(tenant.db, owner)
    return await _dataset(tenant, owner)


async def _level(
    db: AsyncSession, row: OwnedResource, kind: ResourceType, person: AuthContext
) -> GrantLevel | None:
    assert person.user_id is not None
    return await resource_grant_repo.get_level(
        db,
        organization_id=person.organization_id,
        subject_user_id=person.user_id,
        resource_type=kind.key,
        resource_id=row.id,
    )


async def _grant(
    db: AsyncSession, row: OwnedResource, kind: ResourceType, person: AuthContext
) -> None:
    assert person.user_id is not None
    await resource_grant_repo.upsert(
        db,
        organization_id=person.organization_id,
        subject_user_id=person.user_id,
        resource_type=kind.key,
        resource_id=row.id,
        level=GrantLevel.EDIT,
    )


async def _transfer(
    db: AsyncSession,
    caller: AuthContext,
    row: OwnedResource,
    kind: ResourceType,
    to: AuthContext,
    *,
    keep: bool = True,
) -> None:
    assert to.user_id is not None
    await SharingService(db).transfer_owner(
        caller, row, resource_type=kind, to_user_id=to.user_id, keep_previous_owner=keep
    )


async def _told(db: AsyncSession, row: OwnedResource) -> list[uuid.UUID]:
    return list(
        (
            await db.execute(
                select(Notification.recipient_user_id).where(
                    Notification.render_context["resource_id"].astext == str(row.id)
                )
            )
        )
        .scalars()
        .all()
    )


KINDS = [AGENT, WORKFLOW, COLLECTION, SKILL, DATASET]


class TestTransfer:
    @pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.key)
    async def test_the_owner_hands_each_kind_over_and_keeps_editing(
        self, db: AsyncSession, tenant: Tenant, kind: ResourceType
    ) -> None:
        giver = await tenant.person("builder")
        taker = await tenant.person("member")
        row = await _row(tenant, kind, giver)
        await _grant(db, row, kind, taker)

        await _transfer(db, giver, row, kind, taker)

        await db.refresh(row)
        assert row.owner_user_id == taker.user_id
        assert await _level(db, row, kind, taker) is None
        assert await _level(db, row, kind, giver) is GrantLevel.EDIT
        entry = (
            await db.execute(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "resource.owner_changed",
                    AppAdminAuditLog.target_id == str(row.id),
                )
            )
        ).scalar_one()
        assert entry.target_type == kind.key
        assert entry.details == {
            "from": str(giver.user_id),
            "to": str(taker.user_id),
            "by": str(giver.user_id),
            "kept_previous_owner": True,
            "recipient_grant_removed": True,
        }

    async def test_an_admin_hands_over_someone_elses_row_and_leaves_them_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("builder")
        taker = await tenant.person("builder")
        admin = await tenant.person("admin")
        agent = await tenant.agent(owner=giver)

        await _transfer(db, admin, agent, AGENT, taker, keep=False)

        await db.refresh(agent)
        assert agent.owner_user_id == taker.user_id
        assert await _level(db, agent, AGENT, giver) is None

    async def test_a_previous_owner_who_left_gets_no_grant(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent(owner=giver)
        await db.execute(update(User).where(User.id == giver.user_id).values(is_active=False))

        await _transfer(db, tenant.owner, agent, AGENT, taker)

        assert await _level(db, agent, AGENT, giver) is None


class TestNotice:
    async def test_both_owners_are_told_and_the_caller_is_not(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent(owner=giver)

        await _transfer(db, tenant.owner, agent, AGENT, taker)

        told = dict(
            (
                await db.execute(
                    select(Notification.recipient_user_id, Notification.render_context).where(
                        Notification.render_context["resource_id"].astext == str(agent.id)
                    )
                )
            ).all()
        )
        assert set(told) == {giver.user_id, taker.user_id}
        assert told[taker.user_id]["wording"] == "resource_owner_given"
        assert told[giver.user_id]["wording"] == "resource_owner_taken"
        assert told[giver.user_id]["resource_kind"] == "agent"

    async def test_the_owner_who_hands_it_over_is_not_told_of_their_own_act(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("builder")
        taker = await tenant.person("builder")
        skill = await _skill(db, giver)

        await _transfer(db, giver, skill, SKILL, taker)

        told = (
            (
                await db.execute(
                    select(Notification.recipient_user_id).where(
                        Notification.render_context["resource_id"].astext == str(skill.id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert told == [taker.user_id]

    async def test_an_admin_taking_a_row_tells_only_its_previous_owner(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("builder")
        agent = await tenant.agent(owner=giver)

        await _transfer(db, tenant.owner, agent, AGENT, tenant.owner)

        assert await _told(db, agent) == [giver.user_id]

    async def test_a_row_nobody_owned_tells_only_its_new_owner(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        taker = await tenant.person("builder")
        agent = await tenant.agent()
        agent.owner_user_id = None
        await db.flush()

        await _transfer(db, tenant.owner, agent, AGENT, taker)

        assert await _told(db, agent) == [taker.user_id]

    async def test_nobody_is_told_when_the_previous_owner_left_and_the_caller_took_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("builder")
        agent = await tenant.agent(owner=giver)
        await db.execute(update(User).where(User.id == giver.user_id).values(is_active=False))

        await _transfer(db, tenant.owner, agent, AGENT, tenant.owner)

        assert await _told(db, agent) == []


@pytest.mark.security
class TestWhoMayTransfer:
    async def test_an_edit_grant_is_not_enough(self, db: AsyncSession, tenant: Tenant) -> None:
        giver = await tenant.person("member")
        editor = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent(owner=giver)
        await _grant(db, agent, AGENT, editor)

        assert SharingService.may_change_owner(editor, agent, resource_type=AGENT) is False
        with pytest.raises(AuthorizationError):
            await _transfer(db, editor, agent, AGENT, taker)
        await db.refresh(agent)
        assert agent.owner_user_id == giver.user_id

    async def test_nobody_impersonated_hands_anything_over(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        taker = await tenant.person("builder")
        agent = await tenant.agent()

        with impersonated():
            assert (
                SharingService.may_change_owner(tenant.owner, agent, resource_type=AGENT) is False
            )
            with pytest.raises(AuthorizationError):
                await _transfer(db, tenant.owner, agent, AGENT, taker)

    async def test_a_key_not_issued_for_editing_hands_nothing_over(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        taker = await tenant.person("builder")
        agent = await tenant.agent()
        key = AuthContext(
            user_id=tenant.owner.user_id,
            organization_id=tenant.org.id,
            role="owner",
            api_key_id=uuid.uuid4(),
            key_scopes=frozenset({Perm.AGENTS_VIEW}),
        )

        with pytest.raises(AuthorizationError):
            await _transfer(db, key, agent, AGENT, taker)

    async def test_the_owner_and_an_admin_are_told_they_may(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        giver = await tenant.person("member")
        agent = await tenant.agent(owner=giver)

        assert SharingService.may_change_owner(giver, agent, resource_type=AGENT) is True
        assert SharingService.may_change_owner(tenant.owner, agent, resource_type=AGENT) is True

    async def test_another_organizations_row_is_not_found(self, db: AsyncSession) -> None:
        here = await Tenant(db).setup()
        there = await Tenant(db).setup()
        agent = await there.agent()

        with pytest.raises(NotFoundError):
            await load_agent(db, agent.id, here.owner)


@pytest.mark.security
class TestWhoMayReceive:
    async def test_a_member_of_another_organization_is_refused(self, db: AsyncSession) -> None:
        here = await Tenant(db).setup()
        there = await Tenant(db).setup()
        agent = await here.agent()

        with pytest.raises(BadRequestError) as refused:
            await _transfer(db, here.owner, agent, AGENT, there.owner)

        assert refused.value.details is not None
        assert refused.value.details["fields"][0]["field"] == "user_id"
        await db.refresh(agent)
        assert agent.owner_user_id == here.owner.user_id

    async def test_someone_who_is_no_member_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        stranger = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
        db.add(stranger)
        await db.flush()
        agent = await tenant.agent()

        with pytest.raises(BadRequestError):
            await SharingService(db).transfer_owner(
                tenant.owner,
                agent,
                resource_type=AGENT,
                to_user_id=stranger.id,
                keep_previous_owner=True,
            )

    async def test_a_deactivated_member_is_refused(self, db: AsyncSession, tenant: Tenant) -> None:
        taker = await tenant.person("builder")
        await db.execute(update(User).where(User.id == taker.user_id).values(is_active=False))
        agent = await tenant.agent()

        with pytest.raises(BadRequestError):
            await _transfer(db, tenant.owner, agent, AGENT, taker)

    async def test_a_role_that_cannot_edit_the_kind_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        operator = await tenant.person("operator")
        agent = await tenant.agent()

        with pytest.raises(BadRequestError) as refused:
            await _transfer(db, tenant.owner, agent, AGENT, operator)

        assert "role" in refused.value.message

    async def test_the_current_owner_is_refused(self, db: AsyncSession, tenant: Tenant) -> None:
        agent = await tenant.agent()

        with pytest.raises(BadRequestError):
            await _transfer(db, tenant.owner, agent, AGENT, tenant.owner)


@pytest.mark.security
class TestWhatCannotChangeHands:
    async def test_a_personal_knowledge_base_stays_with_its_owner(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        taker = await tenant.person("builder")
        base = await _base(tenant, tenant.owner, scope="personal")

        assert (
            SharingService.may_change_owner(tenant.owner, base, resource_type=COLLECTION) is False
        )
        with pytest.raises(BadRequestError):
            await _transfer(db, tenant.owner, base, COLLECTION, taker)
        await db.refresh(base)
        assert base.owner_user_id == tenant.owner.user_id

    async def test_a_kind_outside_the_list_cannot_change_hands(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        taker = await tenant.person("builder")
        agent = await tenant.agent()

        assert SharingService.may_change_owner(tenant.owner, agent, resource_type=SECRET) is False
        with pytest.raises(BadRequestError):
            await _transfer(db, tenant.owner, agent, SECRET, taker)
        grants = (await db.execute(select(ResourceGrant))).scalars().all()
        assert grants == []
