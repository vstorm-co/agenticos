"""Run history, the approval queue and the cost dashboard.

Three views of the same fact - that an agent did something - from three angles:
what happened (runs), what needs a person (approvals), and what it cost (spend).
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import (
    AgentRunnerSvc,
    ApprovalSvc,
    Auth,
    ChatCostVisibilitySvc,
    ConversationSvc,
    EvalRunSvc,
    KnowledgeBaseSvc,
    ParkedRunSvc,
    RunExportSvc,
    RunOutcomeSvc,
    RunsOfGroup,
    SkillSvc,
    require,
)
from app.api.public_api import INTERNAL, PUBLIC
from app.api.responses import csv_response
from app.api.routes.v1._chat_file_bytes import chat_file_response
from app.api.routes.v1._run_results import run_result
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_run import (
    AgentRun,
    ApprovalStatus,
    PlatformWorkKind,
    ProactiveWork,
    RunOrder,
    RunRating,
    RunSource,
    RunStatus,
    RunSurface,
)
from app.db.models.rag_model_call import RagOperation
from app.repositories.agent_run import ApprovalFilters, RunFilters
from app.schemas.agent import AgentRunResult, ParkedCall, ParkedQuestion, QuestionAnswers
from app.schemas.agent_run import (
    AgentRunList,
    AgentRunRead,
    ApprovalDecision,
    ApprovalList,
    ApprovalRead,
    CacheByAgentModel,
    CostByAgent,
    CostByDay,
    CostByKey,
    CostByPlatformWork,
    CostByProvider,
    CostSummary,
    RunsLeftOutRead,
    RunTranscript,
    RunTranscriptMessage,
    ToolConsentRead,
)
from app.schemas.conversation import MessageList, MessageRead
from app.schemas.rag_activity import (
    ActivityCall,
    ActivityFeed,
    ActivityRun,
    RagCallDetail,
    RagCallRead,
)
from app.schemas.run_manifest import RunManifestRead
from app.schemas.run_outcome import RunOutcomeCreate, RunOutcomeList, RunOutcomeRead
from app.services.agent_runner import AgentRunnerService
from app.services.approvals import withhold
from app.services.channels.handback import continues_in_chat
from app.services.eval_run import EvalRunService

router = APIRouter(dependencies=[PUBLIC])


# routes-helper: Two listings answer the same row, joined from the runner and the eval service.
async def _run_rows(
    service: AgentRunnerService, evals: EvalRunService, ctx: AuthContext, items: list[AgentRun]
) -> list[AgentRunRead]:
    """A page of runs with what each row says beside its own columns."""
    down_rated = (
        await service.down_rated_run_ids(ctx, [run.id for run in items]) if items else set()
    )
    # An eval run's answer keeps no conversation to preview; its case's question is it.
    evaluated = [run.id for run in items if run.surface == RunSurface.EVAL.value]
    links = await evals.case_links(ctx, evaluated)
    origins = await service.origins(ctx, evaluated)
    previews = await service.previews(
        ctx,
        [run.id for run in items],
        questions={run_id: link.case_input for run_id, link in links.items()},
    )
    chains = await service.voice_chains(ctx, [run.id for run in items if run.modality == "voice"])
    channel_runs = [run.id for run in items if run.channel_identity_id is not None]
    askers = await service.run_chat_askers(ctx, channel_runs) if channel_runs else {}
    return [
        AgentRunRead.model_validate(run).model_copy(
            update={
                "asked_in_chat": askers.get(run.id),
                "down_rated": run.id in down_rated,
                "eval_case": links.get(run.id),
                "origin": origins.get(run.id),
                "preview": previews.get(run.id),
                "voice_chain": chains.get(run.id),
            }
        )
        for run in items
    ]


@router.get("/runs", response_model=AgentRunList, dependencies=[Depends(require(Perm.RUNS_VIEW))])
async def list_runs(
    service: AgentRunnerSvc,
    evals: EvalRunSvc,
    ctx: Auth,
    group_id: RunsOfGroup,
    agent_id: UUID | None = Query(None),
    status: str | None = Query(
        None, description="Comma-separated run statuses, e.g. failed,budget_exceeded"
    ),
    partial: bool | None = Query(
        None,
        description=(
            "`true` also matches completed runs whose answer is only partial: beside "
            "`status` they are added to it, alone they are the only runs listed. `false` "
            "leaves them out, so `status=completed&partial=false` is the clean completions"
        ),
    ),
    parent_run_id: UUID | None = Query(
        None, description="List one run's delegations instead of the top level"
    ),
    include_delegations: bool = Query(
        False, description="Include delegated runs - what one agent itself did"
    ),
    surface: RunSurface | ProactiveWork | None = Query(
        None,
        description=(
            "Where the run came from. `proactive` holds three kinds of work, and "
            "`watch_check`, `channel_reply` or `platform_work` asks for one of them, as a "
            "run's `surface_name` says it"
        ),
    ),
    exclude_surface: RunSurface | None = Query(
        None, description="Leave out runs from this surface - the eval traffic, say"
    ),
    include_background: bool = Query(
        True,
        description=(
            "`false` leaves out platform work: what the platform does on its own to look "
            "after people, which is preparing nightly suggestions, tidying their memory, "
            "proposing follow-up questions and deciding whether to answer in a watched "
            "channel, and a watch's checks that found nothing. `background_left_out` then "
            "says how many runs that was and what they cost. A run waiting for somebody's "
            "decision is listed either way"
        ),
    ),
    user_id: UUID | None = Query(None, description="Who the run ran as"),
    conversation_id: UUID | None = Query(None, description="Runs that ran inside this thread"),
    trigger_id: UUID | None = Query(
        None, description="Runs of one scheduled/event routine, across all execution chats"
    ),
    model_label: str | None = Query(
        None,
        max_length=255,
        description="The model as the run recorded it, matched exactly",
    ),
    started_from: datetime | None = Query(
        None, description="Runs started at or after this instant"
    ),
    started_to: datetime | None = Query(None, description="Runs started at or before this instant"),
    environment_id: UUID | None = Query(
        None, description="Runs on the version this environment pins. Never a delegated run"
    ),
    exposure_id: UUID | None = Query(None, description="Runs admitted through this binding"),
    agent_version_id: UUID | None = Query(None, description="Runs that executed this frozen spec"),
    rated: RunRating | None = Query(None, description="Only runs somebody rated this way"),
    modality: Literal["text", "voice"] | None = Query(None, description="Text runs or voice calls"),
    test: bool | None = Query(
        None,
        description=(
            "Only runs from the Builder's test panel or from trying a workflow step on its "
            "cases, or only the rest"
        ),
    ),
    source: RunSource | None = Query(
        None,
        description=(
            "`conversation` leaves out evals and platform work. `person` is the part of it "
            "that the person each run names started themselves: a chat, a channel message, an "
            "API call or a workflow, and never a routine, a watch, a delegated run or a "
            "widget visitor's, which names its publisher. `evaluation` is the "
            "organization's agents answering evals, `system` the platform's own agents at "
            "work - the judge, the assistant, the knowledge-gap and case helpers. "
            "`platform_work` is what `include_background=false` leaves out, with a run of it "
            "that waits for somebody's decision"
        ),
    ),
    platform_work_kind: PlatformWorkKind | None = Query(
        None,
        description=(
            "Only the platform work that was this job, as `by_platform_work` in `GET /spend` "
            "counts it. `watch_check` is a watch's checks that found nothing"
        ),
    ),
    order_by: RunOrder = Query(
        RunOrder.STARTED_AT, description="Sort by start time, duration, cost or tokens"
    ),
    descending: bool = Query(True, description="Newest, slowest, most expensive or heaviest first"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Runs for the organization, newest first, optionally for one agent.

    Top-level runs only by default - see the service for why a delegated row
    and a run somebody started are never summed down one column.

    `status` takes a set, comma-separated - `?status=failed,budget_exceeded` is
    the "show me the problems" query, and the two are separate statuses precisely
    so that asking for one does not mean asking for the other. An unknown value is
    refused by name rather than ignored, because a filter that silently matches
    nothing looks exactly like an organization with nothing wrong.

    `started_from` and `started_to` are what let the count beside this list be
    reconciled with a spend figure. Without a window the count reads all time
    while the money reads one calendar month, and the obvious comparison between
    the two is wrong by however old the organization is (#198).

    `order_by=duration` sorts on `ended_at - started_at`, computed in SQL over
    the whole narrowed set - which is what gets from "p95 is 14.8s" on the
    dashboard to *those runs*. Sorting a page of twenty-five would sort the wrong
    set. `order_by=cost` is the same arrangement for money - the most expensive
    runs of the whole narrowed set, not of one page - and `order_by=tokens` for
    context weight, on input and output together. Under all three, a run still
    going sorts last in both directions rather than as zero: it has no duration,
    and its cost and token figures are written only when it finishes.

    `rated=down` is the highest-signal queue here: the answers real people said
    were wrong. A run matches if *anybody* rated a message it produced that way,
    so a run one person liked and another disliked matches both - collapsing that
    into one verdict per run would invent a consensus the rows do not record.

    Every filter narrows both the page and `total`, so the number always
    describes the rows under it.

    A call is one row (#54): a reconnect's run continues the call and is left
    out, and the first run carries `voice_chain` - every connection summed.
    `modality=voice` lists calls alone.
    """
    filters = RunFilters(
        statuses=RunStatus.parse_csv(status),
        partial=partial,
        surface=None if surface is None else surface.value,
        exclude_surface=None if exclude_surface is None else exclude_surface.value,
        include_background=include_background,
        user_id=user_id,
        group_id=group_id,
        conversation_id=conversation_id,
        trigger_id=trigger_id,
        model_label=model_label,
        started_from=started_from,
        started_to=started_to,
        environment_id=environment_id,
        exposure_id=exposure_id,
        agent_version_id=agent_version_id,
        rated=rated,
        modality=modality,
        one_row_per_call=True,
        is_test=test,
        source=source,
        platform_work_kind=platform_work_kind,
    )
    items, total = await service.list_runs(
        ctx,
        agent_id=agent_id,
        parent_run_id=parent_run_id,
        include_delegations=include_delegations,
        filters=filters,
        order_by=order_by,
        descending=descending,
        skip=skip,
        limit=limit,
    )
    left_out = None
    if not include_background:
        left_out = RunsLeftOutRead.model_validate(
            await service.background_left_out(
                ctx,
                agent_id=agent_id,
                parent_run_id=parent_run_id,
                include_delegations=include_delegations,
                filters=filters,
            )
        )
    return AgentRunList(
        items=await _run_rows(service, evals, ctx, items),
        total=total,
        background_left_out=left_out,
    )


