"""One call, for exactly as long as its socket is open (#54).

The socket's lifetime is the call's lifetime on our side: four tasks in one
anyio task group - the event pump, the socket reader, the heartbeat and the time
cap - and nothing outlives the group. A relay call's audio rides on two of them:
the socket reader passes the caller's to the provider, the pump forwards the
agent's in event order. Every way out (the caller's `end`, the socket gone, a
limit, an error, a revocation, a shutdown, a cancellation) goes through one
shielded `finally`, which records the call row's end, then hangs the provider
call up - the end first, so a reconnect waiting on it does not also wait out
the hang-up - then finishes the run (spend recorded on every path) and commits:
the terminal commit of the run path (amendment 5).
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

import anyio
from fastapi import WebSocketDisconnect
from pydantic import TypeAdapter, ValidationError
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import SystemPromptPart
from pydantic_ai.realtime import RealtimeSession
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.guardrails import GuardrailBlocked
from app.agents.observability import run_span
from app.core.exceptions import AppException, AuthenticationError
from app.core.permissions import Perm
from app.db.models.agent_run import RunStatus
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.models.voice_call import VoiceEndReason
from app.db.session import get_db_context
from app.repositories import (
    agent_embed_repo,
    agent_repo,
    agent_run_repo,
    member_repo,
    user_repo,
    voice_call_repo,
)
from app.schemas.voice import (
    AnswerFrame,
    AnswersFrame,
    ApprovalFrame,
    ApprovalSettledFrame,
    ApprovalUnavailableFrame,
    ClientFrame,
    EndedFrame,
    EndFrame,
    LimitFrame,
    MuteFrame,
    NoticeFrame,
    PlayedFrame,
    QuestionsSettledFrame,
    ReadyFrame,
    ServerFrame,
    StartFrame,
    StateFrame,
    ToolFrame,
    TurnSavedFrame,
)
from app.services.authz import (
    Action,
    AgentTarget,
    AuthorizationService,
    Principal,
    PrincipalService,
)
from app.services.conversation import check_history_snapshot
from app.services.embed_session import visible_frames
from app.services.message_history import ModelHistory
from app.services.voice import limits
from app.services.voice.exceptions import VoiceRefused
from app.services.voice.hangup import HangUpTarget, hang_up
from app.services.voice.limits import HEARTBEAT_SECONDS
from app.services.voice.pump import EventPump
from app.services.voice.registry import LIVE_CALLS
from app.services.voice.relay import AudioRelay
from app.services.voice.seed import seed_history, summariser
from app.services.voice.settings import agent_takes_calls
from app.services.voice.starter import StartedCall, VoiceCaller, VoiceCallStarter
from app.services.voice.tool_authority import WITHDRAWN_NOTE
from app.services.voice.transcript import SessionFactory
from app.services.voice.transport import VoiceSocket, send_audio_frame, send_frame
from app.services.ws_auth import authenticate_socket_token

logger = logging.getLogger(__name__)

Reauthorize = Callable[[AsyncSession], Awaitable[Principal | None]]
"""A heartbeat's re-check: the caller's context as it stands now, or `None` to end the call."""

_FRAMES: TypeAdapter[ClientFrame] = TypeAdapter(ClientFrame)

FLOODED = "The call's audio arrived far faster than anyone can speak, so it was ended."
"""Why a relay call whose audio was not a microphone's ended. Stored as an `error`
end: a reason of its own would need the `voice_calls` CHECK constraint widened."""

NOTICE_WAIT_SECONDS = 8.0
"""How long a spoken limit notice may take before the call is ended anyway."""

CONNECT_SECONDS = 60.0
"""How long setting a call up may take, from the history to the provider session
open: past it the call fails rather than leaving the caller on a call that never
connects. Above `OFFER_SECONDS`, which it contains, and a long thread's summary."""

OFFER_SECONDS = 30.0
"""How long answering a browser's offer may take. It is shielded - cut off midway
it could leave a provider call nobody knows the id of - so it gets a bound of its
own: it also lists the agent's MCP tools, and a server that never answers would
hold End, a closed tab and shutdown off until the library's own timeouts."""

# The reason is stated in words a visitor may hear: on a public page "budget"
# would say more about the organization than the visitor needs to know. The
# notice frame names the reason by its code, which the visitor's page turns into
# copy of its own (the widget's and the hosted page's say only that calls are
# not available).
NOTICES: dict[VoiceEndReason, str] = {
    VoiceEndReason.TIME_LIMIT: "In one short sentence, tell the person the call is ending now and why: it has reached its time limit.",
    VoiceEndReason.BUDGET: "In one short sentence, tell the person the call is ending now and why: calls with you are not available right now.",
}

