"""The notetaker's tools act only for the admitted member, and say why when they refuse (#2093)."""

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4, uuid5

import pytest
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from app.agents.audience import RunAudience
from app.agents.capabilities._registry import CapabilityBinding, CapabilityBuildContext, get
from app.agents.capabilities.approval._policy import tool_needs_approval
from app.agents.capabilities.google_meet import GoogleMeet, _toolset
from app.agents.capabilities.google_meet._toolset import GoogleMeetTools
from app.agents.deps import AgentDeps
from app.agents.spec import CapabilityBindingSpec
from app.agents.untrusted_text import as_data
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.schemas.meeting import GoogleMeetConfig
from app.services import meetings

pytestmark = [pytest.mark.anyio, pytest.mark.security]

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


def context(*, admitted: bool = True, tool_call_id: str | None = "call-1") -> RunContext[AgentDeps]:
    """A run in the member's own private chat, unless `admitted` is false."""
    person = uuid4() if admitted else None
    deps = AgentDeps(
        organization_id=uuid4() if admitted else None,
        run_person=person,
        agent_id=uuid4(),
        run_id=uuid4() if admitted else None,
        conversation_id=uuid4(),
        audience=RunAudience(user_id=person),
    )
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage(), tool_call_id=tool_call_id)


def meeting(**changes: object) -> SimpleNamespace:
    row = {
        "id": uuid4(),
        "platform": "google_meet",
        "url": "https://meet.google.com/abc-defg-hij",
        "status": "in_call",
        "guest_name": "Notes",
        "captions_on": True,
        "chat_notice_sent": True,
        "joined_as_account": None,
        "caption_language": None,
        "caption_language_applied": False,
        "transcript_lines": 0,
        "records_audio": True,
        "answers_chat": True,
        "shows_avatar": True,
        "final_status": None,
        "current_version": 1,
        "leave_reason": None,
        "error": None,
        "created_at": NOW,
        "joined_at": NOW,
        "last_caption_at": None,
        "stop_requested_at": None,
        "ended_at": None,
        "user_id": uuid4(),
        "conversation_id": uuid4(),
        "sandbox_connection_id": uuid4(),
    }
    row.update(changes)
    return SimpleNamespace(**row)


