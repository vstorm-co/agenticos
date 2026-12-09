"""Asking an agent to write into a record's document (#3900).

The agent runs through the ordinary asynchronous run path, in the asker's name -
their access, their budget, their books - and its answer is only a suggestion:
the console shows it beside the document, and nothing is written until the
person accepts it, which is their own update naming the agent as its drafter
(`RecordUpdate.drafted_by_run_id`).

The page reaches the model as data. Its document, its properties and what it
links to were written by whoever could edit them, so they are fenced under a line
saying so, and the only instruction is the person's own.
"""

from collections.abc import Sequence
from uuid import UUID

from app.agents.untrusted_text import as_data
from app.core.permissions import AuthContext, Perm
from app.schemas.agent import AgentRunRequest, RunRequestRead
from app.schemas.virtual_table import ColumnDef, RecordDraftRequest, RecordRead
from app.services.virtual_tables.comments import record_title
from app.services.virtual_tables.presentation import readable
from app.services.virtual_tables.records import RecordOperations

MAX_DOCUMENT_CHARS = 60_000
"""How much of a document the agent reads; a longer one is cut, and the cut is said."""

_ASK = (
    "Write Markdown for the person to insert into the document of the record below, "
    "doing what they ask. Answer with that Markdown alone: no preamble, no remark about "
    "it, and no code fence around the whole answer. The person reads it before anything "
    "is saved."
)


def _property(column: ColumnDef, record: RecordRead) -> str | None:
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


def draft_prompt(instruction: str, record: RecordRead, columns: Sequence[ColumnDef]) -> str:
    """What the agent is asked: the person's words, then the record as data."""
    title = record_title(record.values, columns, "Untitled")
    properties = [line for column in columns if (line := _property(column, record))]
    documents = [
        value
        for column in columns
        if column.type == "rich_text" and not column.archived
        if isinstance(value := record.values.get(str(column.id)), str) and value.strip()
    ]
    document = "\n\n".join(documents)
    cut = len(document) > MAX_DOCUMENT_CHARS
    page = "\n".join(
        [
            f"Title: {title}",
            *properties,
            "",
            document[:MAX_DOCUMENT_CHARS],
            *(["", "[The document goes on past this point.]"] if cut else []),
        ]
    )
    return "\n\n".join(
        [_ASK, f"What the person asks:\n{instruction.strip()}", as_data("The record", page)]
    )


class DraftOperations(RecordOperations):
    """Ask an agent for a suggestion to write into a record."""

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
