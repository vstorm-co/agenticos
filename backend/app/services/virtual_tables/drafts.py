"""Agents asked to work on a record: drafts for its document, answers in its comments (#3900).

Both run through the ordinary asynchronous run path, in the asker's name - their
access, their budget, their books.

A draft is only a suggestion: the console shows it beside the document, and
nothing is written until the person accepts it, which is their own update
naming the agent as its drafter (`RecordUpdate.drafted_by_run_id`). An agent
asked with `@` in a comment answers in that comment's thread: the worker posts
its answer as the agent once the run completes (`answer_in_thread`).

The page reaches the model as data. Its document, its properties, what it links
to and the comments before were written by whoever could, so they are fenced
under a line saying so, and the only instruction is the person's own.
"""

import logging
from collections.abc import Sequence
from uuid import UUID

from app.agents.untrusted_text import as_data
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_run import RunStatus
from app.db.models.record_comment import MAX_COMMENT_LENGTH, RecordComment
from app.repositories import record_comment as comment_repo
from app.schemas.agent import AgentRunRequest, AgentRunResult, RunRequestRead
from app.schemas.virtual_table import (
    ColumnDef,
    RecordCommentCreate,
    RecordCommentWrite,
    RecordDraftRequest,
    RecordRead,
)
from app.services.virtual_tables.comments import CommentOperations, record_title, stored_source
from app.services.virtual_tables.presentation import readable
from app.services.virtual_tables.record_sources import from_agent
from app.services.virtual_tables.records import RecordOperations
from app.worker.jobs import CommentReply

logger = logging.getLogger(__name__)

MAX_DOCUMENT_CHARS = 60_000
"""How much of a document the agent reads; a longer one is cut, and the cut is said."""

THREAD_COMMENTS = 20
"""How many of a thread's latest comments an answering agent reads."""

_DRAFT = (
    "Write Markdown for the person to insert into the document of the record below, "
    "doing what they ask. Answer with that Markdown alone: no preamble, no remark about "
    "it, and no code fence around the whole answer. The person reads it before anything "
    "is saved."
)
_ANSWER = (
    "The person asked you in a comment on the record below. Answer them in Markdown; "
    "your answer is posted as a reply in the comment thread, so keep to what they asked."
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


def _page(record: RecordRead, columns: Sequence[ColumnDef]) -> str:
    """The record as the agent reads it: title, properties, then its document."""
    title = record_title(record.values, columns, "Untitled")
    properties = [line for column in columns if (line := property_line(column, record))]
    documents = [
        value
        for column in columns
        if column.type == "rich_text" and not column.archived
        if isinstance(value := record.values.get(str(column.id)), str) and value.strip()
    ]
    document = "\n\n".join(documents)
    cut = len(document) > MAX_DOCUMENT_CHARS
    return "\n".join(
        [
            f"Title: {title}",
            *properties,
            "",
            document[:MAX_DOCUMENT_CHARS],
            *(["", "[The document goes on past this point.]"] if cut else []),
        ]
    )


def draft_prompt(instruction: str, record: RecordRead, columns: Sequence[ColumnDef]) -> str:
    """What the agent is asked for a draft: the person's words, then the record as data."""
    return "\n\n".join(
        [
            _DRAFT,
            f"What the person asks:\n{instruction.strip()}",
            as_data("The record", _page(record, columns)),
        ]
    )


def answer_prompt(
    question: str,
    record: RecordRead,
    columns: Sequence[ColumnDef],
    thread: Sequence[RecordComment],
) -> str:
    """What an agent asked in a comment reads: the comment, the record, the thread before it."""
    parts = [
        _ANSWER,
        f"The person's comment:\n{question.strip()}",
        as_data("The record", _page(record, columns)),
    ]
    if thread:
        said = "\n\n".join(
            f"{stored_source(comment.source).name}: {comment.body}" for comment in thread
        )
        parts.append(as_data("The thread so far", said))
    return "\n\n".join(parts)


class DraftOperations(RecordOperations, CommentOperations):
    """Ask an agent for a draft of a record's document, or for an answer in its comments."""

    async def ask_for_draft(
        self, ctx: AuthContext, table_id: UUID, record_id: UUID, data: RecordDraftRequest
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
        return await ApiRunService(self.db).queue(
            ctx, data.agent_id, AgentRunRequest(prompt=prompt), idempotency_key=None
        )

    async def create_comment(
        self, ctx: AuthContext, table_id: UUID, record_id: UUID, data: RecordCommentCreate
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


async def answer_in_thread(
    service: CommentOperations,
    ctx: AuthContext,
    agent_id: UUID,
    reply: CommentReply,
    result: AgentRunResult,
) -> None:
    """Post a completed run's answer in the thread it was asked in, as the agent.

    A run that did not complete, or answered nothing, posts nothing: the asker
    sees why on the run itself. A thread, record or table that is gone - or that
    the asker can no longer open - by the time the answer is ready is logged and
    left, never retried: retrying would pay for the run again.
    """
    output = result.output.strip()
    if result.status != RunStatus.COMPLETED or not output:
        return
    if len(output) > MAX_COMMENT_LENGTH:
        output = output[: MAX_COMMENT_LENGTH - 1] + "…"
    try:
        with from_agent(agent_id):
            await service.create_comment(
                ctx,
                reply.table_id,
                reply.record_id,
                RecordCommentCreate(body=output, parent_id=reply.thread_id),
            )
    except NotFoundError:
        logger.info(
            "An agent's answer had no thread left to go to",
            extra={"run_id": str(result.run_id), "thread_id": str(reply.thread_id)},
        )
