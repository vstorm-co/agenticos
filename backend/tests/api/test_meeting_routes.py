"""`/meetings`: the console's routes over a member's meetings (#2093).

What each one may do is the service's (`tests/integration/test_meeting_records.py`);
what is left is the route - which service call it makes, what it answers, and that
the reader's own meetings say so.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.api import deps
from app.core.config import settings
from app.core.permissions import AuthContext
from app.db.models.meeting import AttachmentKind
from app.main import app
from app.schemas.meeting import (
    AssistantSettingsWrite,
    AttachmentCreate,
    CalendarSettingsWrite,
    CandidateDecision,
    ComparedSummary,
    EarlierMeeting,
    EffectiveAssistantSettings,
    LineCorrection,
    MeetingDetail,
    MeetingItem,
    MeetingKept,
    MeetingReadiness,
    MeetingUpdate,
    ReadinessCheck,
    SeriesFollow,
    SinceLast,
    SummaryComparison,
    SummaryEdit,
    SummaryRedelivery,
    TasksAdd,
    UpcomingMeetingList,
)

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
CTX = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="member")


def meeting(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "user_id": CTX.user_id,
        "title": "Weekly sync",
        "platform": "google_meet",
        "url": "https://meet.google.com/abc-defg-hij",
        "status": "ended",
        "guest_name": "AgenticOS notetaker",
        "captions_on": True,
        "chat_notice_sent": True,
        "joined_as_account": False,
        "caption_language": None,
        "caption_language_applied": False,
        "transcript_lines": 2,
        "records_audio": True,
        "answers_chat": True,
        "shows_avatar": True,
        "final_status": "ready",
        "current_version": 1,
        "leave_reason": "call_ended",
        "error": None,
        "created_at": NOW,
        "joined_at": NOW,
        "last_caption_at": NOW,
        "stop_requested_at": None,
        "ended_at": NOW,
        "project_id": None,
        "series_id": None,
        "current_summary": 1,
        "final_error": None,
        "audio_segments": 0,
        "audio_gap_ms": 0,
        "audio_deleted_at": None,
        "transcript_erased_at": None,
        "summary_erased_at": None,
        "records_erased_at": None,
        "revision": 3,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def line(seq: int, speaker: str, text: str) -> SimpleNamespace:
    return SimpleNamespace(seq=seq, source="captions", speaker=speaker, text=text, spoken_at=NOW)


@pytest.fixture
def services() -> Iterator[SimpleNamespace]:
    records = MagicMock()
    records.processing = AsyncMock(return_value=False)

    async def detail(ctx: AuthContext, row: SimpleNamespace) -> MeetingDetail:
        kept = MeetingKept(audio=False, transcript=True, summary=True, records=False)
        processing = await records.processing(row)
        return MeetingDetail.of(
            row, reader=ctx.user_id, processing=processing, kept=kept, lines=row.transcript_lines
        )

    async def listed(ctx: AuthContext, rows: list[SimpleNamespace]) -> list[MeetingItem]:
        return [MeetingItem.of(row, reader=ctx.user_id, lines=0) for row in rows]

    records.detail = detail
    records.listed = listed
    meetings = MagicMock()
    assistant = MagicMock()
    calendar = MagicMock()
    readiness = MagicMock()
    removals = MagicMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_meeting_record_service] = lambda: records
    app.dependency_overrides[deps.get_meeting_service] = lambda: meetings
    app.dependency_overrides[deps.get_meeting_assistant_service] = lambda: assistant
    app.dependency_overrides[deps.get_meeting_calendar_service] = lambda: calendar
    app.dependency_overrides[deps.get_meeting_readiness_service] = lambda: readiness
    app.dependency_overrides[deps.get_meeting_file_removal_service] = lambda: removals
    yield SimpleNamespace(
        records=records,
        meetings=meetings,
        assistant=assistant,
        calendar=calendar,
        readiness=readiness,
        removals=removals,
    )
    app.dependency_overrides.clear()


async def call(method: str, path: str, **kwargs: object):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, f"{settings.API_V1_STR}/meetings{path}", **kwargs)


async def test_only_org_admins_can_open_or_remove_the_meet_account(services):
    account_id = uuid.uuid4()
    service = SimpleNamespace(
        status=AsyncMock(return_value={"account_id": account_id, "can_connect": True}),
        connect=AsyncMock(
            return_value=SimpleNamespace(run_id="sign-in-meet-42", call_id="sign-in")
        ),
        disconnect=AsyncMock(),
    )
    app.dependency_overrides[deps.get_meeting_account_service] = lambda: service
    app.dependency_overrides[deps.get_current_user] = lambda: SimpleNamespace(
        full_name="Ada", email="ada@example.org"
    )
    paths = [
        ("GET", "/google-account"),
        ("POST", "/google-account/sign-in"),
        ("DELETE", f"/google-account/{account_id}"),
    ]
    for method, path in paths:
        assert (await call(method, path)).status_code == 403
    admin = AuthContext(user_id=CTX.user_id, organization_id=CTX.organization_id, role="admin")
    app.dependency_overrides[deps.get_auth_context] = lambda: admin
    read, started, removed = [await call(method, path) for method, path in paths]
    assert read.json() == {"account_id": str(account_id), "can_connect": True}
    assert started.status_code == 201
    assert started.json() == {"run_id": "sign-in-meet-42", "call_id": "sign-in"}
    assert removed.status_code == 204
    service.connect.assert_awaited_once_with(admin, holder="Ada")
    service.disconnect.assert_awaited_once_with(admin, account_id)


async def test_readiness_is_read_for_the_agent_and_platform_asked_about(services):
    agent_id = uuid.uuid4()
    services.readiness.check = AsyncMock(
        return_value=MeetingReadiness(
            ready=False,
            checks=[ReadinessCheck(key="workers", status="blocked", code="none")],
        )
    )

    response = await call("GET", f"/readiness?agent_id={agent_id}&platform=teams")
    refused = await call("GET", "/readiness?platform=zoom")

    assert response.status_code == 200
    assert response.json() == {
        "ready": False,
        "checks": [{"key": "workers", "status": "blocked", "code": "none", "limit": None}],
    }
    services.readiness.check.assert_awaited_once_with(CTX, agent_id=agent_id, platform="teams")
    assert refused.status_code == 422


def removal(**changes: object) -> SimpleNamespace:
    fields: dict[str, object] = {
        "id": uuid.uuid4(),
        "meeting_id": uuid.uuid4(),
        "whole": True,
        "meeting_created_at": NOW,
        "status": "removing",
        "error": None,
        "created_at": NOW,
        "finished_at": None,
    }
    return SimpleNamespace(**(fields | changes))


async def test_a_deleted_meeting_answers_with_the_removal_of_its_files(services):
    meeting_row = meeting()
    services.records.owned = AsyncMock(return_value=meeting_row)
    queued = removal(meeting_id=meeting_row.id)
    services.meetings.delete = AsyncMock(return_value=queued)

    response = await call("DELETE", f"/{meeting_row.id}")

    assert response.status_code == 202
    assert response.json()["status"] == "removing"
    assert response.json()["meeting_id"] == str(meeting_row.id)
    services.meetings.delete.assert_awaited_once_with(meeting_row)


async def test_file_removals_are_listed_read_and_tried_again(services):
    failed = removal(status="failed", error="The removal stopped before it finished")
    services.removals.unfinished = AsyncMock(return_value=[failed])
    services.removals.get = AsyncMock(return_value=failed)
    services.removals.retry = AsyncMock(return_value=removal(id=failed.id))

    listed = await call("GET", "/file-removals")
    read = await call("GET", f"/file-removals/{failed.id}")
    retried = await call("POST", f"/file-removals/{failed.id}/retry")

    assert [item["status"] for item in listed.json()] == ["failed"]
    assert read.json()["error"] == "The removal stopped before it finished"
    assert retried.json()["status"] == "removing"
    services.removals.unfinished.assert_awaited_once_with(CTX)
    services.removals.get.assert_awaited_once_with(CTX, failed.id)
    services.removals.retry.assert_awaited_once_with(CTX, failed.id)


async def test_a_summary_is_compared_with_the_one_read_for_a_reader(services):
    row = meeting()
    services.records.readable = AsyncMock(return_value=row)
    side = {
        "origin": "assistant",
        "transcript_version": 1,
        "based_on": None,
        "created_at": NOW,
    }
    services.assistant.comparison = AsyncMock(
        return_value=SummaryComparison(
            read=ComparedSummary(number=1, **side),
            other=ComparedSummary(number=2, **side),
            transcript=None,
            decisions=[],
            kept_decisions=1,
            tasks=[],
            same_tasks=2,
        )
    )

    response = await call("GET", f"/{row.id}/summaries/2/comparison")

    assert response.status_code == 200
    assert (response.json()["other"]["number"], response.json()["same_tasks"]) == (2, 2)
    services.assistant.comparison.assert_awaited_once_with(CTX, row, 2)


async def test_the_list_says_which_meetings_are_the_readers_own(services):
    mine, theirs = meeting(), meeting(user_id=uuid.uuid4())
    services.records.list_meetings = AsyncMock(return_value=([mine, theirs], 2))
    project_id = uuid.uuid4()

    response = await call("GET", f"?owned=true&project_id={project_id}&skip=5&limit=2")

    body = response.json()
    assert response.status_code == 200 and body["total"] == 2
    assert [(i["id"], i["owned"]) for i in body["items"]] == [
        (str(mine.id), True),
        (str(theirs.id), False),
    ]
    assert services.records.list_meetings.await_args is not None
    assert services.records.list_meetings.await_args.kwargs == {
        "owned_only": True,
        "project_id": project_id,
        "series_id": None,
        "skip": 5,
        "limit": 2,
    }


@pytest.mark.security
async def test_a_shared_meeting_reads_with_its_revision_but_without_the_call_link(services):
    row = meeting(user_id=uuid.uuid4())
    services.records.readable = AsyncMock(return_value=row)
    services.records.processing = AsyncMock(return_value=True)

    response = await call("GET", f"/{row.id}")

    body = response.json()
    assert (body["revision"], body["owned"], body["title"]) == (3, False, "Weekly sync")
    assert body["url"] is None
    assert row.url not in response.text
    assert body["processing"] is True
    assert body["kept"] == {"audio": False, "transcript": True, "summary": True, "records": False}
    services.records.processing.assert_awaited_once_with(row)
    assert "user_id" not in body


async def test_a_correction_goes_to_the_service_as_sent(services):
    row = meeting(title="New")
    services.records.update = AsyncMock(return_value=row)

    response = await call("PATCH", f"/{row.id}", json={"expected_revision": 3, "title": "New"})

    assert response.status_code == 200 and response.json()["owned"] is True
    assert response.json()["url"] == row.url
    assert services.records.update.await_args is not None
    sent = services.records.update.await_args.args[2]
    assert sent.model_fields_set == {"expected_revision", "title"}


async def test_leave_acts_on_the_owners_meeting(services):
    row = meeting(status="in_call")
    services.records.owned = AsyncMock(return_value=row)
    services.meetings.leave = AsyncMock(
        return_value=meeting(status="in_call", stop_requested_at=NOW)
    )

    left = await call("POST", f"/{row.id}/leave")

    assert left.json()["stop_requested_at"] is not None
    services.meetings.leave.assert_awaited_once_with(row)


async def test_the_recording_is_transcribed_again_and_reads_as_processing(services):
    row = meeting(final_status="queued")
    services.records.transcribe_again = AsyncMock(return_value=row)
    services.records.processing = AsyncMock(return_value=True)

    response = await call("POST", f"/{row.id}/transcribe")

    assert response.status_code == 200 and response.json()["processing"] is True
    services.records.transcribe_again.assert_awaited_once()


async def test_parts_of_a_meeting_are_erased_as_chosen(services):
    row = meeting()
    services.records.owned = AsyncMock(return_value=row)
    services.meetings.erase = AsyncMock(return_value=meeting(transcript_erased_at=NOW))

    erased = await call("POST", f"/{row.id}/erase", json={"transcript": True})
    nothing = await call("POST", f"/{row.id}/erase", json={})

    assert erased.status_code == 200
    assert erased.json()["transcript_erased_at"] is not None
    [(_, parts)] = [awaited.args for awaited in services.meetings.erase.await_args_list]
    assert (parts.audio, parts.transcript, parts.summary, parts.records) == (
        False,
        True,
        False,
        False,
    )
    assert nothing.status_code == 422


async def test_asking_about_a_meeting_opens_a_chat_for_its_agent(services):
    row, agent_id, conversation_id = meeting(), uuid.uuid4(), uuid.uuid4()
    row.agent_id = agent_id
    services.records.ask = AsyncMock(return_value=(SimpleNamespace(id=conversation_id), row))

    response = await call("POST", f"/{row.id}/ask")

    assert response.status_code == 201
    assert response.json() == {
        "conversation_id": str(conversation_id),
        "agent_id": str(agent_id),
    }
    services.records.ask.assert_awaited_once_with(CTX, row.id)


async def test_the_transcript_names_speakers_as_corrected(services):
    row = meeting()
    services.records.readable = AsyncMock(return_value=row)
    services.records.versions = AsyncMock(
        return_value=[
            SimpleNamespace(
                number=1,
                origin="live",
                status="ready",
                provider=None,
                model=None,
                lines=2,
                error=None,
                based_on=None,
                created_at=NOW,
            )
        ]
    )
    services.records.transcript = AsyncMock(
        return_value=(1, [line(0, "Ann", "Hello"), line(1, "", "Hi")], {"Ann": "Ann Smith"})
    )

    transcript = (await call("GET", f"/{row.id}/transcript?version=1")).json()
    versions = (await call("GET", f"/{row.id}/versions")).json()

    assert (transcript["version"], transcript["revision"]) == (1, 3)
    assert [(x["speaker"], x["name"]) for x in transcript["lines"]] == [
        ("Ann", "Ann Smith"),
        ("", ""),
    ]
    assert services.records.transcript.await_args is not None
    assert services.records.transcript.await_args.kwargs == {"version": 1, "after": None}
    assert versions[0]["origin"] == "live"

    await call("GET", f"/{row.id}/transcript?after=7")
    assert services.records.transcript.await_args is not None
    assert services.records.transcript.await_args.kwargs == {"version": None, "after": 7}


async def test_a_corrected_line_answers_with_its_speakers_name(services):
    row = meeting()
    services.records.correct_line = AsyncMock(return_value=(line(4, "Bob", "Fixed"), "Robert"))

    response = await call(
        "PATCH", f"/{row.id}/transcript/4", json={"expected_revision": 3, "text": "Fixed"}
    )

    assert response.json()["name"] == "Robert"
    assert services.records.correct_line.await_args is not None
    assert services.records.correct_line.await_args.args[2] == 4


async def test_people_speakers_and_history(services):
    row = meeting()
    person = SimpleNamespace(
        id=uuid.uuid4(),
        name="Bob Stone",
        speaker="Bob",
        email="bob@example.com",
        user_id=uuid.uuid4(),
        source="manual",
    )
    services.records.readable = AsyncMock(return_value=row)
    services.records.participants = AsyncMock(return_value=[person])
    services.records.add_participant = AsyncMock(return_value=person)
    services.records.remove_participant = AsyncMock()
    services.records.map_speaker = AsyncMock(return_value=person)
    services.records.history = AsyncMock(
        return_value=[
            SimpleNamespace(
                revision=4,
                kind="speaker",
                target="Bob",
                before=None,
                after={"name": "Bob Stone", "email": "bob@example.com"},
                user_id=CTX.user_id,
                created_at=NOW,
            )
        ]
    )

    listed = await call("GET", f"/{row.id}/participants")
    added = await call(
        "POST", f"/{row.id}/participants", json={"name": "Bob", "email": "bob@example.com"}
    )
    removed = await call("DELETE", f"/{row.id}/participants/{person.id}")
    mapped = await call(
        "PUT",
        f"/{row.id}/speakers",
        json={"expected_revision": 3, "speaker": "Bob", "name": "Bob Stone"},
    )
    history = await call("GET", f"/{row.id}/history")

    assert listed.json()[0]["user_id"] == str(person.user_id)
    assert (added.status_code, removed.status_code, mapped.status_code) == (201, 204, 200)
    assert history.json()[0]["after"] == {"name": "Bob Stone", "email": "bob@example.com"}


async def test_a_participant_needs_a_real_email(services):
    response = await call(
        "POST", f"/{uuid.uuid4()}/participants", json={"name": "Bob", "email": "bob"}
    )

    assert response.status_code == 422


async def test_shares_and_the_proposal(services):
    row = meeting()
    member = SimpleNamespace(id=uuid.uuid4(), email="cara@example.com", full_name="Cara")
    services.records.shares = AsyncMock(return_value=[(SimpleNamespace(created_at=NOW), member)])
    services.records.share = AsyncMock()
    services.records.unshare = AsyncMock()
    services.records.share_proposal = AsyncMock(return_value=[(member, ["Cara", "C."])])

    shares = await call("GET", f"/{row.id}/shares")
    shared = await call("POST", f"/{row.id}/shares", json={"user_id": str(member.id)})
    unshared = await call("DELETE", f"/{row.id}/shares/{member.id}")
    proposal = await call("GET", f"/{row.id}/share-proposal")

    [share] = shares.json()
    assert (share["user_id"], share["email"], share["full_name"]) == (
        str(member.id),
        "cara@example.com",
        "Cara",
    )
    assert (shared.status_code, unshared.status_code) == (204, 204)
    assert services.records.share.await_args is not None
    assert services.records.share.await_args.args[2] == member.id
    assert proposal.json()[0]["names"] == ["Cara", "C."]


async def test_attachments(services):
    row = meeting()
    note = SimpleNamespace(
        id=uuid.uuid4(),
        kind="note",
        title="Agenda",
        note="1. Budget",
        chat_file_id=None,
        linked_meeting_id=None,
        created_at=NOW,
    )
    services.records.readable = AsyncMock(return_value=row)
    services.records.attachments = AsyncMock(return_value=[note])
    services.records.attach = AsyncMock(return_value=note)
    services.records.detach = AsyncMock()

    listed = await call("GET", f"/{row.id}/attachments")
    attached = await call(
        "POST",
        f"/{row.id}/attachments",
        json={"kind": "note", "title": "Agenda", "note": "1. Budget"},
    )
    detached = await call("DELETE", f"/{row.id}/attachments/{note.id}")

    assert listed.json()[0]["note"] == "1. Budget"
    assert (attached.status_code, detached.status_code) == (201, 204)


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": AttachmentKind.NOTE},
        {"kind": AttachmentKind.NOTE, "note": "x", "chat_file_id": uuid.uuid4()},
        {"kind": AttachmentKind.FILE, "note": "x"},
        {"kind": AttachmentKind.MEETING, "chat_file_id": uuid.uuid4()},
    ],
    ids=["nothing", "two", "wrong_for_file", "wrong_for_meeting"],
)
def test_an_attachment_gives_exactly_what_its_kind_needs(fields):
    with pytest.raises(ValidationError):
        AttachmentCreate(title="T", **fields)


def test_a_correction_names_the_revision_it_was_made_on():
    with pytest.raises(ValidationError):
        MeetingUpdate.model_validate({"title": "T"})
    with pytest.raises(ValidationError):
        LineCorrection.model_validate({"expected_revision": 0, "text": ""})


def summary(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "number": 1,
        "origin": "assistant",
        "status": "ready",
        "transcript_version": 1,
        "based_on": None,
        "run_id": uuid.uuid4(),
        "held": None,
        "deliveries": [],
        "error": None,
        "created_by_user_id": None,
        "created_at": NOW,
        "body": "We agreed the date.",
        "decisions": ["Monday"],
        "decision_lines": [4],
        "proposed_project_id": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def candidate(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "title": "Send the brief",
        "details": "",
        "assignee_name": "Ann",
        "assignee_user_id": None,
        "due_on": None,
        "line_seq": 0,
        "clear": True,
        "state": "proposed",
        "task_id": None,
        "task_table_id": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def own_settings(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {"instructions": "Name owners"}
    values.update(overrides)
    return SimpleNamespace(**values)


EFFECTIVE = EffectiveAssistantSettings(instructions=["Mention the budget"])


class TestSummaries:
    async def test_the_versions_are_listed_for_a_reader(self, services):
        row = meeting()
        services.records.readable = AsyncMock(return_value=row)
        services.assistant.summaries = AsyncMock(return_value=[summary(), summary(number=2)])

        response = await call("GET", f"/{row.id}/summaries")

        assert [s["number"] for s in response.json()] == [1, 2]
        services.assistant.summaries.assert_awaited_once_with(row)

    async def test_a_summary_reads_with_its_action_items(self, services):
        row = meeting()
        services.records.readable = AsyncMock(return_value=row)
        services.assistant.summary = AsyncMock(return_value=(summary(), [candidate()]))

        response = await call("GET", f"/{row.id}/summary?number=1")

        body = response.json()
        assert (body["body"], body["decisions"]) == ("We agreed the date.", ["Monday"])
        assert [t["title"] for t in body["tasks"]] == ["Send the brief"]
        assert services.assistant.summary.await_args is not None
        assert services.assistant.summary.await_args.kwargs == {"number": 1}
        assert body["since_last"] is None and body["decision_lines"] == [4]

    async def test_the_summary_read_carries_what_the_previous_meeting_left_open(self, services):
        row = meeting()
        services.records.readable = AsyncMock(return_value=row)
        services.assistant.summary = AsyncMock(return_value=(summary(), []))
        earlier = EarlierMeeting(
            meeting_id=uuid.uuid4(), title="Sync", platform="google_meet", created_at=NOW
        )
        services.assistant.since_last = AsyncMock(
            return_value=SinceLast(meeting=earlier, open=[], closed=[], suggested=[])
        )

        response = await call("GET", f"/{row.id}/summary")

        assert response.json()["since_last"]["meeting"]["title"] == "Sync"
        services.assistant.since_last.assert_awaited_once_with(CTX, row)

    async def test_an_edit_goes_to_the_service_as_sent(self, services):
        meeting_id = uuid.uuid4()
        services.assistant.edit = AsyncMock(
            return_value=(summary(number=2, origin="edit", based_on=1, body="Ours"), [])
        )

        response = await call(
            "PATCH", f"/{meeting_id}/summary", json={"expected_revision": 3, "body": "Ours"}
        )

        assert response.status_code == 200 and response.json()["origin"] == "edit"
        services.assistant.edit.assert_awaited_once_with(
            CTX, meeting_id, SummaryEdit(expected_revision=3, body="Ours")
        )

    async def test_a_failed_delivery_is_tried_again_through_the_service(self, services):
        meeting_id = uuid.uuid4()
        delivery = {"effect": "memory", "status": "delivered", "detail": None, "at": NOW}
        services.assistant.redeliver = AsyncMock(
            return_value=(summary(deliveries=[delivery]), [candidate()])
        )

        response = await call(
            "POST", f"/{meeting_id}/summaries/1/redeliver", json={"effect": "memory"}
        )

        assert response.status_code == 200
        assert response.json()["deliveries"][0]["status"] == "delivered"
        services.assistant.redeliver.assert_awaited_once_with(
            CTX, meeting_id, 1, SummaryRedelivery(effect="memory")
        )
        refused = await call(
            "POST", f"/{meeting_id}/summaries/1/redeliver", json={"effect": "everything"}
        )
        assert refused.status_code == 422

    async def test_another_summary_is_accepted_for_later(self, services):
        meeting_id = uuid.uuid4()
        services.assistant.resummarize = AsyncMock(
            return_value=summary(number=2, status="queued", body="", run_id=None)
        )

        response = await call("POST", f"/{meeting_id}/summaries")

        assert response.status_code == 202 and response.json()["status"] == "queued"
        services.assistant.resummarize.assert_awaited_once_with(CTX, meeting_id)


class TestActionItems:
    async def test_items_are_added(self, services):
        meeting_id, item = uuid.uuid4(), candidate(state="added", task_id=uuid.uuid4())
        services.assistant.add_tasks = AsyncMock(return_value=[item])

        response = await call(
            "POST", f"/{meeting_id}/tasks", json={"candidate_ids": [str(item.id)]}
        )

        assert response.json()[0]["state"] == "added"
        services.assistant.add_tasks.assert_awaited_once_with(
            CTX, meeting_id, TasksAdd(candidate_ids=[item.id])
        )

    async def test_an_item_is_dismissed(self, services):
        meeting_id, item = uuid.uuid4(), candidate(state="dismissed")
        services.assistant.decide = AsyncMock(return_value=item)

        response = await call(
            "PATCH", f"/{meeting_id}/tasks/{item.id}", json={"state": "dismissed"}
        )

        assert response.json()["state"] == "dismissed"
        services.assistant.decide.assert_awaited_once_with(
            CTX, meeting_id, item.id, CandidateDecision(state="dismissed")
        )

    async def test_an_item_cannot_be_marked_added_by_hand(self, services):
        response = await call(
            "PATCH", f"/{uuid.uuid4()}/tasks/{uuid.uuid4()}", json={"state": "added"}
        )

        assert response.status_code == 422


class TestAssistantSettings:
    async def test_a_meeting_without_its_own_reads_empty_beside_what_applies(self, services):
        services.assistant.meeting_settings = AsyncMock(return_value=(None, EFFECTIVE))

        response = await call("GET", f"/{uuid.uuid4()}/assistant")

        body = response.json()
        assert body["own"]["instructions"] is None
        assert body["effective"]["instructions"] == ["Mention the budget"]

    async def test_a_meetings_own_are_replaced(self, services):
        meeting_id = uuid.uuid4()
        services.assistant.put_meeting_settings = AsyncMock(
            return_value=(own_settings(), EFFECTIVE)
        )

        response = await call(
            "PUT", f"/{meeting_id}/assistant", json={"instructions": "Name owners"}
        )

        assert response.json()["own"] == {"instructions": "Name owners"}
        services.assistant.put_meeting_settings.assert_awaited_once_with(
            CTX, meeting_id, AssistantSettingsWrite(instructions="Name owners")
        )

    async def test_an_unknown_setting_is_refused(self, services):
        response = await call("PUT", f"/{uuid.uuid4()}/assistant", json={"tone": "warm"})

        assert response.status_code == 422

    @pytest.mark.parametrize("scope", ["series", "projects"])
    async def test_a_series_or_project_reads_null_until_set_and_is_replaced(self, services, scope):
        scope_id = uuid.uuid4()
        method = "series" if scope == "series" else "project"
        setattr(services.assistant, f"{method}_settings", AsyncMock(return_value=None))
        put = AsyncMock(return_value=own_settings())
        setattr(services.assistant, f"put_{method}_settings", put)

        read = await call("GET", f"/{scope}/{scope_id}/assistant")
        written = await call(
            "PUT", f"/{scope}/{scope_id}/assistant", json={"instructions": "Name owners"}
        )

        assert read.status_code == 200 and read.json() is None
        assert written.json()["instructions"] == "Name owners"
        put.assert_awaited_once_with(
            CTX, scope_id, AssistantSettingsWrite(instructions="Name owners")
        )


async def test_the_chat_reads_with_the_bots_replies(services):
    row = meeting(user_id=uuid.uuid4())
    services.records.readable = AsyncMock(return_value=row)
    services.records.chat = AsyncMock(
        return_value=[
            SimpleNamespace(
                seq=0,
                sender="Ann",
                text="@Notes what is the budget?",
                said_at=NOW,
                answer_status="answered",
                reply="5k.",
                reply_sent=True,
                run_id=uuid.uuid4(),
            )
        ]
    )

    response = await call("GET", f"/{row.id}/chat")
    await call("GET", f"/{row.id}/chat?after=3")

    [message] = response.json()
    assert (message["sender"], message["reply"], message["reply_sent"]) == ("Ann", "5k.", True)
    assert services.records.chat.await_args_list[0].kwargs == {"after": None}
    assert services.records.chat.await_args_list[1].kwargs == {"after": 3}


def calendar_join(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "event_key": "acct:evt1",
        "title": "Weekly sync",
        "url": "https://meet.google.com/abc-defg-hij",
        "starts_at": NOW,
        "ends_at": NOW,
        "source": "manual",
        "status": "scheduled",
        "meeting_id": None,
        "error": None,
    }
    return SimpleNamespace(**{**values, **overrides})


async def test_the_calendar_lists_the_readers_coming_calls(services):
    services.calendar.upcoming = AsyncMock(
        return_value=UpcomingMeetingList(
            items=[], calendars=1, errors=[], incomplete=0, settings=None
        )
    )

    response = await call("GET", "/calendar", params={"days": 3})

    assert response.json() == {
        "items": [],
        "calendars": 1,
        "errors": [],
        "incomplete": 0,
        "settings": None,
    }
    services.calendar.upcoming.assert_awaited_once_with(CTX, days=3)


async def test_the_calendar_reads_at_most_two_weeks_ahead(services):
    response = await call("GET", "/calendar", params={"days": 15})

    assert response.status_code == 422


async def test_the_calendar_settings_read_and_set(services):
    row = SimpleNamespace(
        auto_join="not_one_on_one",
        agent_id=None,
        series_keys=[],
        synced_at=None,
        sync_error=None,
    )
    services.calendar.settings = AsyncMock(return_value=row)
    services.calendar.update_settings = AsyncMock(return_value=row)

    read = await call("GET", "/calendar/settings")
    written = await call("PUT", "/calendar/settings", json={"auto_join": "not_one_on_one"})

    assert read.json()["auto_join"] == written.json()["auto_join"] == "not_one_on_one"
    services.calendar.update_settings.assert_awaited_once_with(
        CTX, CalendarSettingsWrite(auto_join="not_one_on_one")
    )


async def test_one_series_is_followed_by_its_key(services):
    row = SimpleNamespace(
        auto_join="selected", agent_id=None, series_keys=["a:s"], synced_at=None, sync_error=None
    )
    services.calendar.follow_series = AsyncMock(return_value=row)

    response = await call("POST", "/calendar/series", json={"series_key": "a:s", "follow": True})

    assert response.json()["series_keys"] == ["a:s"]
    services.calendar.follow_series.assert_awaited_once_with(
        CTX, SeriesFollow(series_key="a:s", follow=True)
    )


@pytest.mark.parametrize("action", ["send", "skip"])
async def test_a_calendar_call_is_sent_or_skipped_by_its_key(services, action):
    method = AsyncMock(return_value=calendar_join(status="skipped" if action == "skip" else "sent"))
    setattr(services.calendar, action, method)

    response = await call("POST", f"/calendar/{action}", json={"event_key": "acct:evt1"})

    assert response.json()["event_key"] == "acct:evt1"
    method.assert_awaited_once_with(CTX, "acct:evt1")


def test_a_calendar_rule_takes_only_known_values():
    with pytest.raises(ValidationError):
        CalendarSettingsWrite.model_validate({"auto_join": "sometimes"})


async def test_a_bot_is_sent_from_a_link_with_the_picked_agent(services):
    row = meeting(status="joining")
    services.meetings.send = AsyncMock(return_value=row)
    agent_id, key = uuid.uuid4(), uuid.uuid4()

    response = await call(
        "POST",
        "",
        json={"url": row.url, "agent_id": str(agent_id), "request_key": str(key)},
    )

    assert response.status_code == 201
    assert response.json()["id"] == str(row.id)
    services.meetings.send.assert_awaited_once_with(
        CTX,
        url=row.url,
        agent_id=agent_id,
        request_key=key,
        project_id=None,
        join_as=None,
        instructions=None,
    )


async def test_sending_a_bot_needs_a_request_key(services):
    response = await call("POST", "", json={"url": "https://meet.google.com/abc-defg-hij"})

    assert response.status_code == 422
