"""What a person's card shows another member, against a real database (#3902).

A card names the projects both people take part in, and only those the reader
could open anyway: the card must never be how somebody learns that a private
project exists. Taking part is owning a project or holding a grant on it, for
oneself or through a group; a project open to the whole organization is not
shared with anyone by that alone, or every card would list the same handbook.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import Perm, Scope
from app.db.models.custom_role import CustomRole
from app.db.models.group import Group, GroupMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.repositories import project_repo, resource_grant_repo
from app.services.authz.types import Credential, Execution, Principal
from app.services.person_card import SHARED_PROJECTS_SHOWN, PersonCardService

pytestmark = pytest.mark.anyio


async def _user(db: AsyncSession, **fields: object) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
        **fields,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db: AsyncSession, *members: tuple[User, str]) -> Organization:
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=members[0][0].id,
    )
    db.add(org)
    await db.flush()
    for user, role in members:
        db.add(
            OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role=role)
        )
    await db.flush()
    return org


async def _project(
    db: AsyncSession, org: Organization, owner: User, name: str, visibility: Visibility
) -> Project:
    return await project_repo.create(
        db,
        organization_id=org.id,
        owner_user_id=owner.id,
        name=name,
        description=None,
        instructions="",
        default_agent_id=None,
        backend="state",
        visibility=visibility.value,
    )


async def _share(db: AsyncSession, project: Project, user: User) -> None:
    await resource_grant_repo.upsert(
        db,
        organization_id=project.organization_id,
        subject_user_id=user.id,
        resource_type="project",
        resource_id=project.id,
        level=GrantLevel.READ,
    )


async def _share_with_group(db: AsyncSession, project: Project, *users: User) -> None:
    group = Group(id=uuid.uuid4(), organization_id=project.organization_id, name="Design")
    db.add(group)
    await db.flush()
    for user in users:
        db.add(GroupMember(id=uuid.uuid4(), group_id=group.id, user_id=user.id))
    await db.flush()
    await resource_grant_repo.upsert_for_group(
        db,
        organization_id=project.organization_id,
        subject_group_id=group.id,
        resource_type="project",
        resource_id=project.id,
        level=GrantLevel.READ,
    )


def _reader(org: Organization, user: User, role: str) -> Principal:
    return Principal(
        organization_id=org.id,
        user_id=user.id,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def test_a_card_names_who_the_person_is_and_the_projects_both_can_open(
    db: AsyncSession,
) -> None:
    alice = await _user(db)
    bob = await _user(
        db, full_name="Bob Nowak", job_title="Data engineer", time_zone="Europe/Warsaw"
    )
    carol = await _user(db)
    org = await _org(db, (alice, "member"), (bob, "builder"), (carol, "member"))

    bobs_open = await _project(db, org, bob, "Pipeline", Visibility.ORG)
    await _project(db, org, bob, "Bob's notes", Visibility.PRIVATE)
    through_group = await _project(db, org, carol, "Redesign", Visibility.PRIVATE)
    await _share(db, through_group, alice)
    await _share_with_group(db, through_group, bob)
    await _project(db, org, carol, "Handbook", Visibility.ORG)
    alices_shared = await _project(db, org, alice, "Launch", Visibility.PRIVATE)
    await _share(db, alices_shared, bob)

    card = await PersonCardService(db).read(_reader(org, alice, "member"), bob.id)

    assert card.user_id == bob.id
    assert card.name == "Bob Nowak"
    assert card.role == "builder"
    assert card.job_title == "Data engineer"
    assert card.time_zone == "Europe/Warsaw"
    assert {project.name for project in card.shared_projects} == {
        bobs_open.name,
        through_group.name,
        alices_shared.name,
    }
    assert card.shared_projects_total == 3


async def test_custom_role_names_are_shown_without_changing_the_role_key(db: AsyncSession) -> None:
    reader, colleague = await _user(db), await _user(db)
    org = await _org(db, (reader, "owner"))
    role = CustomRole(organization_id=org.id, name="UX lead", permissions={})
    db.add(role)
    await db.flush()
    db.add(
        OrganizationMember(
            organization_id=org.id, user_id=colleague.id, role="custom", custom_role=role
        )
    )
    await db.flush()

    card = await PersonCardService(db).read(_reader(org, reader, "owner"), colleague.id)

    assert card.role == "custom"
    assert card.custom_role_name == role.name


async def test_custom_reader_sees_only_granted_projects_without_project_scope(
    db: AsyncSession,
) -> None:
    reader, colleague = await _user(db), await _user(db)
    org = await _org(db, (reader, "member"), (colleague, "member"))
    await _project(db, org, colleague, "Directory", Visibility.ORG)
    shared = await _project(db, org, colleague, "Launch", Visibility.PRIVATE)
    await _share(db, shared, reader)
    ctx = Principal(
        organization_id=org.id,
        user_id=reader.id,
        active_member_role="custom",
        role_perms=((Perm.MEMBERS_VIEW, Scope.ALL),),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    card = await PersonCardService(db).read(ctx, colleague.id)

    assert [project.id for project in card.shared_projects] == [shared.id]
    assert card.shared_projects_total == 1


async def test_a_reader_who_sees_every_project_sees_the_persons_private_ones_too(
    db: AsyncSession,
) -> None:
    admin, bob = await _user(db), await _user(db)
    org = await _org(db, (admin, "admin"), (bob, "member"))
    private = await _project(db, org, bob, "Bob's notes", Visibility.PRIVATE)

    card = await PersonCardService(db).read(_reader(org, admin, "admin"), bob.id)

    assert [project.id for project in card.shared_projects] == [private.id]


async def test_a_card_shows_a_few_projects_and_counts_them_all(db: AsyncSession) -> None:
    alice, bob = await _user(db), await _user(db)
    org = await _org(db, (alice, "member"), (bob, "member"))
    for number in range(SHARED_PROJECTS_SHOWN + 2):
        await _project(db, org, bob, f"Project {number}", Visibility.ORG)

    card = await PersonCardService(db).read(_reader(org, alice, "member"), bob.id)

    assert len(card.shared_projects) == SHARED_PROJECTS_SHOWN
    assert card.shared_projects_total == SHARED_PROJECTS_SHOWN + 2


async def test_projects_of_another_organization_are_never_on_the_card(db: AsyncSession) -> None:
    alice, bob = await _user(db), await _user(db)
    org = await _org(db, (alice, "admin"), (bob, "member"))
    elsewhere = await _org(db, (bob, "owner"))
    await _project(db, elsewhere, bob, "Side business", Visibility.ORG)

    card = await PersonCardService(db).read(_reader(org, alice, "admin"), bob.id)

    assert card.shared_projects == []
    assert card.shared_projects_total == 0


async def test_nobody_outside_the_organization_or_signed_out_for_good_has_a_card(
    db: AsyncSession,
) -> None:
    alice, stranger, gone = await _user(db), await _user(db), await _user(db)
    org = await _org(db, (alice, "member"), (gone, "member"))
    await _org(db, (stranger, "owner"))
    gone.is_active = False
    await db.flush()
    service = PersonCardService(db)

    for user_id in (stranger.id, gone.id, uuid.uuid4()):
        with pytest.raises(NotFoundError):
            await service.read(_reader(org, alice, "member"), user_id)
