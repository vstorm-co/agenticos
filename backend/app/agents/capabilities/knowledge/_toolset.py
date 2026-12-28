"""The tools the knowledge capability exposes."""

import logging
from datetime import date
from typing import Literal

from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent, BinaryContent, RunContext, ToolReturn
from pydantic_ai.exceptions import (
    FallbackExceptionGroup,
    ModelAPIError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import UsageLimits

from app.agents.capabilities._ambient import ambient_wait_seconds, run_model_settings
from app.agents.capabilities._failures import steer
from app.agents.capabilities._generated import admit, store_generated
from app.agents.capabilities._metered import MeteredModel
from app.agents.capabilities.budget import BudgetExceeded, ambient_call_admission
from app.agents.capabilities.knowledge._log import KnowledgeSearchLog
from app.agents.capabilities.knowledge._read import read_knowledge_document
from app.agents.capabilities.knowledge._search import (
    organizational_units_in_scope,
    search_knowledge_base,
)
from app.agents.capabilities.knowledge._self_query import (
    describe_filters,
    has_any_filter,
    infer_filters_from_query,
)
from app.agents.deps import AgentDeps
from app.agents.manifest import _settings as recorded_settings
from app.agents.model_fallback import inherited_model
from app.agents.observability import inherited_instrumentation
from app.core.exceptions import AppException, NotFoundError
from app.db.session import get_db_context
from app.services.file_storage import get_file_storage
from app.services.rag.activity import single_call
from app.services.rag.filters import DocumentType, RetrievalFilters, Source
from app.services.rag.models import ParentContextMode
from app.services.rag.query_analysis import GenerateText, QueryAnalysisMode, QueryExpansionFailed
from app.services.rag_document import RAGDocumentService

logger = logging.getLogger(__name__)

_SHOWN_FORMATS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
"""The picture formats a model reads and a browser draws, with the extension each is kept under."""


class DocumentPicture(BaseModel):
    """What `view_picture` answers besides the picture itself: what it is and where the chat finds it.

    `filename` and `url` are absent on a run with no organization to keep the
    shown copy for (a preview, a test).
    """

    kind: Literal["document_picture"] = "document_picture"
    picture_id: str
    document: str
    page: int
    filename: str | None = None
    url: str | None = None


def parse_document_picture(result: str) -> DocumentPicture | None:
    """Parse a `view_picture` result back into a model, or `None` for any other text."""
    try:
        payload = DocumentPicture.model_validate_json(result)
    except ValidationError:
        return None
    return payload


# A retry rather than a returned message: an error in the shape of a result reads
# as "nothing found", and the model then answers from memory - confidently, and
# without saying it had to.
_UNAVAILABLE = "Knowledge base temporarily unavailable, please try again."
_BUSY = "The knowledge base is busy, not empty. Search again, one search at a time."
# The expansion agent has no tools and a plain-text output, so it makes one
# request - and a second only when Pydantic AI asks again for an empty answer,
# which is its default single output retry. Anything past that is a misbehaving
# model, and the expansion gives up rather than spending more on it.
_EXPANSION_LIMITS = UsageLimits(request_limit=2)

# What an expansion call is expected to fail with: the provider refused or was
# unreachable (a `FallbackModel` gathers its members' refusals into a group), the
# model answered with nothing usable, the call hit its own limit, or the run's
# budget is spent. Each makes the search fall back to the plain query; anything
# else is a bug and propagates.
_EXPECTED_EXPANSION_FAILURES = (
    ModelAPIError,
    FallbackExceptionGroup,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    BudgetExceeded,
)


def _model_generate(ctx: RunContext[AgentDeps]) -> GenerateText | None:
    """A metered one-prompt caller over the run's own model, for query expansion.

    Expansion inherits `ctx.model` - the model whose credential was resolved from
    the vault - rather than a model named in config, which on this platform would
    be looked up against process environment variables (compaction and the LLM
    system reminder make the same choice, for the same reason).

    The nested call runs on its own usage, not the host run's: the host's request
    wrapper never sees it, so `MeteredModel` books each response to the run's
    ledger itself, once, whatever else is in flight - two parallel searches each
    book exactly what they spent. `MeteredModel` also checks the budget before
    every request, since the host guard only refuses the host's *next* request,
    and parallel searches are admitted as ambient calls, so near a cap their
    expansions take turns rather than each spending past it.

    It runs under the host run's model settings, which `ctx.model` does not carry:
    the factory merges them onto the host agent, so an agent built on the bare model
    would run on the provider's defaults and could outlive the agent's `timeout` or
    exceed its `max_tokens` (agenticos#1810).

    Returns `None` for a realtime model, which cannot serve a request-response
    call; `plan_queries` then degrades to the plain query.
    """
    model = inherited_model(ctx)
    if not isinstance(model, Model):
        return None
    # Traced as the host run is traced - its Logfire project and its content
    # setting - or the prompt built from the user's question leaves through the
    # global, content-on default.
    agent: Agent[None, str] = Agent(MeteredModel(model), output_type=str)
    agent.instrument = inherited_instrumentation(ctx.agent)
    model_settings = run_model_settings(ctx)

    async def generate(prompt: str) -> str:
        async with ambient_call_admission(
            wait_seconds=ambient_wait_seconds(model_settings)
        ) as admitted:
            if not admitted:
                raise QueryExpansionFailed("BudgetExceeded")
            return await _expand(prompt)

    async def _expand(prompt: str) -> str:
        async with single_call(
            "query_expansion",
            model.model_name,
            model.system,
            {"prompt": prompt, "settings": recorded_settings(model_settings)},
        ) as call:
            try:
                result = await agent.run(
                    prompt, usage_limits=_EXPANSION_LIMITS, model_settings=model_settings
                )
            except _EXPECTED_EXPANSION_FAILURES as exc:
                raise QueryExpansionFailed(type(exc).__name__) from exc
            call.response = result.output
        return result.output

    return generate


PICTURES_PER_RUN = 8
"""Pictures one agent run may open with `view_picture`.

Each opened picture stays in the run's messages, and one model response can
ask for many at once, so the count is what bounds a run's memory.
"""

MAX_PICTURE_BYTES = 10 * 2**20
"""The largest stored picture `view_picture` reads; a model takes none larger."""


def _steer_failed_search(ctx: RunContext[AgentDeps], error: Exception) -> str:
    """Ask for another search, saying so when it was a rate limit rather than an outage."""
    if isinstance(error, AppException) and (error.details or {}).get("outcome") == "rate_limited":
        return steer(ctx, _BUSY)
    return steer(ctx, _UNAVAILABLE)


def _pictures_before(ctx: RunContext[AgentDeps]) -> int:
    """How many `view_picture` calls this run made before this one, in the model's order.

    Read from the run's own responses, so calls the model makes together in one
    response are counted in the order it made them, whichever runs first.
    """
    seen = 0
    for message in ctx.messages:
        if not isinstance(message, ModelResponse) or message.run_id != ctx.run_id:
            continue
        for part in message.parts:
            if isinstance(part, ToolCallPart) and part.tool_name == ctx.tool_name:
                if part.tool_call_id == ctx.tool_call_id:
                    return seen
                seen += 1
    return seen


def _normalize(value: list[str] | None) -> list[str] | None:
    """Map an empty list to None at the tool boundary (FA-039 §2.1).

    A model that emits `[]` for a list it means to leave unfiltered is expressing
    a correct not-filtering intent, so it becomes `None` rather than tripping the
    empty-list validation into a needless retry. (`extra="forbid"` is not the
    tool's guard - the typed signature is; the smuggled-key rejection lives on
    the API route.)
    """
    return value or None


def build_knowledge_toolset(
    *,
    default_top_k: int,
    self_query_enabled: bool = False,
    query_analysis_mode: QueryAnalysisMode = "off",
    query_analysis_max_variants: int = 3,
    parent_context: ParentContextMode = ParentContextMode.OFF,
    search_log: KnowledgeSearchLog | None = None,
    read_documents: bool = False,
) -> FunctionToolset[AgentDeps]:
    """A toolset with the search tool and the picture viewer, under the names they are declared with.

    The same search is "Search orders" for one agent and "Look up policies" for
    another - but that is said in the binding's `tool_overrides`, applied for
    every capability at once, not here. A rename this toolset performed itself
    would be invisible to the approval gate.

    With `self_query_enabled`, a search the model runs without naming any filter
    of its own first asks an LLM to derive the FA-039 business filters the query
    implies (`_self_query.infer_filters_from_query`). The model's explicit filters
    win when it supplies them, and `infer_filters=False` skips the inference. The
    result names what was inferred on its first line, so the model can see why a
    search came back narrow and repeat it without. An empty or failed inference
    falls back to an unfiltered - but still tenant/collection-scoped - search.

    `query_analysis_mode` optionally expands the query before retrieval (#1649):
    the expansion runs through the host run's model and every produced query is
    retrieved under the same scope and filters as the original.

    With a `search_log`, every search that succeeds is recorded in it with the
    best similarity it returned, which is what knowledge gaps are found from.

    `read_documents` adds `read_document`. Off unless the agent's author turned it
    on: a published agent may need approval to search, and a tool it gained without
    a new version would read the same documents without asking.
    """

    async def search_documents(
        ctx: RunContext[AgentDeps],
        query: str,
        top_k: int | None = None,
        source: list[Source] | None = None,
        document_type: list[DocumentType] | None = None,
        organizational_unit: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        infer_filters: bool = True,
        document: str | None = None,
        edition: str | None = None,
    ) -> str:
        """Search the organization's documents for passages relevant to a question.

        Use before answering anything that depends on internal knowledge, and
        cite the document names from the results rather than paraphrasing.

        When the question names a document, or an earlier result shows which one it
        is about, name it in `document`: only that document is searched, and pages
        that look alike in others take no places. A document kept in several
        editions is searched in its current one. Ask for an older `edition` only
        when the question is about it, such as an event booked under last year's
        rules; the result says which older editions there are.

        The optional filters narrow the search; they can only narrow it, never
        widen it, and none of them can reach another organization's documents.

        If this agent infers filters, a call that passes none of them may have
        filters inferred from the query ("pdfs from last month" becomes a
        document type and a date range). The result then starts with a line
        naming them. If they narrowed too far, search again with
        `infer_filters` false.

        Args:
            query: What to look for, phrased as the user would ask it.
            top_k: How many passages to return. Omit to use the agent's default.
            source: Restrict to these ingestion origins (upload, local, gdrive, s3).
            document_type: Restrict to these document types (file extensions, e.g.
                "pdf", "docx"). Choose from the closed set the schema lists.
            organizational_unit: Restrict to these organizational-unit tags.
            date_from: Only documents dated on or after this date (YYYY-MM-DD).
            date_to: Only documents dated on or before this date (YYYY-MM-DD).
            infer_filters: Whether filters may be inferred from the query when you
                pass none. Set false to search the query as written.
            document: The name of the one document to search, or part of it. If it
                fits several documents or none, nothing is searched and the names
                that fit are returned instead.
            edition: Which edition of `document` to search, by its label. Omit for
                the current one.

        Returns:
            Formatted passages with their source documents and relevance scores,
            preceded by a line naming any filters inferred from the query, and for
            each document with older editions one saying which file is the current
            edition and which were left out.
        """
        # A model leaves an argument out by sending it empty.
        document, edition = (document or "").strip() or None, (edition or "").strip() or None
        if edition is not None and document is None:
            return "Nothing was searched: name the `document` that this is an edition of."
        try:
            filters = RetrievalFilters(
                # A model's `[]` means "not filtering this"; normalize it away
                # before validation so it is not read as an empty allow-list.
                source=_normalize([str(s) for s in source] if source else None),
                document_type=_normalize(
                    [str(d) for d in document_type] if document_type else None
                ),
                organizational_unit=_normalize(organizational_unit),
                date_from=date_from,
                date_to=date_to,
            )
        except ValidationError as exc:
            # A corrected-call steer, not an outage: an unknown document_type or a
            # reversed date range is something the model can fix on the next
            # attempt, so it must not land in the broad "unavailable" handler
            # below (which reads as "the knowledge base is down", untrue and
            # unactionable). The field messages tell the model what to change.
            logger.info("knowledge_search_invalid_filter")
            problems = "; ".join(
                f"{'.'.join(str(p) for p in err['loc']) or 'filters'}: {err['msg']}"
                for err in exc.errors()
            )
            return steer(ctx, f"Those search filters are not valid: {problems}. Adjust and retry.")

        notice = ""
        if (
            self_query_enabled
            and infer_filters
            and document is None
            and not has_any_filter(filters)
        ):
            # Only when the model named no filter and no document itself - its
            # explicit intent wins. The inferred object is a `RetrievalFilters`, so it carries no
            # tenant or authorization field and runs through the same validation;
            # a `None` result leaves the search unfiltered within the still-enforced
            # scope, never widened.
            try:
                units = await organizational_units_in_scope(
                    ctx.deps.kb_collection_names,
                    ctx.deps.organization_id,
                    kb_vector_scopes=ctx.deps.kb_vector_scopes,
                )
            except Exception:
                logger.exception("knowledge_facet_lookup_failed")
                return steer(ctx, _UNAVAILABLE)
            # Outside any broad `except`: a defect in the inference must reach
            # the runner, not read as an unavailable search. At a budget cap the
            # inference returns None and the search runs unfiltered.
            inferred = await infer_filters_from_query(
                inherited_model(ctx),
                query,
                organizational_units=units,
                instrument=inherited_instrumentation(ctx.agent),
                model_settings=run_model_settings(ctx),
            )
            if inferred is not None:
                filters = inferred
                notice = (
                    f"Filters inferred from the question: {describe_filters(inferred)}. "
                    "To search without them, call again with infer_filters=false.\n\n"
                )

        # Built only when a mode will call the model, so `off` never constructs
        # one. `plan_queries` degrades to the plain query if this is None.
        generate = _model_generate(ctx) if query_analysis_mode != "off" else None
        try:
            return notice + await search_knowledge_base(
                query=query,
                # Resolved server-side from the agent's bound collections. The
                # model chooses *what* to search, never *where*.
                kb_collection_names=ctx.deps.kb_collection_names,
                # The bound base behind each name, so a same-named base of the
                # organization is never searched in its place (#2537).
                kb_vector_scopes=ctx.deps.kb_vector_scopes,
                top_k=top_k or default_top_k,
                # Builds the security-bearing tenant scope, so a shared collection
                # name returns and embeds only this organization's chunks (#913).
                organization_id=ctx.deps.organization_id,
                filters=filters,
                analysis_mode=query_analysis_mode,
                analysis_max_variants=query_analysis_max_variants,
                generate=generate,
                # The agent's configured small-to-big mode. Return-path only:
                # matching still runs on the small chunks (#1651).
                parent_context=parent_context,
                on_results=(
                    None
                    if search_log is None
                    else lambda names, results: search_log.record(
                        query, names, results, one_document=document is not None
                    )
                ),
                document=document,
                edition=edition,
            )
        except Exception as error:
            logger.exception("knowledge_search_failed")
            return _steer_failed_search(ctx, error)

    async def read_document(
        ctx: RunContext[AgentDeps],
        document: str,
        edition: str | None = None,
        page: int = 1,
        chunk: int = 0,
    ) -> str:
        """Read on in one document, from a place in it.

        Use when a passage from `search_documents` stops before the answer does:
        "follow these steps" with the steps on the next page, a table that goes on,
        a rule that names a later section. Search first to find the document and
        the page: this tool reads the text in order and does not search it.

        Args:
            document: The name of the document, as a search result gives it, or
                part of it.
            edition: Which edition to read, by its label. Omit for the current one.
            page: The page to start at, as a citation names it.
            chunk: The chunk on that page to start at. Omit it, or give what
                "Continues at" said.

        Returns:
            The text from there, one numbered block per page, followed by
            "Continues at ..." with the place to call again with, or "End of
            document.". If the name fits several documents or files, or none, the
            names to choose from.
        """
        names, organization_id = ctx.deps.kb_collection_names, ctx.deps.organization_id
        if not names or organization_id is None:
            return "No knowledge base is available to read from."
        try:
            return await read_knowledge_document(
                document=document,
                edition=(edition or "").strip() or None,
                page=page,
                chunk=chunk,
                kb_collection_names=names,
                kb_vector_scopes=ctx.deps.kb_vector_scopes,
                organization_id=organization_id,
            )
        except Exception as error:
            logger.exception("knowledge_read_failed")
            return _steer_failed_search(ctx, error)

    async def view_picture(ctx: RunContext[AgentDeps], picture_id: str) -> ToolReturn | str:
        """Open a picture from a document, to look at it and show it to the user.

        A passage from `search_documents` that describes a picture carries it as
        `<image_description id="...">...</image_description>`. Pass that id to see
        the picture itself, when its description does not answer the question or
        the user asks to see it. The picture is also shown in the chat.

        To put a picture into text you write - an answer, an email, a table cell -
        write `![caption](picture:<id>)` with the same id; it needs no call to this
        tool. Its reader sees the picture where they can read its document.

        Args:
            picture_id: The `id` of an `image_description` in a search result.

        Returns:
            Which document and page the picture is from, with the picture attached.
        """
        organization_id = ctx.deps.organization_id
        if organization_id is None or not ctx.deps.kb_collection_names:
            return "No organization context is available, so no picture can be opened."
        if _pictures_before(ctx) >= PICTURES_PER_RUN:
            return (
                f"Not shown: this answer has already opened {PICTURES_PER_RUN} pictures, the "
                "most one answer may. Use the pictures already opened, or their descriptions."
            )
        try:
            async with get_db_context() as db:
                picture = await RAGDocumentService(db).picture_for_agent(
                    picture_id.strip(),
                    organization_id=organization_id,
                    collection_names=ctx.deps.kb_collection_names,
                    vector_scopes=ctx.deps.kb_vector_scopes,
                )
        except NotFoundError:
            return steer(
                ctx,
                f"No picture {picture_id!r} is in the documents this agent can read. Use "
                "the id of an image_description from a search result, exactly as written.",
            )
        extension = _SHOWN_FORMATS.get(picture.mime_type)
        if extension is None:
            return f"The picture is stored as {picture.mime_type}, which cannot be shown."
        if picture.size > MAX_PICTURE_BYTES:
            return (
                f"Not shown: the picture is {picture.size // 2**20} MiB, larger than the "
                f"{MAX_PICTURE_BYTES // 2**20} MiB a picture may be to open. Use its description."
            )
        # Reserved before it is read, so a burst of calls is held to the quota
        # rather than to the memory of whichever process runs it.
        slot = await admit(ctx, estimate_bytes=picture.size, verdict="Not shown")
        if isinstance(slot, str):
            return slot
        async with slot:
            data = await get_file_storage().load(picture.storage_path)
            stored = await store_generated(ctx, data, filename=f"picture.{extension}", slot=slot)
        answer = DocumentPicture(
            picture_id=picture_id.strip(),
            document=picture.document.filename,
            page=picture.page,
            filename=stored.filename,
            url=stored.url,
        )
        return ToolReturn(
            return_value=answer.model_dump_json(),
            content=[BinaryContent(data=data, media_type=picture.mime_type)],
        )

    toolset: FunctionToolset[AgentDeps] = FunctionToolset()
    toolset.add_function(search_documents, takes_ctx=True)
    toolset.add_function(view_picture, takes_ctx=True)
    if read_documents:
        toolset.add_function(read_document, takes_ctx=True)
    return toolset
