"""Current authorization for every tool of an unattended routine, including delegates.

The initial admission is still the trigger service's. This is its continuation:
pause, deletion, expiry, lost consent, role changes or revoked run grants take
effect before the next tool. A changed role requires a fresh run, so tool contexts
assembled under the previous role cannot retain its authority.
"""

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cache
from typing import Literal, Self
from uuid import UUID

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic_ai.tools import ToolDefinition
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import get as capability
from app.agents.capabilities._registry import READ_SKILL
from app.agents.capabilities.skills._loader import SKILL_LOAD_KIND
from app.agents.mcp import (
    PLATFORM_MCP_NAME,
    PLATFORM_TOOL,
    McpSourceIdentity,
    McpToolOrigin,
    fitted_tool_name,
    needs_approval,
    tool_origin,
    tool_prefix,
)
from app.agents.routine_actions import RoutineToolDecision, RoutineToolsOff
from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import AgentStatus
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.context import ContextFile
from app.db.models.project import Project
from app.db.models.skill import Skill
from app.db.models.watch import Watch
from app.db.session import get_db_context
from app.repositories import (
    agent_repo,
    agent_trigger_repo,
    mcp_connection_repo,
    member_repo,
    organization_repo,
    session_repo,
    user_repo,
    watch_repo,
)
from app.schemas.local_target import LocalTarget, target_fingerprint
from app.schemas.routine_actions import (
    RoutineAction,
    RoutineActionKey,
    RoutineConsent,
    RoutineMcpActionKey,
    RoutinePlatformActionKey,
)
from app.schemas.routine_sources import RoutineSourcePolicy
from app.schemas.routine_tools import RoutineMcpToolKey, RoutineToolKey, RoutineToolSettingValue
from app.schemas.watch_sources import WatchSources
from app.services.access import AGENT, resolve_access
from app.services.project import ProjectService
from app.services.routine_actions import (
    CONSENTS,
    action_intent,
    action_key,
    instruction_fingerprint,
    routine_effect,
)
from app.services.routine_sources import (
    RoutineSourceService,
    RoutineSourcesRequired,
    account_identities,
    compatible_spec_fingerprints,
    materialized_behavior,
    project_fingerprint,
    read_policy,
    require_bound_sources,
    source_scope,
)
from app.services.routine_tools import provider_executed, read_tool_settings, stricter

MCP_SOURCES = TypeAdapter(dict[UUID, McpSourceIdentity])

SEARCH_TOOLS = "search_tools"
"""Pydantic AI's own tool search: it reads the run's tool list and changes nothing."""


@cache
def _platform_tool_names() -> dict[str, str]:
    """Each platform tool's name on its server, by the name a run's model calls it."""
    # Imported here: the platform's tools reach workflow execution, whose node
    # handlers import the agent registry, which this module imports.
    from app.services.platform_mcp import platform_tool_catalog

    prefix = tool_prefix(PLATFORM_MCP_NAME)
    return {
        fitted_tool_name(f"{prefix}_{tool.name}"): tool.name for tool in platform_tool_catalog()
    }


def _refused() -> AuthorizationError:
    return AuthorizationError(
        message="This routine stopped or its authorization changed. Start a new run after reviewing its access."
    )


def _intent(watch: Watch, *, version: Literal[1, 2] = 2) -> str:
    material = [
        watch.instructions,
        watch.exclusions,
        watch.urgent,
        str(watch.source_conversation_id),
    ]
    if version == 2:
        material.append(watch.report_mode)
    return hashlib.sha256(json.dumps(material, ensure_ascii=True).encode()).hexdigest()


async def _manual_credential_version(
    db: AsyncSession, person: UUID, run: AgentRun | None
) -> int | None:
    """The version a run started by hand on a paused routine stays bound to.

    The routine's own pause does not stop such a run, so ending what acted as its
    creator - a password change, a revocation, an address confirmed by somebody
    else - must, and each of those raises `credential_version`.
    """
    if run is not None:
        recorded = (run.routine_policy or {}).get("credential_version")
        return recorded if isinstance(recorded, int) else None
    creator = await user_repo.get_by_id(db, person)
    return None if creator is None else creator.credential_version


