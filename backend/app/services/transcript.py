"""What a run actually did, written down.

Every surface reaches the runner, so every run has always had a row - its cost,
its status, its tokens, and the budget enforced against it. Writing the
*transcript* was the caller's job, and the callers were not equal: web chat
recorded everything, a channel bot recorded two lines of text, and the embedded
widget, a channel mention, the HTTP API and every resumed run recorded nothing at
all. An organization was billed for an answer given to a visitor on a client's
site with no row saying what was asked or what was said back.

So this is not a helper each surface may call. It is called from
:meth:`AgentRunnerService._run`, which is the one place a non-streaming run
executes, for the reason `PreparedRun.stash` gives about the run's budget caps:
a thing every surface has to remember is a thing the next surface will not, and
this one failed by silently recording nothing rather than by raising.

Writes go through the repository rather than `ConversationService.add_message`,
and both departures are deliberate. The conversation comes off the run row,
which is already tenant-checked, so re-resolving it would re-ask a question
already answered. And `add_message` refuses an archived conversation - the right
answer for a person appending a turn, the wrong one here: archiving a thread
must not make the run inside it unaccountable.
"""

import json
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic_ai.messages import (
    ERROR_OUTCOMES,
    ModelMessage,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.tools import ToolUIVisibility
from pydantic_core import to_jsonable_python

from app.agents.ask_user import parked_status
from app.agents.code_checkpoint import ScriptCall
from app.agents.ephemeral_media import describe_binary
from app.agents.mcp_apps import McpAppRecord, app_record
from app.agents.tool_errors import controlled_tool_error
from app.core.tool_identity import PresentationKind, ToolIdentity
from app.db.models.agent_run import PartialReason
from app.db.models.conversation import ScriptCallEntry, ScriptCalls
from app.repositories import chat_file as chat_file_repo
from app.repositories import conversation as conversation_repo

if TYPE_CHECKING:
    from pydantic_ai import AgentRunResult
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models.agent_run import AgentRun
    from app.db.models.chat_file import ChatFile

STOPPED_TOOL_RESULT = "Not performed: the run was stopped."

SCRIPT_CALLS_KEPT = 100
"""How many of one `run_code` script's calls its row keeps; the rest are counted as `omitted`.

A script may make up to 500. A row whose script lost calls this way is not offered
to a recording call by call: a partial list would answer some calls and leave the
rest divergent, which reads as the agent's doing.
"""

SCRIPT_CALL_BYTES = 64_000
"""The most one kept script call may take, as JSON. A larger one is counted, not kept."""

SCRIPT_CALLS_BYTES = 1_000_000
"""The most one script's kept calls may take together, as JSON.

A script on a public surface can call a tool that returns a page a hundred times;
without this, one turn could add megabytes to one row.
"""

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecordedToolCall:
    """One tool call a run made, and what came back from it.

    Attributes:
        tool_call_id: The provider's own id for the call, so a row here and a
            `tool_call` frame on a streaming surface are the same call.
        tool_name: What was called.
        args: What it was called with. Stored because "the agent sent an email"
            is not reviewable and "the agent sent an email to X" is.
        result: What it returned, or its controlled, actionable error. Untrusted
            failure text is replaced with a notice (:func:`_result_text`).
            `None` for a call that never returned - the
            run was parked on it, stopped, or broke before it completed.
        ui_visibility: How the agent's author hid the call from the people using it
            (:mod:`app.services.tool_visibility`); `None` for a public call.
        mcp_app: The MCP Apps page record its toolset kept (#3450), for web chat
            to draw the page from; `None` for a call with no page shown.
        script_calls: For a `run_code` call, what its script called
            (:func:`script_calls_record`); `None` for any other call, and for a
            script that called nothing.
    """

    tool_call_id: str
    tool_name: str
    args: dict[str, Any]
    result: str | None = None
    tool_id: str | None = None
    presentation_kind: PresentationKind | None = None
    ui_visibility: ToolUIVisibility | None = None
    mcp_app: McpAppRecord | None = None
    script_calls: ScriptCalls | None = None

    @property
    def renderer_name(self) -> str | None:
        return None if self.presentation_kind == "generic" else self.tool_id or self.tool_name


def tool_failure_notice(part: ToolReturnPart) -> str:
    """What a failed or retried tool call may tell a reader.

    Controlled error envelopes keep the same correction and error reference the
    model received. All other failure text remains masked: a provider exception
    or an MCP server's string may contain credentials in a URL (#681, #695).
    Validation rejects extra diagnostics and an envelope naming another tool.

    Both the live `tool_result` frame and the stored transcript use this function.
    Neither changes Pydantic AI's model messages or the history saved for resume.
    """
    envelope = controlled_tool_error(part)
    if envelope is not None:
        return envelope.model_dump_json(exclude_none=True)
    called = f"The {part.tool_name} call" if part.tool_name else "A tool call"
    retry = " and the model was asked to try again" if part.outcome == "retried" else ""
    return f"{called} failed{retry}. The server log has the full error."


def tool_result_text(content: Any) -> str:
    """One text form for whatever a tool answered with.

    A tool that answers in text - almost all of them - is recorded as it wrote
    it. A tool that answers with a structure is recorded as JSON rather than as
    `str(...)`, because a Python repr arrives on the other side quoted
    `'like this'`, which no reader and no renderer can parse. `load_capability`
    is the first tool a run here emits that returns a mapping: what the model
    got back when it opened a skill.

    `str` is the fallback for a value JSON will not take. A tool return that
    cannot be serialised must not take the run down with it - the model already
    has the answer; this only decides what a person reads afterwards.
    """
    if isinstance(content, str):
        return content
    try:
        return json.dumps(content, ensure_ascii=False, default=describe_binary)
    except TypeError, ValueError:
        # `default=` is consulted for a *value* json cannot write and never for a
        # key, so a mapping keyed by a tuple raises `TypeError` and escaped this
        # fallback - taking the stream down on a tool call that had succeeded.
        return str(content)


def _result_text(part: ToolReturnPart) -> str:
    """What the row stores as the call's outcome.

    Successful output is stored whole. Failures retain a validated controlled
    error envelope, or the same safe notice the live frame sends. Arbitrary
    vendor diagnostics go only to the log. Model messages remain untouched.
    """
    if part.outcome in ERROR_OUTCOMES:
        logger.warning(
            "Tool call %s returned %s: %s", part.tool_call_id, part.outcome, part.content
        )
        return tool_failure_notice(part)
    return tool_result_text(part.content)


def script_calls_record(
    calls: Sequence[ScriptCall], *, earlier: ScriptCalls | None = None, omitted: int = 0
) -> ScriptCalls | None:
    """What a script's calls are stored as: `{"calls": [...], "omitted": n}`, in its order.

    Each call keeps its id, tool, arguments, result and outcome (`success`,
    `failed` or `denied`), the result exactly as a direct call's row holds it
    (:func:`_result_text`). `earlier` is what the row
    already holds from before a park; a call it lists is not added twice. Calls are
    kept in order until :data:`SCRIPT_CALLS_KEPT`, :data:`SCRIPT_CALL_BYTES` or
    :data:`SCRIPT_CALLS_BYTES` is reached; from there on they are counted, so the
    kept ones are always the script's first. `omitted` carries a whole-script
    replay's known missing coverage; it does not fabricate calls the replay never ran.
    """
    kept: list[ScriptCallEntry] = [] if earlier is None else list(earlier["calls"])
    omitted = max(omitted, 0 if earlier is None else earlier["omitted"])
    listed = {entry["tool_call_id"] for entry in kept}
    size = sum(_size(entry) for entry in kept)
    for script in calls:
        if script.call.tool_call_id in listed:
            continue
        entry: ScriptCallEntry = {
            "tool_call_id": script.call.tool_call_id,
            "tool_name": script.call.tool_name,
            "args": to_jsonable_python(
                script.call.args_as_dict(raise_if_invalid=False),
                bytes_mode="base64",
                serialize_unknown=True,
            ),
            "result": _result_text(script.returned),
            "outcome": script.returned.outcome,
        }
        if script.call.ui_visibility in ("redacted", "private"):
            entry["ui_visibility"] = script.call.ui_visibility
        grown = _size(entry)
        if (
            omitted
            or len(kept) >= SCRIPT_CALLS_KEPT
            or grown > SCRIPT_CALL_BYTES
            or size + grown > SCRIPT_CALLS_BYTES
        ):
            omitted += 1
            continue
        kept.append(entry)
        size += grown
    if not kept and not omitted:
        return None
    return {"calls": kept, "omitted": omitted}


def _size(entry: ScriptCallEntry) -> int:
    return len(json.dumps(entry, ensure_ascii=False).encode())


def run_messages(result: AgentRunResult[Any]) -> list[ModelMessage]:
    """This run's messages, including the ones a compaction during it took away.

    `result.new_messages()` reads the history the run ended with. A compaction
    partway through replaces the start of that history with a summary or drops
    it, so the run's own earlier tool calls are no longer there to record. Each
    kept compaction holds what it replaced, and the run's part of it is put back
    in front, oldest first. A message from an earlier run - another execution of
    a parked run, or a stored history, which may carry no run id at all - is left
    out: it was recorded by the run that made it.

    Clearing tool results rewrites a message rather than removing it, so the
    original and its cleared copy can both be here, in that order. A message is
    listed where it first appears, which keeps each call ahead of its returns.
    :func:`tool_calls_in` and :func:`settled_calls_in` keep the first return of
    each call for that reason. Clearing a call's inputs rewrites the response that
    made it, and only the original of that is listed: the copy would read as the
    same call made again with no arguments.
    """
    compacted = [
        message
        for record in result.compactions
        for message in record.summarized or ()
        if message.run_id == result.run_id
    ]
    seen: set[int] = set()
    answered: set[tuple[datetime, tuple[str, ...]]] = set()
    listed: list[ModelMessage] = []
    for message in [*compacted, *result.new_messages()]:
        if id(message) in seen:
            continue
        seen.add(id(message))
        if isinstance(message, ModelResponse):
            called = tuple(
                part.tool_call_id for part in message.parts if isinstance(part, ToolCallPart)
            )
            if called and (message.timestamp, called) in answered:
                continue
            answered.add((message.timestamp, called))
        listed.append(message)
    return listed


def tool_calls_in(
    messages: Sequence[ModelMessage],
    *,
    identities: Mapping[str, ToolIdentity] | None = None,
    definitions: Mapping[str, ToolIdentity] | None = None,
    scripts: Mapping[str, Sequence[ScriptCall]] | None = None,
    omitted_scripts: Mapping[str, int] | None = None,
) -> list[RecordedToolCall]:
    """Every tool call in these messages, each paired with what it returned.

    Pass :func:`run_messages`, never `all_messages()`. A resumed run is handed
    everything up to the park as history, so the wider list would write the first
    attempt's calls a second time under the same run - and a transcript that
    shows one `send_email` twice is one nobody can use to decide whether the
    agent behaved.

    A retried `ToolReturnPart` counts as a result. A call the model was told to retry
    did happen and did fail, and dropping it would leave the transcript showing
    an argument list with no outcome - which reads as "still running" for ever.

    A result whose call is not here is skipped rather than collected and then
    dropped: it is :func:`settled_calls_in`'s to store, and reading it in both
    places logged a settled retry's vendor text twice. Gating on `calls` is
    sound because a result part sits in the `ModelRequest` that answers its
    call's `ModelResponse`, so the call - when it is in these messages at all -
    has always been seen first.

    A result belongs to the latest call before it with its id that has none yet,
    so two calls sharing an id, which some providers reuse, stay two calls. A
    result whose call already has one, such as a cleared copy, is skipped.

    `scripts` holds what each `run_code` script called, by the script's call id
    (`CodeContinuations.script_calls`); the model's messages hold only the script.
    """
    calls: list[RecordedToolCall] = []
    awaiting: dict[str, int] = {}
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                identity = (identities or {}).get(
                    part.tool_call_id, (definitions or {}).get(part.tool_name, ToolIdentity())
                )
                awaiting[part.tool_call_id] = len(calls)
                calls.append(
                    RecordedToolCall(
                        tool_call_id=part.tool_call_id,
                        tool_name=part.tool_name,
                        args=part.args_as_dict(raise_if_invalid=False),
                        tool_id=identity.tool_id,
                        presentation_kind=identity.presentation_kind,
                        ui_visibility=identity.ui_visibility,
                        script_calls=script_calls_record(
                            (scripts or {}).get(part.tool_call_id, ()),
                            omitted=(omitted_scripts or {}).get(part.tool_call_id, 0),
                        ),
                    )
                )
            elif isinstance(part, ToolReturnPart) and part.tool_call_id in awaiting:
                index = awaiting.pop(part.tool_call_id)
                calls[index] = replace(
                    calls[index], result=_result_text(part), mcp_app=app_record(part.metadata)
                )
    return calls


def settled_calls_in(messages: Sequence[ModelMessage]) -> dict[str, str]:
    """Returns that arrived without the call they belong to, by tool call id.

    The other half of :func:`tool_calls_in`, and the shape a resume produces. A
    parked call is replayed against a history that already holds its
    `ToolCallPart`, so what is *new* is only its `ToolReturnPart` - which
    `tool_calls_in` drops, having nothing to hang it on. That is why the one call
    a person deliberately reviewed was the one whose output the transcript did not
    hold: the row was written open when the run parked and nothing ever closed it.

    An orphan return outside a resume would mean a provider answered a call nobody
    made, so this is empty for an ordinary run.
    """
    called = {
        part.tool_call_id
        for message in messages
        for part in message.parts
        if isinstance(part, ToolCallPart)
    }
    settled: dict[str, str] = {}
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolReturnPart) and part.tool_call_id not in called:
                settled.setdefault(part.tool_call_id, _result_text(part))
    return settled


