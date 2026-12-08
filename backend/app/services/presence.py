"""A member's state, as the people around them see it (#3902).

The one place that turns the signals into a state. Today that is whether a
console of theirs is open (`org_presence`); a manual status and a calendar
meeting are merged here as they arrive, so every screen reads the same answer.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import member_repo
from app.schemas.presence import PersonPresence
from app.services import org_presence


class PresenceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def read(self, organization_id: UUID, user_ids: list[UUID]) -> list[PersonPresence]:
        """The state of each of `user_ids` who is an active member of the organization.

        In the order asked, each once. Anybody else is left out without a word -
        not looked up in Redis at all - so this cannot tell whether a person from
        another organization is online, or that a given id exists.
        """
        wanted = list(dict.fromkeys(user_ids))
        if not wanted:
            return []
        members = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=wanted
        )
        people = [user_id for user_id in wanted if user_id in members]
        here = await org_presence.online(organization_id, people)
        return [
            PersonPresence(user_id=user_id, state="available" if user_id in here else "offline")
            for user_id in people
        ]
