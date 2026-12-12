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
from app.schemas.meeting import AttachmentCreate, LineCorrection, MeetingUpdate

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
        "revision": 3,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def line(seq: int, speaker: str, text: str) -> SimpleNamespace:
    return SimpleNamespace(seq=seq, source="captions", speaker=speaker, text=text, spoken_at=NOW)


@pytest.fixture
def services() -> Iterator[SimpleNamespace]:
    records = MagicMock()
    meetings = MagicMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_meeting_record_service] = lambda: records
    app.dependency_overrides[deps.get_meeting_service] = lambda: meetings
    yield SimpleNamespace(records=records, meetings=meetings)
    app.dependency_overrides.clear()


async def call(method: str, path: str, **kwargs: object):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, f"{settings.API_V1_STR}/meetings{path}", **kwargs)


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
    assert services.records.list_meetings.await_args.kwargs == {
        "owned_only": True,
        "project_id": project_id,
        "series_id": None,
        "skip": 5,
        "limit": 2,
    }


async def test_a_meeting_reads_with_its_revision(services):
    row = meeting(user_id=uuid.uuid4())
    services.records.readable = AsyncMock(return_value=row)

    response = await call("GET", f"/{row.id}")

    body = response.json()
    assert (body["revision"], body["owned"], body["title"]) == (3, False, "Weekly sync")
    assert "user_id" not in body


async def test_a_correction_goes_to_the_service_as_sent(services):
    row = meeting(title="New")
    services.records.update = AsyncMock(return_value=row)

    response = await call("PATCH", f"/{row.id}", json={"expected_revision": 3, "title": "New"})

    assert response.status_code == 200 and response.json()["owned"] is True
    sent = services.records.update.await_args.args[2]
    assert sent.model_fields_set == {"expected_revision", "title"}


async def test_leave_and_delete_act_on_the_owners_meeting(services):
    row = meeting(status="in_call")
    services.records.owned = AsyncMock(return_value=row)
    services.meetings.leave = AsyncMock(
        return_value=meeting(status="in_call", stop_requested_at=NOW)
    )
    services.meetings.delete = AsyncMock()

    left = await call("POST", f"/{row.id}/leave")
    deleted = await call("DELETE", f"/{row.id}")

    assert left.json()["stop_requested_at"] is not None
    assert deleted.status_code == 204
    services.meetings.delete.assert_awaited_once_with(row)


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
    assert services.records.transcript.await_args.kwargs == {"version": 1}
    assert versions[0]["origin"] == "live"


async def test_a_corrected_line_answers_with_its_speakers_name(services):
    row = meeting()
    services.records.correct_line = AsyncMock(return_value=(line(4, "Bob", "Fixed"), "Robert"))

    response = await call(
        "PATCH", f"/{row.id}/transcript/4", json={"expected_revision": 3, "text": "Fixed"}
    )

    assert response.json()["name"] == "Robert"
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