def settled_apps_in(messages: Sequence[ModelMessage]) -> dict[str, McpAppRecord]:
    """The MCP Apps page records of :func:`settled_calls_in`'s returns, by tool call id.

    A parked call's row was written before the call ran, so its page record
    arrives with the resume, like its result.
    """
    called = {
        part.tool_call_id
        for message in messages
        for part in message.parts
        if isinstance(part, ToolCallPart)
    }
    apps: dict[str, McpAppRecord] = {}
    for message in messages:
        for part in message.parts:
            if (
                isinstance(part, ToolReturnPart)
                and part.tool_call_id not in called
                and part.tool_call_id not in apps
                and (app := app_record(part.metadata)) is not None
            ):
                apps[part.tool_call_id] = app
    return apps


def what_arrived(attachments: Sequence[ChatFile]) -> str:
    """The user turn's body when files arrived with no words around them.

    A blank user message reads as somebody sending nothing, so a caption-less
    upload names its files instead - the vocabulary `AttachmentRouter` already
    uses for the model's briefing (#704). Only the names: the linked rows carry
    the size and the type.

    Public because there are two write sites and one format: :meth:`record`
    for every non-streaming surface, and `persist_user_turn` for the streaming
    chat, which writes its own turn and used to leave it blank (#750). Two
    copies of this string is how the same turn reads differently by surface.
    """
    return "\n".join(
        f"Attached {'image' if attachment.file_type == 'image' else 'file'}: {attachment.filename}"
        for attachment in attachments
    )


