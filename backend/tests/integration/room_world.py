"""People in one organization and the room they share, for the room tests."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import OrgRoleName
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.schemas.room import RoomCreate, RoomMessagePost, RoomRead
from app.services.authz.types import Credential, Execution, Principal
from app.services.room import RoomService


class RoomWorld:
    """Ada owns the room, Grace is in it and Eve is a colleague outside it."""

    def __init__(self, db: AsyncSession, organization: Organization, people: dict[str, User]):
        self.db = db
        self.organization = organization
        self.people = people
        self.room: RoomRead

    def id(self, name: str) -> uuid.UUID:
        return self.people[name].id

    def ctx(self, name: str) -> Principal:
        return Principal(
            user_id=self.id(name),
            organization_id=self.organization.id,
            active_member_role=OrgRoleName.BUILDER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def say(self, name: str, content: str, *, reply_to: uuid.UUID | None = None) -> uuid.UUID:
        posted, _ = await RoomService(self.db).post_message(
            self.ctx(name),
            self.room.id,
            RoomMessagePost(content=content, reply_to_message_id=reply_to),
        )
        return posted.id


async def room_world(db: AsyncSession) -> RoomWorld:
    people = {
        name: User(
            email=f"{uuid.uuid4().hex}@example.com",
            full_name=name.capitalize(),
            hashed_password="x",
            is_active=True,
        )
        for name in ("ada", "grace", "eve")
    }
    db.add_all(people.values())
    await db.flush()
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=people["ada"].id
    )
    db.add(organization)
    await db.flush()
    db.add_all(
        OrganizationMember(
            organization_id=organization.id, user_id=person.id, role=OrgRoleName.BUILDER.value
        )
        for person in people.values()
    )
    await db.flush()
    world = RoomWorld(db, organization, people)
    world.room = await RoomService(db).create(
        world.ctx("ada"),
        RoomCreate(name="Launch", visibility="private", member_ids=[world.id("grace")]),
    )
    return world