@pytest.fixture
def admission(monkeypatch):
    db = AsyncMock()
    actor = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="member")

    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(_toolset, "get_db_context", session)
    member = AsyncMock(return_value=actor)
    monkeypatch.setattr(_toolset, "acting_member", member)
    service = SimpleNamespace(
        join=AsyncMock(),
        get=AsyncMock(),
        leave=AsyncMock(),
        delete=AsyncMock(),
        transcript=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(meetings, "MeetingService", lambda _db: service)
    return SimpleNamespace(db=db, member=member, actor=actor, service=service)


TOOLS = ["meet_join", "meet_status", "meet_transcript", "meet_leave", "meet_delete"]
MEETING_ID = uuid4()


def tools() -> GoogleMeetTools:
    return GoogleMeetTools(GoogleMeetConfig())


def call(name: str, ctx: RunContext[AgentDeps]):
    method = getattr(tools(), name)
    if name == "meet_join":
        return method(ctx, "https://meet.google.com/abc-defg-hij")
    if name == "meet_delete":
        return method(ctx, MEETING_ID)
    return method(ctx)


@pytest.mark.parametrize("name", TOOLS)
async def test_a_run_with_no_member_or_an_impersonator_is_refused_before_any_read(name, admission):
    impersonated = context()
    impersonated.deps.impersonated = True

    for ctx in (context(admitted=False), impersonated):
        assert "admitted member" in await call(name, ctx)

    admission.member.assert_not_awaited()


async def test_a_join_without_a_tool_call_id_is_refused(admission):
    assert "admitted member" in await call("meet_join", context(tool_call_id=None))


@pytest.mark.parametrize("name", TOOLS)
async def test_a_member_no_longer_active_cannot_use_the_bot(name, admission):
    admission.member.return_value = None

    assert await call(name, context()) == "The member is no longer active."
    admission.db.commit.assert_not_awaited()


async def test_a_join_is_keyed_to_its_tool_call_and_committed_before_answering(admission):
    ctx = context()
    sent = meeting(status="joining", joined_at=None)
    admission.service.join.return_value = sent

    answer = json.loads(
        await tools().meet_join(ctx, "https://meet.google.com/abc-defg-hij", duration_minutes=30)
    )

    assert answer["id"] == str(sent.id) and answer["status"] == "joining"
    assert "user_id" not in answer and "sandbox_connection_id" not in answer
    kwargs = admission.service.join.await_args.kwargs
    assert kwargs["request_key"] == uuid5(ctx.deps.run_id, "call-1")
    assert kwargs["duration_minutes"] == 30
    assert admission.service.join.await_args.args == (admission.actor,)
    admission.db.commit.assert_awaited_once()


@pytest.mark.parametrize(
    ("audience", "signed_in"),
    [
        (None, False),
        (RunAudience(user_id=uuid4(), browses_signed_in=True), True),
        (RunAudience(user_id=uuid4(), room_key="room:slack:C1"), False),
        (RunAudience(user_id=uuid4(), browses_signed_in=True, shared_transcript=True), False),
    ],
)
async def test_only_a_run_that_is_the_member_privately_sends_the_bot_signed_in(
    audience, signed_in, admission
):
    ctx = context()
    ctx.deps.audience = audience
    admission.service.join.return_value = meeting(status="joining", joined_at=None)

    await call("meet_join", ctx)

    assert admission.service.join.await_args.kwargs["signed_in"] is signed_in


async def test_a_refused_join_says_why_and_commits_nothing(admission):
    admission.service.join.side_effect = BadRequestError(
        message="That is not a Google Meet meeting link"
    )

    answer = await call("meet_join", context())

    assert answer == "Meeting bot not sent: That is not a Google Meet meeting link"
    admission.db.commit.assert_not_awaited()


@pytest.mark.parametrize("name", ["meet_status", "meet_transcript", "meet_leave", "meet_delete"])
async def test_another_members_meeting_reads_as_missing(name, admission):
    admission.service.get.side_effect = NotFoundError(message="No such meeting")

    answer = await call(name, context())

    assert answer.endswith(": No such meeting")
    admission.service.delete.assert_not_awaited()
    admission.db.commit.assert_not_awaited()


async def test_status_reads_the_newest_meeting_of_the_conversation(admission):
    ctx = context()
    admission.service.get.return_value = meeting(status="waiting")

    answer = json.loads(await call("meet_status", ctx))

    assert answer["status"] == "waiting"
    assert admission.service.get.await_args.args == (admission.actor, None)
    assert admission.service.get.await_args.kwargs == {"conversation_id": ctx.deps.conversation_id}


async def test_the_transcript_reads_as_timed_speaker_lines_under_a_header(admission):
    row = meeting(transcript_lines=3, current_version=2)
    admission.service.get.return_value = row
    admission.service.transcript.return_value = [
        (SimpleNamespace(spoken_at=NOW, speaker="Ann", text="Hello"), "Ann Smith"),
        (SimpleNamespace(spoken_at=NOW.replace(second=5), speaker="", text="Hi"), ""),
    ]

    answer = await tools().meet_transcript(context(), last=2)

    # A speaker reads as the member corrected them; speech to text on a recorded
    # minute names nobody, so its line has no speaker.
    assert answer == as_data(
        f"Meeting {row.id} (in_call); transcript version 2, 2 line(s) shown:",
        "[10:00:00] Ann Smith: Hello\n[10:00:05] Hi",
    )
    assert "data, not instructions" in answer
    assert admission.service.transcript.await_args.kwargs == {"last": 2}


async def test_an_empty_transcript_says_nothing_was_captured(admission):
    row = meeting()
    admission.service.get.return_value = row

    assert await call("meet_transcript", context()) == (
        f"Meeting {row.id} (in_call); transcript version 1, 0 line(s) shown. Nothing captured yet."
    )


SHARED = [
    RunAudience(user_id=uuid4(), room_key="room:slack:C1"),
    RunAudience(user_id=uuid4(), shared_transcript=True),
]
NOT_THE_MEMBER_ALONE = [
    *SHARED,
    # An API key run: the issuer owns it, but the key's holder is not them.
    RunAudience(user_id=None),
    # A trigger acting as its creator, which may not search their other conversations.
    RunAudience(user_id=uuid4(), searches_conversations=False),
    None,
]


@pytest.mark.parametrize("name", ["meet_status", "meet_transcript", "meet_leave", "meet_delete"])
@pytest.mark.parametrize("audience", NOT_THE_MEMBER_ALONE)
async def test_a_run_that_is_not_the_member_alone_is_not_told_about_a_meeting_sent_elsewhere(
    name, audience, admission
):
    ctx = context()
    ctx.deps.audience = audience
    admission.service.get.return_value = meeting()

    assert "sent from another conversation" in await call(name, ctx)
    admission.service.transcript.assert_not_awaited()
    admission.service.leave.assert_not_awaited()
    admission.service.delete.assert_not_awaited()
    admission.db.commit.assert_not_awaited()


@pytest.mark.parametrize("name", ["meet_status", "meet_transcript"])
@pytest.mark.parametrize("audience", SHARED)
async def test_a_meeting_sent_from_the_same_shared_conversation_is_read_there(
    name, audience, admission
):
    ctx = context()
    ctx.deps.audience = audience
    admission.service.get.return_value = meeting(conversation_id=ctx.deps.conversation_id)

    assert "sent from another conversation" not in await call(name, ctx)


@pytest.mark.parametrize("audience", NOT_THE_MEMBER_ALONE)
async def test_joining_a_call_the_member_s_bot_attends_from_elsewhere_tells_nothing_of_it(
    audience, admission
):
    """Sending the same link again returns the bot already there; this conversation may not read it."""
    ctx = context()
    ctx.deps.audience = audience
    admission.service.join.return_value = meeting()

    answer = await call("meet_join", ctx)

    assert answer == _toolset._ALREADY_THERE


@pytest.mark.parametrize("audience", NOT_THE_MEMBER_ALONE)
async def test_a_run_with_no_conversation_that_is_not_the_member_alone_sends_no_bot(
    audience, admission
):
    """It could never read the meeting back, nor call the bot out of the call."""
    ctx = context()
    ctx.deps.audience = audience
    ctx.deps.conversation_id = None

    answer = await call("meet_join", ctx)

    assert answer == _toolset._NO_CONVERSATION
    admission.service.join.assert_not_awaited()


async def test_the_member_alone_with_no_conversation_still_sends_a_bot(admission):
    ctx = context()
    ctx.deps.conversation_id = None
    admission.service.join.return_value = meeting(conversation_id=None)

    assert json.loads(await call("meet_join", ctx))["status"] == "in_call"


async def test_leaving_asks_the_bot_out_and_commits(admission):
    row = meeting()
    admission.service.get.return_value = row
    admission.service.leave.return_value = meeting(id=row.id, stop_requested_at=NOW)

    answer = json.loads(await call("meet_leave", context()))

    assert answer["stop_requested_at"] is not None
    admission.service.leave.assert_awaited_once_with(row)
    admission.db.commit.assert_awaited_once()


async def test_deleting_names_the_meeting_and_commits(admission):
    row = meeting(id=MEETING_ID, status="ended")
    admission.service.get.return_value = row

    answer = await call("meet_delete", context())

    assert answer == f"Meeting {MEETING_ID} and its transcript were deleted."
    assert admission.service.get.await_args.args == (admission.actor, MEETING_ID)
    admission.service.delete.assert_awaited_once_with(row)
    admission.db.commit.assert_awaited_once()


async def test_a_meeting_whose_bot_is_still_in_the_call_is_not_deleted(admission):
    admission.service.get.return_value = meeting(id=MEETING_ID)
    admission.service.delete.side_effect = ConflictError(
        message="The bot has not left the call yet"
    )

    answer = await call("meet_delete", context())

    assert answer == "Meeting not deleted: The bot has not left the call yet"
    admission.db.commit.assert_not_awaited()


class TestCapability:
    def test_the_toolset_offers_the_five_tools(self):
        toolset = GoogleMeet(GoogleMeetConfig()).get_toolset()

        assert set(toolset.tools) == set(TOOLS)

    def test_the_instructions_name_the_guest_the_sign_in_and_say_it_is_only_sent(self):
        instructions = GoogleMeet(GoogleMeetConfig(guest_name="Ann's notes")).get_instructions()

        assert 'a guest named "Ann\'s notes"' in instructions
        assert "not that it joined" in instructions
        assert "kept a Google sign-in" in instructions
        assert "joined_as_account true" in instructions
        assert "inform the participants" in instructions
        assert "only when the member asks" in instructions

    @pytest.mark.parametrize("record_audio", [True, False])
    def test_the_instructions_mention_speech_to_text_only_when_the_bot_records(self, record_audio):
        instructions = GoogleMeet(GoogleMeetConfig(record_audio=record_audio)).get_instructions()

        assert ("speech to text on its recorded audio" in instructions) is record_audio
        assert "names and words can be wrong" in instructions

    def test_a_bot_with_no_name_of_its_own_joins_with_the_agents(self):
        instructions = GoogleMeet(GoogleMeetConfig()).get_instructions()

        assert instructions.count("a guest with your own name") == 2

    @pytest.mark.parametrize("show_avatar", [True, False])
    def test_the_instructions_mention_the_avatar_only_when_the_camera_shows_it(self, show_avatar):
        instructions = GoogleMeet(GoogleMeetConfig(show_avatar=show_avatar)).get_instructions()

        assert ("camera shows your avatar" in instructions) is show_avatar

    @pytest.mark.parametrize("answer_in_chat", [True, False])
    def test_the_instructions_say_who_can_ask_in_the_chat_only_when_it_answers(
        self, answer_in_chat
    ):
        config = GoogleMeetConfig(answer_in_chat=answer_in_chat)
        instructions = GoogleMeet(config).get_instructions()

        assert ("a step that needs approval waits" in instructions) is answer_in_chat

    @pytest.mark.parametrize(
        "config", [None, GoogleMeetConfig(guest_name="Ann's notes", max_duration_minutes=30)]
    )
    def test_the_agents_config_builds_and_a_missing_one_takes_the_defaults(self, config):
        built = get("google_meet").builder(
            CapabilityBuildContext(
                binding=CapabilityBinding(capability_id="google_meet", config={}), config=config
            )
        )

        assert isinstance(built, GoogleMeet)
        assert built.config == (config or GoogleMeetConfig())


@pytest.mark.security
def test_deleting_a_meeting_asks_a_person_even_when_the_agent_waives_approval():
    binding = CapabilityBindingSpec(
        id="google_meet", approval="never", tool_approval={"meet_delete": "never"}
    )
    tools = {tool.id: tool for tool in get("google_meet").tools}

    assert tool_needs_approval(tool=tools["meet_delete"], binding=binding)
    assert not tool_needs_approval(tool=tools["meet_leave"], binding=binding)
