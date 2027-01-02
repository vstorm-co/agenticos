"""A person's agents, and what each is doing for them now (the chat sidebar's Agents).

Presence answers one person's question - "who is working for me, who is waiting
on me, who stopped" - so it reads only that person's own runs: the chats they
started, the routines they created, the work an agent delegated on their behalf.
Somebody else's run of a shared agent does not light it up here; the agent's own
page is where everybody's runs are.

An ended run stays in the list while its conversation holds an answer this person
has not opened, by the same rule the chat list marks a conversation unread
(`conversation_repo.unread_ids`), so opening the result settles both at once. A
stopped run may have written no answer at all - a provider that failed before
its first token - so it stays until the person opens the chat or the agent
takes another turn there.

Each shown run carries what it asks of the person or what came of it, so the
sidebar can say it in the row and settle it from there: the calls a waiting run
parked and the questions it asked, read by the runner's own rules for deciding
and answering; the browser or screen it has open, to watch or take over; and one
line of a finished run's answer or a stopped run's reason.
"""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent, AgentStatus
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.repositories import agent_presence_repo, agent_repo, conversation_repo
from app.repositories.agent_presence import PresenceRunRow
from app.schemas.agent_presence import (
    PRESENCE_ORDER,
    AgentPresence,
    AgentPresenceList,
    PresencePlace,
    PresenceRun,
    PresenceState,
)
from app.services import live_browse
from app.services.access import AGENT, resolve_access, visible_resource_ids
from app.services.agent_runner import AgentRunnerService
from app.services.approval_policy import may_decide
from app.services.authz import PrincipalService

ACTIVE = (
    RunStatus.RUNNING.value,
    RunStatus.AWAITING_APPROVAL.value,
    RunStatus.AWAITING_ANSWER.value,
)
STOPPED = (
    RunStatus.FAILED.value,
    RunStatus.BUDGET_EXCEEDED.value,
    RunStatus.GUARDRAIL_BLOCKED.value,
    RunStatus.LOOP_STOPPED.value,
)
"""Ended by something the person may need to look at. A cancelled run is not
here: the person who cancelled it already knows."""

ENDED_WINDOW = timedelta(days=7)
"""How far back an unopened result still asks for attention."""
RECENT_WINDOW = timedelta(days=14)
RECENT_LIMIT = 5
RUNS_SCANNED = 200
RUNS_PER_AGENT = 5
HEADLINE_LENGTH = 160
"""The longest headline shown; a longer first line is cut with an ellipsis."""
_HEAD_READ = 400
"""How much of an answer is read to find its first line."""

_CHANNELS = frozenset(
    {
        RunSurface.SLACK,
        RunSurface.TELEGRAM,
        RunSurface.MATTERMOST,
        RunSurface.TEAMS,
        RunSurface.SMS,
        RunSurface.EMAIL,
        RunSurface.IMESSAGE,
        RunSurface.ZALO,
        RunSurface.DISCORD,
        RunSurface.MATRIX,
        RunSurface.GOOGLE_CHAT,
    }
)
_API = frozenset({RunSurface.API, RunSurface.A2A, RunSurface.WORKFLOW})
_ROUTINE = frozenset({RunSurface.SCHEDULE, RunSurface.PROACTIVE})


def _rank(state: PresenceState) -> int:
    return PRESENCE_ORDER.index(state)


def _run_state(status: str, step: str | None) -> PresenceState:
    if status == RunStatus.RUNNING.value:
        return "working" if step else "thinking"
    if status in (RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value):
        return "waiting"
    if status in STOPPED:
        return "stopped"
    return "done"


def _waiting_for(status: str) -> Literal["approval", "answer"] | None:
    if status == RunStatus.AWAITING_APPROVAL.value:
        return "approval"
    if status == RunStatus.AWAITING_ANSWER.value:
        return "answer"
    return None


def _place(row: PresenceRunRow) -> PresencePlace:
    run = row.run
    if run.parent_run_id is not None:
        return "delegation"
    surface = RunSurface(run.surface)
    if run.trigger_id is not None or surface in _ROUTINE:
        return "routine"
    if surface in _CHANNELS:
        return "channel"
    if surface in _API:
        return "api"
    return "chat"


def _presence_run(row: PresenceRunRow) -> PresenceRun:
    run = row.run
    running = run.status == RunStatus.RUNNING.value
    step = run.current_step if running else None
    return PresenceRun(
        run_id=run.id,
        state=_run_state(run.status, step),
        waiting_for=_waiting_for(run.status),
        step=step,
        step_started_at=run.current_step_at if step else None,
        started_at=run.started_at or run.created_at,
        ended_at=run.ended_at,
        place=_place(row),
        place_label=row.trigger_name or row.conversation_title,
        conversation_id=run.conversation_id,
        project_id=row.project_id,
        project_name=row.project_name,
        trigger_id=run.trigger_id,
        for_agent_id=row.parent_agent_id if run.parent_run_id is not None else None,
    )