@dataclass(frozen=True)
class RoutineAuthority:
    routine_id: UUID
    organization_id: UUID
    user_id: UUID
    root_agent_id: UUID
    role: str
    acts_as_creator: bool
    action_mode: Literal["agent", "manual", "per_tool"] | None = None
    routine_kind: Literal["trigger", "watch"] = "trigger"
    chat_mode: Literal["per_run", "shared"] | None = None
    result_mode: Literal["report", "inbox"] = "report"
    sources: WatchSources | None = None
    action_consents: tuple[RoutineConsent, ...] = ()
    root_version_id: UUID | None = None
    mcp_sources: dict[UUID, McpSourceIdentity] | None = None
    local_target_hash: str | None = None
    source_policy: RoutineSourcePolicy | None = None
    tool_settings: dict[RoutineToolKey, RoutineToolSettingValue] | None = None
    """The owner's narrowing as the run started; the current one is read per call too."""
    manual: bool = False
    """Started with Run now on a paused trigger, so it may finish while the trigger stays paused."""
    manual_credential_version: int | None = None
    """The creator's `credential_version` when a manual run started; a later one ends it."""

    def tool_key(self, spec: AgentSpec, tool: ToolDefinition) -> RoutineToolKey | None:
        """The tool a routine's narrowing names, as the run's model sees it."""
        if (tool.metadata or {}).get(PLATFORM_TOOL) is True:
            platform = _platform_tool_names().get(tool.name)
            return (
                None
                if platform is None
                else RoutinePlatformActionKey(kind="platform", tool_id=platform)
            )
        origin = tool_origin(tool)
        if origin is not None:
            return RoutineMcpToolKey(connection_id=origin.connection_id, tool_id=origin.tool_id)
        for binding in spec.capabilities:
            if not binding.enabled or binding.id != tool.capability_id:
                continue
            for declared in capability(binding.id).effective_tools(binding.tool_overrides):
                if declared.name == tool.name:
                    return RoutineActionKey(capability_id=binding.id, tool_id=declared.id)
        return None

    def tools_off(self, spec: AgentSpec) -> tuple[RoutineToolsOff, ...]:
        """Hide what the owner turned off from the root agent's model.

        Only the root's: a delegate's tools are its own spec's, and a key naming
        a capability tool would otherwise reach the same tool of every delegate.

        Raises:
            AuthorizationError: If a setting names a tool the model provider runs
                under this spec, where neither `ask` nor `off` can be enforced -
                as when the agent moved a tool to its provider after the owner
                narrowed it.
        """
        if self.routine_kind != "trigger" or not self.tool_settings:
            return ()
        unenforceable = sorted(
            key.tool_id for key in provider_executed(spec) if key in self.tool_settings
        )
        if unenforceable:
            raise AuthorizationError(
                message=(
                    "This routine narrows a tool the model provider now runs, where "
                    "the narrowing cannot be enforced. Review the routine's tools."
                ),
                details={"tools": unenforceable},
            )
        off = {key for key, value in self.tool_settings.items() if value == "off"}
        if not off:
            return ()
        return (RoutineToolsOff(hidden=lambda tool: self.tool_key(spec, tool) in off),)

    def allows_tool(self, tool: ToolDefinition) -> bool:
        origin = tool_origin(tool)
        if origin is None:
            return True
        source = (
            None
            if self.source_policy is None
            else self.source_policy.mcp_sources.get(origin.connection_id)
        )
        return source is not None and origin.tool_id in source.tool_ids

    def require_project(self, project: Project | None) -> None:
        if self.routine_kind != "trigger":
            return
        if (
            self.source_policy is None
            or (None if project is None else project.id) != self.source_policy.project_id
            or (None if project is None else project_fingerprint(project))
            != self.source_policy.project_hash
        ):
            raise RoutineSourcesRequired()

    def require_materialized(
        self, skills: list[Skill], contexts: list[ContextFile], *, namespace: str = "root"
    ) -> None:
        if self.source_policy is None or self.source_policy.mode != "follow_agent":
            return
        approved = self.source_policy.behavior
        if approved is None or any(
            approved.get(key) != value
            for key, value in materialized_behavior(skills, contexts, namespace=namespace).items()
        ):
            raise RoutineSourcesRequired()

    def require_spec(self, spec: AgentSpec) -> None:
        if self.routine_kind == "trigger" and (
            self.source_policy is None
            or self.source_policy.spec_hash not in compatible_spec_fingerprints(spec)
        ):
            raise RoutineSourcesRequired()

    @classmethod
    async def capture(
        cls,
        db: AsyncSession,
        ctx: AuthContext,
        *,
        agent_id: UUID,
        run: AgentRun | None,
        version_id: UUID | None = None,
    ) -> Self | None:
        """Freeze the actor's current role, retaining origin across approval and deletion."""
        origin = ctx.routine_id if run is None else run.routine_origin_id
        if origin is None:
            if run is not None and run.surface == RunSurface.SCHEDULE.value:
                raise _refused()
            return None
        person = ctx.user_id if run is None else run.user_id
        if person is None:
            raise _refused()
        kind = ctx.routine_kind if run is None else run.routine_kind
        if kind not in ("trigger", "watch"):
            raise _refused()
        sources: WatchSources | None = None
        if kind == "watch":
            watch = await watch_repo.get_by_id(db, origin)
            if watch is None or watch.organization_id != ctx.organization_id:
                raise _refused()
            try:
                sources = WatchSources.model_validate(
                    watch.approved_sources if run is None else run.routine_policy
                )
                if run is None:
                    sources = sources.model_copy(
                        update={"intent_hash": _intent(watch), "intent_version": 2}
                    )
            except PydanticValidationError:
                raise _refused() from None
        action_consents: tuple[RoutineConsent, ...] = ()
        mcp_sources: dict[UUID, McpSourceIdentity] | None = None
        local_target_hash: str | None = None
        reviewed_sources: RoutineSourcePolicy | None = None
        result_mode: Literal["report", "inbox"] = "report"
        chat_mode: Literal["per_run", "shared"] | None = None
        action_mode: Literal["agent", "manual", "per_tool"] | None = None
        tool_settings: dict[RoutineToolKey, RoutineToolSettingValue] | None = None
        manual = False
        manual_credential_version: int | None = None
        acts_as_creator = (
            ctx.fired_as_creator is not None
            if run is None
            else not run.initiated_by_publisher_fallback
        )
        if kind == "trigger":
            trigger = await agent_trigger_repo.get(db, origin, organization_id=ctx.organization_id)
            if trigger is None:
                raise _refused()
            if run is not None:
                # Older snapshots predate this flag. Their reviewed source scope
                # includes runs_as_creator, so check_in still refuses a changed mode.
                recorded_actor = (run.routine_policy or {}).get(
                    "acts_as_creator", trigger.runs_as_creator and acts_as_creator
                )
                if not isinstance(recorded_actor, bool):
                    raise _refused()
                acts_as_creator = recorded_actor
            recorded_chat = (
                trigger.chat_mode if run is None else (run.routine_policy or {}).get("chat_mode")
            )
            if recorded_chat not in (None, "per_run", "shared"):
                raise _refused()
            chat_mode = (
                "per_run"
                if recorded_chat == "per_run"
                else "shared"
                if recorded_chat == "shared"
                else None
            )
            recorded_action = (
                trigger.action_mode
                if run is None
                else (run.routine_policy or {}).get("action_mode")
            )
            if recorded_action not in (None, "agent", "manual", "per_tool"):
                raise _refused()
            action_mode = (
                "agent"
                if recorded_action == "agent"
                else "manual"
                if recorded_action == "manual"
                else "per_tool"
                if recorded_action == "per_tool"
                else None
            )
            mode = (
                trigger.result_mode
                if run is None
                else (run.routine_policy or {}).get("result_mode", "report")
            )
            result_mode = "inbox" if mode == "inbox" else "report"
            manual = (
                ctx.routine_manual
                if run is None
                else (run.routine_policy or {}).get("manual") is True
            )
            if manual:
                manual_credential_version = await _manual_credential_version(db, person, run)
            reviewed_sources = read_policy(
                trigger.approved_sources
                if run is None
                else (run.routine_policy or {}).get("approved_sources")
            )
            if run is None and ctx.routine_source_policy_id != reviewed_sources.id:
                raise RoutineSourcesRequired()
            mcp_sources = account_identities(reviewed_sources)
            # A run recorded before routines had tool settings had none.
            tool_settings = read_tool_settings(
                trigger.tool_settings
                if run is None
                else (run.routine_policy or {}).get("tool_settings", [])
            )
            try:
                recorded = (
                    trigger.action_consents
                    if run is None
                    else (run.routine_policy or {}).get("action_consents", [])
                )
                action_consents = tuple(CONSENTS.validate_python(recorded))
                source_policy = (
                    None if run is None else (run.routine_policy or {}).get("mcp_sources")
                )
                if source_policy is not None:
                    mcp_sources = MCP_SOURCES.validate_python(source_policy)
                local_policy = (
                    target_fingerprint(trigger.local_target)
                    if run is None
                    else (run.routine_policy or {}).get("local_target_hash")
                )
                if local_policy is not None:
                    if (
                        not isinstance(local_policy, str)
                        or len(local_policy) != 64
                        or any(char not in "0123456789abcdef" for char in local_policy)
                    ):
                        raise _refused()
                    local_target_hash = local_policy
            except PydanticValidationError:
                raise _refused() from None
        member = await member_repo.get_active(
            db, organization_id=ctx.organization_id, user_id=person
        )
        if member is None or (run is None and member.role != ctx.role):
            raise _refused()
        authority = cls(
            routine_id=origin,
            organization_id=ctx.organization_id,
            user_id=person,
            root_agent_id=agent_id,
            role=member.role,
            acts_as_creator=acts_as_creator,
            action_mode=action_mode,
            routine_kind="watch" if kind == "watch" else "trigger",
            chat_mode=chat_mode,
            result_mode=result_mode,
            sources=sources,
            action_consents=action_consents,
            mcp_sources=mcp_sources,
            source_policy=reviewed_sources,
            local_target_hash=local_target_hash,
            root_version_id=version_id if run is None else run.agent_version_id,
            tool_settings=tool_settings,
            manual=manual,
            manual_credential_version=manual_credential_version,
        )
        await authority.check_in(db, agent_id)
        return authority

    async def check(self, agent_id: UUID) -> None:
        """Use a short, fresh session; model calls never hold an authorization snapshot."""
        async with get_db_context() as db:
            await self.check_in(db, agent_id)

    async def check_in(self, db: AsyncSession, agent_id: UUID) -> None:
        trigger = None
        if self.routine_kind == "watch":
            await self._watch_in(db)
        else:
            trigger = await self._trigger_in(db)
        await self._actor_in(db, agent_id)
        if trigger is not None:
            assert self.source_policy is not None
            await RoutineSourceService(db).require_behavior(
                AuthContext(
                    user_id=self.user_id, organization_id=self.organization_id, role=self.role
                ),
                trigger,
                self.source_policy,
            )

    async def _trigger_in(self, db: AsyncSession) -> AgentTrigger:
        trigger = await agent_trigger_repo.get(
            db, self.routine_id, organization_id=self.organization_id
        )
        trigger = self._require_trigger(trigger)
        if self.manual:
            creator = await user_repo.get_by_id(db, self.user_id)
            if creator is None or creator.credential_version != self.manual_credential_version:
                raise _refused()
        if trigger.one_shot is True:
            from app.services.access import member_context
            from app.services.task_access import execution_allows

            ctx = await member_context(
                db, organization_id=self.organization_id, user_id=self.user_id
            )
            if ctx is None or not await execution_allows(db, ctx, trigger.id):
                raise _refused()
        assert self.source_policy is not None
        await require_bound_sources(
            db, organization_id=self.organization_id, policy=self.source_policy
        )
        if self.local_target_hash is not None:
            target = LocalTarget.model_validate(trigger.local_target)
            if (
                target.routine_grant is None
                or target.device_id is None
                or await session_repo.active_device(
                    db, session_id=target.device_id, user_id=self.user_id, now=datetime.now(UTC)
                )
                is None
            ):
                raise _refused()
        return trigger

    def local_context(self, ctx: AuthContext, *, public_origin: bool) -> AuthContext:
        """A resumed workspace belongs to the original routine owner, never its approver."""
        if not self.acts_as_creator or ctx.organization_id != self.organization_id:
            raise _refused()
        return replace(
            ctx,
            user_id=self.user_id,
            role=self.role,
            api_key_id=None,
            source_conversation_id=None,
            subject_is_publisher_fallback=False,
            routine_id=self.routine_id,
            routine_kind=self.routine_kind,
            fired_as_creator="event" if public_origin else "schedule",
        )

    def require_local_target(self, local: LocalTarget | None) -> None:
        if target_fingerprint(local) != self.local_target_hash:
            raise _refused()

    def _require_trigger(self, trigger: AgentTrigger | None) -> AgentTrigger:
        if (
            trigger is None
            or trigger.organization_id != self.organization_id
            or not (trigger.is_active or (self.manual and trigger.archived_at is None))
            or trigger.created_by_user_id != self.user_id
            or trigger.agent_id != self.root_agent_id
            or trigger.action_mode != self.action_mode
            or (trigger.result_mode == "inbox") != (self.result_mode == "inbox")
            or (trigger.ends_at is not None and trigger.ends_at <= datetime.now(UTC))
            or (self.acts_as_creator and not trigger.runs_as_creator)
        ):
            raise _refused()
        if (
            self.source_policy is None
            or read_policy(trigger.approved_sources).id != self.source_policy.id
            or source_scope(trigger) != self.source_policy.scope_hash
            or trigger.created_by_user_id != self.source_policy.consented_by
        ):
            raise RoutineSourcesRequired()
        try:
            if target_fingerprint(trigger.local_target) != self.local_target_hash:
                raise _refused()
        except PydanticValidationError:
            raise _refused() from None
        return trigger

    async def _watch_in(self, db: AsyncSession) -> None:
        watch = await watch_repo.get_by_id(db, self.routine_id)
        if (
            self.sources is None
            or watch is None
            or watch.organization_id != self.organization_id
            or watch.user_id != self.user_id
            or watch.agent_id != self.root_agent_id
            or not watch.is_active
            or (watch.ends_at is not None and watch.ends_at <= datetime.now(UTC))
        ):
            raise _refused()
        try:
            current_sources = WatchSources.model_validate(watch.approved_sources).model_copy(
                update={
                    "intent_hash": _intent(watch, version=self.sources.intent_version),
                    "intent_version": self.sources.intent_version,
                }
            )
        except PydanticValidationError:
            raise _refused() from None
        if current_sources != self.sources:
            raise _refused()
        organization = await organization_repo.get_by_id(db, self.organization_id)
        connection = await mcp_connection_repo.get_by_id(db, self.sources.connection_id)
        if (
            organization is None
            or not organization.proactive_watches_enabled
            or connection is None
            or not connection.usable
            or connection.user_id != self.user_id
            or connection.scope != "user"
            or connection.purpose != "mcp"
            or hashlib.sha256(connection.url.encode()).hexdigest() != self.sources.endpoint_hash
            or self.sources.authorization_generation is None
            or connection.authorization_generation != self.sources.authorization_generation
            or connection.catalog_key != self.sources.catalog_key
            or (
                connection.allowed_tools is not None
                and (
                    self.sources.allowed_tools is None
                    or not set(self.sources.allowed_tools).issubset(connection.allowed_tools)
                )
            )
        ):
            raise _refused()

    async def _actor_in(self, db: AsyncSession, agent_id: UUID) -> None:
        member = await member_repo.get_active(
            db, organization_id=self.organization_id, user_id=self.user_id
        )
        if member is None or member.role != self.role:
            raise _refused()
        current = AuthContext(
            user_id=self.user_id, organization_id=self.organization_id, role=member.role
        )
        if self.source_policy is not None and self.source_policy.project_id is not None:
            try:
                await ProjectService(db).source_for_routine(current, self.source_policy.project_id)
            except (AuthorizationError, BadRequestError, NotFoundError) as exc:
                raise _refused() from exc
        for identifier in sorted({self.root_agent_id, agent_id}):
            agent = await agent_repo.get(db, identifier, organization_id=self.organization_id)
            if agent is None or agent.status == AgentStatus.ARCHIVED.value:
                raise _refused()
            # A published parent lends its pinned delegates, as _resolve_delegate
            # does. Requiring a new direct grant would change that contract.
            if identifier == self.root_agent_id and not await resolve_access(
                db, current, agent, Perm.AGENTS_RUN, resource_type=AGENT
            ):
                raise _refused()

    async def action_policy(
        self, agent_id: UUID, spec: AgentSpec, tool: ToolDefinition
    ) -> RoutineToolDecision:
        """Default to approval for effects; only current, snapshotted consent may waive it.

        The owner's narrowing applies on top, to the root agent's tools: `off`
        refuses the call and `ask` requires approval whatever else decided.
        """
        async with get_db_context() as db:
            await self.check_in(db, agent_id)
            narrowed = await self._narrowed(db, agent_id, spec, tool)
            if narrowed == "off":
                raise AuthorizationError(message="This tool is turned off for this routine")
            decision = await self._decision(db, agent_id, spec, tool)
            if narrowed == "ask":
                return RoutineToolDecision(required=True)
            return decision

    async def _narrowed(
        self, db: AsyncSession, agent_id: UUID, spec: AgentSpec, tool: ToolDefinition
    ) -> RoutineToolSettingValue | None:
        if (
            self.routine_kind != "trigger"
            or agent_id != self.root_agent_id
            or self.tool_settings is None
        ):
            return None
        key = self.tool_key(spec, tool)
        if key is None:
            return None
        trigger = self._require_trigger(
            await agent_trigger_repo.get(db, self.routine_id, organization_id=self.organization_id)
        )
        # A narrowing saved mid-run applies at once; one removed mid-run waits
        # for the next run.
        return stricter(
            self.tool_settings.get(key), read_tool_settings(trigger.tool_settings).get(key)
        )

    async def _decision(
        self, db: AsyncSession, agent_id: UUID, spec: AgentSpec, tool: ToolDefinition
    ) -> RoutineToolDecision:
        if (
            tool.name == "agenticos_publish_inbox_finding"
            and (tool.metadata or {}).get(PLATFORM_TOOL) is True
        ):
            # Private reporting is the run's output, not a standing grant to
            # operate the platform. An explicit spec gate still applies.
            return RoutineToolDecision()
        if self.action_mode == "agent" or (
            self.action_mode is None
            and self.source_policy is not None
            and self.source_policy.mode == "follow_agent"
        ):
            origin = tool_origin(tool)
            if origin is not None:
                await self._mcp_in(db, origin)
            # The normal ApprovalGate still enforces the agent, connection,
            # mandatory platform and native consent floors.
            return RoutineToolDecision()
        # The native loader has no registry capability_id. Its owned kind,
        # not an MCP tool's claimed name/read-only hint, identifies a skill
        # instruction read. Explicit agent gates still run in ApprovalGate.
        if (
            tool.name == READ_SKILL
            and tool.tool_kind == SKILL_LOAD_KIND.id
            and tool_origin(tool) is None
            and any(binding.id == "skills" and binding.enabled for binding in spec.capabilities)
        ):
            return RoutineToolDecision()
        if tool.capability_id is None:
            origin = tool_origin(tool)
            if origin is None and tool.name == SEARCH_TOOLS:
                return RoutineToolDecision()
            # The platform's own server, marked so by the run's toolset and
            # never by the server: what it sends lands under `meta`.
            platform = (
                _platform_tool_names().get(tool.name)
                if origin is None and (tool.metadata or {}).get(PLATFORM_TOOL) is True
                else None
            )
            if platform is not None:
                if not needs_approval(tool, "writes"):
                    return RoutineToolDecision()
                return RoutineToolDecision(
                    required=True,
                    consented_by=await self._consent_in(
                        db,
                        agent_id,
                        RoutinePlatformActionKey(kind="platform", tool_id=platform),
                    ),
                )
            if origin is not None:
                await self._mcp_in(db, origin)
            required = needs_approval(tool, "writes")
            if not required or origin is None or not 1 <= len(origin.tool_id) <= 1000:
                return RoutineToolDecision(required=required)
            key = RoutineMcpActionKey(
                connection_id=origin.connection_id,
                authorization_generation=origin.identity.authorization_generation,
                endpoint_hash=origin.identity.endpoint_hash,
                tool_id=origin.tool_id,
            )
            return RoutineToolDecision(
                required=True, consented_by=await self._consent_in(db, agent_id, key)
            )
        for binding in spec.capabilities:
            if not binding.enabled or binding.id != tool.capability_id:
                continue
            definition = capability(binding.id)
            for declared in definition.effective_tools(binding.tool_overrides):
                if declared.name != tool.name:
                    continue
                trigger = (
                    await agent_trigger_repo.get_by_id(db, self.routine_id, fresh=True)
                    if self.routine_kind == "trigger"
                    else None
                )
                effect = routine_effect(
                    definition,
                    declared,
                    local=trigger is not None and trigger.local_target is not None,
                )
                if not effect:
                    return RoutineToolDecision()
                return RoutineToolDecision(
                    required=True,
                    consented_by=await self._consent_in(
                        db,
                        agent_id,
                        RoutineActionKey(capability_id=binding.id, tool_id=declared.id),
                    ),
                )
        # Framework/third-party capability tools absent from the declared catalog
        # have no authority that the routine can grant by guessing a name.
        return RoutineToolDecision(required=True)

    async def _mcp_in(self, db: AsyncSession, origin: McpToolOrigin) -> None:
        expected = None if self.mcp_sources is None else self.mcp_sources.get(origin.connection_id)
        if self.routine_kind == "watch" and self.sources is not None:
            if origin.connection_id != self.sources.connection_id:
                raise _refused()
            expected = (
                McpSourceIdentity(
                    endpoint_hash=self.sources.endpoint_hash,
                    authorization_generation=self.sources.authorization_generation,
                )
                if self.sources.authorization_generation is not None
                else None
            )
        if (
            expected is None
            or expected.endpoint_hash != origin.identity.endpoint_hash
            or expected.authorization_generation != origin.identity.authorization_generation
            or (self.routine_kind == "trigger" and expected.tool_prefix is None)
            or (
                expected.tool_prefix is not None
                and expected.tool_prefix != origin.identity.tool_prefix
            )
        ):
            raise _refused()
        if self.routine_kind == "trigger":
            source = (
                None
                if self.source_policy is None
                else self.source_policy.mcp_sources.get(origin.connection_id)
            )
            if source is None or origin.tool_id not in source.tool_ids:
                raise RoutineSourcesRequired()
        connection = await mcp_connection_repo.get_by_id(db, origin.connection_id)
        if (
            connection is None
            or not connection.usable
            or connection.purpose != "mcp"
            or (
                connection.allowed_tools is not None
                and origin.tool_id not in connection.allowed_tools
            )
            or connection.authorization_generation != expected.authorization_generation
            or hashlib.sha256(connection.url.encode()).hexdigest() != expected.endpoint_hash
            or not (
                (
                    connection.scope == "user"
                    and self.acts_as_creator
                    and connection.user_id == self.user_id
                )
                or (
                    connection.scope == "org" and connection.organization_id == self.organization_id
                )
            )
        ):
            raise _refused()

    async def _consent_in(
        self, db: AsyncSession, agent_id: UUID, key: RoutineAction
    ) -> UUID | None:
        if (
            self.routine_kind != "trigger"
            or self.action_mode == "manual"
            or agent_id != self.root_agent_id
            or not self.action_consents
            or self.root_version_id is None
        ):
            return None
        trigger = await agent_trigger_repo.get_by_id(db, self.routine_id, fresh=True)
        organization = await organization_repo.get_by_id(db, self.organization_id)
        trigger = self._require_trigger(trigger)
        if organization is None:
            raise _refused()
        if not organization.chat_may_waive_approvals:
            return None
        member = await member_repo.get_active(
            db, organization_id=self.organization_id, user_id=self.user_id
        )
        if member is None:
            raise _refused()
        if not AuthContext(
            user_id=self.user_id, organization_id=self.organization_id, role=member.role
        ).has(Perm.APPROVALS_DECIDE):
            return None
        try:
            current = CONSENTS.validate_python(trigger.action_consents)
        except PydanticValidationError:
            raise _refused() from None
        version = await agent_repo.get_version(
            db, self.root_version_id, organization_id=self.organization_id
        )
        if version is None:
            return None
        instructions = await instruction_fingerprint(
            db,
            organization_id=self.organization_id,
            spec=AgentSpec.model_validate(version.spec),
            project_id=trigger.project_id,
        )
        for consent in self.action_consents:
            if (
                consent in current
                and consent.consented_by == self.user_id
                and consent.version_id == self.root_version_id
                and consent.intent_hash == action_intent(trigger)
                and consent.instructions_hash == instructions
                and action_key(consent) == key
            ):
                return self.user_id
        return None