@router.get(
    "/runs/export",
    response_model=None,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def export_runs(
    service: RunExportSvc,
    ctx: Auth,
    group_id: RunsOfGroup,
    started_from: datetime | None = Query(None, description="Window start, inclusive. Required"),
    started_to: datetime | None = Query(None, description="Window end, inclusive. Required"),
    agent_id: UUID | None = Query(None),
    status: str | None = Query(None, description="Comma-separated run statuses"),
    partial: bool | None = Query(
        None,
        description="As on `GET /runs`: `true` adds the partial answers, `false` leaves them out",
    ),
    parent_run_id: UUID | None = Query(None),
    include_delegations: bool = Query(False),
    surface: RunSurface | ProactiveWork | None = Query(None),
    exclude_surface: RunSurface | None = Query(None),
    include_background: bool = Query(
        True,
        description=(
            "As on `GET /runs`: `false` leaves out platform work, a watch's checks that "
            "found nothing included, and the file's name says so"
        ),
    ),
    user_id: UUID | None = Query(None),
    model_label: str | None = Query(None, max_length=255),
    environment_id: UUID | None = Query(None),
    exposure_id: UUID | None = Query(None),
    agent_version_id: UUID | None = Query(None),
    rated: RunRating | None = Query(None),
    modality: Literal["text", "voice"] | None = Query(
        None, description="Text runs or voice calls. Every run of a call is exported"
    ),
    test: bool | None = Query(None),
    source: RunSource | None = Query(None),
    platform_work_kind: PlatformWorkKind | None = Query(None),
) -> Any:
    """Run history as CSV, over exactly the rows `GET /runs` would list.

    The same filters as the list route, so the file is what is on screen. Two
    differences the design demands: the date range is **mandatory** here, and a
    match over the row cap is **refused** rather than paged - both because an
    export has no ceiling by nature and so needs one by design. A caller whose
    `runs:view` reaches less than the whole organization exports only their own
    rows, enforced in the query.
    """
    result = await service.export_runs(
        ctx,
        agent_id=agent_id,
        parent_run_id=parent_run_id,
        include_delegations=include_delegations,
        filters=RunFilters(
            statuses=RunStatus.parse_csv(status),
            partial=partial,
            surface=None if surface is None else surface.value,
            exclude_surface=None if exclude_surface is None else exclude_surface.value,
            include_background=include_background,
            user_id=user_id,
            group_id=group_id,
            model_label=model_label,
            started_from=started_from,
            started_to=started_to,
            environment_id=environment_id,
            exposure_id=exposure_id,
            agent_version_id=agent_version_id,
            rated=rated,
            # Not `one_row_per_call`: a reconnect's run is money spent, and the
            # file has to add up to the bill (#54).
            modality=modality,
            is_test=test,
            source=source,
            platform_work_kind=platform_work_kind,
        ),
    )
    return csv_response(result)


@router.get(
    "/runs/feed",
    response_model=ActivityFeed,
    openapi_extra=INTERNAL,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def list_activity(
    knowledge: KnowledgeBaseSvc,
    service: AgentRunnerSvc,
    evals: EvalRunSvc,
    ctx: Auth,
    started_from: datetime | None = None,
    started_to: datetime | None = None,
    operation: RagOperation | None = None,
    include_background: bool = Query(
        True, description="`false` leaves platform work out and says how much that is"
    ),
    order_by: RunOrder = RunOrder.STARTED_AT,
    descending: bool = True,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Agent runs beside the model calls for retrieval and summaries, in one order.

    `operation` lists that kind of call alone. Prompts, pictures and vectors stay on
    the call's own read.
    """
    rows, total = await knowledge.activity_page(
        ctx,
        since=started_from,
        until=started_to,
        operation=operation,
        include_background=include_background,
        order_by=order_by,
        descending=descending,
        skip=skip,
        limit=limit,
    )
    left_out = None
    if operation is None and not include_background:
        left_out = RunsLeftOutRead.model_validate(
            await service.background_left_out(
                ctx,
                filters=RunFilters(
                    started_from=started_from, started_to=started_to, one_row_per_call=True
                ),
            )
        )
    runs = await _run_rows(service, evals, ctx, [row for row in rows if isinstance(row, AgentRun)])
    reads = {run.id: run for run in runs}
    return ActivityFeed(
        items=[
            ActivityRun(run=reads[row.id])
            if isinstance(row, AgentRun)
            else ActivityCall(call=RagCallRead.model_validate(row))
            for row in rows
        ],
        total=total,
        background_left_out=left_out,
    )


@router.get(
    "/runs/rag/export",
    response_model=None,
    openapi_extra=INTERNAL,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def export_model_calls(
    service: KnowledgeBaseSvc,
    ctx: Auth,
    started_from: datetime | None = None,
    started_to: datetime | None = None,
    operation: RagOperation | None = None,
) -> Any:
    """Download model call metadata as CSV within a required date range."""
    return csv_response(
        await service.export_model_calls(
            ctx, since=started_from, until=started_to, operation=operation
        )
    )


@router.get(
    "/runs/rag/{call_id}",
    response_model=RagCallDetail,
    openapi_extra=INTERNAL,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def get_rag_call(call_id: UUID, service: KnowledgeBaseSvc, ctx: Auth) -> Any:
    """Read the recorded exchange under current organization and collection access."""
    return await service.model_call(ctx, call_id)


@router.get(
    "/runs/{run_id}", response_model=AgentRunRead, dependencies=[Depends(require(Perm.RUNS_VIEW))]
)
async def get_run(
    run_id: UUID,
    service: AgentRunnerSvc,
    evals: EvalRunSvc,
    skills: SkillSvc,
    outcomes: RunOutcomeSvc,
    ctx: Auth,
) -> Any:
    """One run, its trace link, and its neighbours in its conversation.

    `logfire_url` is on this read and not on the list: resolving it needs the
    version's stored spec, because an agent may redirect its traces to a client's
    own Logfire project, and fifty rows have no use for fifty trace links.
    `prev_run_id`/`next_run_id` ride here for the same reason - a detail view
    walks to its neighbours, a list already is the neighbours. `eval_case` names
    the eval run and the case an eval run's answer belongs to, which is where its
    answer and grade are read - such a run keeps no conversation. `skills_used`
    names the skills it opened or read, at the version each was served, and
    `outcomes` what was reported of it after it ended.
    """
    run = await service.get_run(ctx, run_id)
    evaluated = run.surface == RunSurface.EVAL.value
    eval_case = await evals.case_link(ctx, run.id) if evaluated else None
    origin = (await service.origins(ctx, [run.id])).get(run.id) if evaluated else None
    down_rated = await service.down_rated_run_ids(ctx, [run.id])
    prev_run_id, next_run_id = await service.neighbor_run_ids(ctx, run)
    askers = (
        await service.run_chat_askers(ctx, [run.id]) if run.channel_identity_id is not None else {}
    )
    return AgentRunRead.model_validate(run).model_copy(
        update={
            "asked_in_chat": askers.get(run.id),
            "logfire_url": await service.trace_url(ctx, run),
            "down_rated": run.id in down_rated,
            "prev_run_id": prev_run_id,
            "next_run_id": next_run_id,
            "eval_case": eval_case,
            "origin": origin,
            "skills_used": await skills.used_in_run(ctx, run.id),
            "outcomes": [
                RunOutcomeRead.model_validate(outcome)
                for outcome in await outcomes.list_for_run(ctx, run.id)
            ],
            "continues_in_chat": continues_in_chat(run, ctx),
        }
    )


@router.post(
    "/runs/{run_id}/outcomes",
    response_model=RunOutcomeRead,
    dependencies=[Depends(require(Perm.RUNS_VIEW, Perm.AGENTS_RUN))],
)
async def report_run_outcome(
    run_id: UUID, data: RunOutcomeCreate, service: RunOutcomeSvc, ctx: Auth
) -> Any:
    """Report what came of a run after it ended: a reply, a sale, a complaint.

    One outcome per run and `label`: reporting the label again replaces it, so a
    system that retries does not count twice. `bad` counts against the run as a
    down-rating does - Improve reads it as evidence, with the label and the note
    as its comment, and a case kept from the answer takes that as its note -
    and `good` counts for it. Needs `agents:run` beside `runs:view`, so a
    read-only key cannot write evidence. 400 for a run that has not ended, or
    for a new label on a run that already holds `MAX_OUTCOMES_PER_RUN` (20).
    """
    return await service.report(ctx, run_id, data)


@router.get(
    "/runs/{run_id}/outcomes",
    response_model=RunOutcomeList,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def list_run_outcomes(run_id: UUID, service: RunOutcomeSvc, ctx: Auth) -> Any:
    """The outcomes reported for a run, the latest observed first."""
    items = await service.list_for_run(ctx, run_id)
    return RunOutcomeList(
        items=[RunOutcomeRead.model_validate(item) for item in items], total=len(items)
    )


@router.get("/runs/{run_id}/transcript", response_model=RunTranscript)
async def get_run_transcript(
    run_id: UUID,
    service: AgentRunnerSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    scope: Literal["run", "conversation"] = Query(
        "run",
        description=(
            "`run` answers the run's own turns; `conversation` answers the whole "
            "thread it sits in, each turn carrying its `run_id` so a client can "
            "still tell which ones are this run's"
        ),
    ),
    for_model: bool = Query(
        False,
        description="Omit guardrail-refused turns before pagination and quoted reply excerpts",
    ),
) -> Any:
    """The turns one run produced, for a run detail view to render as steps.

    `scope=conversation` is the detail view showing the run in context: the whole
    thread, scrolled to the run - including turns no run wrote, such as a message
    a member appended by hand through `POST /conversations/{id}/messages`, which
    carries `run_id: null`. That reach is deliberate: the run's model read those
    turns as its context, so a reviewer of the run must be able to read them too,
    and `runs:view` is the wider lens that authorizes it. In a room both
    scopes return an empty page to anyone outside its current membership.

    No `require(...)` gate, on purpose: reading a run is authorized rather than
    owned, so the decision belongs to the service, which resolves the run against
    the caller's organization and then checks `runs:view`. A run in another tenant
    reads as absent - the same 404 an id that never existed answers with - so the
    response cannot be used to discover that a run exists. The conversation
    endpoint one route over stays owner-scoped; this does not widen it.

    `conversation_id` is null when the run ran with no conversation, which is how
    the response says "there is no transcript" rather than answering an empty list
    that reads as "the run did nothing".
    """
    run, messages, total = await service.get_run_transcript(
        ctx,
        run_id,
        skip=skip,
        limit=limit,
        whole_conversation=scope == "conversation",
        for_model=for_model,
    )
    ratings = await service.transcript_ratings(ctx, [m.id for m in messages])
    # A chat account's name is what its owner typed, so a model is not handed one.
    askers = {} if for_model else await service.transcript_askers(ctx, run, messages)
    return RunTranscript(
        run_id=run.id,
        conversation_id=run.conversation_id,
        items=[
            RunTranscriptMessage.model_validate(m).model_copy(
                update={
                    **ratings[m.id],
                    **askers.get(m.id, {}),
                    **({"reply_to": None} if for_model else {}),
                }
            )
            for m in messages
        ],
        total=total,
    )


@router.get(
    "/conversations/{conversation_id}/transcript",
    response_model=MessageList,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def get_conversation_transcript(
    conversation_id: UUID,
    conversations: ConversationSvc,
    ctx: Auth,
    costs: ChatCostVisibilitySvc,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    for_model: bool = Query(
        False, description="Omit guardrail-refused turns and quoted reply excerpts"
    ),
) -> Any:
    """One of the caller's own conversations, turn by turn (#2122).

    For a script continuing a conversation it opened over the API: what was asked
    and answered, with the tools each turn called and what the thread has cost.
    The caller's own conversations only - a key reads as its issuer, and another
    member's thread answers `404` like one that does not exist. The console reads
    the same transcript through its own route.
    """
    items, total, cost, requires_rooms = await conversations.transcript(
        conversation_id,
        skip=skip,
        limit=limit,
        include_tool_calls=True,
        organization_id=ctx.organization_id,
        user_id=ctx.subject_id,
        ctx=ctx,
        for_model=for_model,
    )
    return await costs.transcript(
        ctx,
        MessageList(
            items=[MessageRead.model_validate(item) for item in items],
            total=total,
            cost=cost,
            requires_rooms=requires_rooms,
        ),
    )


@router.get("/runs/{run_id}/files/{file_id}", response_model=None)
async def get_run_attachment(
    run_id: UUID,
    file_id: UUID,
    service: AgentRunnerSvc,
    ctx: Auth,
    disposition: str = Query("inline", description="`attachment` forces a download dialog"),
) -> Any:
    """One file that arrived with a turn of this run.

    `GET /files/{id}` is scoped to whoever uploaded it, which is the wrong scope
    here: reading a run is the organization's right rather than its starter's, so
    the attachment cards on a colleague's transcript rendered and every preview
    answered 404 - on the surface whose whole job is to say what reached the
    model. "The agent answered badly" and "the agent was handed a scan with no
    text layer" are the same transcript until somebody can open the file.

    No `require(...)` gate, for the reason the transcript route has none: the
    decision belongs to the service, which resolves the run against the caller's
    organization, checks `runs:view`, and then admits the file only where it hangs
    on a turn of the run's own conversation. Room files, including those
    produced by the run, return 404 outside the room's current membership.
    """
    chat_file = await service.get_run_attachment(ctx, run_id, file_id)
    return await chat_file_response(chat_file, disposition=disposition)


@router.get("/runs/{run_id}/manifest", response_model=RunManifestRead)
async def get_run_manifest(run_id: UUID, service: AgentRunnerSvc, ctx: Auth) -> Any:
    """What this run actually handed its model.

    The instructions as composed and sent, every tool as the provider was told
    about it - name, description and argument schema - the settings, one entry
    per model request with what it cost in time and tokens, and the last
    request's messages. Recorded from the wire as the run happened, because none
    of it is derivable afterwards: the prompt is the spec's text plus the
    platform's plus a binding's plus the bound skills', and the tool list is the
    registry plus the organization's MCP servers minus whatever tool search
    hid.

    No `require(...)` gate, for the reason the transcript route has none:
    reading a run is authorized rather than owned, so the decision belongs to the
    service, which resolves the run against the caller's organization and then
    checks `runs:view`. A run in another tenant reads as absent.

    404 for a run that recorded nothing - one refused before it reached a model,
    or one that ran before this was recorded. An empty document would claim the
    agent was given no prompt and no tools.
    """
    manifest = await service.get_run_manifest(ctx, run_id)
    return RunManifestRead(
        run_id=manifest.run_id,
        recorded_at=manifest.created_at,
        truncated=manifest.truncated,
        **manifest.payload,
    )


@router.get(
    "/runs/{run_id}/parked",
    response_model=list[ParkedCall],
)
async def get_parked_calls(run_id: UUID, service: AgentRunnerSvc, ctx: Auth) -> Any:
    """What this run is waiting on a decision for, right now.

    The same rows `POST /runs/{run_id}/resume` returns in `parked`, readable
    without resuming anything. A live surface is handed them as a
    `tool_approval_required` frame the moment the run parks, but that frame
    exists only for whoever was watching: reloading the conversation lost the
    panel, and the only way to finish the run was the approvals queue on another
    page (#601). Empty for a run that is not parked - including one whose calls
    were all decided and which is now waiting to be resumed. A room run
    also returns an empty list to anyone outside that room, including approvers.

    Needs `approvals:decide`, like the resume and the queue, because the rows are
    offered here to be decided - or to be the run's own person, signed in as
    themselves, or a member of the room the run answers in, who reads what the
    agent waits on without deciding it. Each row says whether the caller may
    decide it (`may_decide`) and approve it (`may_approve`), and names the one
    person it waits for when only their answer will do (`waits_for`).
    """
    run = await service.get_run(ctx, run_id)
    return await service.parked_calls(ctx, run, for_decision=True)


@router.post(
    "/runs/{run_id}/resume",
    response_model=AgentRunResult,
)
async def resume_run(
    run_id: UUID,
    service: AgentRunnerSvc,
    parked: ParkedRunSvc,
    ctx: Auth,
    costs: ChatCostVisibilitySvc,
) -> Any:
    """Continue a run whose parked tool calls have all been decided.

    Separate from deciding on purpose: a decision is a click and should return
    at once, while continuing the run means executing an agent. Deciding the
    last outstanding call is what makes this call possible, not what performs
    it.

    A run asked in a chat is the exception. When a person decides its last
    pending call, the server continues it as them and posts the answer to the
    chat (`continues_in_chat` on the decision's response); do not call this
    route for it. A call that arrives after the server's continuation gets the
    400 "This run is not waiting for approval", with the run's `status`. A key's
    decision continues nothing, and a person-started run is still not resumed
    with a key.

    Needs `approvals:decide`, or to be the run's own person, signed in as
    themselves, continuing it past a call that was theirs to answer. Only that person may
    continue a run past an approved platform call that always asks.
    """
    continued = await parked.resume(ctx, run_id)
    result = await run_result(
        service, ctx, continued.segment, continues_in_chat=continued.continues_in_chat
    )
    return await costs.run_result(ctx, result)


@router.get("/runs/{run_id}/can-stop", response_model=bool, openapi_extra=INTERNAL)
async def can_stop_parked_run(run_id: UUID, service: AgentRunnerSvc, ctx: Auth) -> Any:
    """Whether the session can stop this parked run, even without approval permissions."""
    return await service.can_stop_parked(ctx, run_id)


@router.post("/runs/{run_id}/cancel", response_model=str | None, openapi_extra=INTERNAL)
async def cancel_parked_run(run_id: UUID, service: AgentRunnerSvc, ctx: Auth) -> Any:
    """Stop a run waiting for a question or approval, without resuming it.

    Console sessions only. The initiating person can stop their run. An approval
    decider can also stop a run awaiting approval. In a room, the decider must
    still be a member. Completed and running runs are refused. Spend is preserved,
    pending calls are closed and the stop is audited.
    Returns the persisted tool result, or null if the run was already cancelled.
    """
    return await service.cancel_parked(ctx, run_id)


@router.get("/runs/{run_id}/questions", response_model=list[ParkedQuestion])
async def get_parked_questions(
    run_id: UUID, service: AgentRunnerSvc, ctx: Auth, conversation_id: UUID | None = None
) -> Any:
    """The questions this run is waiting on you to answer (#2064).

    A run whose agent asked something you left unanswered parks, and reopening the
    conversation is where the card comes back - the frame that carried it live
    went with the page. Empty unless the run is waiting on *your* answer.
    A conversation deep link can require the run to belong to that conversation.
    """
    run = await service.get_run(ctx, run_id)
    if conversation_id is not None and run.conversation_id != conversation_id:
        return []
    return await service.parked_questions(ctx, run)


@router.post("/runs/{run_id}/answers", response_model=AgentRunResult)
async def answer_run(
    run_id: UUID,
    data: QuestionAnswers,
    service: AgentRunnerSvc,
    parked: ParkedRunSvc,
    ctx: Auth,
    costs: ChatCostVisibilitySvc,
) -> Any:
    """Answer the questions a run parked on, and continue it (#2064).

    Only the person the run asked may answer. The continuation runs here, like a
    resume, and its answer comes back in the response. On a run asked in a chat the
    answer is also posted to that chat (`continues_in_chat`), unless the room no
    longer admits the asker or the chat has started over.

    For a workflow agent step, answers are saved and its owning workflow step
    is queued instead. The workflow worker resumes the same agent conversation
    under its current budget; this request does not run the model.
    """
    continued = await parked.answer(ctx, run_id, data.responses)
    result = await run_result(
        service, ctx, continued.segment, continues_in_chat=continued.continues_in_chat
    )
    return await costs.run_result(ctx, result)


@router.get(
    "/approvals",
    response_model=ApprovalList,
)
async def list_approvals(
    service: ApprovalSvc,
    ctx: Auth,
    status: Annotated[list[ApprovalStatus] | None, Query()] = None,
    triggered_by_user_id: UUID | None = Query(
        None, description="Only calls parked by runs this person started"
    ),
    created_from: datetime | None = Query(None, description="Parked at or after this instant"),
    created_to: datetime | None = Query(None, description="Parked at or before this instant"),
    oldest_first: bool = Query(True, description="The queue drains from the top"),
    outside_live_calls: bool = Query(
        False, description="Leave out the calls a live voice call is deciding"
    ),
    run_id: Annotated[
        list[UUID] | None,
        Query(max_length=50, description="Only the calls these runs parked on"),
    ] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Tool calls waiting on a human, oldest first - or the record of decisions.

    `status` defaults to pending, which is the queue. Asking for `approved` and
    `rejected` gives the same rows read as an accountability trail: each carries
    the decider and the note, and there is deliberately no way to decide one
    again - a second decision on a decided approval is one of the things this
    platform refuses.

    Oldest first by default, and the default is load-bearing. Nothing expires a
    parked call, so the oldest row can be from months ago; a newest-first queue
    would bury exactly the row somebody needs to see.

    Needs `approvals:decide` for the organization's queue. Without it, the
    caller's own pending calls that are theirs to answer, signed in as themselves:
    platform calls that always ask, and calls through their own MCP account.
    `status` does not widen that.
    """
    items, total = await service.list_approvals(
        ctx,
        filters=ApprovalFilters(
            statuses=None if not status else [value.value for value in status],
            triggered_by_user_id=triggered_by_user_id,
            created_from=created_from,
            created_to=created_to,
            outside_live_calls=outside_live_calls,
            run_ids=run_id,
        ),
        oldest_first=oldest_first,
        skip=skip,
        limit=limit,
    )
    return ApprovalList(items=items, total=total)


@router.get(
    "/approvals/export",
    response_model=None,
    dependencies=[Depends(require(Perm.APPROVALS_DECIDE))],
)
async def export_approvals(
    service: RunExportSvc,
    ctx: Auth,
    created_from: datetime | None = Query(None, description="Parked at or after. Required"),
    created_to: datetime | None = Query(None, description="Parked at or before. Required"),
    status: Annotated[list[ApprovalStatus] | None, Query()] = None,
    triggered_by_user_id: UUID | None = Query(None),
    oldest_first: bool = Query(True),
) -> Any:
    """The approvals record as CSV, over exactly the rows `GET /approvals` lists.

    Gated on `approvals:decide` like the list route - organization-wide, so no
    `Scope.OWN` floor - with the same mandatory-range and row-cap rules the runs
    export has. Absent `status`, the pending queue; asking for `approved` and
    `rejected` is the decided record, decider and note included.
    """
    result = await service.export_approvals(
        ctx,
        filters=ApprovalFilters(
            statuses=None if not status else [value.value for value in status],
            triggered_by_user_id=triggered_by_user_id,
            created_from=created_from,
            created_to=created_to,
        ),
        oldest_first=oldest_first,
    )
    return csv_response(result)


@router.post(
    "/approvals/{approval_id}",
    response_model=ApprovalRead,
)
async def decide_approval(
    approval_id: UUID, data: ApprovalDecision, service: ParkedRunSvc, ctx: Auth
) -> Any:
    """Approve or reject a parked tool call. A decision cannot be revisited.

    On a run asked in a chat, a person's decision on its last pending call makes
    the server continue the run as them and post the answer to the chat. A decision
    on an earlier call leaves the run waiting. The response says `continues_in_chat`
    for every person's decision on such a run, and a client must not resume the
    run itself then. A key's decision continues nothing.

    Needs `approvals:decide`. A platform call that always asks - accepting an
    improvement, publishing an agent - runs with its run's person's authority, so
    only that person, signed in as themselves, may approve it, and they need no
    permission beyond being that person. Anybody else holding `approvals:decide`
    may reject it. A call through the run's person's own MCP account may be answered
    by that person without the permission too, unless the organization turned
    `members_approve_own_accounts` off.
    """
    decided = await service.decide(
        ctx,
        approval_id,
        approved=data.approved,
        note=data.note,
        **({"remember_scope": data.remember_scope} if data.remember_scope else {}),
    )
    read = ApprovalRead.model_validate(decided.approval)
    tool_args, context = withhold(
        decided.hidden,
        tool_args=read.tool_args,
        context=read.context if decided.described else None,
    )
    return read.model_copy(
        update={
            "continues_in_chat": decided.continues_in_chat,
            "tool_args": tool_args,
            "context": context,
            "content_hidden": bool(decided.hidden),
        }
    )


@router.get("/spend", response_model=CostSummary, dependencies=[Depends(require(Perm.RUNS_VIEW))])
async def get_spend(
    service: AgentRunnerSvc,
    ctx: Auth,
    group_id: RunsOfGroup,
    days: int = Query(30, ge=1, le=365, description="A rolling window. Ignored if `from` is given"),
    from_date: datetime | None = Query(
        None, alias="from", description="Start of an explicit window, instead of `days`"
    ),
    to_date: datetime | None = Query(None, alias="to", description="End of it. Defaults to now"),
) -> Any:
    """Month-to-date spend plus a per-agent breakdown over the chosen window.

    Two ways to say which window, because the page asks for both kinds: `days`
    for the "last N days" presets, `from`/`to` for "this month", "last month" and
    a calendar range. `from` wins when both arrive - an explicit range is a more
    specific request than a default nobody changed.

    **Month-to-date ignores the window entirely**, and every per-agent cap is
    measured against it rather than against the range on screen. A monthly
    ceiling compared with a rolling seven days reads as 20% used on the day the
    cap was actually reached.

    Month-to-date is also calendar-aligned rather than rolling, so the number can
    be reconciled against an invoice.

    `group_id` narrows the window's total and every breakdown to one group's people.
    Month-to-date and the caps are then null: they measure the whole organization's
    runs, or an agent's.
    """
    since = from_date if from_date is not None else datetime.now(UTC) - timedelta(days=days)
    agents = await service.spend_by_agent(ctx, since=since, until=to_date, group_id=group_id)
    window = await service.window_spend(ctx, since=since, until=to_date, group_id=group_id)
    return CostSummary(
        # Null once a range is explicit: "30 days" beside a `from`/`to` that says
        # otherwise is a second answer to a question already answered.
        period_days=None if from_date is not None else days,
        from_date=since,
        to_date=to_date,
        window_cost_usd=window.total,
        window_retained_usd=window.retained,
        month_to_date_usd=None if group_id is not None else await service.monthly_spend(ctx),
        # How much of everything below is a fact. Summed from the per-agent rows
        # rather than queried again, so this figure and `by_agent` cannot
        # disagree about which runs could not be priced - they count the same
        # rows. It marks the two breakdowns below without measuring them; see
        # `CostSummary.partial_run_count`.
        partial_run_count=sum(row.partial_run_count for row in agents),
        by_agent=[
            CostByAgent(
                agent_id=row.agent_id,
                agent_slug=row.agent_slug,
                agent_name=row.agent_name,
                agent_has_avatar=row.agent_has_avatar,
                agent_avatar_color=row.agent_avatar_color,
                cost_usd=row.cost_usd,
                run_count=row.run_count,
                partial_run_count=row.partial_run_count,
                background_usd=row.background_usd,
                background_run_count=row.background_run_count,
                background_partial_run_count=row.background_partial_run_count,
                month_to_date_usd=row.month_to_date_usd,
                monthly_cap_usd=row.monthly_cap_usd,
            )
            for row in agents
        ],
        # The two questions an invoice raises, which a per-agent breakdown
        # cannot answer: which vendor was paid, and through which key.
        by_provider=[
            CostByProvider(provider=provider, cost_usd=cost, run_count=runs)
            for provider, cost, runs in await service.spend_by_provider(
                ctx, since=since, until=to_date, group_id=group_id
            )
        ],
        by_key=[
            CostByKey(secret_id=secret_id, label=label, cost_usd=cost, run_count=runs)
            for secret_id, label, cost, runs in await service.spend_by_key(
                ctx, since=since, until=to_date, group_id=group_id
            )
        ],
        by_platform_work=[
            CostByPlatformWork(kind=kind, cost_usd=cost, run_count=runs, partial_run_count=unpriced)
            for kind, cost, runs, unpriced in await service.spend_by_platform_work(
                ctx, since=since, until=to_date, group_id=group_id
            )
        ],
        by_day=[
            CostByDay(day=day, cost_usd=cost, run_count=runs)
            for day, cost, runs in await service.spend_by_day(
                ctx, since=since, until=to_date, group_id=group_id
            )
        ],
        # Where a cost investigation looks for full-price tokens the provider
        # could have served from cache (#2109).
        cache_by_agent_model=[
            CacheByAgentModel(
                agent_id=agent_id,
                agent_name=name,
                agent_slug=slug,
                model_label=model,
                busts=busts,
                expiries=expiries,
                missed_tokens=missed,
                run_count=runs,
                agent_has_avatar=has_avatar,
                agent_avatar_color=color,
            )
            for agent_id, name, slug, model, busts, expiries, missed, runs, has_avatar, color in (
                await service.cache_collapses(ctx, since=since, until=to_date, group_id=group_id)
            )
        ],
    )


@router.get(
    "/spend/export",
    response_model=None,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def export_spend(
    service: RunExportSvc,
    ctx: Auth,
    group_id: RunsOfGroup,
    from_date: datetime | None = Query(None, alias="from", description="Window start. Required"),
    to_date: datetime | None = Query(None, alias="to", description="Window end. Required"),
) -> Any:
    """The per-agent spend breakdown as CSV, over the window on the Spend tab.

    One row per agent - its window share (top-level runs only, so the column sums
    to the bill), the runs behind it, how many could not be priced, and how much of
    each was platform work - which is inside them, not beside them. The tab's
    month-to-date and cap columns are left off, so every dollar column in the file
    shares one time base, and an agent that did nothing in the window has no row.
    The date range is **mandatory**, unlike `GET /spend` where `days` stands in for
    it, because an export has no default window to fall back to. `group_id` narrows
    it as it does `GET /spend`. The `Scope.OWN` floor pins the sums to the caller's
    own runs when it binds.
    """
    result = await service.export_spend(ctx, since=from_date, until=to_date, group_id=group_id)
    return csv_response(result)


@router.get(
    "/approvals/consents",
    response_model=list[ToolConsentRead],
    dependencies=[Depends(require(Perm.APPROVALS_DECIDE))],
)
async def tool_consents(service: ApprovalSvc, ctx: Auth) -> Any:
    """The initiating person's remembered tool choices in this organization."""
    return await service.list_consents(ctx)


@router.delete(
    "/approvals/{approval_id}/consent",
    status_code=204,
    response_model=None,
    dependencies=[Depends(require(Perm.APPROVALS_DECIDE))],
)
async def revoke_tool_consent(approval_id: UUID, service: ApprovalSvc, ctx: Auth) -> Any:
    """Forget a remembered choice; the original approval and audit history remain."""
    await service.revoke_consent(ctx, approval_id)
