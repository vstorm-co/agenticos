"""Named environments of an agent - create, promote, rename, remove.

The registry owns what a version *is*; this service owns which one answers
under which name. It sits beside `AgentExposureService` on purpose: both
manage operational state that publishing deliberately does not touch, and both
hand every access decision to the registry, which reads the caller's role and
grants and reports refusals as "not found" so agent ids stay unprobeable.

What this service refuses is as deliberate as what it allows:

* No environment without a version. An unpinned environment would be a name
  that answers with nothing, and the first message routed to it would fail far
  from the form that created it.
* The default is managed by publish, not here. Deleting it, renaming another
  row onto it, or hand-toggling `is_default` would put "what does a plain
  surface get" into two hands, and they would eventually disagree.
* No connection override that names something the organization does not hold,
  or that lends a secret the caller cannot see. An override is a binding the
  spec does not carry, so it is checked the way publish checks a binding.
"""

import logging
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import hold_housekeeping_then_audit, record_audit
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent, AgentKind, AgentVersion
from app.db.models.agent_environment import (
    AgentEnvironment,
    AgentEnvironmentConnection,
    ConnectionKind,
)
from app.db.updates import cleared, writable
from app.repositories import (
    agent_environment_repo,
    agent_repo,
    agent_run_repo,
    artifact_repo,
    eval_run_repo,
    mcp_connection_repo,
    organization_secret_repo,
    promotion_gate_repo,
)
from app.schemas.agent_environment import (
    EnvironmentConnectionRead,
    EnvironmentConnectionWrite,
    EnvironmentCreate,
    EnvironmentRead,
    EnvironmentUpdate,
)
from app.services.access import SECRET, resolve_access
from app.services.agent_registry import AgentRegistryService
from app.services.channels.public_line import refuse_unbounded_bindings, served_versions
from app.services.housekeeping import HousekeepingService
from app.services.promotion_gate import PromotionGateService

logger = logging.getLogger(__name__)


def _refuse_system_agent_pin(agent: Agent) -> None:
    """Refuse an environment of its own, a pin or a guard on a system agent.

    The platform runs a system agent on its default environment, which follows
    every publish: a pinned or second environment would keep what runs apart
    from what was published, with nobody to promote between them.

    Raises:
        BadRequestError: The agent is a system agent.
    """
    if agent.kind != AgentKind.AGENT.value:
        raise BadRequestError(
            message=(
                f"'{agent.name}' is a system agent: it runs on its default environment, "
                "which follows every publish. Publish or restore a version to change "
                "what it runs."
            ),
            details={"agent_id": agent.id, "kind": agent.kind},
        )