VISITOR_UNAVAILABLE = "Calls are not available right now."
"""What a visitor refused for one of `_OPERATORS_REASONS` is told instead of the reason's words."""

_OPERATORS_REASONS = frozenset({"not_configured", "not_priced", "budget"})
"""Refusals whose words are written for whoever runs the agent: its Voice card, its
model's price and the organization's budget. Not a visitor's to read."""

_STATUS = {
    VoiceEndReason.USER: RunStatus.COMPLETED,
    VoiceEndReason.TIME_LIMIT: RunStatus.COMPLETED,
    VoiceEndReason.GUARDRAIL: RunStatus.COMPLETED,
    VoiceEndReason.BUDGET: RunStatus.BUDGET_EXCEEDED,
    VoiceEndReason.DISCONNECTED: RunStatus.CANCELLED,
    VoiceEndReason.REVOKED: RunStatus.CANCELLED,
    VoiceEndReason.SHUTDOWN: RunStatus.CANCELLED,
    VoiceEndReason.REAPED: RunStatus.FAILED,
    VoiceEndReason.ERROR: RunStatus.FAILED,
}


async def still_allowed(
    db: AsyncSession, caller: VoiceCaller, *, agent_id: UUID
) -> Principal | None:
    """The caller's context as it stands now, or `None` when the call may not go on (amendment 11).

    Re-read on every heartbeat rather than trusted from the start: the session
    token (revoked by signing out), the membership and its *current* role, the
    caller's run access to the agent (a grant may have been withdrawn) and the
    agent's published state. The role comes back in the context, so
    the call can stop taking approvals from somebody who lost `approvals:decide`.
    A visitor's call from an embed also needs that embed still active with its
    voice switch on, and still on this agent - pausing the page, switching calls
    off or pointing it at another agent ends calls on it - and runs under the publisher's role as it stands now (`PrincipalService.for_public_surface`).
    """
    from dataclasses import replace

    from app.services.authz.types import Execution

    # Re-read membership and account admin so a revoked flag drops mid-call.
    organization_id = caller.ctx.organization_id
    ctx = caller.ctx
    if caller.user_id is not None and not caller.anonymous:
        if caller.auth_token is not None:
            try:
                user = await authenticate_socket_token(
                    db,
                    caller.auth_token,
                    allow_expired=True,
                    organization_id=organization_id,
                )
            except AuthenticationError:
                return None
        else:
            user = await user_repo.get_by_id(db, caller.user_id)
            if user is None or not user.is_active:
                return None
        membership = await member_repo.get(
            db, organization_id=organization_id, user_id=caller.user_id
        )
        if membership is None:
            return None
        ctx = replace(
            PrincipalService(db).from_request(
                user=user, membership=membership, organization_id=organization_id
            ),
            execution=Execution.SOCKET,
        )
    if caller.embed_id is not None:
        embed = await agent_embed_repo.get(db, caller.embed_id, organization_id=organization_id)
        if (
            embed is None
            or not embed.is_active
            or not embed.config.get("voice_conversation")
            # Pointed at another agent since: the page no longer offers this one.
            or embed.agent_id != agent_id
        ):
            return None
        # Re-derived as a text turn derives it, so a publisher deactivated or
        # demoted mid-call stops lending the call their role.
        principal = await PrincipalService(db).for_public_surface(
            organization_id=organization_id, publisher_user_id=embed.owner_user_id
        )
        ctx = principal
    agent = await agent_repo.get(db, agent_id, organization_id=organization_id)
    if agent is None or not agent_takes_calls(agent):
        return None
    decision = await AuthorizationService(db).authorize(
        ctx,
        Action.AGENTS_RUN,
        AgentTarget(agent_id=agent.id, row=agent),
    )
    if not decision.allowed:
        return None
    return ctx