def _one_per_chat(runs: list[PresenceRun]) -> list[PresenceRun]:
    """The most demanding run of each conversation, in the order given.

    Three turns of one chat are one place to go, not three: the row would count them
    and its popover list the same chat three times. A run with no conversation (a
    routine's own run log, a delegation) stands for itself.
    """
    seen: set[UUID] = set()
    kept: list[PresenceRun] = []
    for run in runs:
        if run.conversation_id is not None:
            if run.conversation_id in seen:
                continue
            seen.add(run.conversation_id)
        kept.append(run)
    return kept


def _headline(text: str | None) -> str | None:
    """The first line of `text` that has words in it, without Markdown's marks.

    A table's rows are passed over: cut to one line they are bars and headers.
    """
    for line in (text or "").splitlines():
        if line.lstrip().startswith("|"):
            continue
        words = line.strip().lstrip("#>*-+ ").replace("**", "").replace("`", "").strip()
        if words:
            if len(words) <= HEADLINE_LENGTH:
                return words
            return words[: HEADLINE_LENGTH - 1].rstrip() + "\u2026"
    return None


def _unsettled(run: AgentRun, unread: set[UUID], read_at: dict[UUID, datetime]) -> bool:
    """Whether a run still asks for the person's eye: under way, unread, or stopped unseen."""
    if run.status in ACTIVE:
        return True
    if run.conversation_id is None:
        return False
    if run.conversation_id in unread:
        return True
    if run.status not in STOPPED:
        return False
    seen = read_at.get(run.conversation_id)
    return seen is None or (run.ended_at is not None and seen < run.ended_at)


