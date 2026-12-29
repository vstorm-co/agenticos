"""Agents asked to work on a record: drafts for its document, answers in its comments (#3900).

Both run through the ordinary asynchronous run path, in the asker's name - their
access, their budget, their books.

A draft is only a suggestion: the console shows it beside the document, and
nothing is written until the person accepts it, which is their own update
naming the agent as its drafter (`RecordUpdate.drafted_by_run_id`). An agent
asked with `@` in a comment answers the same way: its answer waits for the
person who asked, who posts it in the thread as the agent (`post_answer`) or
dismisses it. Nothing it wrote reaches the thread on its own, since it read what
anyone who may comment wrote, with the asker's authority (Codex on #3959).

The page reaches the model as data. Its document, its properties, what it links
to and the comments before were written by whoever could, so they are fenced
under a line saying so, and the only instruction is the person's own.
"""

from collections.abc import Sequence
from uuid import UUID

from app.agents.untrusted_text import as_data
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.db.models.agent_run import RunStatus
from app.db.models.background_job import BackgroundJob
from app.db.models.record_comment import MAX_COMMENT_LENGTH, RecordComment
from app.repositories import agent as agent_repo
from app.repositories import record_comment as comment_repo
from app.schemas.agent import AgentRunRequest, RunRequestRead
from app.schemas.virtual_table import (
    ColumnDef,
    RecordCommentAnswer,
    RecordCommentAnswerList,
    RecordCommentCreate,
    RecordCommentWrite,
    RecordDraftRequest,
    RecordRead,
)
from app.services.virtual_tables.comments import CommentOperations, record_title, stored_source
from app.services.virtual_tables.presentation import readable
from app.services.virtual_tables.record_sources import from_agent
from app.services.virtual_tables.records import RecordOperations
from app.worker.jobs import RUN_AGENT, CommentReply, RunAgent

MAX_DOCUMENT_CHARS = 60_000
"""How much of a document the agent reads; a longer one is cut, and the cut is said."""

MAX_PROMPT_CHARS = 400_000
"""What a draft or an answer sends the agent in all, under the run's own prompt limit
(`MAX_RUN_PROMPT_CHARS`) with room for the framing: the person's words come first, then
the record, then the thread, each cut to what is left and the cut said (#3959 review)."""

MAX_PROPERTY_CHARS = 4_000
"""How much of one property the agent reads, so one long value cannot crowd out the rest."""

THREAD_COMMENTS = 20
"""How many of a thread's latest comments an answering agent reads."""
WAITING_ANSWERS = 20
"""How many of the asker's undecided answers on one record are listed."""

_DRAFT = (
    "Write Markdown for the person to insert into the document of the record below, "
    "doing what they ask. Answer with that Markdown alone: no preamble, no remark about "
    "it, and no code fence around the whole answer. The person reads it before anything "
    "is saved."
)
_ANSWER = (
    "The person asked you in a comment on the record below. Answer them in Markdown; "
    "they read your answer and may post it as a reply in the comment thread, so keep "
    "to what they asked."
)


def property_line(column: ColumnDef, record: RecordRead) -> str | None:
    """One property as `Label: value`, or `None` for an empty one or a document."""
    if column.type == "rich_text" or column.archived:
        return None
    if column.type == "link":
        labels = [linked.label for linked in record.links.get(str(column.id), [])]
        return f"{column.label}: {', '.join(labels)}" if labels else None
    value = readable(column, record.values.get(str(column.id)))
    if value is None or value == "" or value == []:
        return None
    shown = ", ".join(str(item) for item in value) if isinstance(value, list) else str(value)
    return f"{column.label}: {shown}"