def _steered_parts(
    steers: Mapping[str | None, list[str]],
    calls: Sequence[RecordedToolCall],
    answer: str,
    author: UUID | None,
) -> list[dict[str, object]]:
    """Keep corrections in their model-step order alongside visible tool calls."""
    call_ids = {call.tool_call_id for call in calls}
    steer: dict[str, object] = {"type": "steer"}
    if author is not None:
        steer["author_user_id"] = str(author)
    # An anchor in an earlier turn is before all the calls in this segment.
    parts: list[dict[str, object]] = [
        {**steer, "text": text}
        for after, texts in steers.items()
        if after not in call_ids
        for text in texts
    ]
    for call in calls:
        parts.append({"type": "tool", "tool_call_id": call.tool_call_id})
        parts.extend({**steer, "text": text} for text in steers.get(call.tool_call_id, []))
    if answer:
        parts.append({"type": "text", "text": answer})
    return parts


class TranscriptService:
    """Writes a run's turns into the conversation the run belongs to."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def record(
        self,
        run: AgentRun,
        *,
        prompt: str | None,
        answer: str,
        attachments: Sequence[ChatFile] = (),
        attachment_context: str | None = None,
        model_content: str | None = None,
        tool_calls: Sequence[RecordedToolCall] = (),
        settled: Mapping[str, str] | None = None,
        settled_apps: Mapping[str, McpAppRecord] | None = None,
        steers: Mapping[str | None, list[str]] | None = None,
        scripts: Mapping[str, Sequence[ScriptCall]] | None = None,
        omitted_scripts: Mapping[str, int] | None = None,
        parked: Collection[str] = (),
        question_tool_call_ids: Collection[str] = (),
        model_label: str | None = None,
        context_used_tokens: int | None = None,
        mcp_origins: Mapping[str, UUID] | None = None,
        draft_tools: Collection[str] = (),
        impersonated: bool = False,
        public_origin: bool = False,
    ) -> UUID | None:
        """Write whatever this run produced, and never fail the run for it.

        `prompt` is `None` where there is nothing new to record: a resumed run
        picks up at the tool call it stopped on, and inventing a user turn there
        would put words in somebody's mouth.

        `attachments` are the files that arrived with the turn, linked to the row
        holding it - which is how a file becomes something the product can show.
        Without them the only trace of a file posted in a channel was the briefing
        `AttachmentRouter` appends to the prompt for the *model*, so what a person
        read in `/chat` was `co tu widzisz` followed by `--- Attached file: …
        (/uploads/…, 43 KB, image)`. The dashboard's own uploads have been rows
        since they existed; a channel's became nothing at all.

        `attachment_context` is that briefing, kept beside the row rather than in
        it: the transcript shows what the person wrote, and a later turn's history
        appends this so the model still knows the file is there.

        An empty *prompt* with a file beside it is a turn, because a picture
        posted with no caption is one: the row is what the file hangs off, and
        without it the attachment belongs to nothing. Its body names what
        arrived rather than staying blank - an empty user message reads as
        somebody sending nothing (#704). `None` is different from `""` here:
        a resume passes `None` and no attachments, so it writes no user turn,
        while an empty caption always arrives with the file that makes it one.

        An empty `answer` is written when the run called something, and skipped
        when it did not. A blank assistant message with nothing under it reads as
        the agent replying with silence, but a run that parked, broke or was
        stopped mid-work *did* things - and gating the write on the answer meant
        none of them were recorded. A continuation that ran a command and then
        parked on a second one wrote nothing at all: the command ran, it cost
        money, it changed a workspace, and history showed the run going straight
        from one approval to the next. The tool calls are the record of what
        happened; the answer is only how it ended.

        `settled` closes rows this run wrote *earlier*, which is the only way an
        approved call's output is ever recorded: the row was created open when the
        run parked, and the resume that finally ran it produces the return without
        the call it belongs to (:func:`settled_calls_in`). So the one call somebody
        deliberately reviewed used to be the one call the transcript showed
        finishing with nothing under it.

        `scripts` is what each `run_code` script called in this segment, by the
        script's call id. A script resumed from a park adds to the row the parked
        segment wrote, whether or not it has finished.

        `impersonated` and `public_origin` are the run's own terms, for the
        suggestions made after its answer (:func:`follow_ups.queue_next_steps`).

        `mcp_origins` maps a tool the run was given by an organization MCP
        connection to that connection, and each call to one is stored against it
        - what the server's call log reads (#2072).

        `parked` names the calls this run just stopped on, and their rows are
        written `awaiting_approval` rather than `running`. The parked state
        otherwise lives only on `agent_runs` and the `approvals` rows, so a
        reloaded conversation read the one call somebody has to decide about as
        a step that ran (#601). The row is not left that way for ever: a resume
        settles it with what the call returned, and an expiry settles it with
        the timeout notice (:meth:`ApprovalService._settle_expired_run`).

        `question_tool_call_ids` names calls awaiting an answer instead of an
        approval, including questions renamed by the agent's tool overrides.

        Never raises, and never poisons the session it shares with the caller.
        The answer has already been produced and the money already spent; losing
        either to a failed write would be the worst possible trade, and the run
        row remains the record that it happened.

        The write runs inside a SAVEPOINT (`begin_nested`) for the second half of
        that promise. A flush that fails here - a constraint, a lost connection -
        leaves the session in a rolled-back state, and `finish()` commits the run
        row two calls later on this same session: without the savepoint, catching
        the exception is not enough, because that commit then fails too and the
        run - its cost, its status - is lost along with the transcript. The
        savepoint rolls back only this write, and the outer transaction the run
        row rides on stays usable.
        """
        if run.conversation_id is None:
            return None
        # Whoever started the run typed it, unless it ran as a surface's publisher
        # for a visitor. A question from a channel names its chat account instead.
        writer = None if run.initiated_by_publisher_fallback else run.user_id
        author = None if run.channel_identity_id is not None else writer
        try:
            async with self.db.begin_nested():
                if prompt or attachments:
                    asked = await conversation_repo.create_message(
                        self.db,
                        conversation_id=run.conversation_id,
                        role="user",
                        content=prompt or what_arrived(attachments),
                        model_content=model_content,
                        attachment_context=attachment_context,
                        run_id=run.id,
                        # Off the run rather than passed in: the run row already
                        # records which chat account asked, and a second route to
                        # the same fact is a second route to getting it wrong.
                        channel_identity_id=run.channel_identity_id,
                        author_user_id=author,
                    )
                    await self._attach(asked.id, attachments, briefing=attachment_context)
                written = {call.tool_call_id for call in tool_calls}
                for tool_call_id in (settled or {}).keys() | (
                    ((scripts or {}).keys() | (omitted_scripts or {}).keys()) - written
                ):
                    await self._settle(
                        run,
                        tool_call_id=tool_call_id,
                        result=(settled or {}).get(tool_call_id),
                        mcp_app=(settled_apps or {}).get(tool_call_id),
                        script=(scripts or {}).get(tool_call_id, ()),
                        omitted=(omitted_scripts or {}).get(tool_call_id, 0),
                    )
                if answer or tool_calls or steers:
                    return await self._answer(
                        run.conversation_id,
                        run,
                        answer=answer,
                        tool_calls=tool_calls,
                        parts=_steered_parts(steers, tool_calls, answer, writer)
                        if steers
                        else None,
                        parked=parked,
                        question_tool_call_ids=question_tool_call_ids,
                        model_label=model_label,
                        context_used_tokens=context_used_tokens,
                        mcp_origins=mcp_origins or {},
                        draft_tools=draft_tools,
                        impersonated=impersonated,
                        public_origin=public_origin,
                    )
        except Exception:
            # `exception`, not `warning`: this is the only place in this file that
            # swallows one, and a swallowed exception whose cause is recorded
            # nowhere leaves a reader knowing a transcript is missing and nothing
            # about why. The run row survives by design, so the traceback is the
            # only account of what took the transcript with it.
            logger.exception(
                "transcript_write_failed",
                extra={"run_id": str(run.id), "conversation_id": str(run.conversation_id)},
            )

    async def _attach(
        self, message_id: UUID, attachments: Sequence[ChatFile], *, briefing: str | None
    ) -> None:
        """Link the turn's files to its user message, at no risk to the rest.

        In a SAVEPOINT of its own inside the transcript's, because this is the
        only write here that touches rows the conversation does not own: a
        failure rolls back the link alone, where sharing the outer savepoint
        would cost a run that has already spent money its answer and its tool
        calls over a file. Web chat makes the same trade for the same write, in
        `persist_user_turn`.

        Nothing when nothing was attached - a SAVEPOINT and its release on every
        turn in the deployment is a real cost for a list that is usually empty.

        The link is scoped to each row's own uploader, because the repository
        refuses to move anybody else's file (#706). The rows here were stored by
        `ChannelAttachmentService.receive` for the turn's sender, so grouping by
        owner is one UPDATE in practice - it only splits if a caller ever hands
        it rows from more than one uploader.

        A briefing that said a file was still being read moves the conversation's
        history revision: the read may have settled while the model answered, when
        no message held the file yet, and the checkpoint this run would store keeps
        "still being read" for good (Codex on #3991). Without one, later turns read
        the transcript, which adds what the read came to.
        """
        if not attachments:
            return
        # Function-local: `attachments` reaches this module through `file_upload`.
        from app.services.attachments import STILL_BEING_READ
        from app.services.file_limits import check_chat_files

        waited = briefing is not None and STILL_BEING_READ in briefing
        by_owner: dict[UUID, list[UUID]] = {}
        for attachment in attachments:
            by_owner.setdefault(attachment.user_id, []).append(attachment.id)
        try:
            async with self.db.begin_nested():
                await check_chat_files(self.db, attachments, message_id=message_id)
                for owner_id, ids in by_owner.items():
                    await chat_file_repo.link_to_message(
                        self.db,
                        message_id=message_id,
                        file_ids=ids,
                        user_id=owner_id,
                    )
                if waited:
                    await conversation_repo.forget_history_from_message(self.db, message_id)
        except Exception:
            logger.exception("transcript_file_link_failed", extra={"message_id": str(message_id)})

    async def _settle(
        self,
        run: AgentRun,
        *,
        tool_call_id: str,
        result: str | None,
        script: Sequence[ScriptCall],
        omitted: int = 0,
        mcp_app: McpAppRecord | None = None,
    ) -> None:
        """Close a call this run left open, if the row is still open.

        Silent when there is no such row. A return with no call in the transcript
        is a call that was never written - a surface that recorded nothing, or a
        run whose park predates the write - and inventing a row here would put a
        step in a turn that has no other trace of it.

        A script that parked again adds the calls it settled meanwhile and stays open.
        """
        row = await conversation_repo.get_open_tool_call_in_run(
            self.db, run_id=run.id, tool_call_id=tool_call_id
        )
        if row is None:
            return
        script_calls = (
            script_calls_record(script, earlier=row.script_calls, omitted=omitted)
            if script or omitted
            else None
        )
        if result is None:
            await conversation_repo.record_script_calls(
                self.db, db_tool_call=row, script_calls=script_calls
            )
            return
        await conversation_repo.complete_tool_call(
            self.db,
            db_tool_call=row,
            result=result,
            completed_at=datetime.now(UTC),
            mcp_app=mcp_app,
            script_calls=script_calls,
        )

    async def _answer(
        self,
        conversation_id: UUID,
        run: AgentRun,
        *,
        answer: str,
        tool_calls: Sequence[RecordedToolCall],
        parts: list[dict[str, object]] | None,
        parked: Collection[str],
        question_tool_call_ids: Collection[str],
        model_label: str | None,
        context_used_tokens: int | None,
        mcp_origins: Mapping[str, UUID],
        draft_tools: Collection[str],
        impersonated: bool,
        public_origin: bool,
    ) -> UUID:
        """The assistant turn and the calls it made, attributed to the version.

        `agent_version_id` comes off the run rather than the agent: an agent is
        rewritten between runs, and attributing last Tuesday's answer to the
        spec it has today would rewrite what it was told to do.
        """
        # What this turn cost, so a channel, an API caller and a widget report it
        # the way web chat has since the columns existed - and so a conversation
        # can be totalled at all on those surfaces, where every message read null.
        #
        # The *difference*, not the run row's figure: a run that parked and was
        # resumed writes two assistant turns and the row is cumulative, so
        # stamping both with it would count the parked half twice.
        spent = await conversation_repo.attributed_to_run(self.db, run.id)
        # A continuation goes on where its run's first half was written: a run
        # asked in a room's thread answers there, not in the room's main line.
        thread = await conversation_repo.thread_of_run(self.db, run.id)
        message = await conversation_repo.create_message(
            self.db,
            conversation_id=conversation_id,
            role="assistant",
            content=answer,
            parts=parts,
            model_name=model_label,
            input_tokens=run.input_tokens - spent.input_tokens,
            output_tokens=run.output_tokens - spent.output_tokens,
            cache_read_tokens=run.cache_read_tokens - spent.cache_read_tokens,
            cache_write_tokens=run.cache_write_tokens - spent.cache_write_tokens,
            cost_usd=run.cost_usd - spent.cost_usd,
            # Not a difference: one unpriced request makes the whole run's figure a
            # floor, and every turn of it is short by an amount nobody can split.
            cost_is_partial=run.cost_is_partial,
            # Rewritten on each segment: a resumed run writes another answer row, and
            # the run's reason is the one that segment ended with.
            partial_reason=(
                None if run.partial_reason is None else PartialReason(run.partial_reason)
            ),
            # What the *last* request of the run carried, which is not the sum
            # above and must not be confused with it. It is the anchor the
            # compaction estimator reads when this turn is replayed - one
            # request's true size, where the totals are a run's whole bill
            # (`app.services.agent.build_message_history`).
            context_used_tokens=context_used_tokens,
            agent_id=run.agent_id,
            agent_version_id=run.agent_version_id,
            run_id=run.id,
            reply_to_message_id=thread,
        )
        now = datetime.now(UTC)
        for call in tool_calls:
            row = await conversation_repo.create_tool_call(
                self.db,
                message_id=message.id,
                tool_call_id=call.tool_call_id,
                tool_name=call.tool_name,
                args=call.args,
                started_at=now,
                status=(
                    parked_status(
                        call.tool_name, awaiting_answer=call.tool_call_id in question_tool_call_ids
                    )
                    if call.tool_call_id in parked or call.tool_call_id in question_tool_call_ids
                    else "running"
                ),
                mcp_connection_id=mcp_origins.get(call.tool_name),
                tool_id=call.tool_id,
                presentation_kind=call.presentation_kind
                or ("draft" if call.tool_name in draft_tools else None),
                ui_visibility=call.ui_visibility,
                mcp_app=call.mcp_app,
                script_calls=call.script_calls,
            )
            if call.result is not None:
                await conversation_repo.complete_tool_call(
                    self.db,
                    db_tool_call=row,
                    result=call.result,
                    completed_at=now,
                )

        if answer.strip():
            from app.services.follow_ups import queue_next_steps

            queue_next_steps(
                self.db,
                message.id,
                run.organization_id,
                impersonated=impersonated,
                public_origin=public_origin,
            )

        return message.id
