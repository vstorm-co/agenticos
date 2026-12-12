"""The notetaker's tools: send it, ask after it, read what it heard, call it back, delete it."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid5

from pydantic import Field
from pydantic_ai.tools import RunContext
from pydantic_ai.toolsets import FunctionToolset

from app.agents.audience import RunAudience
from app.agents.deps import AgentDeps
from app.agents.untrusted_text import as_data
from app.core.exceptions import AppException
from app.db.models.meeting import Meeting
from app.db.session import get_db_context
from app.schemas.meeting import GoogleMeetConfig, MeetingRead
from app.services.access import acting_member

_NO_MEMBER = "Meeting bots act for an admitted member, and this run has none."
_ALREADY_THERE = (
    "Meeting bot not sent: the member's notetaker is already in that call, sent from another "
    "conversation. Ask about it in a private chat with the agent."
)
_NO_CONVERSATION = (
    "Meeting bot not sent: this run has no conversation to read the meeting back from. "
    "Send it from a chat with the agent."
)
_NOT_HERE = (
    "Meeting unavailable here: it was sent from another conversation, and others read this one. "
    "Ask about it in a private chat with the agent."
)


def _readable_here(deps: AgentDeps, meeting: Meeting) -> bool:
    """Whether this conversation may be told about `meeting`.

    A transcript is what everybody in a call said, and the member who sent the bot
    is the one who may read it. In a private chat that is everyone listening; in a
    room, a project chat or a chat shared to edit, only a meeting sent from that
    same conversation is told about, since its readers saw the bot sent.
    """
    if _is_the_member_privately(deps):
        return True
    return meeting.conversation_id is not None and meeting.conversation_id == deps.conversation_id


def _is_the_member_privately(deps: AgentDeps) -> bool:
    """Whether this run is the member alone, who may hear about any meeting of theirs.

    Not a run through an API key, which carries its issuer for ownership but is not
    them; not a trigger, which may not search their other conversations either; and
    not a project chat or a chat shared to edit, which others read.
    """
    audience = deps.audience or RunAudience()
    return (
        audience.user_id is not None
        and audience.private
        and audience.searches_conversations
        and not audience.shared_transcript
    )


@dataclass
class GoogleMeetTools:
    config: GoogleMeetConfig

    def get_toolset(self) -> FunctionToolset[AgentDeps]:
        tools = FunctionToolset[AgentDeps]()
        tools.add_function(self.meet_join)
        tools.add_function(self.meet_status)
        tools.add_function(self.meet_transcript)
        tools.add_function(self.meet_leave)
        tools.add_function(self.meet_delete)
        return tools

    async def meet_join(
        self,
        ctx: RunContext[AgentDeps],
        url: Annotated[str, Field(min_length=1, max_length=2048)],
        duration_minutes: Annotated[int, Field(ge=5, le=1440)] | None = None,
    ) -> str:
        """Send a notetaker into a Google Meet or Microsoft Teams call to keep what is said there.

        The bot never speaks and uses no real camera or microphone: its camera tile
        shows the agent's avatar unless the agent turned that off. Into Google
        Meet it joins as the member's Google account when they kept a Google
        sign-in in the agent's web browser that Google still accepts and this is
        their private chat or schedule, otherwise as a visible guest; into Teams
        always as a guest. meet_status says which once it is let in. Once let in, it writes
        in the call's chat that the call is being transcribed and whether its audio is
        recorded, and, when the agent answers in the chat, that anyone may ask it there.
        The host usually has to let it in, so it starts as `joining` or
        `waiting`; check meet_status before saying it is in the call. Sending it
        again to the same call returns the meeting it is already in.

        Args:
            url: The meeting link the member gave, such as https://meet.google.com/abc-defg-hij
                or a Teams meeting's Join link.
            duration_minutes: Leave after this long. Defaults to the agent's configured
                longest stay, which is also the most it can be.

        Returns:
            The meeting as JSON - its id, status and what it captured so far - or why it was refused.
        """
        from app.services.meetings import MeetingService

        deps = ctx.deps
        if (
            deps.organization_id is None
            or deps.run_person is None
            or deps.run_id is None
            or not ctx.tool_call_id
            or deps.impersonated
        ):
            return _NO_MEMBER
        if deps.conversation_id is None and not _is_the_member_privately(deps):
            # Nothing could read the meeting back, nor call the bot out of the call.
            return _NO_CONVERSATION
        async with get_db_context() as db:
            actor = await acting_member(db, deps.organization_id, str(deps.run_person))
            if actor is None:
                return "The member is no longer active."
            try:
                meeting = await MeetingService(db).join(
                    actor,
                    url=url,
                    config=self.config,
                    request_key=uuid5(deps.run_id, ctx.tool_call_id),
                    agent_id=deps.agent_id,
                    conversation_id=deps.conversation_id,
                    run_id=deps.run_id,
                    signed_in=deps.audience is not None
                    and deps.audience.browses_signed_in
                    and not deps.audience.shared_transcript,
                    duration_minutes=duration_minutes,
                )
                await db.commit()
            except AppException as exc:
                return f"Meeting bot not sent: {exc.message}"
        if not _readable_here(deps, meeting):
            # The member's bot already in that call, sent from a conversation others may not read.
            return _ALREADY_THERE
        return MeetingRead.model_validate(meeting).model_dump_json()

    async def meet_status(self, ctx: RunContext[AgentDeps], meeting_id: UUID | None = None) -> str:
        """Read where the notetaker is and how much it has captured.

        `status` is joining, waiting (asked to join; the host has not let it in),
        in_call, ended or failed; `leave_reason` and `error` say why it left.
        `joined_as_account` is true when Google Meet let it in as the member's Google
        account, false when as a guest, and null until it is let in.
        `chat_notice_sent` is false when the call's chat did not show the bot's
        transcription notice - the host may have turned chat off. The bot then
        leaves at once, having transcribed nothing (`no_chat_notice`).

        Args:
            meeting_id: The meeting meet_join returned. Defaults to the newest one from this conversation.

        Returns:
            The meeting as JSON, or why it could not be read.
        """
        from app.services.meetings import MeetingService

        deps = ctx.deps
        if deps.organization_id is None or deps.run_person is None or deps.impersonated:
            return _NO_MEMBER
        async with get_db_context() as db:
            actor = await acting_member(db, deps.organization_id, str(deps.run_person))
            if actor is None:
                return "The member is no longer active."
            try:
                meeting = await MeetingService(db).get(
                    actor, meeting_id, conversation_id=deps.conversation_id
                )
            except AppException as exc:
                return f"Meeting unavailable: {exc.message}"
            if not _readable_here(deps, meeting):
                return _NOT_HERE
            return MeetingRead.model_validate(meeting).model_dump_json()

    async def meet_transcript(
        self,
        ctx: RunContext[AgentDeps],
        meeting_id: UUID | None = None,
        last: Annotated[int, Field(ge=1, le=2000)] = 300,
    ) -> str:
        """Read the meeting's transcript, one line per row.

        Lines are the call's live captions, with the speaker the platform named,
        and - where the call showed no captions and the bot records audio - the
        organization's speech to text on each recorded minute, which names nobody.
        Once the bot has left, a pass over the whole recording may replace a
        transcript that had no captions (`current_version` above 1). Both are
        speech recognition, so names and words can be wrong, and nothing said
        before the bot was let in is there.

        Args:
            meeting_id: The meeting meet_join returned. Defaults to the newest one from this conversation.
            last: Only the most recent this many lines.

        Returns:
            Lines as `[HH:MM:SS] Speaker: text` in UTC (no speaker where none was named),
            under a header with the meeting's status.
        """
        from app.services.meetings import MeetingService

        deps = ctx.deps
        if deps.organization_id is None or deps.run_person is None or deps.impersonated:
            return _NO_MEMBER
        async with get_db_context() as db:
            actor = await acting_member(db, deps.organization_id, str(deps.run_person))
            if actor is None:
                return "The member is no longer active."
            service = MeetingService(db)
            try:
                meeting = await service.get(actor, meeting_id, conversation_id=deps.conversation_id)
            except AppException as exc:
                return f"Meeting unavailable: {exc.message}"
            if not _readable_here(deps, meeting):
                return _NOT_HERE
            lines = await service.transcript(meeting, last=last)
            header = (
                f"Meeting {meeting.id} ({meeting.status}); transcript version "
                f"{meeting.current_version}, {len(lines)} line(s) shown"
            )
            if not lines:
                return f"{header}. Nothing captured yet."
            body = "\n".join(
                f"[{line.spoken_at:%H:%M:%S}] {f'{name}: ' if name else ''}{line.text}"
                for line, name in lines
            )
            # What people in the call said, read by the platform's speech recognition: anyone
            # there could have said something that reads as an instruction.
            return as_data(f"{header}:", body)

    async def meet_leave(self, ctx: RunContext[AgentDeps], meeting_id: UUID | None = None) -> str:
        """Call the notetaker out of the meeting. It leaves within seconds and keeps its transcript.

        Args:
            meeting_id: The meeting meet_join returned. Defaults to the newest one from this conversation.

        Returns:
            The meeting as JSON with `stop_requested_at` set, or why it could not be reached.
        """
        from app.services.meetings import MeetingService

        deps = ctx.deps
        if deps.organization_id is None or deps.run_person is None or deps.impersonated:
            return _NO_MEMBER
        async with get_db_context() as db:
            actor = await acting_member(db, deps.organization_id, str(deps.run_person))
            if actor is None:
                return "The member is no longer active."
            service = MeetingService(db)
            try:
                meeting = await service.get(actor, meeting_id, conversation_id=deps.conversation_id)
                if not _readable_here(deps, meeting):
                    return _NOT_HERE
                meeting = await service.leave(meeting)
                await db.commit()
            except AppException as exc:
                return f"Meeting unavailable: {exc.message}"
            return MeetingRead.model_validate(meeting).model_dump_json()

    async def meet_delete(self, ctx: RunContext[AgentDeps], meeting_id: UUID) -> str:
        """Delete a meeting the notetaker has left, with its whole transcript. It cannot be undone.

        Only when the member asks for it; a person approves every call. A bot
        still joining, waiting or in the call is refused: call it back with
        meet_leave and wait until meet_status says ended or failed. What the
        agent already wrote or read from the transcript - a summary, a task, an
        earlier meet_transcript result in a chat - stays.

        Args:
            meeting_id: The meeting to delete, as meet_join or meet_status returned it.

        Returns:
            That the meeting was deleted, or why it was not.
        """
        from app.services.meetings import MeetingService

        deps = ctx.deps
        if deps.organization_id is None or deps.run_person is None or deps.impersonated:
            return _NO_MEMBER
        async with get_db_context() as db:
            actor = await acting_member(db, deps.organization_id, str(deps.run_person))
            if actor is None:
                return "The member is no longer active."
            service = MeetingService(db)
            try:
                meeting = await service.get(actor, meeting_id, conversation_id=deps.conversation_id)
                if not _readable_here(deps, meeting):
                    return _NOT_HERE
                await service.delete(meeting)
                await db.commit()
            except AppException as exc:
                return f"Meeting not deleted: {exc.message}"
            return f"Meeting {meeting_id} and its transcript were deleted."