def _clipped(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " [cut]"


def _page(record: RecordRead, columns: Sequence[ColumnDef], budget: int) -> str:
    """The record as the agent reads it, in at most about `budget` characters: title,
    properties - each cut long, and the last left out once they fill half - then its
    document, cut to the rest."""
    title = _clipped(record_title(record.values, columns, "Untitled"), MAX_PROPERTY_CHARS)
    lines = [f"Title: {title}"]
    used, left_out = len(lines[0]), 0
    for column in columns:
        line = property_line(column, record)
        if line is None:
            continue
        line = _clipped(line, MAX_PROPERTY_CHARS)
        if used + len(line) > budget // 2:
            left_out += 1
            continue
        lines.append(line)
        used += len(line) + 1
    if left_out:
        lines.append(f"[{left_out} more properties left out for length.]")
    documents = [
        value
        for column in columns
        if column.type == "rich_text" and not column.archived
        if isinstance(value := record.values.get(str(column.id)), str) and value.strip()
    ]
    document = "\n\n".join(documents)
    room = max(min(MAX_DOCUMENT_CHARS, budget - used), 0)
    cut = len(document) > room
    return "\n".join(
        [
            *lines,
            "",
            document[:room],
            *(["", "[The document goes on past this point.]"] if cut else []),
        ]
    )


def draft_prompt(instruction: str, record: RecordRead, columns: Sequence[ColumnDef]) -> str:
    """What the agent is asked for a draft: the person's words, then the record as data."""
    asked = [_DRAFT, f"What the person asks:\n{instruction.strip()}"]
    budget = MAX_PROMPT_CHARS - sum(len(part) for part in asked)
    return "\n\n".join([*asked, as_data("The record", _page(record, columns, budget))])


def answer_prompt(
    question: str,
    record: RecordRead,
    columns: Sequence[ColumnDef],
    thread: Sequence[RecordComment],
) -> str:
    """What an agent asked in a comment reads: the comment, the record, the thread before it.

    The thread's latest comments are kept first, and the record gets what a full thread
    leaves; the earliest comments go when the rest does not fit, and that is said.
    """
    parts = [_ANSWER, f"The person's comment:\n{question.strip()}"]
    left = MAX_PROMPT_CHARS - sum(len(part) for part in parts)
    said: list[str] = []
    for comment in reversed(thread):
        line = f"{stored_source(comment.source).name}: {comment.body}"
        if len(line) + 2 > left // 2:
            break
        said.insert(0, line)
        left -= len(line) + 2
    parts.append(as_data("The record", _page(record, columns, left)))
    if thread:
        earlier = len(thread) - len(said)
        notes = [f"[{earlier} earlier comments left out for length.]"] if earlier else []
        parts.append(as_data("The thread so far", "\n\n".join([*notes, *said])))
    return "\n\n".join(parts)


def _postable(request: RunRequestRead) -> tuple[str | None, bool]:
    """What posting a completed run's answer writes, and whether it was cut to fit.

    The preview and the post both read this, so the person accepts the very text
    that lands in the thread (#3959 review). None while there is no answer.
    """
    result = request.result
    output = (
        result.output.strip() if result is not None and result.status == RunStatus.COMPLETED else ""
    )
    if not output:
        return None, False
    if len(output) <= MAX_COMMENT_LENGTH:
        return output, False
    return output[: MAX_COMMENT_LENGTH - 1] + "…", True


class DraftOperations(RecordOperations, CommentOperations):
    """Ask an agent for a draft of a record's document, or for an answer in its comments."""

    async def ask_for_draft(
        self, ctx: Principal, table_id: UUID, record_id: UUID, data: RecordDraftRequest
    ) -> RunRequestRead:
        """Queue a run of `data.agent_id`, as the caller, and answer the request to poll.

        Needs edit access to the table: what comes back is for writing into it.

        Raises:
            NotFoundError: The table, the record or the agent is not the caller's to see.
            AuthorizationError: The caller may not edit the table, or may not run the agent.
            BadRequestError: The agent is archived or unpublished.
        """
        # Imported here: the run path reaches the agents, whose table tools import this service.
        from app.services.api_runs import ApiRunService

        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT)
        record = await self.get_record(ctx, table_id, record_id)
        prompt = draft_prompt(data.instruction, record, await self._columns(table))
        # The record's cells and document are anybody's who may edit the table:
        # the run reads them as quoted input (Codex on #3959).
        return await ApiRunService(self.db).queue(
            ctx,
            data.agent_id,
            AgentRunRequest(prompt=prompt),
            idempotency_key=None,
            quotes_others=True,
        )

    async def create_comment(
        self, ctx: Principal, table_id: UUID, record_id: UUID, data: RecordCommentCreate
    ) -> RecordCommentWrite:
        """Comment on the record, and with `ask_agent_id` queue that agent's answer.

        The comment and the queued run commit together: an agent the caller may not
        run refuses the comment too, rather than leaving a question nobody answers.

        Raises:
            NotFoundError: The table, the record, `parent_id` or the agent is not one
                the caller can reach.
            AuthorizationError: The caller may read the agent but not run it.
            BadRequestError: The agent is archived or unpublished.
        """
        written = await super().create_comment(ctx, table_id, record_id, data)
        if data.ask_agent_id is None:
            return written
        from app.services.api_runs import ApiRunService

        thread_id = written.comment.parent_id or written.comment.id
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        record = await self.get_record(ctx, table_id, record_id)
        before = await comment_repo.list_thread(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            record_id=record.id,
            thread_id=thread_id,
            limit=THREAD_COMMENTS + 1,
        )
        thread = [comment for comment in before if comment.id != written.comment.id]
        prompt = answer_prompt(
            data.body, record, await self._columns(table), thread[-THREAD_COMMENTS:]
        )
        asked = await ApiRunService(self.db).queue(
            ctx,
            data.ask_agent_id,
            AgentRunRequest(prompt=prompt),
            idempotency_key=None,
            reply=CommentReply(table_id=table.id, record_id=record.id, thread_id=thread_id),
        )
        return written.model_copy(update={"asked": asked})

    async def comment_answers(
        self, ctx: Principal, table_id: UUID, record_id: UUID
    ) -> RecordCommentAnswerList:
        """The agents the caller asked in this record's comments whose answers wait for them.

        Raises:
            NotFoundError: The table or the record is not the caller's to see.
        """
        from app.services.api_runs import ApiRunService

        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        record = await self.get_record(ctx, table_id, record_id)
        if ctx.user_id is None:
            return RecordCommentAnswerList(items=[])
        jobs = await comment_repo.waiting_asks(
            self.db,
            organization_id=ctx.organization_id,
            kind=RUN_AGENT.kind,
            user_id=ctx.subject_id,
            api_key_id=ctx.api_key_id,
            table_id=table.id,
            record_id=record.id,
            limit=WAITING_ANSWERS,
        )
        # Only the credential that asked sees the answer: a narrower key of the
        # same member could otherwise read, and post, what a run with broader
        # scopes wrote.
        asks = [
            (job, payload, payload.reply)
            for job in jobs
            for payload in [RUN_AGENT.load(job.payload)]
            if payload.reply is not None
            and payload.reply.table_id == table.id
            and payload.api_key_id == ctx.api_key_id
        ]
        agents = await agent_repo.get_many(
            self.db,
            list({payload.agent_id for _, payload, _ in asks}),
            organization_id=ctx.organization_id,
        )
        items: list[RecordCommentAnswer] = []
        for job, payload, reply in asks:
            request = ApiRunService.read_request(job)
            comment, shortened = _postable(request)
            agent = agents.get(payload.agent_id)
            items.append(
                RecordCommentAnswer(
                    request=request,
                    agent_id=payload.agent_id,
                    agent_name=agent.name if agent else "",
                    thread_id=reply.thread_id,
                    comment=comment,
                    shortened=shortened,
                )
            )
        return RecordCommentAnswerList(items=items)

    async def post_answer(
        self, ctx: Principal, table_id: UUID, record_id: UUID, request_id: UUID
    ) -> RecordCommentWrite:
        """Post the answer of an agent the caller asked, in its thread, as the agent.

        The answer is posted as the run gave it, cut to a comment's length.

        Raises:
            NotFoundError: The table, the record, the thread or the caller's own
                request asked from this record is not there to reach.
            ConflictError: The answer was already posted or dismissed.
            BadRequestError: The run has not completed with an answer.
        """
        from app.services.api_runs import ApiRunService

        payload, reply, job = await self._undecided_ask(ctx, table_id, record_id, request_id)
        output, _shortened = _postable(ApiRunService.read_request(job))
        if output is None:
            raise BadRequestError(message="The agent has no answer to post")
        with from_agent(payload.agent_id):
            written = await self.create_comment(
                ctx,
                table_id,
                record_id,
                RecordCommentCreate(body=output, parent_id=reply.thread_id),
            )
        await comment_repo.decide(
            self.db,
            request_id=request_id,
            organization_id=ctx.organization_id,
            record_id=reply.record_id,
            decision="posted",
            comment_id=written.comment.id,
        )
        return written

    async def dismiss_answer(
        self, ctx: Principal, table_id: UUID, record_id: UUID, request_id: UUID
    ) -> None:
        """Set aside the answer of an agent the caller asked, without posting it.

        Raises:
            NotFoundError: As `post_answer`.
            ConflictError: The answer was already posted or dismissed.
        """
        _payload, reply, _job = await self._undecided_ask(ctx, table_id, record_id, request_id)
        await comment_repo.decide(
            self.db,
            request_id=request_id,
            organization_id=ctx.organization_id,
            record_id=reply.record_id,
            decision="dismissed",
        )

    async def _undecided_ask(
        self, ctx: Principal, table_id: UUID, record_id: UUID, request_id: UUID
    ) -> tuple[RunAgent, CommentReply, BackgroundJob]:
        """The caller's own request asked from this record, locked, with no decision yet.

        Own means the same member through the same credential that asked.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        record = await self.get_record(ctx, table_id, record_id)
        job = await comment_repo.lock_ask(self.db, request_id)
        payload = (
            RUN_AGENT.load(job.payload)
            if job is not None
            and job.kind == RUN_AGENT.kind
            and job.organization_id == ctx.organization_id
            else None
        )
        reply = None if payload is None else payload.reply
        if (
            job is None
            or payload is None
            or reply is None
            or payload.user_id != ctx.subject_id
            or payload.api_key_id != ctx.api_key_id
            or reply.table_id != table.id
            or reply.record_id != record.id
        ):
            raise NotFoundError(message="Run request not found", details={"id": str(request_id)})
        if await comment_repo.decision(self.db, request_id) is not None:
            raise ConflictError(message="This answer was already posted or dismissed")
        return payload, reply, job
