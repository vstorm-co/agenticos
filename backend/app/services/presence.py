"""A member's state, as the people around them see it (#3902).

The one place that turns the signals into a state, so every screen reads the
same answer: a status set by hand (`user_statuses`), then a meeting their
connected calendar says they are in (`meeting_presence`), then whether a console
of theirs is open (`org_presence`). An away period (#3899) is merged here as it
arrives.

Setting and clearing a status are here too, independent of HTTP, so the
platform MCP tools (#3904) can set the acting person's own status the same way.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import member_repo, user_repo, user_status_repo
from app.schemas.presence import PersonPresence, StatusUpdate
from app.services import change_feed, meeting_presence, org_presence, rate_limit


async def _limit_status_writes(organization_id: UUID, user_id: UUID) -> None:
    await rate_limit.require_write_budget(
        surface="manual_status",
        organization_id=organization_id,
        user_id=user_id,
        member_limit=rate_limit.Limit(attempts=12),
        organization_limit=rate_limit.Limit(attempts=120),
    )


class PresenceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def read(self, organization_id: UUID, user_ids: list[UUID]) -> list[PersonPresence]:
        """The state of each of `user_ids` who is an active member of the organization.

        In the order asked, each once. Anybody else is left out without a word -
        their status not read, not looked up in Redis at all - so this cannot tell
        whether a person from another organization is online, or that an id exists.
        A status set by hand shows until it ends, whether or not they are online,
        and outranks a meeting; a meeting outranks being online. A meeting is shown
        only for a person who has not switched it off, read at the moment of asking,
        so switching it off takes effect at once.
        """
        wanted = list(dict.fromkeys(user_ids))
        if not wanted:
            return []
        members = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=wanted
        )
        people = [user_id for user_id in wanted if user_id in members]
        now = datetime.now(UTC)
        statuses = {
            status.user_id: status
            for status in await user_status_repo.list_current(
                self.db, organization_id=organization_id, user_ids=people, now=now
            )
        }
        meetings = await self._meetings(
            organization_id, [user_id for user_id in people if user_id not in statuses], now=now
        )
        here = await org_presence.online(organization_id, people)
        answer: list[PersonPresence] = []
        for user_id in people:
            status = statuses.get(user_id)
            if status is not None:
                answer.append(PersonPresence.model_validate(status))
            elif user_id in meetings:
                answer.append(
                    PersonPresence(user_id=user_id, state="meeting", until=meetings[user_id])
                )
            else:
                answer.append(
                    PersonPresence(
                        user_id=user_id, state="available" if user_id in here else "offline"
                    )
                )
        return answer

    async def _meetings(
        self, organization_id: UUID, user_ids: list[UUID], *, now: datetime
    ) -> dict[UUID, datetime]:
        if not user_ids:
            return {}
        meetings = await meeting_presence.ending(organization_id, user_ids, now=now)
        if not meetings:
            return meetings
        people = await user_repo.get_many(self.db, list(meetings))
        return {
            user_id: until
            for user_id, until in meetings.items()
            if user_id in people and people[user_id].calendar_presence
        }

    async def in_focus(self, organization_id: UUID, user_id: UUID) -> bool:
        """Whether the person's Focus in the organization is still running, which
        quiets the pushes that tell them about a message."""
        statuses = await user_status_repo.list_current(
            self.db, organization_id=organization_id, user_ids=[user_id], now=datetime.now(UTC)
        )
        return any(status.state == "focus" for status in statuses)

    async def set_status(
        self, organization_id: UUID, user_id: UUID, data: StatusUpdate
    ) -> PersonPresence:
        """Set the person's Focus or Away, replacing any they had, and tell the
        consoles of the organization once it is committed."""
        await _limit_status_writes(organization_id, user_id)
        status = await user_status_repo.upsert(
            self.db,
            organization_id=organization_id,
            user_id=user_id,
            state=data.state,
            until=data.until,
            text=data.text,
        )
        if status is None:
            return PersonPresence(
                user_id=user_id, state=data.state, until=data.until, text=data.text
            )
        change_feed.announce_presence(self.db, organization_id=organization_id, user_id=user_id)
        return PersonPresence.model_validate(status)

    async def clear_status(self, organization_id: UUID, user_id: UUID) -> None:
        """End the person's status now. Clearing none is not an error, and tells nobody."""
        await _limit_status_writes(organization_id, user_id)
        if await user_status_repo.delete(self.db, organization_id=organization_id, user_id=user_id):
            change_feed.announce_presence(self.db, organization_id=organization_id, user_id=user_id)
