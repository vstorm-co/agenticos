"""Deciding, resuming and answering a parked run, as the routes do it (#2656).

A run asked in a chat is the chat's. When a person settles its last pending call
somewhere else, this service queues the continuation for after the decision
commits, as them, and the answer is posted to the chat. A run asked in the web
chat is continued by a queued job (`app.services.web_chat_continuation`), so the
browser never waits inside one request for the rest of a run. HTTP resume and
answer requests run inline and post to the chat once they commit. The socket uses the
same result builder while retaining its live question channels.
Workflow answers are saved before their owning dispatcher continues the agent,
so resuming through this surface cannot bypass workflow budgets or cancellation.

Lock order, on every decision for a channel-surface or web chat run (a key's
included): the run row, then the approval row. The chat's press takes them in that order too.
Settling the chat's buttons comes before `ApprovalService.decide`, which audits,
because the audit lock is the last one a transaction takes.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator
from app.core.background import spawn_after_commit
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.db.models.agent_run import (
    CHANNEL_SURFACES,
    AgentRun,
    ApprovalStatus,
    RunSurface,
    ToolApproval,
)
from app.repositories import agent_run_repo, channel_prompt_repo
from app.repositories.channel_prompt import SettledBy
from app.schemas.agent import AgentRunResult, RunStep, SettledCall, SettledDelegation
from app.services.agent_runner import AgentRunnerService, RunSegment, started_by_a_person
from app.services.approvals import ApprovalService, past_own_platform_call
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.background_jobs import enqueue
from app.services.channels.continuation import continue_in_chat
from app.services.channels.handback import chat_destination, continues_in_chat, decided_by_a_person
from app.services.channels.handback_jobs import queue_segment
from app.services.channels.prompts import ChannelPrompts
from app.services.room import room_input_hidden
from app.services.tool_visibility import hides_calls, shown_as, view_run_result
from app.worker.jobs import CONTINUE_WEB_CHAT, ContinueWebChat


@dataclass(frozen=True)
class DecidedApproval:
    """A decision, and whether the chat it was asked in continues the run."""

    approval: ToolApproval
    continues_in_chat: bool
    hidden: frozenset[str] = frozenset()
    """The keys of the call the decider may not read, from `ApprovalService.hidden_fields`."""
    described: bool = True
    """Whether the decider may read the call's description, from `ApprovalService.described_to`."""


@dataclass(frozen=True)
class Continued:
    """A continuation run inline, and whether its answer also went to a chat."""

    segment: RunSegment
    continues_in_chat: bool


