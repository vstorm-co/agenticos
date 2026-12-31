"""Where a notification stands in the Inbox: what waits, what is new, what is done.

Against a real database, because which part a row is in is a condition in SQL and an
approval's depends on what its reader may decide.
"""

import uuid
from datetime import UTC, datetime

import pytest

from app.db.models.notification import (
    ELSEWHERE_EVENT_TYPES,
    WAITING_EVENT_TYPES,
    InboxPart,
    NotificationEventType,
)
from app.repositories import notification as notification_repo
from app.schemas.notification import NotificationRead
from app.services.notification_center import NotificationCenterService
from app.services.notifications import NotificationService
from tests.integration.test_notification_center import _ctx, _member, _org, _user

pytestmark = pytest.mark.anyio


class _Inbox:
    def __init__(self, db, org, reader, role):
        self.db, self.org, self.reader = db, org, reader
        self.ctx = _ctx(reader, org, role=role)
        self.center = NotificationCenterService(db)

    async def told(self, event_type, occurrence, *, also=(), **row):
        await self.center.write(
            recipients=[self.reader.id, *also],
            event_type=event_type,
            occurrence_id=occurrence,
            summary=occurrence,
            organization_id=self.org.id,
            **row,
        )

    async def part(self, part, *, ctx=None):
        rows, _, _ = await self.center.list_inbox(ctx or self.ctx, after=None, limit=50, part=part)
        return {row.summary for row in rows}


@pytest.fixture
async def inbox(db):
    owner = await _user(db)
    org = await _org(db, owner)
    return _Inbox(db, org, owner, "owner")


async def test_no_event_is_in_two_parts():
    assert not WAITING_EVENT_TYPES & ELSEWHERE_EVENT_TYPES


async def test_what_waits_stays_when_read_and_is_done_when_put_away(inbox):
    await inbox.told(NotificationEventType.MCP_SERVER_DOWN, "file")
    await inbox.told(NotificationEventType.RUN_COMPLETED, "answer")
    assert await inbox.part(InboxPart.WAITING) == {"file"}
    assert await inbox.part(InboxPart.NEWS) == {"answer"}
    assert await inbox.part(InboxPart.DONE) == set()

    await inbox.center.mark_all_read(inbox.ctx)
    assert await inbox.part(InboxPart.WAITING) == {"file"}
    assert await inbox.part(InboxPart.NEWS) == set()
    assert await inbox.part(InboxPart.DONE) == {"answer"}

    [row], _, _ = await inbox.center.list_inbox(
        inbox.ctx, after=None, limit=1, part=InboxPart.WAITING
    )
    await inbox.center.dismiss_one(inbox.ctx, row.id)
    assert await inbox.part(InboxPart.WAITING) == set()
    assert await inbox.part(InboxPart.DONE) == {"answer", "file"}


async def test_only_the_news_is_marked_read(inbox):
    await inbox.told(NotificationEventType.MCP_SERVER_DOWN, "file")
    await inbox.told(NotificationEventType.MENTIONED, "mention", render_context=None)
    await inbox.told(NotificationEventType.RUN_COMPLETED, "answer")
    before = (await inbox.center.unread_count(inbox.ctx)).count
    marked = await inbox.center.mark_all_read(inbox.ctx, part=InboxPart.NEWS)
    assert (await inbox.center.unread_count(inbox.ctx)).count == before - marked.marked
    assert await inbox.part(InboxPart.NEWS) == set()
    assert await inbox.part(InboxPart.WAITING) == {"file"}


async def test_a_matter_listed_as_itself_has_no_second_entry(inbox):
    await inbox.told(NotificationEventType.SUGGESTION, "suggestion")
    await inbox.told(NotificationEventType.FINDING, str(uuid.uuid4()))
    await inbox.told(NotificationEventType.FINDING, "briefing:today")
    for part in (InboxPart.WAITING, InboxPart.NEWS):
        assert await inbox.part(part) <= {"briefing:today"}
    # The finding keeps its outcome, and is cleared with it.
    assert await inbox.part(InboxPart.ELSEWHERE) == {"suggestion"}
    await inbox.center.mark_all_read(inbox.ctx, part=InboxPart.ELSEWHERE)
    assert (await inbox.center.unread_count(inbox.ctx)).count == 2
    assert await inbox.part(InboxPart.NEWS) == {"briefing:today"}


async def test_an_approval_is_news_only_to_who_cannot_decide_it(db, inbox):
    member = await _member(db, inbox.org, role="member")
    await inbox.told(NotificationEventType.APPROVAL_REQUESTED, "approval", also=[member.id])
    assert await inbox.part(InboxPart.NEWS) == set()
    theirs = await inbox.part(InboxPart.NEWS, ctx=_ctx(member, inbox.org, role="member"))
    assert theirs == {"approval"}


async def test_a_settled_matter_closes_for_everybody_told_of_it(db, inbox):
    admin = await _member(db, inbox.org, role="admin")
    request = str(uuid.uuid4())
    await inbox.told(NotificationEventType.CHANNEL_BINDING_REQUESTED, request, also=[admin.id])
    rows, _, _ = await inbox.center.list_inbox(
        inbox.ctx, after=None, limit=1, part=InboxPart.WAITING
    )
    assert NotificationRead.from_row(rows[0], strip_context_url=False).request_id == uuid.UUID(
        request
    )
    # No such request waits any more: decided, void, or gone with its agent.
    await NotificationService(db).requests_settled(inbox.org.id)
    assert await inbox.part(InboxPart.WAITING) == set()
    assert await inbox.part(InboxPart.WAITING, ctx=_ctx(admin, inbox.org, role="admin")) == set()


async def test_an_occurrence_closes_whole_or_by_how_it_starts(db, inbox):
    now = datetime.now(UTC)
    for occurrence in ("ingest:Acme:1", "ingest:Acme:2", "ingest::3", "ingest_all:Acme:4"):
        await inbox.told(NotificationEventType.MCP_SERVER_DOWN, occurrence)

    async def close(occurrence):
        return await notification_repo.dismiss_occurrence(
            db,
            event_type=NotificationEventType.MCP_SERVER_DOWN,
            occurrence=occurrence,
            dismissed_at=now,
        )

    assert await close("ingest:Acme:%") == 2
    assert await close("ingest::3") == 1
    assert await close("ingest::3") == 0
    assert await inbox.part(InboxPart.WAITING) == {"ingest_all:Acme:4"}