async def socket_caller(
    user: User, organization: Organization, *, auth_token: str
) -> VoiceCaller | None:
    """The person a console voice socket carries, or `None` when they are no longer a member.

    `ActiveOrgWS` checked membership at the handshake but returns no role, and a
    call's approvals depend on the role; read here, in the service, because a
    route may not reach a repository.
    """
    async with get_db_context() as db:
        membership = await member_repo.get(db, organization_id=organization.id, user_id=user.id)
        if membership is None:
            return None
        # The same context `deps.get_auth_context` builds, app-admin flag included.
        ctx = PrincipalService(db).from_request(
            user=user, membership=membership, organization_id=organization.id
        )
    return VoiceCaller(
        ctx=ctx,
        user_id=user.id,
        user_name=user.full_name,
        surface="web",
        anonymous=False,
        auth_token=auth_token,
        embed_id=None,
        agent_id=None,
        conversation_id=None,
    )


_VISITOR_TURN_FIELDS = ("id", "role", "content", "interrupted", "turn_id")
"""What the widget and the hosted page draw of a saved turn. The rest of the saved
message - its run, agent and version ids, its model, tokens, cost and tool calls -
is the organization's, as `ready` keeps the run's id from a visitor."""


_NEUTRAL_TO_VISITORS = frozenset({"budget", "not_configured", "not_priced"})
"""Reasons that are the operator's to know: a visitor is told `unavailable` instead,
code and all - the words were already neutral, the code said the budget had run
out to anyone reading the page's frames."""

VISITOR_REASON = "unavailable"


def _visible(frame: ServerFrame, shows: frozenset[str]) -> ServerFrame | None:
    """A frame as an embed's operator agreed to show it, or `None` when it is not sent.

    The text embed's switches (`visible_frames`), read the same way: without tool
    steps a visitor is not told a tool ran, nor its name; without tool results a
    step does not open into what it was called with or what came back - raw
    output is the most likely thing to carry something internal. A saved turn
    is sent as its words alone (`_VISITOR_TURN_FIELDS`), whatever the switches:
    the steps reach the page as `tool` frames, never from the saved message. An
    end or a notice for one of `_NEUTRAL_TO_VISITORS` says `unavailable`.
    """
    steps = "tool_call" in shows
    details = "tool_result" in shows
    if isinstance(frame, ToolFrame):
        return frame if steps else None
    if isinstance(frame, StateFrame) and frame.state == "tool_running" and not steps:
        return StateFrame(type="state", state="thinking")
    if isinstance(frame, ApprovalUnavailableFrame) and not details:
        return frame.model_copy(update={"args": {}})
    if isinstance(frame, TurnSavedFrame):
        message = {field: frame.message.get(field) for field in _VISITOR_TURN_FIELDS}
        return frame.model_copy(update={"message": message})
    if isinstance(frame, EndedFrame) and frame.reason in _NEUTRAL_TO_VISITORS:
        return frame.model_copy(update={"reason": VISITOR_REASON})
    if isinstance(frame, NoticeFrame) and frame.kind in _NEUTRAL_TO_VISITORS:
        return frame.model_copy(update={"kind": VISITOR_REASON})
    return frame