class ParkedRunService:
    """The route-facing orchestration around a parked run's decision and continuation."""

    def __init__(
        self, db: AsyncSession, *, runner: AgentRunnerService, approvals: ApprovalService
    ) -> None:
        self.db = db
        self.runner = runner
        self.approvals = approvals

    async def decide(
        self,
        ctx: Principal,
        approval_id: UUID,
        *,
        approved: bool,
        note: str | None,
        remember_scope: Literal["conversation", "agent"] | None = None,
    ) -> DecidedApproval:
        """Approve or reject a parked call; on a chat run, continue it there when it was the last.

        Decision conflicts also identify a server-owned chat continuation. A web chat
        run is continued on the server too (`_decide_in_web_chat`). A decision on any
        other run is exactly that call, with the flag false.
        """
        web = await self._claimed_web_chat_run(ctx, approval_id)
        if web is not None:
            return await self._decide_in_web_chat(
                ctx, web, approval_id, approved=approved, note=note, remember_scope=remember_scope
            )
        run = await self._claimed_chat_run(ctx, approval_id)
        if run is None:
            decided = await self.approvals.decide(
                ctx,
                approval_id,
                approved=approved,
                note=note,
                remember_scope=remember_scope,
            )
            return await self._decided(ctx, decided, continues=False)
        # Computed on the row held now, not on one read before the claim.
        flag = continues_in_chat(run, ctx)
        await channel_prompt_repo.settle_open(
            self.db, run_id=run.id, approval_id=approval_id, by="decided"
        )
        try:
            decided = await self.approvals.decide(
                ctx,
                approval_id,
                approved=approved,
                note=note,
                remember_scope=remember_scope,
            )
        except BadRequestError as error:
            if error.details and "status" in error.details:
                error.details["continues_in_chat"] = (
                    self._continuation_queued(run) and chat_destination(run) is not None
                )
            raise
        destination = chat_destination(run)
        if flag and destination is not None and not await self._anything_pending(run):
            # Ownership belongs to the queued continuation, not a later caller's identity.
            assert run.paused_state is not None
            await agent_run_repo.keep_paused_state(
                self.db,
                run=run,
                paused_state={
                    **run.paused_state,
                    "chat_continuation_approval_id": str(approval_id),
                },
            )
            spawn_after_commit(
                self.db,
                continue_in_chat(
                    organization_id=run.organization_id,
                    run_id=run.id,
                    decider_user_id=ctx.subject_id,
                    impersonator_id=current_impersonator(),
                    destination=destination,
                    approval_id=approval_id,
                ),
                name=f"channel-continuation:{run.id}",
            )
        # True while other calls are pending too: the browser must not resume either way.
        return await self._decided(ctx, decided, continues=flag)

    async def _decided(
        self, ctx: Principal, approval: ToolApproval, *, continues: bool
    ) -> DecidedApproval:
        return DecidedApproval(
            approval,
            continues,
            await self.approvals.hidden_fields(ctx, approval),
            await self.approvals.described_to(ctx, approval),
        )

    async def _decide_in_web_chat(
        self,
        ctx: Principal,
        run: AgentRun,
        approval_id: UUID,
        *,
        approved: bool,
        note: str | None,
        remember_scope: Literal["conversation", "agent"] | None,
    ) -> DecidedApproval:
        """Decide a web chat run's call, and continue the run on the server after the last.

        Continued here rather than by the browser's `/resume`, which ran the rest of
        the run inside one request: a proxy that ends slow requests cut the browser
        off from a run nothing could stop any more. The flag is true for a person's
        decision even while other calls wait, so no browser resumes the run as well.
        A key's decision continues nothing, as on a channel run. When it decides the
        last call of a run a person started, which the key cannot resume, the park is
        marked so the stranded sweep ends the run rather than leaving it parked.
        """
        try:
            decided = await self.approvals.decide(
                ctx,
                approval_id,
                approved=approved,
                note=note,
                remember_scope=remember_scope,
            )
        except BadRequestError as error:
            if error.details and "status" in error.details:
                error.details["continues_in_chat"] = self._continuation_queued(run)
            raise
        person = decided_by_a_person(ctx)
        if person and not await self._anything_pending(run):
            assert run.paused_state is not None
            await agent_run_repo.keep_paused_state(
                self.db,
                run=run,
                paused_state={
                    **run.paused_state,
                    "chat_continuation_approval_id": str(approval_id),
                },
            )
            # A job rather than a task spawned after the commit: a spawned task died
            # with its process - a deploy, or the watchdog ending a worker whose loop
            # stalled - and left the run waiting on a decision already made, with
            # nothing to continue it and nothing telling the chat.
            await enqueue(
                self.db,
                CONTINUE_WEB_CHAT,
                ContinueWebChat(
                    organization_id=run.organization_id,
                    run_id=run.id,
                    decider_user_id=ctx.subject_id,
                    impersonator_id=current_impersonator(),
                    approval_id=approval_id,
                ),
                organization_id=run.organization_id,
            )
        elif started_by_a_person(run) and not await self._anything_pending(run):
            assert run.paused_state is not None
            await agent_run_repo.keep_paused_state(
                self.db,
                run=run,
                paused_state={**run.paused_state, "key_decided_approval_id": str(approval_id)},
            )
        return await self._decided(ctx, decided, continues=person)

    @staticmethod
    def _continuation_queued(run: AgentRun) -> bool:
        """Whether a decision on the run's current park already queued its continuation."""
        state = run.paused_state
        queued = state.get("chat_continuation_approval_id") if state else None
        calls = state.get("tool_call_ids", {}) if state else {}
        return isinstance(queued, str) and isinstance(calls, dict) and queued in calls

    async def _claimed_web_chat_run(self, ctx: Principal, approval_id: UUID) -> AgentRun | None:
        """The approval's run, held, when it is a web chat's and the server continues it.

        A call an MCP app asked for is left to the app, which resumes the run itself.
        """
        approval = await agent_run_repo.get_approval(
            self.db, approval_id, organization_id=ctx.organization_id
        )
        if approval is None or approval.mcp_app_tool_call_id is not None:
            return None
        run = await agent_run_repo.get_run(
            self.db, approval.run_id, organization_id=ctx.organization_id
        )
        if run is None or run.surface != RunSurface.WEB.value or run.conversation_id is None:
            return None
        claimed = await agent_run_repo.claim_parked_run(
            self.db, run.id, organization_id=ctx.organization_id
        )
        # A live native approval is decided while its run is still `running`, with no
        # parked state: nothing here may continue that run, which goes on by itself.
        if claimed is None or claimed.paused_state is None:
            return None
        return claimed

    async def _claimed_chat_run(self, ctx: Principal, approval_id: UUID) -> AgentRun | None:
        """The approval's run, held, when it is a channel run; None for any other."""
        approval = await agent_run_repo.get_approval(
            self.db, approval_id, organization_id=ctx.organization_id
        )
        if approval is None:
            return None
        run = await agent_run_repo.get_run(
            self.db, approval.run_id, organization_id=ctx.organization_id
        )
        if run is None or run.surface not in CHANNEL_SURFACES:
            return None
        return await agent_run_repo.claim_parked_run(
            self.db, run.id, organization_id=ctx.organization_id
        )

    async def _anything_pending(self, run: AgentRun) -> bool:
        approvals = await agent_run_repo.list_approvals_for_run(
            self.db, run_id=run.id, organization_id=run.organization_id
        )
        return any(a.status == ApprovalStatus.PENDING.value for a in approvals)

    async def resume(self, ctx: Principal, run_id: UUID) -> Continued:
        """Continue a run whose calls were decided, inline; post to its chat when it has one.

        Needs `approvals:decide`, or to be the run's own person continuing it past
        their own platform call - which nobody else may continue it past.

        Raises:
            AuthorizationError: The caller is neither.
        """
        from app.services.authz.approval_policy import may_resume_parked

        run = await self.runner.get_run(ctx, run_id)
        if (run.was_in_room is True or run.source_room_ids) and await room_input_hidden(
            self.db, ctx, run
        ):
            # What it answers and what its calls returned are the room's to read.
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        if not may_resume_parked(
            holds_approvals_decide=PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE),
            past_own_platform_call=await past_own_platform_call(self.db, ctx, run),
        ):
            raise AuthorizationError(
                message="Continuing a parked run needs approvals:decide",
                details={"permission": Perm.APPROVALS_DECIDE.value},
            )
        if run.surface == RunSurface.WORKFLOW.value:
            raise BadRequestError(
                message="This run is continued by its workflow",
                details={"run_id": run_id},
            )
        return await self._continue(
            ctx,
            run_id,
            by="continued",
            step=lambda callback: self.runner.resume(ctx, run_id, on_segment=callback),
        )

    async def answer(
        self, ctx: Principal, run_id: UUID, responses: Mapping[str, list[dict[str, JsonValue]]]
    ) -> Continued:
        """Answer questions inline, or queue the owning workflow's continuation."""
        run = await self.runner.get_run(ctx, run_id)
        if run.surface == RunSurface.WORKFLOW.value:
            from app.services.workflow_execution import WorkflowExecutionService

            workflow = await WorkflowExecutionService(self.db).answer_agent_questions(
                ctx, run_id, responses
            )
            if workflow is None:
                raise BadRequestError(
                    message="This run is no longer waiting in its workflow",
                    details={"run_id": run_id},
                )
            run = await self.runner.get_run(ctx, run_id)
            return Continued(RunSegment(output="", run=run, tool_calls=[], settled={}), False)
        return await self._continue(
            ctx,
            run_id,
            by="answered",
            step=lambda callback: self.runner.answer(ctx, run_id, responses, on_segment=callback),
        )

    async def _continue(
        self,
        ctx: Principal,
        run_id: UUID,
        *,
        by: SettledBy,
        step: Callable[[Callable[[RunSegment], Awaitable[None]] | None], Awaitable[RunSegment]],
    ) -> Continued:
        run = await self.runner.get_run(ctx, run_id)
        destination = chat_destination(run) if continues_in_chat(run, ctx) else None
        if destination is None:
            return Continued(await step(None), False)
        inherited = ChannelPrompts.inherited_calls(run)
        await channel_prompt_repo.settle_open(self.db, run_id=run_id, by=by)
        segment = await step(queue_segment(self.db, destination, inherited))
        return Continued(segment, True)


