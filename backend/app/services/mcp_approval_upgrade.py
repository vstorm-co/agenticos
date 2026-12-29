"""Moving stored MCP bindings that run changes unasked to ask before writes.

A binding saved before `SPEC_VERSION` 16 keeps the approval it was stored with, and
most of those say `none`: every tool of the server runs without a person approving
it. The Builder warns on each one. This is the operator's one deliberate step that
changes them all, through the same draft and publish paths an edit in the Builder
takes, so a published agent gets a new version and its draft the same change.

A binding qualifies when switching it to `writes` would make a tool ask: one of its
allowed tools does not say it only reads and has no approval of its own, or the
server's tools are not known. The console's warning uses the same rule.

It acts for the deployment, not for one member: another member's private agent is
changed too, because those are exactly the bindings that would otherwise keep running
unasked. It acts as the organization's first owner, who reaches every agent, or as an
agent's own owner where the organization has none. The audit entry carries counts
only.
"""

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import ValidationError

from app.agents.mcp import approval_needed
from app.agents.spec import AgentSpec, McpServerRef, OrgMcpServerRef, PersonalMcpServerRef
from app.core.audit import record_audit
from app.core.exceptions import AppException
from app.core.permissions import Perm
from app.db.models.agent import AgentStatus
from app.db.models.resource_grant import Visibility
from app.repositories import (
    agent_environment_repo,
    agent_repo,
    agent_trigger_repo,
    mcp_connection_repo,
    member_repo,
)
from app.schemas.agent import agent_draft_revision
from app.services.access import AGENT
from app.services.agent_registry import AgentRegistryService
from app.services.authz import AgentTarget, AuthorizationService
from app.services.authz.list_reach import action_for
from app.services.authz.types import Principal

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models.agent import Agent, AgentVersion

logger = logging.getLogger(__name__)

NOTE = "MCP bindings ask before writes (operator command)"
"""The version note on every version this step publishes."""

_PLANNED = (
    "bindings",
    "version_positions",
    "draft_positions",
    "published",
    "routines",
    "reviews",
    "pinned",
    "version_id",
    "draft_revision",
    "affected_trigger_reviews",
    "pinned_environment_ids",
)
"""What a fresh plan under the agent's lock replaces in a change planned before it."""

ARCHIVED = "archived: publishing would restore it; restore it, then run this again"
"""Why an archived agent is named and left alone."""


@dataclass
class AgentChange:
    """What the step did, or would do, to one agent.

    Attributes:
        agent_id: The agent.
        name: Its name, for the operator's report.
        bindings: Every binding that moves, in the version or the draft, by connection id
            or catalog key.
        version_positions: Which of the published spec's bindings move, by position.
        draft_positions: Which of the draft's bindings move, by position.
        published: Whether the published spec changes, so a new version is made.
        private: Whether it is another member's private agent.
        version: The version number published, once it is.
        routines: Active routines that run the new version and start waiting for approval.
        reviews: Active routines that run the new version and stop until their owner
            reviews their sources again, because what they were reviewed against changed.
        pinned: Environments that stay on an older version until somebody promotes.
        skipped: Why nothing was changed, when it was not.
    """

    agent_id: UUID
    name: str
    bindings: list[str] = field(default_factory=list)
    version_positions: list[int] = field(default_factory=list)
    draft_positions: list[int] = field(default_factory=list)
    published: bool = False
    private: bool = False
    version: int | None = None
    routines: list[str] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)
    pinned: list[str] = field(default_factory=list)
    skipped: str | None = None
    version_id: UUID | None = None
    draft_revision: str | None = None
    affected_trigger_reviews: dict[UUID, bool] = field(default_factory=dict)
    pinned_environment_ids: set[UUID] = field(default_factory=set)


@dataclass
class UpgradeReport:
    """One organization's result.

    Attributes:
        organization_id: The organization.
        changes: Every agent that has a qualifying binding, changed or skipped.
        dry_run: Whether anything was written.
    """

    organization_id: UUID
    changes: list[AgentChange] = field(default_factory=list)
    dry_run: bool = True

    def counts(self) -> dict[str, int]:
        """The audit entry's details: how many of each, never what."""
        done = [change for change in self.changes if change.skipped is None]
        return {
            "agents": len(done),
            "versions": sum(change.published for change in done),
            "drafts": sum(not change.published for change in done),
            "bindings": sum(len(change.bindings) for change in done),
            "private_agents": sum(change.private for change in done),
            "routines": sum(len(change.routines) + len(change.reviews) for change in done),
            "skipped": len(self.changes) - len(done),
        }