class AgentEnvironmentService:
    """Manages which published version of an agent each named environment runs."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.agents = AgentRegistryService(db)

    async def list_for_agent(self, ctx: AuthContext, agent_id: UUID) -> list[EnvironmentRead]:
        """Every environment of this agent, with the version number a person
        would look for in the history.

        Requires only `agents:view`, like the exposure listing: which build
        answers where is part of understanding the agent.
        """
        agent = await self.agents.get(ctx, agent_id)
        environments = await agent_environment_repo.list_for_agent(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        numbers = await self._version_numbers(ctx, environments)
        guards = await promotion_gate_repo.guards_for(
            self.db,
            [environment.id for environment in environments],
            organization_id=ctx.organization_id,
        )
        # What "pinned" costs, counted once for the whole listing: an environment
        # three versions behind is a decision somebody made or a thing somebody
        # forgot, and the panel cannot say which without the number.
        newest = await agent_repo.count_versions(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        overrides: dict[UUID, list[EnvironmentConnectionRead]] = {}
        for row in await agent_environment_repo.list_connections(
            self.db,
            environment_ids=[environment.id for environment in environments],
            organization_id=ctx.organization_id,
        ):
            overrides.setdefault(row.environment_id, []).append(
                EnvironmentConnectionRead(
                    kind=ConnectionKind(row.kind).value,
                    production_id=row.production_id,
                    test_id=row.test_id,
                )
            )
        return [
            EnvironmentRead(
                id=environment.id,
                agent_id=environment.agent_id,
                name=environment.name,
                version_id=environment.version_id,
                version=numbers[environment.version_id],
                is_default=environment.is_default,
                tracks_latest=environment.tracks_latest,
                behind_by=max(newest - numbers[environment.version_id], 0),
                logfire_token_secret_id=environment.logfire_token_secret_id,
                service_name=environment.service_name,
                connections=overrides.get(environment.id, []),
                guard_suite_ids=guards.get(environment.id, []),
                created_at=environment.created_at,
            )
            for environment in environments
        ]

    async def create(
        self, ctx: AuthContext, agent_id: UUID, data: EnvironmentCreate
    ) -> AgentEnvironment:
        """Add a named environment, pinned to a version from birth.

        Raises:
            NotFoundError: If the agent is not reachable by this caller, or the
                named version is not this agent's.
            BadRequestError: If the agent has never been published - there is
                no version to pin, so there is nothing an environment could
                mean yet - or the version runs on a ChatGPT sign-in the caller
                cannot use.
            AlreadyExistsError: If the name is taken on this agent.
        """
        agent = await self.agents.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
        _refuse_system_agent_pin(agent)
        if agent.current_version_id is None:
            raise BadRequestError(
                message=f"Publish '{agent.name}' before adding environments - "
                "an environment is a pointer at a published version.",
                details={"agent_id": str(agent.id)},
            )
        if await agent_environment_repo.get_by_name(self.db, agent_id=agent.id, name=data.name):
            raise AlreadyExistsError(
                message=f"'{agent.name}' already has an environment named '{data.name}'",
                details={"agent_id": str(agent.id), "name": data.name},
            )
        version = await self.version_of(ctx, agent, data.version_id or agent.current_version_id)
        await self.agents.refuse_borrowed_sign_ins(ctx, version)
        await self.agents.refuse_archived_forks(ctx, version)
        if data.logfire_token_secret_id is not None:
            await self._check_logfire_secret(ctx, data.logfire_token_secret_id)
        connections = await self._checked_connections(ctx, data.connections)

        environment = await agent_environment_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            name=data.name,
            version_id=version.id,
            tracks_latest=data.tracks_latest,
            created_by_user_id=ctx.user_id,
            logfire_token_secret_id=data.logfire_token_secret_id,
            service_name=data.service_name,
        )
        if connections:
            await agent_environment_repo.replace_connections(
                self.db,
                environment_id=environment.id,
                organization_id=ctx.organization_id,
                connections=connections,
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.environment_created",
            target_type="agent",
            target_id=str(agent.id),
            details={
                "environment_id": str(environment.id),
                "name": environment.name,
                "version": version.version,
                "connections": len(connections),
            },
        )
        return environment

    async def update(
        self, ctx: AuthContext, agent_id: UUID, environment_id: UUID, data: EnvironmentUpdate
    ) -> AgentEnvironment:
        """Repoint an environment at another version, or rename it.

        Repointing *is* promotion: "promote v12 to production" is this call
        with production's id and v12. It is audited as such, because "who put
        this version in front of users" is the first question after a bad one.

        Raises:
            NotFoundError: If the environment is not this agent's, or the named
                version is not.
            BadRequestError: If the target is the default environment being
                renamed - its name is part of the publish contract - the
                update names nothing to change, the version it moves to runs
                on a ChatGPT sign-in the caller cannot use, or the move would
                leave a bot that answers strangers with no spending limit.
            AlreadyExistsError: If the new name is taken on this agent.
            PromotionBlockedError: If the environment's eval suites have not all
                passed on the version, and the caller did not override them.
            AuthorizationError: If the guards change and the caller may not
                override promotions.
        """
        agent, environment = await self.get_environment(ctx, agent_id, environment_id)
        if data.version_id is not None or data.tracks_latest is False or data.guard_suite_ids:
            _refuse_system_agent_pin(agent)
        # Before `writable`, which drops it: an environment is always pinned, so
        # `version_id: null` is a request to refuse rather than a value to write -
        # and dropping it first turned that refusal into "Nothing to change", which
        # is true of the row and useless to whoever asked.
        if cleared(data, "version_id"):
            raise BadRequestError(
                message="An environment is always pinned - point it at a version.",
                details={"environment_id": str(environment.id)},
            )
        changes = writable(
            data,
            over=AgentEnvironment,
            exclude={"connections", "guard_suite_ids", "override_reason"},
        )
        if not changes and data.connections is None and data.guard_suite_ids is None:
            raise BadRequestError(message="Nothing to change", details={})
        if data.connections and environment.is_default:
            raise BadRequestError(
                message=(
                    "The default environment runs the connections the spec binds - "
                    "add test connections to a named environment such as staging."
                ),
                details={"environment_id": str(environment.id)},
            )
        connections = (
            None
            if data.connections is None
            else await self._checked_connections(ctx, data.connections)
        )
        if connections is not None:
            await hold_housekeeping_then_audit(
                self.db,
                organizations=[ctx.organization_id],
                audit_organization_id=ctx.organization_id,
            )
            await self._check_guarding_connections(ctx, agent, environment)

        if changes.get("logfire_token_secret_id") is not None:
            await self._check_logfire_secret(ctx, changes["logfire_token_secret_id"])

        if "name" in changes and environment.is_default:
            raise BadRequestError(
                message="The default environment keeps its name - publish manages it.",
                details={"environment_id": str(environment.id)},
            )
        if (
            "name" in changes
            and changes["name"] != environment.name
            and await agent_environment_repo.get_by_name(
                self.db, agent_id=agent.id, name=changes["name"]
            )
        ):
            raise AlreadyExistsError(
                message=f"'{agent.name}' already has an environment named '{changes['name']}'",
                details={"agent_id": str(agent.id), "name": changes["name"]},
            )

        replaced_version_id = environment.version_id
        version: AgentVersion | None = None
        if "version_id" in changes:
            version = await self.version_of(ctx, agent, changes["version_id"])
        elif changes.get("tracks_latest") is True and agent.current_version_id is not None:
            # Switching an environment to "follows latest" adopts the newest
            # version now rather than at the next publish. The alternative is a
            # mode that claims to follow and does not until something else
            # happens, which is the kind of half-true state this whole setting
            # exists to remove.
            newest = await agent_repo.newest_version(
                self.db, agent_id=agent.id, organization_id=ctx.organization_id
            )
            if newest is not None and newest.id != environment.version_id:
                changes["version_id"] = newest.id
                version = newest
        if version is not None:
            await self.agents.refuse_borrowed_sign_ins(ctx, version)
            await self.agents.refuse_archived_forks(ctx, version)

        # Only a change that can move a version can leave a binding without a limit.
        served_before = (
            {}
            if version is None
            else await served_versions(
                self.db, organization_id=ctx.organization_id, agent_id=agent.id
            )
        )
        gate = PromotionGateService(self.db)
        if data.guard_suite_ids is not None:
            await gate.set_guards(
                ctx, agent=agent, environment=environment, suite_ids=data.guard_suite_ids
            )
        if version is not None and version.id != replaced_version_id:
            await gate.enforce(
                ctx,
                agent=agent,
                environment=environment,
                version=version,
                replaced_version_id=replaced_version_id,
                override_reason=data.override_reason,
            )
        if changes:
            environment = await agent_environment_repo.update(
                self.db, environment=environment, update_data=changes
            )
        if connections is not None:
            await agent_environment_repo.replace_connections(
                self.db,
                environment_id=environment.id,
                organization_id=ctx.organization_id,
                connections=connections,
            )
        if version is not None and version.id != replaced_version_id:
            # Only this environment's triggers now run another version (#3290).
            await AgentRegistryService(self.db).withdraw_creator_consent(
                ctx, agent, environment_ids={environment.id}
            )
            from app.services.eval_suite import EvalSuiteService

            await EvalSuiteService(self.db).environment_promoted(
                agent=agent,
                environment=environment,
                version=version,
                replaced_version_id=replaced_version_id,
            )
        if environment.is_default and version is not None:
            # The denormalized pointer is this environment's, so promoting the
            # default *is* the deploy every surface naming no environment reads.
            # Publish used to keep the two in step by moving both; now that a
            # publish moves neither, this is where they stay in step.
            previous = agent.current_version_id
            await agent_repo.update(
                self.db, agent=agent, update_data={"current_version_id": environment.version_id}
            )
            housekeeping = HousekeepingService(self.db)
            await housekeeping.reconsider(
                agent.organization_id,
                resource_type="agent",
                resource_id=agent.id,
                actor_user_id=ctx.subject_id,
                change=lambda: housekeeping.served_change(
                    agent, served_before=previous, what="deployed"
                ),
            )
        if version is not None:
            await refuse_unbounded_bindings(
                self.db,
                organization_id=ctx.organization_id,
                agent_id=agent.id,
                served_before=served_before,
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.environment_promoted" if version else "agent.environment_updated",
            target_type="agent",
            target_id=str(agent.id),
            details={
                "environment_id": str(environment.id),
                "name": environment.name,
                "fields": sorted([*changes, *(["connections"] if connections is not None else [])]),
                **({"version": version.version} if version else {}),
            },
        )
        return environment

    async def _check_guarding_connections(
        self, ctx: AuthContext, agent: Agent, environment: AgentEnvironment
    ) -> None:
        """Refuse new test connections under a guard, unless the caller may override.

        A guarding suite run against this environment answers from these
        systems, so pointing them elsewhere changes what the guard checks.
        """
        guarding = await promotion_gate_repo.guarding_through(
            self.db, environment.id, organization_id=ctx.organization_id
        )
        if not guarding:
            return
        names = ", ".join(suite.name for suite in guarding)
        if not PromotionGateService.may_override(ctx):
            raise AuthorizationError(
                message=(
                    f"{names} guard{'s' if len(guarding) == 1 else ''} a promotion through "
                    f"{environment.name}'s test connections. Changing them needs "
                    "permission to override promotions."
                ),
                details={"environment_id": environment.id},
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.environment_guards_changed",
            target_type="agent",
            target_id=str(agent.id),
            details={
                "environment_id": str(environment.id),
                "name": environment.name,
                "suites": [str(suite.id) for suite in guarding],
                "fields": ["connections"],
            },
        )

    async def delete(self, ctx: AuthContext, agent_id: UUID, environment_id: UUID) -> None:
        """Remove a named environment.

        Exposures pointing at it fall back to the default (`environment_id`
        becomes NULL on delete), which is the least surprising failure: the
        bot keeps answering, with what everyone else gets. Its artifacts do not
        fall back: they stay readable and lose their publisher, the way an
        agent's do when the agent is deleted, so the default environment's page
        of the same name is never the one they collide with.

        Raises:
            NotFoundError: If the environment is not this agent's.
            BadRequestError: If it is the default - an agent without a default
                is an agent plain surfaces cannot run - or a bot that answers
                strangers would fall back to a version with no spending limit.
            ConcurrentChangeError: If a run of it is still running or parked on
                an approval, or an eval run in it is queued or running. Deleting
                the row sets that run's `environment_id` to null, which reads as
                the default - so a staging run still working, or resumed after a
                decision, would publish its pages over production's, and an eval
                run would go on against production's connections. It is refused
                until the run ends.
        """
        agent, environment = await self.get_environment(ctx, agent_id, environment_id)
        if environment.is_default:
            raise BadRequestError(
                message="The default environment cannot be removed - it is what "
                "every surface that names no environment gets.",
                details={"environment_id": str(environment.id)},
            )
        # Locked first, so no run can start in it between the count and the
        # delete: the count would miss it, and the delete would null its
        # environment while it still runs.
        await agent_environment_repo.lock(self.db, environment.id)
        unfinished = await agent_run_repo.count_unfinished_in_environment(
            self.db, environment_id=environment.id, organization_id=ctx.organization_id
        )
        if unfinished:
            raise ConcurrentChangeError(
                message=(
                    f"{unfinished} run(s) in {environment.name!r} are still running or "
                    "waiting for an approval. Remove it once they finish, or stop them first."
                ),
                details={"environment_id": str(environment.id), "unfinished": unfinished},
            )
        evals = await eval_run_repo.count_live_in_environment(
            self.db, environment_id=environment.id, organization_id=ctx.organization_id
        )
        if evals:
            raise ConcurrentChangeError(
                message=(
                    f"{evals} eval run(s) in {environment.name!r} are still queued or running. "
                    "Remove it once they finish, or cancel them first."
                ),
                details={"environment_id": str(environment.id), "eval_runs": evals},
            )
        # What a binding on this environment falls back to is judged before the
        # delete, while the environment can still be told apart from the default.
        await refuse_unbounded_bindings(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            served_before=await served_versions(
                self.db, organization_id=ctx.organization_id, agent_id=agent.id
            ),
            excluding_environment_id=environment.id,
        )
        name = environment.name
        from app.services.eval_suite import EvalSuiteService

        await EvalSuiteService(self.db).environment_removed(environment)
        await artifact_repo.detach_environment(self.db, environment_id=environment.id)
        guards = (
            await promotion_gate_repo.guards_for(
                self.db, [environment.id], organization_id=ctx.organization_id
            )
        ).get(environment.id, [])
        await agent_environment_repo.delete(self.db, environment=environment)
        # The guards went with the environment; a suite that guards nothing now
        # reads the latest again.
        await PromotionGateService(self.db).pin_guards(
            guarding=set(), removed=set(guards), organization_id=ctx.organization_id
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="agent.environment_deleted",
            target_type="agent",
            target_id=str(agent.id),
            details={"environment_id": str(environment_id), "name": name},
        )

    async def get_environment(
        self, ctx: AuthContext, agent_id: UUID, environment_id: UUID
    ) -> tuple[Agent, AgentEnvironment]:
        """The agent and one of its environments, or "not found".

        The environment must belong to the agent in the URL: an id from another
        agent - even the caller's own - resolving here would let one agent's
        routes act on another's state.
        """
        agent = await self.agents.get(ctx, agent_id, perm=Perm.AGENTS_PUBLISH, for_update=True)
        environment = await agent_environment_repo.get(
            self.db, environment_id, organization_id=ctx.organization_id
        )
        if environment is None or environment.agent_id != agent.id:
            raise NotFoundError(
                message="Environment not found",
                details={"environment_id": str(environment_id)},
            )
        return agent, environment

    async def _checked_connections(
        self, ctx: AuthContext, entries: Sequence[EnvironmentConnectionWrite]
    ) -> list[AgentEnvironmentConnection]:
        """The overrides as rows, once each one names things this caller may lend.

        Both sides must be the organization's own: an MCP override pairs two
        organization connections - never a member's personal one, for the reason
        publish refuses one - and a secret override pairs two vault secrets of
        one kind and purpose, the test one readable by the caller, because an
        environment runs it for everybody who reaches the environment. Misses
        and refusals read alike, as they do at publish, so the vault cannot be
        enumerated one guessed id at a time.

        A null test side is an override too: the binding is off here, which an
        operator can ask for directly and is what a deleted test side becomes.
        The production side of a switched-off MCP binding is still checked, so
        an override cannot name what the organization does not hold.

        Raises:
            BadRequestError: On a duplicate override, an override onto itself, or
                a side the organization does not have or the caller cannot lend.
        """
        seen: set[tuple[str, UUID]] = set()
        for entry in entries:
            if (entry.kind, entry.production_id) in seen:
                raise BadRequestError(
                    message="A binding can have one test replacement per environment",
                    details={"kind": entry.kind, "production_id": entry.production_id},
                )
            seen.add((entry.kind, entry.production_id))
            if entry.production_id == entry.test_id:
                raise BadRequestError(
                    message="A test replacement must be a different connection or secret",
                    details={"kind": entry.kind, "production_id": entry.production_id},
                )

        mcp = [entry for entry in entries if entry.kind == ConnectionKind.MCP]
        found = await mcp_connection_repo.get_org_scoped_by_ids(
            self.db,
            connection_ids=[
                *(entry.production_id for entry in mcp),
                *(entry.test_id for entry in mcp if entry.test_id is not None),
            ],
            organization_id=ctx.organization_id,
        )
        for entry in mcp:
            for connection_id in (entry.production_id, entry.test_id):
                if connection_id is not None and connection_id not in found:
                    raise BadRequestError(
                        message=(
                            f"MCP server {connection_id} is not shared with this organization. "
                            "Both sides of an override must be organization connections."
                        ),
                        details={"connection_id": connection_id},
                    )

        for entry in entries:
            if entry.kind == ConnectionKind.SECRET and entry.test_id is not None:
                await self._check_secret_pair(ctx, entry, entry.test_id)

        return [
            AgentEnvironmentConnection(
                kind=entry.kind,
                production_id=entry.production_id,
                test_connection_id=entry.test_id if entry.kind == ConnectionKind.MCP else None,
                test_secret_id=entry.test_id if entry.kind == ConnectionKind.SECRET else None,
            )
            for entry in entries
        ]

    async def _check_secret_pair(
        self, ctx: AuthContext, entry: EnvironmentConnectionWrite, test_id: UUID
    ) -> None:
        """Refuse a test secret that could not stand in for the production one."""
        production = await organization_secret_repo.get(
            self.db, entry.production_id, organization_id=ctx.organization_id
        )
        test = await organization_secret_repo.get(
            self.db, test_id, organization_id=ctx.organization_id
        )
        if (
            production is None
            or test is None
            or not await resolve_access(self.db, ctx, test, Perm.SECRETS_VIEW, resource_type=SECRET)
        ):
            raise BadRequestError(
                message="That key is not in this organization's vault",
                details={"production_id": entry.production_id, "test_id": entry.test_id},
            )
        if (test.kind, test.purpose) != (production.kind, production.purpose):
            raise BadRequestError(
                message=(
                    "That key cannot stand in for the one the agent binds: a test key must "
                    "be the same kind of key, for the same service"
                ),
                details={"production_id": entry.production_id, "test_id": entry.test_id},
            )

    async def _check_logfire_secret(self, ctx: AuthContext, secret_id: UUID) -> None:
        """Refuse a token the organization does not hold, or one for something else.

        Checked here, where the person choosing can fix it: the runner treats a
        missing token as "run untraced" rather than an error, so a wrong choice
        would otherwise surface as silence in a Logfire project.
        """
        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if row is None:
            raise BadRequestError(
                message="That key is not in this organization's vault",
                details={"logfire_token_secret_id": str(secret_id)},
            )
        if row.purpose != "logfire":
            raise BadRequestError(
                message=f"That key is for {row.purpose}, not Logfire",
                details={"purpose": row.purpose},
            )

    async def version_of(self, ctx: AuthContext, agent: Agent, version_id: UUID) -> AgentVersion:
        """One of *this agent's* versions, or "not found"."""
        version = await agent_repo.get_version(
            self.db, version_id, organization_id=ctx.organization_id
        )
        if version is None or version.agent_id != agent.id:
            raise NotFoundError(
                message="Version not found", details={"version_id": str(version_id)}
            )
        return version

    async def _version_numbers(
        self, ctx: AuthContext, environments: list[AgentEnvironment]
    ) -> dict[UUID, int]:
        """The version number behind each pinned id, for the listing.

        A pinned version can only be missing inside the window between reading
        the environments and reading the versions; 0 names that window rather
        than crashing the whole listing on it.
        """
        version_ids = {environment.version_id for environment in environments}
        found = await agent_repo.get_versions_by_ids(
            self.db, list(version_ids), organization_id=ctx.organization_id
        )
        return {
            version_id: (found[version_id].version if version_id in found else 0)
            for version_id in version_ids
        }