async def run_result(
    service: AgentRunnerService,
    ctx: Principal,
    segment: RunSegment,
    *,
    continues_in_chat: bool = False,
    for_caller: bool = True,
) -> AgentRunResult:
    """The continuation, with what it did and what it is waiting on now.

    `for_caller` shows the steps as the caller may see them
    (:mod:`app.services.tool_visibility`). A socket passes `False`: it sends the
    result to every reader of the chat and filters it for each.
    """
    run = segment.run
    result = AgentRunResult(
        run_id=run.id,
        # The conversation the continuation wrote to, so an API caller resuming
        # a run it did not start in a conversation can continue the thread.
        conversation_id=run.conversation_id,
        output=segment.output,
        structured=segment.structured,
        status=run.status,
        cost_usd=run.cost_usd,
        cost_is_partial=run.cost_is_partial,
        partial_reason=run.partial_reason,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cache_read_tokens=run.cache_read_tokens,
        cache_write_tokens=run.cache_write_tokens,
        # The continuation's own steps let HTTP callers draw its progress and
        # socket callers reconcile streamed calls with their persisted results.
        steps=[
            RunStep(
                tool_call_id=call.tool_call_id,
                tool_name=call.tool_name,
                tool_id=call.tool_id,
                presentation_kind=call.presentation_kind,
                ui_visibility=shown_as(call.ui_visibility),
                args=call.args,
                result=call.result,
            )
            for call in segment.tool_calls
        ],
        # And what the approved call - or the answered question - returned. It
        # belongs to a step the caller drew before the run parked, so it updates
        # that step rather than adding one.
        settled=[
            SettledCall(
                tool_call_id=tool_call_id,
                result=result,
                ui_visibility=shown_as(segment.settled_visibility.get(tool_call_id)),
            )
            for tool_call_id, result in segment.settled.items()
        ],
        delegations=[
            SettledDelegation(task_id=delegation.task_id, status=delegation.status)
            for delegation in segment.delegations
        ],
        # Empty unless the continuation stopped again, which it does whenever the
        # agent reaches a second gated call or asks a second question. Without
        # them a caller was told the run is still waiting and given nothing to do.
        parked=await service.parked_calls(ctx, run),
        questions=await service.parked_questions(ctx, run),
        continues_in_chat=continues_in_chat,
    )
    if not for_caller or not hides_calls(result):
        return result
    return view_run_result(
        result, may_see_hidden=await service.registry.may_see_hidden_calls(ctx, run.agent_id)
    )