class AgentPresenceService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _visible(self, ctx: AuthContext, agent_ids: list[UUID]) -> dict[UUID, Agent]:
        """Those of `agent_ids` this person may see now, by the agent listing's own rule."""
        if not agent_ids:
            return {}
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=AGENT, perm=Perm.AGENTS_VIEW
        )
        agents, _total = await agent_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW),
            shared_ids=shared or [],
            only_ids=agent_ids,
            limit=len(agent_ids),
        )
        return {agent.id: agent for agent in agents}

    async def for_person(self, ctx: AuthContext) -> AgentPresenceList:
        """The caller's agents: busy or unopened ones first, then pinned, then recent,
        then the ones they are building, drafts included."""
        now = datetime.now(UTC)
        rows = await agent_presence_repo.presence_runs(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            active=ACTIVE,
            ended=(*STOPPED, RunStatus.COMPLETED.value),
            ended_since=now - ENDED_WINDOW,
            limit=RUNS_SCANNED,
        )
        ended_conversations = {
            row.run.conversation_id
            for row in rows
            if row.run.status not in ACTIVE and row.run.conversation_id is not None
        }
        unread = await conversation_repo.unread_ids(
            self.db, user_id=ctx.subject_id, conversation_ids=ended_conversations
        )
        read_at = await conversation_repo.read_times(
            self.db, user_id=ctx.subject_id, conversation_ids=ended_conversations
        )
        runs: defaultdict[UUID, list[PresenceRun]] = defaultdict(list)
        shown: dict[UUID, AgentRun] = {}
        # presence_runs returns active runs first and ended runs newest first.
        # Keep all live decisions for ranking. Only the newest outcome per chat
        # can speak for this agent, even when that outcome has already been read.
        seen: set[tuple[UUID, UUID]] = set()
        for row in rows:
            if row.run.conversation_id is not None:
                key = (row.run.agent_id, row.run.conversation_id)
                if key in seen and row.run.status not in ACTIVE:
                    continue
                seen.add(key)
            if _unsettled(row.run, unread, read_at):
                runs[row.run.agent_id].append(_presence_run(row))
                shown[row.run.id] = row.run

        pinned = await agent_presence_repo.pinned_agent_ids(self.db, user_id=ctx.subject_id)
        recent = await agent_presence_repo.recent_agent_ids(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            since=now - RECENT_WINDOW,
            limit=RECENT_LIMIT,
        )
        own = await agent_presence_repo.own_agent_ids(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            since=now - RECENT_WINDOW,
            limit=RECENT_LIMIT,
        )
        candidates = list(dict.fromkeys([*runs, *pinned, *recent, *own]))
        visible = await self._visible(ctx, candidates)
        last = await agent_presence_repo.last_conversations(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            agent_ids=list(visible),
        )
        active_at = await agent_presence_repo.last_active(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            agent_ids=list(visible),
        )
        heads = await agent_presence_repo.answer_heads(
            self.db,
            run_ids=[
                run_id
                for run_id, run in shown.items()
                if run.agent_id in visible and run.status == RunStatus.COMPLETED.value
            ],
            length=_HEAD_READ,
        )
        on_reader = await self._waiting_on_reader(
            ctx, [run for run in shown.values() if run.agent_id in visible]
        )

        def demand(run: PresenceRun) -> tuple[int, bool]:
            return _rank(run.state), run.state == "waiting" and run.run_id not in on_reader

        items: list[AgentPresence] = []
        for agent_id in candidates:
            agent = visible.get(agent_id)
            if agent is None:
                continue
            ordered = _one_per_chat(
                sorted(
                    runs.get(agent_id, []),
                    key=lambda run: (demand(run), -run.started_at.timestamp()),
                )
            )[:RUNS_PER_AGENT]
            ordered = [await self._settled(ctx, run, shown[run.run_id], heads) for run in ordered]
            items.append(
                AgentPresence(
                    agent_id=agent.id,
                    name=agent.name,
                    slug=agent.slug,
                    has_avatar=agent.has_avatar,
                    avatar_color=agent.avatar_color,
                    pinned=agent_id in pinned,
                    draft=agent.status == AgentStatus.DRAFT.value,
                    last_conversation_id=last.get(agent_id),
                    description=agent.description,
                    last_active_at=active_at.get(agent_id),
                    state=ordered[0].state if ordered else "idle",
                    runs=ordered,
                )
            )
        position = {agent_id: index for index, agent_id in enumerate(candidates)}
        # The first run decides first; among equals, the newest run (rows were newest
        # first), then pin order, then recency - which `candidates` already is.
        idle = (_rank("idle"), False)
        items.sort(
            key=lambda item: (
                demand(item.runs[0]) if item.runs else idle,
                position[item.agent_id],
            )
        )
        return AgentPresenceList(items=items, total=len(items))

    async def _waiting_on_reader(self, ctx: AuthContext, runs: list[AgentRun]) -> set[UUID]:
        """Those of `runs` that wait for this person: a question, or a call they may decide."""
        asked = {run.id for run in runs if run.status == RunStatus.AWAITING_ANSWER.value}
        parked = {run.id: run for run in runs if run.status == RunStatus.AWAITING_APPROVAL.value}
        kinds = await agent_presence_repo.pending_call_kinds(
            self.db, organization_id=ctx.organization_id, run_ids=parked
        )
        return asked | {
            kind.run_id
            for kind in kinds
            if may_decide(
                ctx,
                always_asks=kind.always_asks,
                platform_call=kind.platform_call,
                person_may_answer=kind.person_may_answer,
                person_id=parked[kind.run_id].user_id,
            )
        }

    async def _settled(
        self, ctx: AuthContext, run: PresenceRun, row: AgentRun, heads: dict[UUID, str]
    ) -> PresenceRun:
        """`run` with what it asks of the person, its open screen, or what came of it."""
        if row.status in ACTIVE:
            run = run.model_copy(update={"live_view": await live_browse.latest_view(str(row.id))})
        if run.waiting_for == "approval":
            calls = await AgentRunnerService(self.db).parked_calls(ctx, row, for_decision=True)
            return run.model_copy(update={"approvals": calls})
        if run.waiting_for == "answer":
            asked = await AgentRunnerService(self.db).parked_questions(ctx, row)
            return run.model_copy(update={"questions": asked})
        if run.state == "stopped":
            return run.model_copy(update={"headline": _headline(row.error)})
        if run.state == "done":
            return run.model_copy(update={"headline": _headline(heads.get(run.run_id))})
        return run

    async def set_pin(self, ctx: AuthContext, agent_id: UUID, *, pinned: bool) -> None:
        """Pin a visible agent or remove the caller's own pin, even after losing access."""
        if not PrincipalService.key_allows(ctx, Perm.AGENTS_VIEW):
            raise AuthorizationError(
                message="Insufficient permissions",
                details={"required": [Perm.AGENTS_VIEW.value], "org_id": ctx.organization_id},
            )
        if pinned:
            agent = (await self._visible(ctx, [agent_id])).get(agent_id)
            if agent is None or not await resolve_access(
                self.db, ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT
            ):
                raise NotFoundError(message="Agent not found", details={"agent_id": agent_id})
        await agent_presence_repo.set_pin(
            self.db, user_id=ctx.subject_id, agent_id=agent_id, pinned=pinned
        )