def runs_changes_unasked(binding: McpServerRef, tools: list[dict[str, object]] | None) -> bool:
    """Whether moving `binding` to `writes` would make one of its tools ask.

    `tools` is what the server last reported, or `None` when that is not known - a
    personal binding, or a connection never probed - which qualifies unless every tool
    the binding allows already has an approval of its own.
    """
    if not isinstance(binding, OrgMcpServerRef | PersonalMcpServerRef):
        return False
    allowed = binding.allowed_tools
    if binding.approval != "none" or allowed == []:
        return False
    if tools is None:
        return allowed is None or any(
            binding.tool_approval.get(name, "default") == "default" for name in allowed
        )
    for tool in tools:
        name = tool.get("name")
        if not isinstance(name, str) or (allowed is not None and name not in allowed):
            continue
        read_only = tool.get("read_only") is True
        own = binding.tool_approval.get(name, "default")
        if not approval_needed("none", read_only=read_only, own=own) and approval_needed(
            "writes", read_only=read_only, own=own
        ):
            return True
    return False


class McpApprovalUpgradeService:
    """Find and move one organization's bindings that run changes unasked."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._tools: dict[UUID, list[dict[str, object]] | None] = {}
        self._published_before: datetime | None = None

    async def run(
        self,
        organization_id: UUID,
        *,
        dry_run: bool,
        published_before: datetime | None = None,
        skip_agents: frozenset[UUID] = frozenset(),
        confirmed: Mapping[UUID, AgentChange] | None = None,
    ) -> UpgradeReport:
        """Move every qualifying binding of one organization, or say what would move.

        Each agent is changed inside its own savepoint, so a spec that publish refuses
        is reported as skipped and the others still move. `published_before` leaves a
        version published at or after it, and a draft saved at or after it, as they
        are; `skip_agents` leaves those agents alone. `confirmed` limits a write to
        the previewed agents and skips any whose effective change has since moved.
        """
        report = UpgradeReport(organization_id=organization_id, dry_run=dry_run)
        self._published_before = published_before
        owner_id = await member_repo.first_owner_id(self.db, organization_id=organization_id)
        for agent in await agent_repo.list_archived(self.db, organization_id=organization_id):
            if agent.id in skip_agents or (confirmed is not None and agent.id not in confirmed):
                continue
            change = await self._plan(agent, published_before=published_before)
            if change is not None:
                change.skipped = ARCHIVED
                report.changes.append(change)
        for agent in await agent_repo.list_live(self.db, organization_id=organization_id):
            if agent.id in skip_agents or (confirmed is not None and agent.id not in confirmed):
                continue
            change = await self._plan(agent, published_before=published_before)
            if change is None:
                continue
            report.changes.append(change)
            if change.skipped is not None:
                continue
            perm = Perm.AGENTS_PUBLISH if change.published else Perm.AGENTS_EDIT
            ctx = await self._acting(agent, owner_id=owner_id, perm=perm)
            if ctx is None:
                change.skipped = "no member of the organization may change it"
                continue
            change.private = (
                agent.visibility == Visibility.PRIVATE and agent.owner_user_id != ctx.user_id
            )
            if not dry_run:
                await self._apply(
                    agent,
                    change,
                    ctx=ctx,
                    confirmed=confirmed.get(agent.id) if confirmed is not None else None,
                )
        if not dry_run:
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=organization_id,
                action="mcp.bindings_ask_before_writes",
                target_type="organization",
                target_id=str(organization_id),
                details={**report.counts(), "reason": "operator command"},
            )
        return report

    async def _plan(self, agent: Agent, *, published_before: datetime | None) -> AgentChange | None:
        version = await self._published(agent)
        org = agent.organization_id
        try:
            published = (
                AgentSpec.model_validate(version.spec)
                if version is not None and _before(version.created_at, published_before)
                else None
            )
            draft = (
                AgentSpec.model_validate(agent.draft_spec)
                if _before(agent.updated_at, published_before)
                else None
            )
        except ValidationError:
            return AgentChange(agent_id=agent.id, name=agent.name, skipped="invalid stored spec")
        moving = [] if published is None else await self._qualifying(published, org)
        in_draft = [] if draft is None else await self._qualifying(draft, org)
        if not moving and not in_draft:
            return None
        version_labels = Counter(_label(binding) for _, binding in moving)
        draft_labels = Counter(_label(binding) for _, binding in in_draft)
        change = AgentChange(
            agent_id=agent.id,
            name=agent.name,
            bindings=sorted((version_labels | draft_labels).elements()),
            version_positions=[position for position, _ in moving],
            draft_positions=[position for position, _ in in_draft],
            published=bool(moving),
            version_id=agent.current_version_id,
            draft_revision=None if draft is None else agent_draft_revision(draft),
        )
        if moving:
            environments = await agent_environment_repo.list_for_agent(
                self.db, agent_id=agent.id, organization_id=org
            )
            change.pinned = sorted(env.name for env in environments if not env.tracks_latest)
            change.pinned_environment_ids = {
                env.id for env in environments if not env.tracks_latest
            }
            following = {env.id for env in environments if env.tracks_latest}
            default = next((env.id for env in environments if env.is_default), None)
            for trigger in await agent_trigger_repo.list_for_agent(
                self.db, agent_id=agent.id, organization_id=org
            ):
                target = trigger.environment_id or default
                if not trigger.is_active or trigger.pinned_version_id is not None:
                    continue
                if target not in following:
                    continue
                named = trigger.name or str(trigger.id)
                (change.reviews if trigger.approved_sources else change.routines).append(named)
                change.affected_trigger_reviews[trigger.id] = bool(trigger.approved_sources)
            change.reviews.sort()
            change.routines.sort()
        return change

    async def _apply(
        self, agent: Agent, change: AgentChange, *, ctx: Principal, confirmed: AgentChange | None
    ) -> None:
        """Change one agent from its current row, locked, so a concurrent edit is kept."""
        registry = AgentRegistryService(self.db)
        try:
            async with self.db.begin_nested():
                locked = await agent_repo.get(
                    self.db, agent.id, organization_id=agent.organization_id, for_update=True
                )
                current = (
                    None
                    if locked is None
                    else await self._plan(locked, published_before=self._published_before)
                )
                if locked is None or current is None:
                    change.skipped = "it changed meanwhile and has nothing left to move"
                    return
                if locked.status == AgentStatus.ARCHIVED.value:
                    change.skipped = ARCHIVED
                    return
                if current.skipped is not None:
                    change.skipped = current.skipped
                    return
                if confirmed is not None and any(
                    getattr(current, name) != getattr(confirmed, name) for name in _PLANNED
                ):
                    change.skipped = "it changed after preview; run the command again to review it"
                    return
                for name in _PLANNED:
                    setattr(change, name, getattr(current, name))
                draft = _moved(
                    AgentSpec.model_validate(locked.draft_spec), set(change.draft_positions)
                )
                if change.published:
                    version = await self._published(locked)
                    assert version is not None, "a published change has a version"
                    spec = _moved(
                        AgentSpec.model_validate(version.spec), set(change.version_positions)
                    )
                    frozen = await registry.publish_spec(
                        ctx, agent.id, spec, draft=draft, note=NOTE
                    )
                    change.version = frozen.version
                else:
                    await registry.save_draft(ctx, agent.id, draft)
        except AppException as exc:
            logger.info("MCP approval upgrade skipped agent %s: %s", agent.id, exc.message)
            change.skipped = exc.message

    async def _acting(self, agent: Agent, *, owner_id: UUID | None, perm: Perm) -> Principal | None:
        """The first owner, whose role reaches every agent; else the agent's own owner."""
        from app.services.authz import PrincipalService

        if owner_id is not None:
            return PrincipalService(self.db).for_provisioning_owner(
                organization_id=agent.organization_id, owner_id=owner_id
            )
        if agent.owner_user_id is None:
            return None

        member = await PrincipalService(self.db).for_member(
            organization_id=agent.organization_id, user_id=agent.owner_user_id
        )
        if member is None:
            return None
        ctx = member
        action = action_for(AGENT.key, perm)
        if action is None:
            return None
        decision = await AuthorizationService(self.db).authorize(
            member,
            action,
            AgentTarget(agent_id=agent.id, row=agent),
        )
        return ctx if decision.allowed else None

    async def _published(self, agent: Agent) -> AgentVersion | None:
        if agent.current_version_id is None:
            return None
        return await agent_repo.get_version(
            self.db, agent.current_version_id, organization_id=agent.organization_id
        )

    async def _qualifying(
        self, spec: AgentSpec, organization_id: UUID
    ) -> list[tuple[int, OrgMcpServerRef | PersonalMcpServerRef]]:
        """Each binding that moves, with its position: a draft may bind one server twice."""
        return [
            (position, binding)
            for position, binding in enumerate(spec.mcp_servers)
            if isinstance(binding, OrgMcpServerRef | PersonalMcpServerRef)
            and runs_changes_unasked(binding, await self._known_tools(binding, organization_id))
        ]

    async def _known_tools(
        self, binding: McpServerRef, organization_id: UUID
    ) -> list[dict[str, object]] | None:
        if not isinstance(binding, OrgMcpServerRef):
            return None
        if binding.connection_id not in self._tools:
            connection = await mcp_connection_repo.get_org_scoped_by_id(
                self.db, connection_id=binding.connection_id, organization_id=organization_id
            )
            self._tools[binding.connection_id] = (
                None if connection is None else connection.last_tools
            )
        return self._tools[binding.connection_id]


def _before(moment: datetime | None, limit: datetime | None) -> bool:
    return limit is None or moment is None or moment < limit


def _label(binding: OrgMcpServerRef | PersonalMcpServerRef) -> str:
    if isinstance(binding, OrgMcpServerRef):
        return str(binding.connection_id)
    return binding.catalog_key


def _moved(spec: AgentSpec, positions: set[int]) -> AgentSpec:
    """`spec` with the bindings at `positions` that still run freely asking before writes."""
    return spec.model_copy(
        update={
            "mcp_servers": [
                binding.model_copy(update={"approval": "writes"})
                if position in positions
                and isinstance(binding, OrgMcpServerRef | PersonalMcpServerRef)
                and binding.approval == "none"
                else binding
                for position, binding in enumerate(spec.mcp_servers)
            ]
        }
    )
