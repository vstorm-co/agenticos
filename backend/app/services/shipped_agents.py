"""Install and refresh platform agents without taking ownership of people's edits."""

import json
from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.exceptions import ConcurrentChangeError, NotFoundError
from app.core.permissions import Perm
from app.db.models.agent import Agent, AgentStatus
from app.repositories import agent_repo, member_repo, organization_assistant_repo
from app.schemas.agent import ShippedAgentChange, ShippedAgentUpdate
from app.services import agent_templates, skill_library
from app.services.agent_defaults import (
    ARCHITECT,
    FIELDS,
    STARTER,
    baseline,
    digest,
    fingerprint,
    legacy_defaults,
    matches_previous,
    merge_defaults,
    shipped_capabilities,
    template_release,
)
from app.services.agent_registry import AgentRegistryService, slugify
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.context_proposal import ContextProposalService
from app.services.sandbox_connection import SandboxConnectionService
from app.services.skills import SkillService

REVIEW_FIELDS = (
    "instructions",
    "capabilities",
    "mcp_servers",
    "skill_ids",
    "skill_bindings",
    "context_ids",
    "subagents",
    "external_agents",
)


def _managed_spec(spec: AgentSpec, target: AgentSpec) -> AgentSpec:
    baseline = target.model_dump()
    update = {field: baseline[field] for field in REVIEW_FIELDS}
    update["capabilities"] = shipped_capabilities(spec, target)
    return AgentSpec.model_validate({**spec.model_dump(), **update})


def _keep_environment_lifetimes(previous: AgentSpec, updated: AgentSpec) -> AgentSpec:
    # Automatic catalog refreshes cannot extend an existing environment's lifetime.
    # Absence is meaningful: older stored bindings inherit the run-only default.
    existing = {binding.id: binding for binding in previous.capabilities}
    bindings: list[CapabilityBindingSpec] = []
    for binding in updated.capabilities:
        before = existing.get(binding.id)
        if binding.id not in {"browser_use", "computer_use"} or before is None:
            bindings.append(binding)
            continue
        config = dict(binding.config)
        for field in ("session_lifetime", "session_idle_seconds"):
            if field in before.config:
                config[field] = before.config[field]
            else:
                config.pop(field, None)
        bindings.append(binding.model_copy(update={"config": config}))
    return updated.model_copy(update={"capabilities": bindings})


class ShippedAgentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.registry = AgentRegistryService(db)

    async def setup_candidate(self, ctx: Principal, agent_id: UUID | None) -> Agent | None:
        """A setup reply belongs only to the shipped starter or the enabled Architect.

        This grants no draft execution. Ordinary agents, renamed lookalikes and
        archived agents take the normal publication and run checks. A published
        model-independent starter still needs the caller to choose a chat model.
        """
        agent = await agent_repo.get_shipped_starter(self.db, organization_id=ctx.organization_id)
        # An explicit Architect selection is authenticated by the organization row,
        # never by its display name or a client-supplied template marker.
        if agent_id is not None and (agent is None or agent.id != agent_id):
            assistant = await organization_assistant_repo.get(self.db, ctx.organization_id)
            if assistant is None or not assistant.enabled or assistant.agent_id != agent_id:
                return None
            agent = await self.registry.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        if agent is None or (agent_id is not None and agent.id != agent_id):
            return None
        if agent.status == AgentStatus.PUBLISHED.value and agent.current_version_id is not None:
            if agent.shipped_template is None or agent.shipped_template.get("key") != STARTER:
                return None
            version = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if (
                version is None
                or AgentSpec.model_validate(version.spec).model_profile_id is not None
            ):
                return None
        elif agent.status != AgentStatus.DRAFT.value or agent.current_version_id is not None:
            return None
        return await self.registry.get(ctx, agent.id, perm=Perm.AGENTS_RUN)

    @staticmethod
    def may_connect_model(ctx: Principal, agent: Agent) -> bool:
        """Whether this person can give a setup candidate its model themselves.

        The rule the console's setup card offers its connection choices by:
        managing model profiles and editing the agent. The
        Architect is also the organization's assistant, which only `org:settings`
        changes. Everybody else is pointed at an administrator instead.
        """
        if not (
            PrincipalService.holds(ctx, Perm.MODELS_MANAGE)
            and PrincipalService.holds(ctx, Perm.AGENTS_EDIT)
        ):
            return False
        template = agent.shipped_template or {}
        return template.get("key") == STARTER or PrincipalService.holds(ctx, Perm.ORG_SETTINGS)

    async def canonical_starter_spec(self, ctx: Principal) -> AgentSpec:
        """Read deployment-owned starter defaults, without installing or borrowing draft edits."""
        owner = await member_repo.first_owner_id(self.db, organization_id=ctx.organization_id)
        if owner is None:
            raise NotFoundError(message="This organization has no owner")
        canonical_context = PrincipalService(self.db).for_provisioning_owner(
            organization_id=ctx.organization_id, owner_id=owner
        )
        return await self._target(canonical_context, self._template(STARTER), prepare=False)

    async def ensure_skills(self, organization_id: UUID) -> None:
        """Seed deployment-owned know-how without borrowing the current member's rights."""
        await organization_assistant_repo.lock_for_install(self.db, organization_id)
        owner = await member_repo.first_owner_id(self.db, organization_id=organization_id)
        if owner is None:
            raise NotFoundError(message="This organization has no owner")
        await SkillService(self.db).synchronize_library(
            PrincipalService(self.db).for_provisioning_owner(
                organization_id=organization_id, owner_id=owner
            )
        )

    async def installed_starter(self, ctx: Principal) -> Agent | None:
        """Find the starter by provenance or its legacy slug, without changing it."""
        agent = await agent_repo.get_shipped_starter(self.db, organization_id=ctx.organization_id)
        if agent is not None:
            return agent
        template = self._template(STARTER)
        return await agent_repo.get_by_slug(
            self.db, slugify(template.name), organization_id=ctx.organization_id
        )

    async def starter(self, ctx: Principal) -> Agent:
        """Install or refresh the starter as the provisioning owner."""
        return await self.install_or_refresh_starter(ctx, await self.installed_starter(ctx))

    async def install_or_refresh_starter(self, ctx: Principal, agent: Agent | None) -> Agent:
        """Use the same starter the caller looked up under the installation lock."""
        if agent is None:
            installed = await self.registry.install_template(ctx, STARTER)
            agent = await self.registry.get(ctx, installed.agent_id, perm=Perm.AGENTS_EDIT)
        return await self.refresh(ctx, agent, STARTER)

    async def refresh(
        self,
        ctx: Principal,
        agent: Agent,
        key: str,
        *,
        legacy_instructions_fingerprint: str | None = None,
    ) -> Agent:
        """Publish refreshed defaults, preserving even unpublished model/settings edits.

        The published spec and draft are merged independently. A publication uses
        only the old published settings; a pending model/budget edit remains a draft.
        The date of the agent's last edit stays, whatever the refresh changes.
        The caller owns the organization install lock and a savepoint.
        """
        if agent.organization_id != ctx.organization_id:
            raise NotFoundError(message="Agent not found", details={"agent_id": agent.id})
        if agent.status == AgentStatus.ARCHIVED.value:
            return agent
        template = self._template(key)
        container_workspace = await SandboxConnectionService(self.db).can_provide(
            ctx.organization_id
        )
        release = template_release(
            key,
            AgentSpec(
                name=template.name,
                capabilities=agent_templates.for_this_deployment(
                    template.capabilities, container_workspace=container_workspace
                ),
            ).model_dump_json(include={"capabilities"}),
        )
        if agent.shipped_template is not None and agent.shipped_template.get("release") == release:
            return agent
        agent = await self.registry.get(ctx, agent.id, perm=Perm.AGENTS_EDIT, for_update=True)
        if agent.shipped_template is not None and agent.shipped_template.get("release") == release:
            return agent
        edited_at = agent.updated_at
        draft = AgentSpec.model_validate(agent.draft_spec)
        previous = agent.shipped_template
        if previous is None:
            previous = await self._legacy_baseline(
                ctx,
                draft,
                key,
                legacy_instructions_fingerprint=legacy_instructions_fingerprint,
                container_workspace=container_workspace,
            )
            if previous is None:
                return agent
        if previous.get("key") != key:
            return agent
        target = await self._target(ctx, template, container_workspace=container_workspace)
        new_draft = _keep_environment_lifetimes(draft, merge_defaults(draft, target, previous))
        new_published: AgentSpec | None = None
        if agent.current_version_id is not None:
            version = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if version is None:
                raise NotFoundError(message="The shipped agent's published version is missing")
            published = AgentSpec.model_validate(version.spec)
            if key == STARTER and published.model_profile_id is None:
                # RUN-only model choices cannot republish shared configuration. A builder
                # may select an organization model and publish a normal version later.
                return agent
            new_published = _keep_environment_lifetimes(
                published, merge_defaults(published, target, previous)
            )
            # Editing either side of a field protects it on BOTH sides: do not
            # silently update the live prompt while its replacement is being drafted.
            protected = {
                field
                for field in FIELDS
                if not matches_previous(draft, field, previous)
                or not matches_previous(published, field, previous)
            }
            new_draft = AgentSpec.model_validate(
                {
                    **new_draft.model_dump(),
                    **{field: draft.model_dump()[field] for field in protected},
                }
            )
            new_published = AgentSpec.model_validate(
                {
                    **new_published.model_dump(),
                    **{field: published.model_dump()[field] for field in protected},
                }
            )
            if new_published != published:
                await self.registry.publish_spec(
                    ctx,
                    agent.id,
                    new_published,
                    draft=new_draft,
                    note="Refresh shipped agent defaults",
                )
        if AgentSpec.model_validate(agent.draft_spec) != new_draft:
            await self.registry.save_draft(ctx, agent.id, new_draft)
        delivered = baseline(key, _keep_environment_lifetimes(draft, target))
        for field in FIELDS:
            if fingerprint(new_draft, field) != delivered[field] or (
                new_published is not None and fingerprint(new_published, field) != delivered[field]
            ):
                delivered[field] = previous.get(field, "customized")
        return await agent_repo.save_shipped_template(
            self.db,
            agent=agent,
            shipped_template={**delivered, "release": release},
            edited_at=edited_at,
        )

    @staticmethod
    def reviewable(agent: Agent) -> bool:
        return (
            agent.status != AgentStatus.ARCHIVED.value
            and agent.shipped_template is not None
            and agent.shipped_template.get("key") in {STARTER, ARCHITECT}
        )

    async def review_update(self, ctx: Principal, agent_id: UUID) -> ShippedAgentUpdate:
        agent = await self.registry.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        if not self.reviewable(agent) or not await self.registry.may_publish(ctx, agent):
            raise NotFoundError(message="Shipped agent update not found")
        preview, _, _, _ = await self._review(ctx, agent)
        return preview

    async def apply_update(self, ctx: Principal, agent_id: UUID, expected_revision: str) -> None:
        # Same lock ordering as the automatic refresh.
        await organization_assistant_repo.lock_for_install(self.db, ctx.organization_id)
        agent = await self.registry.get(ctx, agent_id, perm=Perm.AGENTS_EDIT, for_update=True)
        if not self.reviewable(agent) or not await self.registry.may_publish(ctx, agent):
            raise NotFoundError(message="Shipped agent update not found")
        preview, draft, published, target = await self._review(ctx, agent)
        if preview.revision != expected_revision:
            raise ConcurrentChangeError(
                message="The agent or its shipped defaults changed. Review the new diff."
            )
        if not preview.changes:
            return
        if published is not None and any(row.version == "published" for row in preview.changes):
            await self.registry.publish_spec(
                ctx, agent.id, published, draft=draft, note="Apply reviewed shipped defaults"
            )
        else:
            await self.registry.save_draft(ctx, agent.id, draft)
        previous = agent.shipped_template or {}
        delivered = {
            field: fingerprint(target, field)
            for field in FIELDS
            if field in REVIEW_FIELDS and fingerprint(draft, field) == fingerprint(target, field)
        }
        await agent_repo.update(
            self.db, agent=agent, update_data={"shipped_template": {**previous, **delivered}}
        )

    async def _review(
        self, ctx: Principal, agent: Agent
    ) -> tuple[ShippedAgentUpdate, AgentSpec, AgentSpec | None, AgentSpec]:
        marker = agent.shipped_template or {}
        template = self._template(marker["key"])
        target = await self._target(ctx, template, prepare=False)
        draft = AgentSpec.model_validate(agent.draft_spec)
        published = None
        if agent.current_version_id is not None:
            version = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if version is None:
                raise NotFoundError(message="The shipped agent's published version is missing")
            published = AgentSpec.model_validate(version.spec)
        new_draft = _managed_spec(draft, target)
        new_published = _managed_spec(published, target) if published is not None else None
        changes = [
            ShippedAgentChange(
                version=side,
                field=field,
                before=old[field]
                if isinstance(old[field], str)
                else json.dumps(old[field], indent=2, ensure_ascii=False),
                after=new[field]
                if isinstance(new[field], str)
                else json.dumps(new[field], indent=2, ensure_ascii=False),
            )
            for side, source, candidate in (
                ("draft", draft, new_draft),
                ("published", published, new_published),
            )
            if source is not None and candidate is not None
            for old, new in [(source.model_dump(mode="json"), candidate.model_dump(mode="json"))]
            for field in REVIEW_FIELDS
            if old[field] != new[field]
        ]
        revision = digest(
            {
                "agent": str(agent.id),
                "version": str(agent.current_version_id),
                "draft": draft.model_dump(mode="json"),
                "changes": [change.model_dump(mode="json") for change in changes],
            }
        )
        return (
            ShippedAgentUpdate(revision=revision, changes=changes),
            new_draft,
            new_published,
            target,
        )

    async def _target(
        self,
        ctx: Principal,
        template: agent_templates.AgentTemplate,
        *,
        container_workspace: bool | None = None,
        prepare: bool = True,
    ) -> AgentSpec:
        if prepare:
            await self.ensure_skills(ctx.organization_id)
        skills = await self.registry.template_skills(ctx, template, install_missing=prepare)
        if prepare:
            for skill_key in template.skills:
                entry = skill_library.gallery_get(skill_key)
                if entry is not None and any(skill.name == entry.name for skill in skills):
                    await SkillService(self.db).refresh_gallery(ctx, skill_key)
        if container_workspace is None:
            container_workspace = await SandboxConnectionService(self.db).can_provide(
                ctx.organization_id
            )
        capabilities = agent_templates.for_this_deployment(
            template.capabilities, container_workspace=container_workspace
        )
        if template.key == ARCHITECT and (
            await SandboxConnectionService(self.db).ensure_local_connection(ctx.organization_id)
            if prepare
            else container_workspace
        ):
            capabilities = [binding for binding in capabilities if binding["id"] != "sandbox"]
            capabilities.append(
                {"id": "sandbox", "config": {"backend": "service", "include_execute": True}}
            )
        context = await ContextProposalService(self.db).bundled_product_context(
            ctx, synchronize=prepare
        )
        return AgentSpec(
            name=template.name,
            instructions=template.instructions,
            capabilities=capabilities,
            mcp_servers=list(template.mcp_servers),
            skill_ids=[skill.id for skill in skills],
            context_ids=[context.id] if context is not None else [],
            unattended_approval=template.unattended_approval,
            starters=list(template.starters),
        )

    async def _legacy_baseline(
        self,
        ctx: Principal,
        spec: AgentSpec,
        key: str,
        *,
        legacy_instructions_fingerprint: str | None = None,
        container_workspace: bool | None = None,
    ) -> dict[str, str] | None:
        """Recognize historical shipped values; never trust the AgenticOS name alone.

        The Architect's identity comes from organization_assistants. A legacy
        starter must also have an exact shipped prompt. Unrecognized values stay
        protected instead of being treated as a new baseline we may overwrite.
        """
        history = legacy_defaults()[key]
        if key == STARTER and not any(
            row.recognizes_prompt(fingerprint(spec, "instructions")) for row in history
        ):
            return None
        previous = {"key": key, **dict.fromkeys(FIELDS, "customized")}
        if (
            key == ARCHITECT
            and legacy_instructions_fingerprint is not None
            and fingerprint(spec, "instructions") == legacy_instructions_fingerprint
        ):
            previous["instructions"] = legacy_instructions_fingerprint
        template = self._template(key)
        for row in history:
            if row.recognizes_prompt(fingerprint(spec, "instructions")):
                previous["instructions"] = fingerprint(spec, "instructions")
            # Resolve the historical skill list through the same gallery access
            # checks as an install; no cross-tenant ids enter an agent spec.
            skills = await self.registry.template_skills(
                ctx, replace(template, skills=tuple(row.skills)), install_missing=False
            )
            variants = [
                row.capabilities,
                agent_templates.for_this_deployment(
                    tuple(row.capabilities), container_workspace=container_workspace
                ),
            ]
            if key == ARCHITECT:
                variants.append(
                    [
                        *[
                            binding
                            for binding in agent_templates.for_this_deployment(
                                tuple(row.capabilities), container_workspace=container_workspace
                            )
                            if binding["id"] != "sandbox"
                        ],
                        {
                            "id": "sandbox",
                            "config": {"backend": "service", "include_execute": True},
                        },
                    ]
                )
            for capabilities in variants:
                old = AgentSpec(
                    name=spec.name,
                    capabilities=capabilities,
                    mcp_servers=row.mcp_servers,
                    skill_ids=[skill.id for skill in skills],
                    starters=row.starters,
                )
                for field in FIELDS[1:]:
                    if fingerprint(spec, field) == fingerprint(old, field):
                        previous[field] = fingerprint(spec, field)
        return previous

    @staticmethod
    def _template(key: str) -> agent_templates.AgentTemplate:
        template = agent_templates.get(key)
        if template is None:
            raise NotFoundError(
                message="The shipped agent template is missing", details={"key": key}
            )
        return template
