"""Each organization's AI Architect: always there, ready to talk (#2063).

Nobody has to install it. A new organization is created with it and with the
AgenticOS agent beside it (:meth:`AssistantService.seed`); one created before
that gets both the first time anybody opens the console and the widget asks for
the assistant. Each is an ordinary agent from its shipped template, shared with
the whole organization, bound to the platform's own MCP server, and published on
the organization's first model. An organization with no model yet has them as
drafts, and the widget says so - an administrator connects a model, and the
next look publishes them.

It is installed as the organization's owner, because the person who happens to
open the console first may not be allowed to create agents. Who may talk to it is
`agents:run`, as for any agent; what it does is done as whoever is talking to it,
through the platform's MCP server with a credential minted for them.
"""

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec, BudgetSpec
from app.core.exceptions import (
    AppException,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent, AgentStatus
from app.db.models.agent_run import RunStatus
from app.db.models.organization_assistant import OrganizationAssistant
from app.db.models.resource_grant import Visibility
from app.db.updates import writable
from app.repositories import (
    agent_repo,
    agent_run_repo,
    credential_repo,
    member_repo,
    organization_assistant_repo,
    organization_repo,
    skill_repo,
)
from app.repositories.agent_run import ApprovalFilters, RunFilters
from app.schemas.assistant import (
    AssistantConfigurationRead,
    AssistantRead,
    AssistantSignals,
    AssistantStatus,
    AssistantUpdate,
)
from app.services import agent_templates, skill_library
from app.services.agent_registry import AgentRegistryService, slugify
from app.services.approvals import ApprovalService
from app.services.authz import PrincipalService
from app.services.model_profile import choosable_for_others
from app.services.sandbox_connection import SandboxConnectionService
from app.services.skills import LibraryRefresh, SkillService

logger = logging.getLogger(__name__)

TEMPLATE_KEY = agent_templates.ARCHITECT_KEY
"""The shipped template every organization's assistant is installed from."""
RECENT_FAILURE = timedelta(days=1)
"""How far back a failed run is still worth the bubble raising."""


GUIDE_KEY = "software/agenticos-guide"


def instructions_fingerprint(instructions: str) -> str:
    return sha256(instructions.strip().encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class AssistantRefresh:
    instructions: LibraryRefresh | None = None
    guide: LibraryRefresh | None = None
    published_version: int | None = None
    detail: str = ""


class AssistantService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.registry = AgentRegistryService(db)

    async def configuration(self, ctx: AuthContext) -> AssistantConfigurationRead:
        """Read only an existing row; install and refresh are separate explicit changes."""
        if not PrincipalService.holds(ctx, Perm.ORG_SETTINGS):
            raise AuthorizationError(
                message="Reading assistant configuration requires org:settings"
            )
        row = await organization_assistant_repo.get(self.db, ctx.organization_id)
        if row is None:
            return AssistantConfigurationRead(installed=False)
        return AssistantConfigurationRead(
            installed=True, agent_id=row.agent_id, enabled=row.enabled, greeting=row.greeting
        )

    async def seed(self, organization_id: UUID) -> None:
        """Install the AgenticOS agent in a brand-new organization.

        The Architect is off by default (2026-12-10): a new organization gets no
        Architect agent until an administrator switches it on in its settings.
        AgenticOS starts as a draft, since a new organization has no model yet:
        the first shared one publishes it on the next console open, or the first
        task's preparation publishes it on the model chosen there. One that cannot
        be installed - the deployment's agent ceiling - is logged and left for the
        console's next look, so it never refuses the organization itself.
        """
        from app.services.shipped_agents import ShippedAgentService

        installer = await self._installer(organization_id)
        try:
            async with self.db.begin_nested():
                await organization_assistant_repo.lock_for_install(self.db, organization_id)
                await ShippedAgentService(self.db).starter(installer)
        except AppException as exc:
            _log_install_failure(
                exc,
                "Could not install shipped agent %s in %s",
                agent_templates.STARTER_TEMPLATE,
                organization_id,
            )

    async def state(self, ctx: AuthContext) -> AssistantRead:
        """The organization's assistant as the widget needs it, never installing it.

        Refreshes and publishes the shipped agents already there, AgenticOS above
        all, on every console open. An organization that never switched the
        Architect on reads `disabled` with no agent. Never refuses a member: an
        assistant whose refresh fails is still reported as it stands.
        """
        return await self._state(ctx, install=False)

    async def install(self, ctx: AuthContext) -> AssistantRead:
        """Install the Architect if it is not there yet, then read it as `state` does.

        An installation that cannot go through - the organization is at its agent
        ceiling - is reported as `unavailable` rather than refused.
        """
        return await self._state(ctx, install=True)

    async def _state(self, ctx: AuthContext, *, install: bool) -> AssistantRead:
        can_configure = PrincipalService.holds(ctx, Perm.ORG_SETTINGS)
        can_use = PrincipalService.holds(ctx, Perm.AGENTS_RUN)
        await organization_assistant_repo.lock_for_install(self.db, ctx.organization_id)
        installed: tuple[OrganizationAssistant, Agent] | None = None
        try:
            # A savepoint, so a failed first install leaves nothing behind: the
            # gallery skills and the sandbox connection it set up before the agent
            # was refused would otherwise commit with the request that reports
            # the assistant unavailable.
            async with self.db.begin_nested():
                # Versions reference their publisher. Pin the installer and org
                # before taking any agent row that account deletion could touch.
                installer = await self._installer(ctx.organization_id, lock_user=True)
                await organization_repo.hold_key_share(self.db, ctx.organization_id)
                if install or await organization_assistant_repo.get(self.db, ctx.organization_id):
                    installed = await self._installed(ctx.organization_id, installer=installer)
        except AppException as exc:
            _log_install_failure(exc, "Could not install the assistant in %s", ctx.organization_id)
            return self._absent("unavailable", can_use=can_use, can_configure=can_configure)
        # The console asks on every open, including organizations created by
        # older releases. The install lock also serializes these refreshes.
        await self._refresh_starter(installer)
        if installed is None:
            return self._absent("disabled", can_use=can_use, can_configure=can_configure)
        row, agent = installed
        from app.services.shipped_agents import ShippedAgentService

        try:
            async with self.db.begin_nested():
                agent = await ShippedAgentService(self.db).refresh(
                    installer,
                    agent,
                    TEMPLATE_KEY,
                    legacy_instructions_fingerprint=row.instructions_fingerprint,
                )
        except AppException as exc:
            # A missing model/service may block a refresh, but must not hide
            # the existing assistant. The next console open retries it.
            _log_install_failure(
                exc, "Could not refresh shipped agent %s in %s", TEMPLATE_KEY, ctx.organization_id
            )
            agent = await self.registry.get(installer, row.agent_id)
        if row.enabled and agent.current_version_id is None:
            try:
                async with self.db.begin_nested():
                    agent = await self._publish_when_possible(installer, agent)
            except AppException as exc:
                # Publish refusing the draft - a binding this deployment cannot
                # serve - leaves it waiting, not every console load erroring.
                _log_install_failure(
                    exc, "Could not publish the assistant in %s", ctx.organization_id
                )
                agent = await self.registry.get(installer, row.agent_id)
        return self._read(row, agent, can_use=can_use, can_configure=can_configure)

    async def _refresh_starter(self, installer: AuthContext) -> None:
        """Keep AgenticOS on its shipped template and publish its draft once it can."""
        from app.services.shipped_agents import ShippedAgentService

        try:
            async with self.db.begin_nested():
                starter = await ShippedAgentService(self.db).starter(installer)
                if (
                    starter.shipped_template is not None
                    and starter.status != AgentStatus.ARCHIVED.value
                    and starter.current_version_id is None
                ):
                    await self._publish_when_possible(installer, starter)
        except AppException as exc:
            _log_install_failure(
                exc,
                "Could not refresh shipped agent %s in %s",
                agent_templates.STARTER_TEMPLATE,
                installer.organization_id,
            )

    async def signals(self, ctx: AuthContext) -> AssistantSignals:
        """What the widget's bubble may speak to, read the way each listing reads it.

        One request on every page instead of three listings - every agent, the
        approval queue and the reader's failed runs - fetched to count them (#2248).
        Each is asked through the same scope its own page uses, so the bubble never
        speaks to something its page would not show.
        """
        # Same reach as GET /approvals and the Inbox count (F-851).
        _, pending = await ApprovalService(self.db).list_approvals(
            ctx, filters=ApprovalFilters(outside_live_calls=True), limit=1
        )
        failed_run_id = None
        if PrincipalService.holds(ctx, Perm.RUNS_VIEW) and ctx.user_id is not None:
            runs, _total = await agent_run_repo.list_runs(
                self.db,
                organization_id=ctx.organization_id,
                filters=RunFilters(
                    statuses=[RunStatus.FAILED.value],
                    user_id=ctx.user_id,
                    started_from=datetime.now(UTC) - RECENT_FAILURE,
                ),
                limit=1,
            )
            failed_run_id = runs[0].id if runs else None
        return AssistantSignals(
            pending_approvals=pending,
            has_agents=PrincipalService.holds(ctx, Perm.AGENTS_VIEW)
            and await self.registry.any_visible(ctx),
            failed_run_id=failed_run_id,
        )

    async def update(self, ctx: AuthContext, data: AssistantUpdate) -> AssistantRead:
        """Change how the assistant greets people, or switch it on or off.

        Switching on an organization's Architect that was never installed installs
        it, which is how one gets an Architect now that it is off by default. Any
        other change to one that is not installed has nothing to change.

        Only what the organization decides about it as its assistant. Its name,
        model, knowledge and the rest of its spec are the agent's, edited and
        published in the Builder like any agent's - one place for them, rather
        than a second form here that wrote the same draft.
        """
        if await organization_assistant_repo.get(self.db, ctx.organization_id) is None:
            if data.enabled is not True:
                raise NotFoundError(
                    message="The Architect is not installed; switch it on to install it"
                )
            installed = await self.install(ctx)
            if installed.status == "unavailable":
                raise ConflictError(
                    message="The Architect could not be installed in this organization"
                )
        row, agent = await self._installed(ctx.organization_id)
        own = writable(data, over=OrganizationAssistant)
        if own:
            row = await organization_assistant_repo.update(self.db, row=row, update_data=own)
        return self._read(
            row, agent, can_use=PrincipalService.holds(ctx, Perm.AGENTS_RUN), can_configure=True
        )

    async def refresh(
        self,
        ctx: AuthContext,
        *,
        dry_run: bool = False,
        replace_edited: bool = False,
        workflow_support_only: bool = False,
    ) -> AssistantRefresh:
        """Refresh installed instructions and guide, preserving organization edits.

        Instructions publish as a new version only when the rest of the draft
        equals the published spec. No model, budget, tool or binding is changed.
        A missing or archived assistant is left alone, and so is an archived guide.
        The guide is an ordinary shared skill: refreshing it reaches all agents
        bound to that copy.
        """
        if not PrincipalService.holds(ctx, Perm.ORG_SETTINGS):
            raise AuthorizationError(
                message="Changing the Architect requires organization settings access"
            )
        if not dry_run:
            await organization_assistant_repo.lock_for_install(self.db, ctx.organization_id)
        row = await organization_assistant_repo.get(self.db, ctx.organization_id)
        if row is None:
            return AssistantRefresh(detail="not installed; left alone")
        agent = await self.registry.get(
            ctx, row.agent_id, perm=Perm.AGENTS_EDIT, for_update=not dry_run
        )
        if agent.status == AgentStatus.ARCHIVED.value:
            return AssistantRefresh(detail="archived; left alone")
        draft = AgentSpec.model_validate(agent.draft_spec)
        published = None
        if agent.current_version_id is not None:
            version = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if version is None:
                raise NotFoundError(message="The Architect's published version is missing")
            published = AgentSpec.model_validate(version.spec)
        if workflow_support_only:
            return await self._refresh_workflow_support(
                ctx, agent, draft, published, dry_run=dry_run
            )
        template = _template()
        target = instructions_fingerprint(template.instructions)
        hashes = {instructions_fingerprint(draft.instructions)}
        if published is not None:
            hashes.add(instructions_fingerprint(published.instructions))
        if hashes == {target}:
            plan = LibraryRefresh.CURRENT
        elif replace_edited or hashes <= {target, row.instructions_fingerprint}:
            plan = LibraryRefresh.UPDATE
        else:
            plan = (
                LibraryRefresh.UNTRACKED
                if row.instructions_fingerprint is None
                else LibraryRefresh.EDITED
            )
        if published is not None and (
            draft.model_dump(exclude={"instructions"})
            != published.model_dump(exclude={"instructions"})
        ):
            return AssistantRefresh(
                instructions=plan,
                detail="pending draft changes outside instructions; nothing refreshed, publish or discard them first",
            )
        guide = skill_library.gallery_get(GUIDE_KEY)
        if guide is None:
            raise NotFoundError(message="The Architect guide is missing from this deployment")
        existing = await skill_repo.get_by_name(
            self.db, guide.name, organization_id=ctx.organization_id
        )
        guide_plan = None
        detail = ""
        if (
            existing is not None
            and existing.id in draft.skill_ids
            and (published is None or existing.id in published.skill_ids)
        ):
            guide_plan = await SkillService(self.db).refresh_gallery(
                ctx, GUIDE_KEY, dry_run=dry_run, replace_edited=replace_edited
            )
            if guide_plan is LibraryRefresh.ARCHIVED:
                detail = "guide archived; left alone until it is restored"
        else:
            detail = "guide missing or detached; binding left alone"
        number = None
        if not dry_run:
            if plan is LibraryRefresh.UPDATE:
                await self.registry.save_draft(
                    ctx,
                    agent.id,
                    draft.model_copy(
                        update={
                            "instructions": template.instructions,
                        }
                    ),
                )
                if published is not None:
                    version = await self.registry.publish(
                        ctx, agent.id, note="Refresh shipped Architect instructions"
                    )
                    number = version.version
                else:
                    in_draft = "instructions refreshed in draft; configure a model and publish in the Builder"
                    detail = f"{detail}; {in_draft}" if detail else in_draft
            if plan in (LibraryRefresh.CURRENT, LibraryRefresh.UPDATE):
                await organization_assistant_repo.update(
                    self.db, row=row, update_data={"instructions_fingerprint": target}
                )
        return AssistantRefresh(
            instructions=plan, guide=guide_plan, published_version=number, detail=detail
        )

    async def _installed(
        self, organization_id: UUID, *, installer: AuthContext | None = None
    ) -> tuple[OrganizationAssistant, Agent]:
        """The assistant's row and agent, installing both if this is the first look."""
        row = await organization_assistant_repo.get(self.db, organization_id)
        if row is None:
            await organization_assistant_repo.lock_for_install(self.db, organization_id)
            row = await organization_assistant_repo.get(self.db, organization_id)
        if row is None:
            installer = installer or await self._installer(organization_id)
            agent = await self._install(installer)
            row = await organization_assistant_repo.create(
                self.db,
                organization_id=organization_id,
                agent_id=agent.id,
                mark_path=agent.avatar_url,
                instructions_fingerprint=instructions_fingerprint(_template().instructions),
            )
            return row, agent
        agent = await agent_repo.get(self.db, row.agent_id, organization_id=organization_id)
        if agent is None:  # pragma: no cover - the row cascades with its agent
            raise NotFoundError(message="The assistant's agent is gone")
        return row, agent

    async def _refresh_workflow_support(
        self,
        ctx: AuthContext,
        agent: Agent,
        draft: AgentSpec,
        published: AgentSpec | None,
        *,
        dry_run: bool,
    ) -> AssistantRefresh:
        """Add shipped workflow support while retaining unrelated draft edits."""
        if dry_run:
            return AssistantRefresh(
                instructions=LibraryRefresh.UPDATE,
                detail="add workflow guidance and skills; preserve other published settings and pending draft changes",
            )
        skills = await self.registry.template_skills(
            ctx,
            replace(_template(), skills=("software/workflow-builder", "software/virtual-tables")),
        )

        async def upgraded(spec: AgentSpec) -> AgentSpec:
            current = await self.registry.with_assistant_guidance(agent, spec)
            return current.model_copy(
                update={
                    "skill_ids": list(
                        dict.fromkeys([*spec.skill_ids, *(skill.id for skill in skills)])
                    )
                }
            )

        new_draft = await upgraded(draft)
        number = None
        if published is not None:
            current = await upgraded(published)
            if current != published:
                await self.registry.save_draft(ctx, agent.id, current)
                version = await self.registry.publish(
                    ctx, agent.id, note="Enable workflow and table building"
                )
                number = version.version
            if new_draft != current and (number is not None or new_draft != draft):
                await self.registry.save_draft(ctx, agent.id, new_draft)
        elif new_draft != draft:
            await self.registry.save_draft(ctx, agent.id, new_draft)
        return AssistantRefresh(
            instructions=LibraryRefresh.UPDATE
            if number is not None or new_draft != draft
            else LibraryRefresh.CURRENT,
            published_version=number,
            detail="workflow guidance and skills updated; other draft changes preserved",
        )

    async def _install(self, installer: AuthContext) -> Agent:
        template = _template()
        organization_id = installer.organization_id
        name = template.name
        if await agent_repo.get_by_slug(self.db, slugify(name), organization_id=organization_id):
            # Somebody already has an agent by that name; the assistant takes the
            # next free one rather than failing to exist.
            name = _fallback_name(template)
        # Its skills - this platform's good practice for building agents (#2069) -
        # installed from the gallery the way a template install installs them.
        skills = await self.registry.template_skills(installer, template)
        capabilities = agent_templates.for_this_deployment(template.capabilities)
        # Files and code - reading a pasted agent, running it - where the
        # deployment has a sandbox to give it. Not in the template: bound there, an
        # organization with none could never publish its assistant (#2069, #2070).
        if await SandboxConnectionService(self.db).ensure_local_connection(organization_id):
            capabilities = [binding for binding in capabilities if binding["id"] != "sandbox"]
            capabilities.append(
                {"id": "sandbox", "config": {"backend": "service", "include_execute": True}}
            )
        spec = AgentSpec(
            name=name,
            description=template.description,
            instructions=template.instructions,
            capabilities=capabilities,
            mcp_servers=list(template.mcp_servers),
            skill_ids=[skill.id for skill in skills],
            budget=(
                BudgetSpec(monthly_usd=template.budget_usd)
                if template.budget_usd is not None
                else None
            ),
            starters=list(template.starters),
        )
        # No model here: `_publish_when_possible` picks one, and keeps a model it
        # finds in the draft as somebody's deliberate choice (#2483).
        agent = await self.registry.create(
            installer, spec, visibility=Visibility.ORG, choose_model=False
        )
        from app.services.agent_defaults import baseline

        await agent_repo.update(
            self.db,
            agent=agent,
            update_data={
                "shipped_template": baseline(
                    TEMPLATE_KEY, AgentSpec.model_validate(agent.draft_spec)
                ),
            },
        )
        return agent

    async def _publish_when_possible(self, installer: AuthContext, agent: Agent) -> Agent:
        """Publish the draft on the organization's first chat model, once it has one.

        A text-to-speech or embedding profile is not one (#2487), and neither is a
        profile whose key was deleted (#2478): publish refuses both, so the
        assistant waits for a model it can run on. Nor is a ChatGPT sign-in
        (#2535), or a profile that falls back to one (#2545): it is one person's
        subscription, and the assistant serves the whole organization, so the
        assistant waits for a model the organization can share.

        A model already in the draft is somebody's deliberate choice and is kept,
        but published here only on the same terms: this runs for whoever opens
        the console next, so a sign-in in the draft, or a model that falls back
        to one, waits for somebody who may change the organization's settings to
        publish it in the Builder.
        """
        profiles = await credential_repo.list_profiles(
            self.db, organization_id=installer.organization_id
        )
        by_id = {profile.id: profile for profile in profiles}
        choosable = {
            profile.id: profile for profile in profiles if choosable_for_others(profile, by_id)
        }
        drafted = AgentSpec.model_validate(agent.draft_spec).model_profile_id
        if not choosable or (drafted is not None and drafted not in choosable):
            return agent
        selected = drafted
        if selected is None:
            # Before the lock: this runs on every console open until the
            # assistant publishes, and a scan that finds nothing must not hold it.
            for profile in choosable.values():
                if (
                    not profile.fallback_profile_ids
                    or not await self.registry.model_profile_problems(installer, profile.id)
                ):
                    selected = profile.id
                    break
            else:
                return agent
        agent = await self.registry.get(installer, agent.id, perm=Perm.AGENTS_EDIT, for_update=True)
        spec = AgentSpec.model_validate(agent.draft_spec)
        # A draft changed since it was read - a sign-in picked meanwhile, say -
        # is decided on the next look, from what it holds then.
        if agent.current_version_id is not None or spec.model_profile_id != drafted:
            return agent
        if drafted is None:
            spec = spec.model_copy(update={"model_profile_id": selected})
            agent = await self.registry.save_draft(installer, agent.id, spec)
        elif await self.registry.model_profile_problems(installer, drafted):
            # A deliberately selected model is the author's to replace.
            return agent
        await self.registry.publish(installer, agent.id, note="Installed")
        return await self.registry.get(installer, agent.id)

    async def _installer(self, organization_id: UUID, *, lock_user: bool = False) -> AuthContext:
        """The organization's owner, whom the assistant is installed and published as."""
        owner_id = await member_repo.first_owner_id(
            self.db, organization_id=organization_id, lock_user=lock_user
        )
        if owner_id is None:
            raise NotFoundError(message="This organization has no owner")
        return PrincipalService(self.db).for_provisioning_owner(
            organization_id=organization_id, owner_id=owner_id
        )

    @staticmethod
    def _absent(status: AssistantStatus, *, can_use: bool, can_configure: bool) -> AssistantRead:
        return AssistantRead(
            status=status,
            agent_id=None,
            name=_template().name,
            greeting=None,
            can_use=can_use,
            can_configure=can_configure,
        )

    @staticmethod
    def _read(
        row: OrganizationAssistant, agent: Agent, *, can_use: bool, can_configure: bool
    ) -> AssistantRead:
        status = (
            "disabled"
            if not row.enabled
            else "ready"
            if agent.current_version_id is not None
            else "needs_model"
        )
        return AssistantRead(
            status=status,
            agent_id=agent.id,
            slug=agent.slug,
            name=agent.name,
            named_by_default=agent.name in (_template().name, _fallback_name(_template())),
            greeting=row.greeting,
            avatar_url=agent.avatar_url,
            avatar_color=agent.avatar_color,
            wears_mark=agent.avatar_url is None or agent.avatar_url == row.mark_path,
            can_use=can_use,
            can_configure=can_configure,
        )


def _log_install_failure(exc: AppException, failure: str, *args: object) -> None:
    """Log a step of installing the shipped agents that did not go through.

    A refusal from publish names what the draft is waiting for - a sandbox
    connection, a chat model - and is retried on every console open and every
    bootstrap, so it is one warning line rather than a traceback each time.
    Anything else is a failure and keeps its traceback.
    """
    problems = (exc.details or {}).get("problems") if isinstance(exc, BadRequestError) else None
    if problems:
        logger.warning(
            "%s: it waits to publish - %s",
            failure % args,
            "; ".join(str(problem) for problem in problems),
        )
        return
    logger.error(failure, *args, exc_info=exc)


def _fallback_name(template: agent_templates.AgentTemplate) -> str:
    """The name it installs under where an agent already took the template's handle."""
    return f"{template.name} (AgenticOS)"


def _template() -> agent_templates.AgentTemplate:
    template = agent_templates.get(TEMPLATE_KEY)
    if template is None:  # pragma: no cover - the template ships with the image
        raise NotFoundError(message="The assistant template is missing from this deployment")
    return template
