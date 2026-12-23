"""*In a meeting*, read from each person's own connected calendar (#3902).

A sweep every few minutes (`presence_tasks.read_calendar_presence`) asks the
calendar of every person who connected a Google or Microsoft account and
turned on sharing (`users.calendar_presence`), when they are busy over the next
hours. The end of the block they are in now goes to `meeting_presence`, which
`PresenceService` reads. Only the busy times are asked for and only an end time is
kept: the free/busy operations return no title, place or attendees.

Each read goes through `IntegrationService.run` with the person's own account and
authority, so a person who left the organization, an account switched off, and a
grant without calendar permission are refused there exactly as for an agent. Such
a refusal means the calendar cannot say the person is busy, so a meeting shown is
ended. A provider that does not answer says nothing either way: the last reading
stays until it runs out (`meeting_presence.KEPT_FOR`).
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, ExternalServiceError
from app.repositories import mcp_connection_repo, user_repo
from app.services import change_feed, meeting_presence
from app.services.integrations.service import (
    AccountSelection,
    IntegrationAccountRequired,
    IntegrationService,
    IntegrationTokenUnavailable,
)

logger = logging.getLogger(__name__)

PRODUCT_FOR = {"google": "google_calendar", "microsoft": "outlook_calendar"}
"""The calendar product read for each provider's personal accounts."""

LOOK_AHEAD = timedelta(hours=8)
"""How far ahead busy times are asked for: a block lasting longer shows as ending here."""

_BUSY_IN_OUTLOOK = frozenset({"busy", "oof"})
"""Outlook's statuses that make a person unreachable. Tentative and free do not."""

Reading = Literal["meeting", "free", "unreadable"]


@dataclass(frozen=True)
class CalendarAccount:
    """A connected account, as much as reading its busy times needs."""

    provider: str
    name: str
    email: str | None


@dataclass(frozen=True)
class CalendarHolder:
    """A person and the calendar accounts they connected in one organization."""

    organization_id: UUID
    user_id: UUID
    accounts: tuple[CalendarAccount, ...]


class _Unreadable(Exception):
    """A provider's answer that holds no busy times this can read."""


def current_block(busy: Iterable[tuple[datetime, datetime]], now: datetime) -> datetime | None:
    """When the run of busy times under way at `now` ends, back to back ones joined.

    None when `now` falls in no busy time.
    """
    end: datetime | None = None
    for start, stop in sorted(busy):
        if end is None:
            if start <= now < stop:
                end = stop
        elif start <= end:
            end = max(end, stop)
    return end


class CalendarPresenceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def holders(self) -> list[CalendarHolder]:
        """Everybody whose calendar may show them in a meeting, per organization.

        A person's account belongs to the organization it was connected in, and is
        read there only; one with no such organization is not read at all.
        """
        from app.services.mcp_connection import account_source_organization

        grouped: dict[tuple[UUID, UUID], list[CalendarAccount]] = {}
        for row in await mcp_connection_repo.list_calendar_accounts(
            self.db, providers=tuple(PRODUCT_FOR)
        ):
            organization_id = account_source_organization(row)
            if organization_id is None or row.user_id is None or row.catalog_key is None:
                continue
            grouped.setdefault((organization_id, row.user_id), []).append(
                CalendarAccount(provider=row.catalog_key, name=row.name, email=row.account_email)
            )
        return [
            CalendarHolder(organization_id=org, user_id=user, accounts=tuple(accounts))
            for (org, user), accounts in grouped.items()
        ]

    async def read(self, holder: CalendarHolder, *, now: datetime) -> Reading:
        """Ask each of the person's calendars and keep what they say together.

        `meeting` and `free` are kept, and the organization is told when that
        changed what colleagues see; `unreadable` when no calendar could say, or
        when the ones that answered are free and another did not answer.
        """
        busy: list[tuple[datetime, datetime]] = []
        answered = False
        complete = True
        for account in holder.accounts:
            # The holder may have waited in the queue or for another provider.
            if not await user_repo.calendar_presence_enabled(self.db, holder.user_id):
                return "unreadable"
            try:
                busy.extend(await self._busy(holder, account, now=now))
            except (ExternalServiceError, IntegrationTokenUnavailable, _Unreadable) as error:
                # No usable token is not an answer: a token endpoint that timed out
                # reads the same as a revoked grant. Either way the last reading
                # runs out within `meeting_presence.KEPT_FOR`.
                complete = False
                logger.warning(
                    "calendar_presence_unreadable",
                    extra={"provider": account.provider, "reason": type(error).__name__},
                )
            except AuthorizationError, IntegrationAccountRequired:
                # The person left, the account was switched off, lacks calendar
                # permission, or was removed since the sweep listed it: this
                # calendar can no longer say the person is busy, which is an answer.
                answered = True
            else:
                answered = True
        until = current_block(busy, now)
        # A calendar that did not answer may hold the meeting, so the ones that did
        # can say the person is busy but not that they are free.
        if not answered or (until is None and not complete):
            return "unreadable"
        # An opt-out while the provider was answering discards the result.
        if not await user_repo.calendar_presence_enabled(self.db, holder.user_id):
            return "unreadable"
        if until is not None:
            changed = await meeting_presence.mark(
                holder.organization_id, holder.user_id, until, now=now
            )
        else:
            changed = await meeting_presence.clear(holder.organization_id, holder.user_id)
        if changed:
            await change_feed.publish(
                change_feed.presence_event(holder.organization_id, holder.user_id)
            )
        return "free" if until is None else "meeting"

    async def _busy(
        self, holder: CalendarHolder, account: CalendarAccount, *, now: datetime
    ) -> list[tuple[datetime, datetime]]:
        product = PRODUCT_FOR[account.provider]
        ahead = now + LOOK_AHEAD
        body: dict[str, JsonValue]
        if product == "google_calendar":
            body = {
                "timeMin": now.isoformat(),
                "timeMax": ahead.isoformat(),
                "items": [{"id": "primary"}],
            }
        else:
            if account.email is None:
                raise _Unreadable("An Outlook account with no address has no schedule to ask for")
            body = {
                "schedules": [account.email],
                "startTime": {"dateTime": _naive(now), "timeZone": "UTC"},
                "endTime": {"dateTime": _naive(ahead), "timeZone": "UTC"},
            }
        answer = await IntegrationService(self.db).run(
            product,
            "free_busy",
            AccountSelection(account="personal", account_name=account.name),
            organization_id=holder.organization_id,
            person_id=holder.user_id,
            parameters={},
            query={},
            body=body,
        )
        try:
            return _google_busy(answer) if product == "google_calendar" else _outlook_busy(answer)
        except ValueError as error:
            # A `ValidationError` for a shape that is not a calendar, or a time
            # that is not one: either way, nothing this can read.
            raise _Unreadable(f"{product} answered without busy times") from error


def _naive(moment: datetime) -> str:
    """A UTC moment the way Graph takes one beside `"timeZone": "UTC"`."""
    return moment.replace(tzinfo=None).isoformat()


class _GoogleBlock(BaseModel):
    start: AwareDatetime
    end: AwareDatetime


class _GoogleCalendar(BaseModel):
    # A calendar Google could not read carries `errors`, with or without an empty
    # `busy`, and fails here either way: an empty list beside an error is not free.
    busy: list[_GoogleBlock]
    errors: list[JsonValue] = Field(default_factory=list, max_length=0)


class _GoogleCalendars(BaseModel):
    # A field rather than a mapping: a mapping only constrains the keys present, so
    # an answer without `primary` validated and then failed on the lookup.
    model_config = ConfigDict(extra="forbid")

    primary: _GoogleCalendar


class _GoogleAnswer(BaseModel):
    calendars: _GoogleCalendars


class _GraphMoment(BaseModel):
    # Graph writes seven fractional digits, which Python reads and Pydantic does not.
    date_time: str = Field(alias="dateTime")

    def utc(self) -> datetime:
        return datetime.fromisoformat(self.date_time).replace(tzinfo=UTC)


class _GraphItem(BaseModel):
    status: str
    start: _GraphMoment
    end: _GraphMoment


class _GraphSchedule(BaseModel):
    schedule_items: list[_GraphItem] = Field(alias="scheduleItems")
    # Graph names a schedule it could not read in `error`, beside empty items.
    error: None = None


class _GraphAnswer(BaseModel):
    value: list[_GraphSchedule] = Field(min_length=1)


def _google_busy(answer: dict[str, JsonValue]) -> list[tuple[datetime, datetime]]:
    calendar = _GoogleAnswer.model_validate(answer).calendars.primary
    return [(block.start, block.end) for block in calendar.busy]


def _outlook_busy(answer: dict[str, JsonValue]) -> list[tuple[datetime, datetime]]:
    schedule = _GraphAnswer.model_validate(answer).value[0]
    return [
        (item.start.utc(), item.end.utc())
        for item in schedule.schedule_items
        if item.status in _BUSY_IN_OUTLOOK
    ]
