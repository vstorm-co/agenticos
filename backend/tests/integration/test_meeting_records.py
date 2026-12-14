"""Meetings as members keep them: series, projects, who reads them, corrections, people,
shares and attachments (#2093), against a real database.

A meeting is its owner's record. Others read it through a share or its project;
nobody else changes it. A participant becomes a member only by an e-mail.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.meeting import (
    AttachmentKind,
    FinalPassStatus,
    LineSource,
    Meeting,
    MeetingAudioSegment,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingParticipant,
    MeetingSeries,
    MeetingStatus,
    MeetingSummary,
    ParticipantSource,
    TranscriptOrigin,
)
from app.db.models.organization import OrganizationMember
from app.db.models.project import Project
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.user import User
from app.repositories import meeting_repo
from app.schemas.meeting import (
    AttachmentCreate,
    LineCorrection,
    MeetingUpdate,
    ParticipantCreate,
    SpeakerMapping,
)
from app.services.meetings import summaries as summaries_module
from app.services.meetings.records import MeetingRecordService, transcript_settled
from tests.integration.test_meetings import LINK, World, join, make_world, second_member
from tests.integration.workflow_run_support import seed_member

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AT = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
OTHER_LINK = "https://meet.google.com/xyz-abcd-efg"


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


async def close(db: AsyncSession, meeting: Meeting) -> Meeting:
    await db.execute(
        update(Meeting).where(Meeting.id == meeting.id).values(status=MeetingStatus.ENDED.value)
    )
    await db.refresh(meeting)
    return meeting


async def held(
    db: AsyncSession, world: World, *, lines=(("Ann", "Hello"), ("Bob", "Hi there")), url=LINK
) -> Meeting:
    """A meeting whose bot has left, with a live transcript of `lines`."""
    meeting = await join(db, world.ctx, url=url)
    await meeting_repo.append_lines(
        db,
        meeting,
        lines=[(s, t, AT + timedelta(seconds=i)) for i, (s, t) in enumerate(lines)],
    )
    await meeting_repo.close_live_version(db, meeting)
    return await close(db, meeting)


async def project(db: AsyncSession, owner: uuid.UUID, org: uuid.UUID, *, visibility="private"):
    row = Project(organization_id=org, owner_user_id=owner, name="Launch", visibility=visibility)
    db.add(row)
    await db.flush()
    return row


async def stranger(db: AsyncSession, ctx: AuthContext) -> AuthContext:
    """A member of the same organization the meeting was not shared with."""
    return await second_member(db, ctx)


def records(db: AsyncSession) -> MeetingRecordService:
    return MeetingRecordService(db)


async def email_of(db: AsyncSession, user_id: uuid.UUID) -> str:
    user = await db.get(User, user_id)
    assert user is not None
    return user.email


class TestSeries:
    async def test_the_second_meeting_at_a_link_makes_a_series_of_both(self, db, world):
        first = await close(db, await join(db, world.ctx))
        assert first.series_id is None

        second = await close(db, await join(db, world.ctx, url=f"{LINK}?authuser=1"))
        third = await join(db, world.ctx)
        await db.refresh(first)

        assert second.series_id is not None
        assert first.series_id == second.series_id == third.series_id
        series = await db.get(MeetingSeries, second.series_id)
        assert series is not None
        assert (series.call, series.platform) == (LINK, "google_meet")

    async def test_a_calendar_series_is_one_from_its_first_meeting_whatever_its_link(
        self, db, world
    ):
        first = await close(db, await join(db, world.ctx, calendar_series="acc:weekly"))
        moved = await close(
            db, await join(db, world.ctx, url=OTHER_LINK, calendar_series="acc:weekly")
        )

        assert first.series_id is not None and moved.series_id == first.series_id
        series = await db.get(MeetingSeries, first.series_id)
        assert series is not None and series.key == "calendar:acc:weekly"

    async def test_a_room_two_calendar_series_share_keeps_them_apart_and_out_of_its_own(
        self, db, world
    ):
        standup = await close(db, await join(db, world.ctx, calendar_series="acc:standup"))
        review = await close(db, await join(db, world.ctx, calendar_series="acc:review"))
        ad_hoc = await join(db, world.ctx)

        assert standup.series_id != review.series_id
        # The calendar's meetings are in their series, so a call at the room is a first.
        assert ad_hoc.series_id is None

    async def test_a_meeting_taken_out_of_its_series_stays_out(self, db, world):
        first = await close(db, await join(db, world.ctx))
        second = await close(db, await join(db, world.ctx))
        await db.refresh(first)
        series_id = first.series_id

        left = await records(db).update(
            world.ctx, first.id, MeetingUpdate(expected_revision=0, leave_series=True)
        )
        third = await join(db, world.ctx)

        assert (left.series_id, left.series_left) == (None, True)
        assert second.series_id == third.series_id == series_id
        correction = (await records(db).history(first))[0]
        assert (correction.kind, correction.target) == ("series", str(series_id))
        # Leaving again, or a meeting in no series, changes nothing.
        unchanged = await records(db).update(
            world.ctx, first.id, MeetingUpdate(expected_revision=1, leave_series=True)
        )
        assert unchanged.revision == 1

    async def test_a_link_left_alone_never_makes_a_series_with_the_meeting_taken_out(
        self, db, world
    ):
        standup = await close(db, await join(db, world.ctx, calendar_series="acc:standup"))
        await records(db).update(
            world.ctx, standup.id, MeetingUpdate(expected_revision=0, leave_series=True)
        )

        ad_hoc = await join(db, world.ctx)

        assert ad_hoc.series_id is None

    async def test_another_link_is_another_series(self, db, world):
        await close(db, await join(db, world.ctx))
        await close(db, await join(db, world.ctx))
        other = await join(db, world.ctx, url=OTHER_LINK)

        assert other.series_id is None

    async def test_a_series_outlives_its_deleted_meetings(self, db, world):
        first = await close(db, await join(db, world.ctx))
        second = await close(db, await join(db, world.ctx))
        series_id = second.series_id
        for meeting in (first, second):
            await meeting_repo.delete_closed(db, meeting.id)

        again = await join(db, world.ctx)

        assert again.series_id == series_id

    async def test_a_link_used_in_another_organization_is_another_series(self, db, world):
        first = await close(db, await join(db, world.ctx))
        mine = await close(db, await join(db, world.ctx))
        _, other_org = await seed_member(db)
        db.add(
            OrganizationMember(
                organization_id=other_org.id, user_id=world.ctx.user_id, role="member"
            )
        )
        world.connection = SandboxConnection(
            id=uuid.uuid4(),
            organization_id=other_org.id,
            name="sandboxd",
            kind="docker",
            base_url="http://sandboxd:8080",
        )
        db.add(world.connection)
        await db.flush()
        there = AuthContext(user_id=world.ctx.user_id, organization_id=other_org.id, role="member")

        await close(db, await join(db, there))
        theirs = await join(db, there)

        assert mine.series_id is not None and first.series_id == mine.series_id
        assert theirs.series_id is not None and theirs.series_id != mine.series_id
        series = await db.get(MeetingSeries, theirs.series_id)
        assert series is not None and series.organization_id == other_org.id


class TestProjectOfANewMeeting:
    async def test_a_meeting_sent_from_a_project_chat_goes_to_that_project(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        chat = Conversation(
            organization_id=world.ctx.organization_id,
            user_id=world.ctx.user_id,
            title="Planning",
            project_id=launch.id,
        )
        db.add(chat)
        await db.flush()

        meeting = await join(db, world.ctx, conversation_id=chat.id)

        assert meeting.project_id == launch.id

    async def test_otherwise_it_goes_where_its_series_remembers(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        await close(db, await join(db, world.ctx))
        second = await close(db, await join(db, world.ctx))
        await records(db).update(
            world.ctx,
            second.id,
            MeetingUpdate(
                expected_revision=0, project_id=launch.id, remember_project_for_series=True
            ),
        )
        chat = Conversation(
            organization_id=world.ctx.organization_id, user_id=world.ctx.user_id, title="Solo"
        )
        db.add(chat)
        await db.flush()

        third = await join(db, world.ctx, conversation_id=chat.id)

        assert third.project_id == launch.id

    async def test_never_into_a_project_the_member_cannot_work_in(self, db, world):
        other = await stranger(db, world.ctx)
        hidden = await project(db, other.user_id, world.ctx.organization_id)
        chat = Conversation(
            organization_id=world.ctx.organization_id,
            user_id=world.ctx.user_id,
            title="Elsewhere",
            project_id=hidden.id,
        )
        db.add(chat)
        await db.flush()

        meeting = await join(db, world.ctx, conversation_id=chat.id)

        assert meeting.project_id is None


class TestReading:
    async def test_a_share_or_a_project_the_reader_sees_lets_them_read_it(self, db, world):
        mine = await held(db, world)
        shared_with = await stranger(db, world.ctx)
        colleague = await stranger(db, world.ctx)
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id, visibility="org")
        await records(db).share(world.ctx, mine.id, shared_with.user_id)
        projected = await held(db, world, url=OTHER_LINK)
        await records(db).update(
            world.ctx, projected.id, MeetingUpdate(expected_revision=0, project_id=launch.id)
        )

        assert (await records(db).readable(world.ctx, mine.id)).id == mine.id
        assert (await records(db).readable(shared_with, mine.id)).id == mine.id
        # An organization-wide project is every member's to see, and so are its meetings.
        assert (await records(db).readable(colleague, projected.id)).id == projected.id
        assert (await records(db).detail(world.ctx, mine)).url == mine.url
        for reader, meeting in ((shared_with, mine), (colleague, projected)):
            detail = await records(db).detail(reader, meeting)
            assert detail.url is None
            assert meeting.url not in detail.model_dump_json()
        with pytest.raises(NotFoundError):
            await records(db).readable(colleague, mine.id)

    async def test_a_private_project_hides_its_meetings_from_who_cannot_see_it(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        meeting = await held(db, world)
        await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, project_id=launch.id)
        )
        outsider = await stranger(db, world.ctx)

        with pytest.raises(NotFoundError):
            await records(db).readable(outsider, meeting.id)
        assert await records(db).list_meetings(
            outsider, owned_only=False, project_id=None, series_id=None, skip=0, limit=10
        ) == ([], 0)

    async def test_another_organization_never_finds_it(self, db, world):
        meeting = await held(db, world)
        user, org = await seed_member(db)

        with pytest.raises(NotFoundError):
            await records(db).readable(
                AuthContext(user_id=user.id, organization_id=org.id, role="owner"), meeting.id
            )
        with pytest.raises(NotFoundError):
            await records(db).readable(world.ctx, uuid.uuid4())

    async def test_the_list_holds_what_the_reader_may_read_newest_first(self, db, world):
        reader = await stranger(db, world.ctx)
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id, visibility="org")
        older = await held(db, world)
        newer = await held(db, world, url=OTHER_LINK)
        await records(db).share(world.ctx, older.id, reader.user_id)
        await records(db).update(
            world.ctx, newer.id, MeetingUpdate(expected_revision=0, project_id=launch.id)
        )
        own = await held(db, world, url="https://meet.google.com/own-mine-ttt")
        for meeting, at in (
            (older, AT - timedelta(days=1)),
            (newer, AT),
            (own, AT + timedelta(days=1)),
        ):
            await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(created_at=at))
        own_meetings = await records(db).list_meetings(
            reader, owned_only=True, project_id=None, series_id=None, skip=0, limit=10
        )

        items, total = await records(db).list_meetings(
            reader, owned_only=False, project_id=None, series_id=None, skip=0, limit=10
        )
        in_project, _ = await records(db).list_meetings(
            reader, owned_only=False, project_id=launch.id, series_id=None, skip=0, limit=10
        )

        assert [m.id for m in items] == [newer.id, older.id] and total == 2
        assert [m.id for m in in_project] == [newer.id]
        assert own_meetings == ([], 0)
        mine, _ = await records(db).list_meetings(
            world.ctx, owned_only=True, project_id=None, series_id=None, skip=0, limit=1
        )
        assert [m.id for m in mine] == [own.id]

    async def test_a_series_lists_its_meetings(self, db, world):
        first = await close(db, await join(db, world.ctx))
        second = await close(db, await join(db, world.ctx))
        await held(db, world, url=OTHER_LINK)

        items, total = await records(db).list_meetings(
            world.ctx,
            owned_only=False,
            project_id=None,
            series_id=second.series_id,
            skip=0,
            limit=10,
        )

        assert {m.id for m in items} == {first.id, second.id} and total == 2

    async def test_a_reader_with_no_role_reaches_no_project(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id, visibility="org")
        meeting = await held(db, world)
        await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, project_id=launch.id)
        )
        other = await stranger(db, world.ctx)
        roleless = AuthContext(
            user_id=other.user_id, organization_id=other.organization_id, role=""
        )

        assert await records(db).list_meetings(
            roleless, owned_only=False, project_id=None, series_id=None, skip=0, limit=10
        ) == ([], 0)

    async def test_a_caller_who_is_no_person_is_refused(self, db, world):
        with pytest.raises(AuthorizationError):
            await records(db).readable(
                AuthContext(user_id=None, organization_id=world.ctx.organization_id, role="member"),
                uuid.uuid4(),
            )


class TestCorrecting:
    async def test_a_title_correction_is_kept_with_what_it_replaced(self, db, world):
        meeting = await held(db, world)

        corrected = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, title="Weekly sync")
        )
        await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=1, title="")
        )
        unchanged = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=2, title=None)
        )

        assert corrected.title is None and unchanged.revision == 2
        history = await records(db).history(meeting)
        assert [(c.kind, c.before, c.after) for c in history] == [
            ("title", {"title": "Weekly sync"}, {"title": None}),
            ("title", {"title": None}, {"title": "Weekly sync"}),
        ]
        assert [c.user_id for c in history] == [world.ctx.user_id] * 2

    async def test_a_correction_made_on_an_older_revision_is_refused(self, db, world):
        meeting = await held(db, world)
        await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, title="A")
        )

        with pytest.raises(ConflictError) as refused:
            await records(db).update(
                world.ctx, meeting.id, MeetingUpdate(expected_revision=0, title="B")
            )

        assert refused.value.details == {"revision": 1, "expected_revision": 0}

    async def test_only_the_owner_corrects_it(self, db, world):
        meeting = await held(db, world)
        reader = await stranger(db, world.ctx)
        await records(db).share(world.ctx, meeting.id, reader.user_id)

        with pytest.raises(AuthorizationError):
            await records(db).update(
                reader, meeting.id, MeetingUpdate(expected_revision=0, title="X")
            )
        with pytest.raises(AuthorizationError):
            await records(db).owned(reader, meeting.id)

    async def test_a_meeting_deleted_while_it_was_read_is_gone(self, db, world, monkeypatch):
        meeting = await held(db, world)

        async def deleted(_db, _meeting_id):
            return None

        monkeypatch.setattr(meeting_repo, "lock", deleted)

        with pytest.raises(NotFoundError):
            await records(db).owned(world.ctx, meeting.id)

    async def test_moving_it_to_a_project_and_out_again(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        meeting = await held(db, world)

        moved = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, project_id=launch.id)
        )
        assert (moved.project_id, moved.revision) == (launch.id, 1)
        again = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=1, project_id=launch.id)
        )
        assert again.revision == 1
        out = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=1, project_id=None)
        )

        assert out.project_id is None and out.revision == 2
        history = await records(db).history(meeting)
        assert history[0].after == {"project_id": None}
        assert history[1].after == {"project_id": str(launch.id)}

    async def test_a_project_it_cannot_see_or_work_in_is_refused(self, db, world):
        meeting = await held(db, world)
        other = await stranger(db, world.ctx)
        hidden = await project(db, other.user_id, world.ctx.organization_id)
        visible = await project(db, other.user_id, world.ctx.organization_id, visibility="org")
        viewer = AuthContext(
            user_id=world.ctx.user_id, organization_id=world.ctx.organization_id, role="viewer"
        )

        with pytest.raises(NotFoundError):
            await records(db).update(
                world.ctx, meeting.id, MeetingUpdate(expected_revision=0, project_id=hidden.id)
            )
        with pytest.raises(NotFoundError):
            await records(db).update(
                world.ctx, meeting.id, MeetingUpdate(expected_revision=0, project_id=uuid.uuid4())
            )
        with pytest.raises(AuthorizationError):
            await records(db).update(
                viewer, meeting.id, MeetingUpdate(expected_revision=0, project_id=visible.id)
            )

    async def test_remembering_a_project_without_a_series_changes_only_the_meeting(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        meeting = await held(db, world)

        moved = await records(db).update(
            world.ctx,
            meeting.id,
            MeetingUpdate(
                expected_revision=0, project_id=launch.id, remember_project_for_series=True
            ),
        )

        assert moved.project_id == launch.id and moved.series_id is None

    async def test_choosing_which_version_is_read(self, db, world):
        meeting = await held(db, world)
        locked = await meeting_repo.lock(db, meeting.id)
        assert locked is not None
        final = await meeting_repo.add_version(
            db, locked, origin=TranscriptOrigin.FINAL, provider="openai", model="whisper-1"
        )
        final.status = "ready"
        await db.flush()

        chosen = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, current_version=2)
        )
        same = await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=1, current_version=2)
        )

        assert chosen.current_version == 2 and same.revision == 1
        assert (await records(db).history(meeting))[0].after == {"version": 2}
        with pytest.raises(BadRequestError):
            await records(db).update(
                world.ctx, meeting.id, MeetingUpdate(expected_revision=1, current_version=7)
            )

    async def test_a_reader_following_the_call_reads_only_what_was_added(self, db, world):
        meeting = await held(db, world)
        locked = await meeting_repo.lock(db, meeting.id)
        assert locked is not None
        # A minute heard late is added after the lines that were said after it.
        await meeting_repo.append_lines(
            db,
            locked,
            lines=[("", "late", AT - timedelta(seconds=30))],
            source=LineSource.SPEECH_TO_TEXT,
        )
        await meeting_repo.add_chat(db, meeting.id, [("Bo", "one"), ("Cy", "two")], at=AT)

        _, added, _ = await records(db).transcript(meeting, version=None, after=1)
        _, whole, _ = await records(db).transcript(meeting, version=None)
        later = await records(db).chat(meeting, after=0)

        assert [(line.seq, line.text) for line in added] == [(2, "late")]
        assert [line.text for line in whole] == ["late", "Hello", "Hi there"]
        assert [message.text for message in later] == ["two"]

    async def test_the_line_count_shown_is_the_version_reads(self, db, world):
        meeting = await held(db, world)
        locked = await meeting_repo.lock(db, meeting.id)
        assert locked is not None
        # A minute transcribed after the call closed still counts in the live version.
        await meeting_repo.append_lines(
            db, locked, lines=[("", "late", AT)], source=LineSource.SPEECH_TO_TEXT
        )
        final = await meeting_repo.add_version(
            db, locked, origin=TranscriptOrigin.FINAL, provider="openai", model="whisper-1"
        )
        await meeting_repo.add_version_lines(
            db, final, lines=[("Ann", "Hello", AT)], source=LineSource.SPEECH_TO_TEXT
        )
        final.status = "ready"
        await db.flush()

        live = await records(db).detail(world.ctx, meeting)
        await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, current_version=2)
        )
        [listed] = await records(db).listed(world.ctx, [meeting])

        assert live.transcript_lines == 3
        assert listed.transcript_lines == 1
        assert (await records(db).detail(world.ctx, meeting)).transcript_lines == 1

    async def test_a_version_still_being_made_cannot_be_chosen(self, db, world):
        meeting = await held(db, world)
        locked = await meeting_repo.lock(db, meeting.id)
        assert locked is not None
        await meeting_repo.add_version(
            db, locked, origin=TranscriptOrigin.FINAL, provider=None, model=None
        )

        with pytest.raises(BadRequestError):
            await records(db).update(
                world.ctx, meeting.id, MeetingUpdate(expected_revision=0, current_version=2)
            )

    @pytest.mark.parametrize(
        "values",
        [{"status": MeetingStatus.IN_CALL.value}, {"final_status": "running"}],
        ids=["bot_in_call", "final_pass_running"],
    )
    async def test_nothing_in_the_transcript_is_corrected_while_it_is_written(
        self, db, world, values
    ):
        meeting = await held(db, world)
        await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(**values))

        with pytest.raises(ConflictError):
            await records(db).correct_line(
                world.ctx, meeting.id, 0, LineCorrection(expected_revision=0, text="Hey")
            )
        with pytest.raises(ConflictError):
            await records(db).update(
                world.ctx, meeting.id, MeetingUpdate(expected_revision=0, current_version=2)
            )

    async def test_the_first_line_correction_copies_the_version_and_the_rest_edit_the_copy(
        self, db, world
    ):
        meeting = await held(db, world)

        line, name = await records(db).correct_line(
            world.ctx, meeting.id, 0, LineCorrection(expected_revision=0, text="Hello all")
        )
        await records(db).correct_line(
            world.ctx, meeting.id, 1, LineCorrection(expected_revision=1, speaker="Robert")
        )

        await db.refresh(meeting)
        assert (line.version, line.text, name) == (2, "Hello all", "Ann")
        assert meeting.current_version == 2 and meeting.revision == 2
        versions = await records(db).versions(meeting)
        assert [(v.number, v.origin, v.based_on, v.lines, v.status) for v in versions] == [
            (1, "live", None, 2, "ready"),
            (2, "edit", 1, 2, "ready"),
        ]
        assert versions[1].created_by_user_id == world.ctx.user_id
        live = await meeting_repo.list_lines(db, meeting.id, version=1)
        assert [(x.speaker, x.text) for x in live] == [("Ann", "Hello"), ("Bob", "Hi there")]
        number, edited, _ = await records(db).transcript(meeting, version=None)
        assert number == 2
        assert [(x.speaker, x.text) for x in edited] == [
            ("Ann", "Hello all"),
            ("Robert", "Hi there"),
        ]
        assert [c.target for c in await records(db).history(meeting)] == ["2:1", "2:0"]
        people = {p.speaker: p.source for p in await records(db).participants(meeting)}
        assert people == {"Ann": "captions", "Bob": "captions", "Robert": "manual"}

    async def test_a_correction_that_changes_nothing_is_not_one(self, db, world):
        meeting = await held(db, world)

        line, _ = await records(db).correct_line(
            world.ctx,
            meeting.id,
            0,
            LineCorrection(expected_revision=0, text="Hello", speaker="Ann"),
        )

        await db.refresh(meeting)
        assert (line.version, meeting.revision, meeting.current_version) == (1, 0, 1)

    async def test_a_line_that_is_not_there_is_not_found(self, db, world):
        meeting = await held(db, world)

        with pytest.raises(NotFoundError):
            await records(db).correct_line(
                world.ctx, meeting.id, 9, LineCorrection(expected_revision=0, text="X")
            )

    async def test_a_corrected_line_reads_with_its_speakers_corrected_name(self, db, world):
        meeting = await held(db, world)
        await records(db).map_speaker(
            world.ctx,
            meeting.id,
            SpeakerMapping(expected_revision=0, speaker="Ann", name="Ann Smith"),
        )

        _, name = await records(db).correct_line(
            world.ctx, meeting.id, 0, LineCorrection(expected_revision=1, text="Hi")
        )

        assert name == "Ann Smith"

    async def test_a_named_version_is_read_and_an_unknown_one_is_not_found(self, db, world):
        meeting = await held(db, world)
        await records(db).map_speaker(
            world.ctx, meeting.id, SpeakerMapping(expected_revision=0, speaker="Bob", name="Robert")
        )

        number, lines, names = await records(db).transcript(meeting, version=1)

        assert number == 1 and len(lines) == 2 and names == {"Bob": "Robert"}
        with pytest.raises(NotFoundError):
            await records(db).transcript(meeting, version=5)


class TestPeople:
    async def test_every_speaker_the_captions_name_is_a_participant_once(self, db, world):
        meeting = await join(db, world.ctx)
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "a", AT), ("", "b", AT)])
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "c", AT), ("Bob", "d", AT)])
        await meeting_repo.append_lines(
            db, meeting, lines=[("", "heard", AT)], source=LineSource.SPEECH_TO_TEXT
        )
        await meeting_repo.append_lines(db, meeting, lines=[("", "unnamed caption", AT)])

        people = await records(db).participants(meeting)

        assert [(p.name, p.speaker, p.source, p.user_id) for p in people] == [
            ("Ann", "Ann", "captions", None),
            ("Bob", "Bob", "captions", None),
        ]

    async def test_a_speaker_named_with_a_members_email_is_linked_to_them(self, db, world):
        meeting = await held(db, world)
        colleague = await stranger(db, world.ctx)
        email = await email_of(db, colleague.user_id)

        mapped = await records(db).map_speaker(
            world.ctx,
            meeting.id,
            SpeakerMapping(
                expected_revision=0, speaker="Bob", name="Bob Stone", email=email.upper()
            ),
        )

        assert (mapped.name, mapped.email, mapped.user_id) == (
            "Bob Stone",
            email,
            colleague.user_id,
        )
        correction = (await records(db).history(meeting))[0]
        assert (correction.kind, correction.target) == ("speaker", "Bob")
        assert correction.before == {"name": "Bob", "email": None}

    @pytest.mark.parametrize("captioned", [True, False])
    async def test_a_speaker_named_with_an_invitees_email_becomes_that_invitee(
        self, db, world, captioned
    ):
        meeting = await held(db, world, lines=(("Bob" if captioned else "Ann", "Hello"),))
        invitee = await meeting_repo.add_participant(
            db,
            meeting.id,
            name="Bob Stone",
            speaker=None,
            email="bob@example.com",
            user_id=None,
            source=ParticipantSource.CALENDAR,
        )

        mapped = await records(db).map_speaker(
            world.ctx,
            meeting.id,
            SpeakerMapping(
                expected_revision=0, speaker="Bob", name="Bob Stone", email="bob@example.com"
            ),
        )

        assert mapped.id == invitee.id
        people = await records(db).participants(meeting)
        assert [(p.name, p.speaker, p.source) for p in people if p.name != "Ann"] == [
            ("Bob Stone", "Bob", "calendar")
        ]

    async def test_a_name_alone_never_links_a_member(self, db, world):
        meeting = await held(db, world)
        colleague = await stranger(db, world.ctx)
        user = await db.get(User, colleague.user_id)
        assert user is not None
        user.full_name = "Bob"
        await db.flush()

        mapped = await records(db).map_speaker(
            world.ctx, meeting.id, SpeakerMapping(expected_revision=0, speaker="Bob", name="Bob")
        )

        assert mapped.user_id is None
        assert await records(db).share_proposal(world.ctx, meeting.id) == []

    async def test_the_database_refuses_a_member_without_an_email(self, db, world):
        meeting = await held(db, world)
        db.add(
            MeetingParticipant(
                meeting_id=meeting.id, name="X", user_id=world.ctx.user_id, source="manual"
            )
        )

        with pytest.raises(IntegrityError):
            await db.flush()

    async def test_an_inactive_or_outside_account_is_not_a_member(self, db, world):
        meeting = await held(db, world)
        colleague = await stranger(db, world.ctx)
        user = await db.get(User, colleague.user_id)
        assert user is not None
        user.is_active = False
        outsider, _ = await seed_member(db)
        await db.flush()

        for speaker, email in (("Ann", user.email), ("Bob", outsider.email)):
            mapped = await records(db).map_speaker(
                world.ctx,
                meeting.id,
                SpeakerMapping(
                    expected_revision=(await db.get(Meeting, meeting.id)).revision,
                    speaker=speaker,
                    name=speaker,
                    email=email,
                ),
            )
            assert mapped.user_id is None

    async def test_a_speaker_nobody_captioned_is_added_when_named(self, db, world):
        meeting = await held(db, world)

        mapped = await records(db).map_speaker(
            world.ctx, meeting.id, SpeakerMapping(expected_revision=0, speaker="Guest 3", name="Cy")
        )

        assert (mapped.speaker, mapped.source) == ("Guest 3", "manual")
        assert (await records(db).history(meeting))[0].before is None

    async def test_someone_is_added_by_email_once_and_can_be_taken_off(self, db, world):
        meeting = await held(db, world)
        colleague = await stranger(db, world.ctx)
        email = await email_of(db, colleague.user_id)

        added = await records(db).add_participant(
            world.ctx, meeting.id, ParticipantCreate(name="Cara", email=email)
        )
        with pytest.raises(ConflictError):
            await records(db).add_participant(
                world.ctx, meeting.id, ParticipantCreate(name="Cara again", email=email.upper())
            )
        await records(db).remove_participant(world.ctx, meeting.id, added.id)

        assert (added.speaker, added.user_id, added.source) == (None, colleague.user_id, "manual")
        assert {p.name for p in await records(db).participants(meeting)} == {"Ann", "Bob"}
        with pytest.raises(NotFoundError):
            await records(db).remove_participant(world.ctx, meeting.id, added.id)


class TestSharing:
    async def test_members_recognized_by_email_are_proposed_until_shared(self, db, world):
        meeting = await held(db, world)
        colleague = await stranger(db, world.ctx)
        email = await email_of(db, colleague.user_id)
        owner_email = await email_of(db, world.ctx.user_id)
        await records(db).map_speaker(
            world.ctx,
            meeting.id,
            SpeakerMapping(expected_revision=0, speaker="Bob", name="Bob", email=email),
        )
        await records(db).add_participant(
            world.ctx, meeting.id, ParticipantCreate(name="Me", email=owner_email)
        )

        proposal = await records(db).share_proposal(world.ctx, meeting.id)
        await records(db).share(world.ctx, meeting.id, colleague.user_id)
        await records(db).share(world.ctx, meeting.id, colleague.user_id)

        assert [(user.id, names) for user, names in proposal] == [(colleague.user_id, ["Bob"])]
        assert await records(db).share_proposal(world.ctx, meeting.id) == []
        shares = await records(db).shares(world.ctx, meeting.id)
        assert [(share.shared_by_user_id, user.id) for share, user in shares] == [
            (world.ctx.user_id, colleague.user_id)
        ]

    async def test_a_share_needs_another_active_member_here(self, db, world):
        meeting = await held(db, world)
        outsider, _ = await seed_member(db)

        for user_id in (world.ctx.user_id, outsider.id):
            with pytest.raises(BadRequestError):
                await records(db).share(world.ctx, meeting.id, user_id)

    async def test_unsharing_takes_the_meeting_away_again(self, db, world):
        meeting = await held(db, world)
        reader = await stranger(db, world.ctx)
        await records(db).share(world.ctx, meeting.id, reader.user_id)

        await records(db).unshare(world.ctx, meeting.id, reader.user_id)

        with pytest.raises(NotFoundError):
            await records(db).readable(reader, meeting.id)
        with pytest.raises(NotFoundError):
            await records(db).unshare(world.ctx, meeting.id, reader.user_id)


class TestAttachments:
    async def test_a_note_an_own_upload_and_a_readable_meeting_attach(self, db, world):
        meeting = await held(db, world)
        earlier = await held(db, world, url=OTHER_LINK)
        upload = ChatFile(
            user_id=world.ctx.user_id,
            organization_id=world.ctx.organization_id,
            filename="agenda.pdf",
            mime_type="application/pdf",
            size=10,
            storage_path="x/agenda.pdf",
            file_type="document",
        )
        db.add(upload)
        await db.flush()

        for data in (
            AttachmentCreate(kind=AttachmentKind.NOTE, title="Agenda", note="1. Budget"),
            AttachmentCreate(kind=AttachmentKind.FILE, title="Deck", chat_file_id=upload.id),
            AttachmentCreate(
                kind=AttachmentKind.MEETING, title="Last week", linked_meeting_id=earlier.id
            ),
        ):
            await records(db).attach(world.ctx, meeting.id, data)

        attached = await records(db).attachments(meeting)
        assert [(a.kind, a.note, a.chat_file_id, a.linked_meeting_id) for a in attached] == [
            ("note", "1. Budget", None, None),
            ("file", None, upload.id, None),
            ("meeting", None, None, earlier.id),
        ]
        await records(db).detach(world.ctx, meeting.id, attached[0].id)
        assert len(await records(db).attachments(meeting)) == 2
        with pytest.raises(NotFoundError):
            await records(db).detach(world.ctx, meeting.id, attached[0].id)

    async def test_someone_elses_upload_or_meeting_does_not_attach(self, db, world):
        meeting = await held(db, world)
        other = await stranger(db, world.ctx)
        theirs = ChatFile(
            user_id=other.user_id,
            organization_id=world.ctx.organization_id,
            filename="secret.txt",
            mime_type="text/plain",
            size=3,
            storage_path="x/secret.txt",
            file_type="text",
        )
        db.add(theirs)
        await db.flush()
        their_meeting = await join(db, other, url=OTHER_LINK)

        with pytest.raises(BadRequestError):
            await records(db).attach(
                world.ctx,
                meeting.id,
                AttachmentCreate(kind=AttachmentKind.FILE, title="Secret", chat_file_id=theirs.id),
            )
        with pytest.raises(NotFoundError):
            await records(db).attach(
                world.ctx,
                meeting.id,
                AttachmentCreate(
                    kind=AttachmentKind.MEETING, title="Theirs", linked_meeting_id=their_meeting.id
                ),
            )
        with pytest.raises(BadRequestError):
            await records(db).attach(
                world.ctx,
                meeting.id,
                AttachmentCreate(
                    kind=AttachmentKind.MEETING, title="Me", linked_meeting_id=meeting.id
                ),
            )

    async def test_corrections_are_deleted_with_their_meeting(self, db, world):
        meeting = await held(db, world)
        await records(db).update(
            world.ctx, meeting.id, MeetingUpdate(expected_revision=0, title="T")
        )

        await meeting_repo.delete_closed(db, meeting.id)

        left = await db.execute(
            select(MeetingCorrection).where(MeetingCorrection.meeting_id == meeting.id)
        )
        assert left.scalars().all() == []


class TestProcessing:
    async def test_a_meeting_is_processing_while_its_pass_or_a_summary_is_being_written(
        self, db, world
    ):
        meeting = await held(db, world)
        assert await records(db).processing(meeting) is False

        meeting.final_status = FinalPassStatus.RUNNING.value
        assert await records(db).processing(meeting) is True

        meeting.final_status = FinalPassStatus.READY.value
        db.add(MeetingSummary(meeting_id=meeting.id, number=1, origin="assistant", status="queued"))
        await db.flush()
        assert await records(db).processing(meeting) is True

    async def test_a_minute_the_captions_missed_still_being_heard_holds_corrections(
        self, db, world
    ):
        meeting = await held(db, world)
        meeting.final_status = FinalPassStatus.READY.value
        minute = MeetingAudioSegment(
            meeting_id=meeting.id,
            seq=0,
            storage_path="meetings/gap.webm",
            mime_type="audio/webm",
            started_at=datetime.now(UTC),
            duration_ms=60_000,
            bytes=3,
            live_transcribed=True,
        )
        db.add(minute)
        await db.flush()

        assert await records(db).processing(meeting) is True
        with pytest.raises(ConflictError):
            await transcript_settled(db, meeting)

        await meeting_repo.settle_live_segment(db, meeting.id, 0)
        assert await records(db).processing(meeting) is False
        await transcript_settled(db, meeting)


class TestAskingAnAgent:
    async def _turns(self, db: AsyncSession, conversation: Conversation) -> list[Message]:
        rows = await db.scalars(select(Message).where(Message.conversation_id == conversation.id))
        return list(rows.all())

    async def test_the_owner_gets_a_private_chat_given_the_whole_meeting(self, db, world):
        meeting = await held(db, world)
        meeting.title = "Launch sync"
        meeting.agent_id = None
        meeting.current_summary = 1
        db.add_all(
            [
                MeetingSummary(
                    meeting_id=meeting.id,
                    number=1,
                    origin="assistant",
                    status="ready",
                    body="We ship on Friday.",
                    decisions=["Ship Friday"],
                ),
                MeetingChatMessage(
                    meeting_id=meeting.id,
                    seq=1,
                    sender="Bob",
                    text="When?",
                    said_at=AT,
                    reply="Friday",
                    reply_sent=True,
                ),
            ]
        )
        await db.flush()

        conversation, asked = await records(db).ask(world.ctx, meeting.id)

        assert asked.id == meeting.id
        assert conversation.user_id == world.ctx.user_id
        assert conversation.organization_id == world.ctx.organization_id
        assert conversation.title == "About: Launch sync"
        [turn] = await self._turns(db, conversation)
        assert turn.role == "user"
        assert turn.author_user_id == world.ctx.user_id
        assert "Launch sync" in turn.content
        assert "Ann: Hello" not in turn.content
        context = turn.attachment_context or ""
        assert "The meeting, as the platform recorded it:" in context
        for said in ("We ship on Friday.", "- Ship Friday", "Bob: When?", "Friday", "Ann: Hello"):
            assert said in context
        # The member sees when the meeting was taken and how much of it the agent got.
        assert "transcript version 1, 2 lines." in turn.content
        assert "transcript version 1, 2 lines" in context

    async def test_a_long_transcript_keeps_its_start_and_its_end(self, db, world, monkeypatch):
        monkeypatch.setattr(summaries_module, "ASK_TRANSCRIPT_CHARS", 60)
        meeting = await held(db, world, lines=[("", f"line {n}") for n in range(2, 12)])

        conversation, _ = await records(db).ask(world.ctx, meeting.id)

        [turn] = await self._turns(db, conversation)
        context = turn.attachment_context or ""
        assert "line 11" in context and "lines cut here" in context and "line 6" not in context
        assert "the middle cut." in turn.content

    async def test_a_reader_gets_a_chat_of_their_own_and_a_stranger_none(self, db, world):
        meeting = await held(db, world)
        reader = await stranger(db, world.ctx)
        await records(db).share(world.ctx, meeting.id, reader.user_id)

        conversation, _ = await records(db).ask(reader, meeting.id)

        assert conversation.user_id == reader.user_id
        assert conversation.title == "About: Untitled meeting"
        with pytest.raises(NotFoundError):
            await records(db).ask(await stranger(db, world.ctx), meeting.id)

    async def test_a_chat_opened_during_the_call_says_it_was_still_going(self, db, world):
        meeting = await join(db, world.ctx)

        conversation, _ = await records(db).ask(world.ctx, meeting.id)

        [turn] = await self._turns(db, conversation)
        assert turn.content.endswith("0 lines; the call was still going.")

    async def test_a_meeting_with_no_transcript_says_so(self, db, world):
        meeting = await close(db, await join(db, world.ctx))

        conversation, _ = await records(db).ask(world.ctx, meeting.id)

        [turn] = await self._turns(db, conversation)
        assert "None: nothing was captured, or it was deleted." in (turn.attachment_context or "")
        assert "## Summary" not in (turn.attachment_context or "")