class VoiceCallSession:
    """One call over one socket: start, live, and a teardown that always hangs up."""

    def __init__(
        self,
        websocket: VoiceSocket,
        caller: VoiceCaller,
        *,
        sessions: SessionFactory = get_db_context,
        reauthorize: Reauthorize | None = None,
        heartbeat_seconds: float = HEARTBEAT_SECONDS,
        first_frame_seconds: float = 10.0,
        notice_seconds: float = NOTICE_WAIT_SECONDS,
        connect_seconds: float = CONNECT_SECONDS,
    ) -> None:
        self._ws = websocket
        self._notice_seconds = notice_seconds
        self._caller = caller
        self._sessions = sessions
        self._reauthorize = reauthorize
        self._heartbeat_seconds = heartbeat_seconds
        self._first_frame_seconds = first_frame_seconds
        self._connect_seconds = connect_seconds
        self._connect_timed_out = False
        self._reason: VoiceEndReason | None = None
        self._message: str | None = None
        self._scope: anyio.CancelScope | None = None
        self._closed = anyio.Event()
        self._pump: EventPump | None = None
        self._session: RealtimeSession | None = None
        self._group: anyio.abc.TaskGroup | None = None
        self._noticing = False
        # `time.monotonic()` when the call was ready: the origin of its cap, its
        # seconds and its metered time, as the row's `started_at` is of the
        # call's seconds. None while it is set up, which counts toward none of them.
        self._started_at: float | None = None
        # A visitor sees what the embed's operator agreed to show (`_visible`); a
        # member on the console sees every frame. Read once, at admission, as the
        # text embed reads it.
        self._shows: frozenset[str] | None = None
        if caller.surface == "embed" or caller.anonymous:
            self._shows = frozenset() if caller.embed is None else visible_frames(caller.embed)

    async def _send(self, frame: ServerFrame) -> None:
        shown = frame if self._shows is None else _visible(frame, self._shows)
        if shown is not None:
            await send_frame(self._ws, shown)

    def request_end(self, reason: VoiceEndReason, *, message: str | None = None) -> None:
        """End the call for `reason`. The first reason wins; the teardown does the rest.

        `message` says why in words, for a reason too broad to (an `error` that
        is the caller's doing rather than ours); it goes with the first reason.
        """
        if self._reason is None:
            self._reason = reason
            self._message = message
        if self._scope is not None:
            self._scope.cancel()

    async def closed(self) -> None:
        """Return once the call has finished its teardown."""
        await self._closed.wait()

    async def _receive(self) -> ClientFrame | bytes | None:
        """The next frame: a client frame, the caller's audio (binary), or `None` for noise."""
        message = await self._ws.receive()
        if message.get("type") == "websocket.disconnect":
            code = message.get("code", 1000)
            raise WebSocketDisconnect(code if isinstance(code, int) else 1000)
        text = message.get("text")
        if not isinstance(text, str):
            audio = message.get("bytes")
            return audio if isinstance(audio, bytes) else None
        try:
            return _FRAMES.validate_python(json.loads(text))
        except ValidationError, ValueError:
            return None

    async def run(self) -> None:
        """Hold the call from its `start` frame to its teardown; returns when it is over."""
        LIVE_CALLS.add(self)
        frame: ClientFrame | bytes | None = None
        try:
            with anyio.move_on_after(self._first_frame_seconds) as waited:
                frame = await self._receive()
            if waited.cancelled_caught or not isinstance(frame, StartFrame):
                await self._send(EndedFrame(type="ended", reason="no_start"))
                return
            async with self._sessions() as db:
                starter = VoiceCallStarter(
                    db,
                    sessions=self._sessions,
                    send=self._send,
                    heard=lambda: None if self._pump is None else self._pump.heard,
                )
                try:
                    started = await starter.start(self._caller, frame)
                except VoiceRefused as refused:
                    message = refused.message
                    if self._caller.anonymous and refused.reason in _OPERATORS_REASONS:
                        message = VISITOR_UNAVAILABLE
                    await self._send(
                        EndedFrame(type="ended", reason=refused.reason, message=message)
                    )
                    return
                except AppException as failed:
                    # Not a refusal with words of its own (a key that cannot be
                    # unsealed, a run that cannot be prepared): its message is
                    # not written for the caller, so it is logged, not sent.
                    logger.warning("voice_call_not_started", extra={"error": failed.message})
                    await self._send(
                        EndedFrame(
                            type="ended", reason="error", message="The call could not be started."
                        )
                    )
                    return
                prepared = started.prepared
                with run_span(prepared.run.id, prepared.built.agent.instrument):
                    await self._live(db, started, frame)
        except WebSocketDisconnect:
            return
        finally:
            LIVE_CALLS.discard(self)
            self._closed.set()

    async def _live(self, db: AsyncSession, started: StartedCall, frame: StartFrame) -> None:
        provider_call_id: str | None = None
        history_refused = False
        error: str | None = None
        entry = started.resolved.entry
        relay = (
            AudioRelay(
                send_bytes=lambda data: send_audio_frame(self._ws, data),
                send=self._send,
                input_sample_rate=entry.input_sample_rate,
                output_sample_rate=entry.output_sample_rate,
            )
            if entry.transport == "relay"
            else None
        )
        pump = self._pump = EventPump(started=started, send=self._send, relay=relay)
        if started.prepared.hand_off is not None:
            started.prepared.hand_off.watch = pump.worker_event
        LIVE_CALLS.bind(started.call_id, self)
        try:
            # After the first commit, so inside this `try`: a failure here still
            # finishes the run, ends the row and tells the client (review fix 6).
            # Setup can outlast the sweep's patience - a summary of a long thread
            # is a model call - and the call's own heartbeat has not started, so
            # the row is beaten for meanwhile, as a live call's is. The socket is
            # read meanwhile too: an End or a closed tab cancels the setup, and
            # the provider session is never opened for a caller who has gone.
            answer = None
            # One group for the whole call, so the watchers that guard its setup -
            # an End or a closed tab, the row's heartbeat, the connect deadline -
            # are still running while the provider session is opened, and `ready`
            # goes only once it is. A relay's upstream connection is opened by
            # entering the session: entered after `ready`, a stalled connection
            # read as a live call nobody could end.
            watching = anyio.CancelScope()
            connecting = anyio.CancelScope()
            async with anyio.create_task_group() as call:
                self._scope = call.cancel_scope
                # An end asked for before there was a scope to cancel - shutdown
                # while the starter still ran - is honoured here, before any
                # provider is called.
                if self._reason is not None:
                    call.cancel_scope.cancel()
                call.start_soon(self._guard_setup, started, watching)
                call.start_soon(self._connect_deadline, connecting, call.cancel_scope)
                try:
                    async with self._sessions() as own:
                        history = await seed_history(
                            own,
                            conversation_id=started.conversation_id,
                            context_window=started.resolved.entry.context_window,
                            summarise=summariser(started.prepared),
                        )
                    if isinstance(history, ModelHistory):
                        async with self._sessions() as own:
                            await check_history_snapshot(own, started.conversation_id, history)
                except GuardrailBlocked as exc:
                    history_refused = True
                    self._reason = VoiceEndReason.GUARDRAIL
                    self._message = str(exc)
                    raise
                started.authority.watch(self._reauthorize or self._default_reauthorize(started))
                realtime = started.prepared.realtime(
                    started.model,
                    settings=started.settings,
                    message_history=history,
                    cost_limit=started.cost_limit,
                )
                if started.resolved.entry.transport == "webrtc":
                    # A cancellation lands only at an await, and the offer below is
                    # shielded: an end asked for by now is taken here, before it.
                    await anyio.lowlevel.checkpoint()
                    # Shielded: the provider may create its call before it answers,
                    # and an offer cut off midway leaves a call nobody knows the id
                    # of to hang up, billing until the provider's own limit. An end
                    # meanwhile is honoured once the id is held, by the teardown.
                    with anyio.CancelScope(shield=True):
                        with anyio.fail_after(OFFER_SECONDS):
                            answer = await started.prepared.answer_offer(
                                realtime, frame.sdp_offer or ""
                            )
                        provider_call_id = answer.session.call_id
                        async with self._sessions() as own:
                            await voice_call_repo.set_provider_call_id(
                                own, started.call_id, provider_call_id=provider_call_id
                            )
                # Ended while the offer was answered: taken here, so neither the
                # answer nor the session goes ahead, and the teardown hangs up.
                await anyio.lowlevel.checkpoint()
                provider_session = None
                if answer is not None:
                    await self._send(AnswerFrame(type="answer", sdp=answer.sdp))
                    provider_session = answer.session
                async with started.prepared.realtime_session(
                    realtime, provider_session=provider_session
                ) as session:
                    connecting.cancel()
                    watching.cancel()
                    await self._go_live(started, pump, session, relay)
            if self._connect_timed_out:
                logger.warning("voice_connect_timeout", extra={"call_id": str(started.call_id)})
                self._reason = self._reason or VoiceEndReason.ERROR
                error = "The call failed."
        except anyio.get_cancelled_exc_class():
            # Cancelled from outside - a shutdown the registry did not reach first.
            self._reason = self._reason or VoiceEndReason.SHUTDOWN
            raise
        except Exception:
            if history_refused:
                error = self._message
            else:
                logger.exception("voice_call_failed", extra={"call_id": str(started.call_id)})
                self._reason = self._reason or VoiceEndReason.ERROR
                error = "The call failed."
        finally:
            with anyio.CancelScope(shield=True):
                await self._teardown(
                    db, started, pump, provider_call_id, error, history_refused=history_refused
                )

    async def _events(self, pump: EventPump, session: RealtimeSession) -> None:
        try:
            async for event in session:
                await pump.handle(event, session)
                if pump.budget_exhausted and self._group is not None and not self._noticing:
                    # Beside the pump, not inside it: the notice waits for the agent
                    # to stop speaking, which only this loop can see.
                    self._group.start_soon(
                        self._end_with_notice, pump, session, VoiceEndReason.BUDGET
                    )
        except UsageLimitExceeded:
            # The hard stop under the per-response check: caught here, inside the
            # group, because a task group re-raises it wrapped in an ExceptionGroup.
            self.request_end(VoiceEndReason.BUDGET)
            return
        self.request_end(VoiceEndReason.ERROR)

    async def _socket(
        self, started: StartedCall, session: RealtimeSession, relay: AudioRelay | None
    ) -> None:
        """Read the caller's frames until they hang up or the socket goes.

        Over WebRTC the browser mutes its own track and the audio never passes
        here, so mute, `played` and binary frames are the relay's. Push-to-talk
        is the browser's alone on both transports: a disabled track is silence.
        """
        while True:
            try:
                frame = await self._receive()
            except WebSocketDisconnect:
                self.request_end(VoiceEndReason.DISCONNECTED)
                return
            if isinstance(frame, EndFrame):
                self.request_end(VoiceEndReason.USER)
                return
            if isinstance(frame, ApprovalFrame):
                await self._decide(started, frame)
            elif isinstance(frame, AnswersFrame):
                if not started.questions.answer(frame.id, frame.answers):
                    # Answered aloud first, or after the wait ran out: the card closes.
                    await self._send(QuestionsSettledFrame(type="questions_settled", id=frame.id))
            elif relay is None:
                continue
            elif isinstance(frame, bytes):
                if not await relay.inbound(session, frame):
                    self.request_end(VoiceEndReason.ERROR, message=FLOODED)
                    return
            elif isinstance(frame, PlayedFrame):
                relay.heard(frame.bytes)
            elif isinstance(frame, MuteFrame):
                relay.mute(frame.muted)

    async def _decide(self, started: StartedCall, frame: ApprovalFrame) -> None:
        """Hand a decision to the call's bridge; one it cannot take is answered, not fatal.

        A decision that lost to the 60-second timeout, or for an approval the call
        is not waiting on, is told as `expired` so the card closes - the call goes on.
        """
        try:
            decided = await started.bridge.decide(frame.id, approve=frame.decision == "approve")
        except AppException:
            logger.info("voice_approval_not_decided", extra={"call_id": str(started.call_id)})
            decided = False
        if not decided:
            await self._send(
                ApprovalSettledFrame(type="approval_settled", id=frame.id, outcome="expired")
            )

    async def _heartbeat(
        self, started: StartedCall, pump: EventPump, session: RealtimeSession
    ) -> None:
        while True:
            await anyio.sleep(self._heartbeat_seconds)
            started.meter.book_elapsed(self._elapsed())
            # Shielded like `_keep_alive`'s beat, and for the same reason.
            with anyio.CancelScope(shield=True):
                async with self._sessions() as db:
                    await self._beat(db, started)
                    now_ctx = await (self._reauthorize or self._default_reauthorize(started))(db)
                    if now_ctx is None:
                        self.request_end(VoiceEndReason.REVOKED)
                        return
                    started.bridge.refresh_decider(
                        now_ctx
                        if not self._caller.anonymous
                        and PrincipalService.holds(now_ctx, Perm.APPROVALS_DECIDE)
                        else None
                    )
                    own_row = await voice_call_repo.get(
                        db, started.call_id, organization_id=self._caller.ctx.organization_id
                    )
                    if own_row is not None and own_row.ended_at is not None:
                        # A reconnect on another worker ended this half-open connection (Task 17).
                        self.request_end(VoiceEndReason.DISCONNECTED)
                        return
                    withdrawn = await started.authority.newly_withdrawn(db, now_ctx)
            if withdrawn:
                # Refused when called either way; told, so the model stops offering them.
                await session.send(
                    SystemPromptPart(content=WITHDRAWN_NOTE.format(names=", ".join(withdrawn))),
                    respond=False,
                )
            budget = started.prepared.built.budget
            # Other runs spend while a call lasts; re-read their spend each heartbeat
            # rather than trusting the figure read when the call began.
            budget.refresh_baselines()
            # Its baselines are read on the shared pool: shielded for the same reason.
            with anyio.CancelScope(shield=True):
                affordable = await budget.can_afford_next_request()
            if not affordable:
                await self._end_with_notice(pump, session, VoiceEndReason.BUDGET)
                return

    async def _go_live(
        self,
        started: StartedCall,
        pump: EventPump,
        session: RealtimeSession,
        relay: AudioRelay | None,
    ) -> None:
        """Tell the caller the call is ready, start its clock, and run it to its end."""
        ready = ReadyFrame(
            type="ready",
            call_id=started.call_id,
            conversation_id=started.conversation_id,
            transport=started.resolved.entry.transport,
            input_sample_rate=started.resolved.entry.input_sample_rate,
            output_sample_rate=started.resolved.entry.output_sample_rate,
            # Whole seconds, rounded down: the caller's timer counts them and
            # must never show more time than the server will hold the call.
            cap_seconds=int(started.cap_seconds),
            resume_token=started.resume_token,
        )
        if not self._caller.anonymous:
            # Not a visitor's: nothing on a public page reads it, and a text
            # embed does not send it either.
            ready.run_id = started.prepared.run.id
        await self._send(ready)
        # The call's clock starts once `ready` has gone, as its caller's timer
        # does on receiving it: never before, so the call cannot end ahead of
        # the timer the caller sees, even by the time `started_at` takes to write.
        at, self._started_at = datetime.now(UTC), time.monotonic()
        async with self._sessions() as own:
            await voice_call_repo.start_clock(own, started.call_id, at=at)
        async with anyio.create_task_group() as group:
            self._scope = group.cancel_scope
            self._session = session
            started.meter.attach(session.usage)
            self._group = group
            if self._reason is not None:
                group.cancel_scope.cancel()
            group.start_soon(self._events, pump, session)
            group.start_soon(self._socket, started, session, relay)
            group.start_soon(self._heartbeat, started, pump, session)
            group.start_soon(self._cap, started, pump, session)

    async def _guard_setup(self, started: StartedCall, scope: anyio.CancelScope) -> None:
        """The setup's watchers - the row's heartbeat and the socket - until `scope` is cancelled."""
        with scope:
            async with anyio.create_task_group() as guards:
                guards.start_soon(self._keep_alive, started)
                guards.start_soon(self._watch_setup)

    async def _connect_deadline(self, scope: anyio.CancelScope, call: anyio.CancelScope) -> None:
        """End a setup whose provider session has not opened within `CONNECT_SECONDS`."""
        with scope:
            await anyio.sleep(self._connect_seconds)
            self._connect_timed_out = True
            call.cancel()

    async def _watch_setup(self) -> None:
        """Read the socket while the call is set up, for the caller hanging up.

        Nothing else is the caller's to send before `ready`, so any other frame
        is dropped; `_socket` takes over once the call is live.
        """
        while True:
            try:
                frame = await self._receive()
            except WebSocketDisconnect:
                self.request_end(VoiceEndReason.DISCONNECTED)
                return
            if isinstance(frame, EndFrame):
                self.request_end(VoiceEndReason.USER)
                return

    async def _keep_alive(self, started: StartedCall) -> None:
        """Beat for the row while the call is set up, until setup cancels it."""
        while True:
            await anyio.sleep(self._heartbeat_seconds)
            # Shielded: a write cut off mid-way closes its pooled connection but
            # hands it back to the pool, where the call's own end then fails on it.
            # A beat that has started finishes; the cancel lands between beats.
            with anyio.CancelScope(shield=True):
                async with self._sessions() as own:
                    await self._beat(own, started)

    async def _beat(self, db: AsyncSession, started: StartedCall) -> None:
        """Prove the call alive, with its seconds and spend so far."""
        at = datetime.now(UTC)
        if self._started_at is None:
            # Still being set up: its clock has not started, so its start moves
            # with the beat, and a sweep ending it here counts no minutes.
            await voice_call_repo.start_clock(db, started.call_id, at=at)
        await voice_call_repo.heartbeat(
            db,
            started.call_id,
            at=at,
            cost_usd=started.meter.total_usd,
            seconds=int(self._elapsed()),
        )
        # On the run too: every other run's budget baseline sums the runs' cost,
        # and would not see this call's until it ended.
        await agent_run_repo.record_live_cost(
            db, run_id=started.prepared.run.id, cost_usd=started.meter.total_usd
        )

    def _elapsed(self) -> float:
        """Seconds since the call was ready: none while it is set up."""
        return 0.0 if self._started_at is None else time.monotonic() - self._started_at

    def _default_reauthorize(self, started: StartedCall) -> Reauthorize:
        async def check(db: AsyncSession) -> Principal | None:
            return await still_allowed(db, self._caller, agent_id=started.prepared.agent.id)

        return check

    async def _cap(self, started: StartedCall, pump: EventPump, session: RealtimeSession) -> None:
        """End the call at the agent's longest call, warned a minute ahead."""
        left = started.cap_seconds - self._elapsed()
        warn_at = left - limits.WARN_SECONDS
        if warn_at > 0:
            await anyio.sleep(warn_at)
            await self._send(LimitFrame(type="limit", seconds_left=limits.WARN_SECONDS))
            await anyio.sleep(limits.WARN_SECONDS)
        else:
            await anyio.sleep(max(left, 0))
        await self._end_with_notice(pump, session, VoiceEndReason.TIME_LIMIT)

    async def _end_with_notice(
        self, pump: EventPump, session: RealtimeSession, reason: VoiceEndReason
    ) -> None:
        """Let the agent say one sentence about why, then end (spec §4.4).

        One notice per call: a second limit reached while the first is being
        said ends the call with the first's reason.
        """
        if self._noticing:
            return
        self._noticing = True
        await self._send(NoticeFrame(type="notice", kind=reason.value))
        try:
            # Armed before the notice is asked for: set when the agent stops
            # speaking after the notice's own response, not an earlier answer's.
            done = pump.arm_output_done()
            try:
                await session.send(NOTICES[reason], respond=True)
            except UsageLimitExceeded:
                # The cost limit is spent, so the notice cannot be said: the call
                # ends on the budget, which is what spent it.
                self.request_end(VoiceEndReason.BUDGET)
                return
            with anyio.move_on_after(self._notice_seconds):
                await done.wait()
        finally:
            self.request_end(reason)

    async def _teardown(
        self,
        db: AsyncSession,
        started: StartedCall,
        pump: EventPump,
        provider_call_id: str | None,
        error: str | None,
        *,
        history_refused: bool = False,
    ) -> None:
        reason = self._reason or VoiceEndReason.ERROR
        call_id = str(started.call_id)
        elapsed = self._elapsed()
        try:
            started.meter.book_elapsed(elapsed)
            if self._session is not None:
                # A response cut off by the end never completed, so it was never
                # booked: the session's running total still holds it.
                started.meter.book_response(self._session.usage)
        except Exception:
            logger.exception("voice_final_booking_failed", extra={"call_id": call_id})
        now = datetime.now(UTC)
        # Whether the row's end and the run's close were both written: only then is
        # the row stamped hung up. Either one failing leaves it to the voice sweep,
        # which hangs up again, writes the end and closes the run, where a row
        # stamped hung up is excluded from it for good (Codex on #2204).
        ended = finished = False
        try:
            # The row's end first: a reconnect on this worker waits for it, and must
            # not wait out the provider's hang-up as well.
            async with self._sessions() as own:
                if self._started_at is None:
                    # Never ready, so it lasted no time: on the minutes as in its seconds.
                    await voice_call_repo.start_clock(own, started.call_id, at=now)
                await voice_call_repo.end(
                    own,
                    started.call_id,
                    at=now,
                    reason=reason,
                    cost_usd=started.meter.total_usd,
                    seconds=int(elapsed),
                    guardrail_hits=started.guard.hits,
                )
            ended = True
        except Exception:
            logger.exception("voice_call_row_end_failed", extra={"call_id": call_id})
        hung = False
        try:
            hung = await hang_up(
                HangUpTarget(
                    transport=started.resolved.entry.transport,
                    provider=started.resolved.provider,
                    provider_call_id=provider_call_id,
                    secret=started.secret,
                )
            )
        except Exception:
            logger.exception("voice_hangup_crashed", extra={"call_id": call_id})
        try:
            await pump.flush()
        except Exception:
            logger.exception("voice_flush_failed", extra={"call_id": call_id})
        try:
            async with self._sessions() as own:
                # A bridge that could not expire its own approval (the call ended
                # mid-write) must not leave it pending for ever.
                await agent_run_repo.expire_pending_approvals(
                    own, run_id=started.prepared.run.id, decided_at=now
                )
        except Exception:
            logger.exception("voice_call_row_close_failed", extra={"call_id": call_id})
        try:
            await started.runner.finish(
                started.prepared,
                status=RunStatus.GUARDRAIL_BLOCKED if history_refused else _STATUS[reason],
                error=error or self._message,
            )
            # `finish` writes whatever is still parked on the run's channel as
            # pending, on this session; the call that would have decided it is over.
            await agent_run_repo.expire_pending_approvals(
                db, run_id=started.prepared.run.id, decided_at=now
            )
            await db.commit()
            finished = True
        except Exception:
            logger.exception("voice_run_finish_failed", extra={"call_id": call_id})
        if hung and ended and finished:
            try:
                async with self._sessions() as own:
                    await voice_call_repo.mark_hung_up(own, started.call_id, at=now)
            except Exception:
                logger.exception("voice_call_mark_hung_up_failed", extra={"call_id": call_id})
        ended = EndedFrame(type="ended", reason=reason.value)
        if self._message is not None:
            ended.message = self._message
        await self._send(ended)
