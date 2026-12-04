"""Review recurring work's source ceiling without probing providers or granting actions."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import all_capabilities
from app.agents.mcp import McpSourceIdentity, tool_prefix
from app.agents.spec import AgentSpec, OrgMcpServerRef, PersonalMcpServerRef, PlatformMcpServerRef
from app.core.audit import current_impersonator, record_audit
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.context import ContextFile
from app.db.models.external_agent import ExternalAgent
from app.db.models.knowledge_base import KBScope
from app.db.models.project import Project
from app.db.models.skill import Skill
from app.db.models.virtual_table import VirtualTable
from app.repositories import (
    agent_repo,
    agent_trigger_repo,
    context_repo,
    knowledge_base_repo,
    mcp_connection_repo,
    organization_secret_repo,
    project_repo,
    skill_repo,
    virtual_table_repo,
)
from app.repositories import external_agent as external_repo
from app.schemas.mcp_connection import McpToolRead
from app.schemas.routine_sources import (
    RoutineSourceAccount,
    RoutineSourceConsent,
    RoutineSourceItem,
    RoutineSourceMode,
    RoutineSourcePolicy,
    RoutineSourceReview,
)
from app.services.access import (
    AGENT,
    COLLECTION,
    CONTEXT,
    SECRET,
    SKILL,
    TABLE,
    OwnedResource,
    ResourceType,
    accessible_ids,
)
from app.services.agent_registry import AgentRegistryService
from app.services.collection_access import readable_kb
from app.services.mcp_connection import reviewed_personal_sources
from app.services.project import ProjectService

_TOOLS = TypeAdapter(list[McpToolRead])
# A future spec field is conservatively source-bearing unless deliberately
# excluded here. Publishing instructions or model settings alone may still follow.
_PRESENTATION_FIELDS = frozenset({"show_starters", "skip_document_text_companions"})
_NON_SOURCE_FIELDS = _PRESENTATION_FIELDS | frozenset(
    {
        "name",
        "description",
        "instructions",
        "variables",
        "starters",
        "time_zone",
        "model_profile_id",
        "model_settings",
        "max_steps",
        "output_schema",
        "loop_guard",
        "reviewers",
        "budget",
        "notifications",
        "observability",
    }
)


def spec_fingerprint(spec: AgentSpec) -> str:
    material = spec.model_dump(mode="json", exclude=set(_NON_SOURCE_FIELDS))
    # An empty app-binding field grants nothing new to a pre-version-14 routine.
    if not spec.table_bindings:
        material.pop("table_bindings", None)
    return hashlib.sha256(
        json.dumps(
            material,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def compatible_spec_fingerprints(spec: AgentSpec) -> frozenset[str]:
    """Recognize the three historical encodings of the chat-only starter switch.

    Every other source-bearing value remains in the hashed material. This does
    not admit a changed binding, account, approval policy or capability.
    """
    material = spec.model_dump(mode="json", exclude=set(_NON_SOURCE_FIELDS))
    if not spec.table_bindings:
        material.pop("table_bindings", None)
    return frozenset(
        _fingerprint(value)
        for value in (
            material,
            {**material, "show_starters": True},
            {**material, "show_starters": False},
        )
    )


def _fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def materialized_behavior(
    skills: list[Skill], contexts: list[ContextFile], *, namespace: str = "root"
) -> dict[str, str]:
    result: dict[str, str] = {}
    for skill in skills:
        digest = _fingerprint(
            {
                "name": skill.name,
                "description": skill.description,
                "content": skill.content,
                "resources": sorted((r.name, r.description, r.content) for r in skill.resources),
            }
        )
        result[f"{namespace}:skill:{skill.id}:{digest}"] = digest
    for context in contexts:
        digest = _fingerprint(
            {
                "name": context.name,
                "description": context.description,
                "content": context.content,
                "mode": context.mode,
                "format": context.format,
            }
        )
        result[f"{namespace}:context:{context.id}:{digest}"] = digest
    return result


def _within_behavior(
    current: dict[str, str],
    approved: dict[str, str],
    compatible: Mapping[str, frozenset[str]] | None = None,
) -> bool:
    return all(
        approved.get(key) == value or approved.get(key) in (compatible or {}).get(key, frozenset())
        for key, value in current.items()
    )


def _within_ceiling(
    current: RoutineSourcePolicy,
    approved: RoutineSourcePolicy,
    compatible: Mapping[str, frozenset[str]] | None = None,
) -> bool:
    if (
        approved.behavior is None
        or current.behavior is None
        or not _within_behavior(current.behavior, approved.behavior, compatible)
    ):
        return False
    for now, before in (
        (current.mirage_accounts, approved.mirage_accounts),
        (current.secret_sources, approved.secret_sources),
        (current.channel_sources, approved.channel_sources),
        (current.phone_sources, approved.phone_sources),
        (current.external_sources, approved.external_sources),
    ):
        if any(before.get(key) != value for key, value in now.items()):
            return False
    for key, source in current.mcp_sources.items():
        before = approved.mcp_sources.get(key)
        if (
            before is None
            or source.model_dump(exclude={"tool_ids"}) != before.model_dump(exclude={"tool_ids"})
            or not set(source.tool_ids).issubset(before.tool_ids)
        ):
            return False
    return (
        current.project_id == approved.project_id
        and current.project_hash == approved.project_hash
        and set(current.root_mcp_ids).issubset(approved.root_mcp_ids)
    )


def source_scope(trigger: AgentTrigger) -> str:
    """Reprioritizing work grants no source; changing actor, origin or audience does.

    Local target changes have their separate native grant and live fingerprint.
    """
    fields = (
        "agent_id",
        "environment_id",
        "pinned_version_id",
        "runs_as_creator",
        "event_source",
        "event_config",
        "connection_id",
        "portal_key",
        "provider_target",
        "delivery_mode",
        "answer_to",
        "delivery_conversation_id",
        "teams_conversation_id",
    )
    return hashlib.sha256(
        json.dumps(
            {
                **{name: getattr(trigger, name) for name in fields},
                **({"source_id": str(trigger.source_id)} if trigger.source_id is not None else {}),
                **(
                    {"project_id": str(trigger.project_id)}
                    if trigger.project_id is not None
                    else {}
                ),
            },
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


class RoutineSourcesRequired(AuthorizationError):
    message = "Review this routine's sources before running it again"
    code = "ROUTINE_SOURCES_REVIEW_REQUIRED"


class PlatformRoutineIdentityRequired(RoutineSourcesRequired):
    message = (
        "The AgenticOS platform MCP server requires Run as me. Turn it on or remove "
        "the platform binding from this agent and its delegates."
    )
    code = "ROUTINE_PLATFORM_IDENTITY_REQUIRED"


PLATFORM_NEEDS_CREATOR = "AgenticOS platform MCP (needs Run as me)"
"""How the platform binding is named in a source list while the routine does not run as its creator.

A name, not a sentence: the console puts it inside its own sentence.
"""


def read_policy(value: object) -> RoutineSourcePolicy:
    try:
        return RoutineSourcePolicy.model_validate(value)
    except ValidationError:
        raise RoutineSourcesRequired() from None


def project_fingerprint(project: Project) -> str:
    return hashlib.sha256(
        json.dumps(
            [
                project.backend,
                str(project.sandbox_connection_id),
                str(project.workspace_generation),
                project.runtime,
                str(project.workspace_move_job_id),
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


async def external_fingerprint(db: AsyncSession, agent: ExternalAgent) -> str:
    from app.repositories import organization_secret_repo

    generation = None
    if agent.secret_id is not None:
        generation = await organization_secret_repo.authorization_generation(
            db, agent.secret_id, organization_id=agent.organization_id
        )
        if generation is None:
            raise RoutineSourcesRequired(message="The remote agent's credential is unavailable")
    return hashlib.sha256(
        json.dumps(
            [agent.endpoint_url, agent.card_url, agent.card, str(agent.secret_id), str(generation)],
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


async def require_bound_sources(
    db: AsyncSession, *, organization_id: UUID, policy: RoutineSourcePolicy
) -> None:
    from app.repositories import organization_secret_repo

    for identifier, expected in policy.mirage_accounts.items():
        account = await mcp_connection_repo.get_account(db, identifier)
        if (
            account is None
            or not account.is_enabled
            or account.authorization_generation != expected
        ):
            raise RoutineSourcesRequired()
    for identifier, expected in policy.secret_sources.items():
        if (
            await organization_secret_repo.authorization_generation(
                db, identifier, organization_id=organization_id
            )
            != expected
        ):
            raise RoutineSourcesRequired()
    if policy.channel_sources:
        from app.repositories import agent_exposure_repo, channel_bot_repo
        from app.services.channel_actions import grant_fingerprint

        for identifier, expected in policy.channel_sources.items():
            exposure = await agent_exposure_repo.get(
                db, identifier, organization_id=organization_id
            )
            bot = (
                None
                if exposure is None
                else await channel_bot_repo.get_for_org(
                    db, exposure.channel_bot_id, organization_id=organization_id
                )
            )
            if (
                exposure is None
                or bot is None
                or not exposure.is_active
                or not bot.is_active
                or grant_fingerprint(exposure, bot) != expected
            ):
                raise RoutineSourcesRequired()
    if policy.phone_sources:
        from app.repositories import channel_bot_repo
        from app.repositories import telephony as phone_repo
        from app.services.telephony.policy import endpoint_fingerprint

        for identifier, expected in policy.phone_sources.items():
            endpoint = await phone_repo.endpoint(db, identifier, organization_id=organization_id)
            bot = (
                await channel_bot_repo.get_for_org(
                    db, endpoint.bot_id, organization_id=organization_id
                )
                if endpoint is not None
                else None
            )
            if (
                endpoint is None
                or not endpoint.enabled
                or bot is None
                or not bot.is_active
                or bot.authorization_generation != endpoint.bot_generation
                or endpoint_fingerprint(endpoint, bot) != expected
            ):
                raise RoutineSourcesRequired()
    if policy.project_id is not None:
        project = await project_repo.get(db, policy.project_id, organization_id=organization_id)
        if project is None or project_fingerprint(project) != policy.project_hash:
            raise RoutineSourcesRequired()
    for identifier, expected in policy.external_sources.items():
        source = await external_repo.get(db, identifier, organization_id=organization_id)
        if source is None or await external_fingerprint(db, source) != expected:
            raise RoutineSourcesRequired()

    bindings = list(policy.mcp_sources.items())
    if policy.input_connection_id is not None and policy.input_source is not None:
        bindings.append((policy.input_connection_id, policy.input_source))
    for identifier, expected_account in bindings:
        account = await mcp_connection_repo.get_by_id(db, identifier, fresh=True)
        if (
            account is None
            or not account.is_enabled
            or hashlib.sha256(account.url.encode()).hexdigest() != expected_account.endpoint_hash
            or account.authorization_generation != expected_account.authorization_generation
        ):
            raise RoutineSourcesRequired()


def account_identities(policy: RoutineSourcePolicy) -> dict[UUID, McpSourceIdentity]:
    return {
        identifier: McpSourceIdentity(
            endpoint_hash=source.endpoint_hash,
            authorization_generation=source.authorization_generation,
            tool_prefix=source.tool_prefix,
        )
        for identifier, source in policy.mcp_sources.items()
    }


def _distinct(items: list[RoutineSourceItem]) -> list[RoutineSourceItem]:
    """Each source once, grouped by kind and sorted by name, as the review lists them."""
    unique = {(item.kind, item.id, item.detail): item for item in items}
    return sorted(
        unique.values(), key=lambda item: (item.kind, (item.name or "").lower(), item.id or "")
    )


@dataclass(frozen=True)
class RoutineSourceSnapshot:
    policy: RoutineSourcePolicy
    accounts: list[str]
    unavailable: list[str]
    resources: list[str]
    requires_creator_identity: bool = False
    optional_unavailable: frozenset[str] = frozenset()
    items: list[RoutineSourceItem] = field(default_factory=list)
    behavior_fingerprints: dict[str, str] = field(default_factory=dict)
    compatible_spec_hashes: frozenset[str] = frozenset()
    compatible_behavior: dict[str, frozenset[str]] = field(default_factory=dict)

    def matches_restricted(self, previous: RoutineSourcePolicy) -> bool:
        excluded = {"id", "reviewed_at", "version_id", "spec_hash"}
        return previous.spec_hash in self.compatible_spec_hashes | {
            self.policy.spec_hash
        } and previous.model_dump(exclude=excluded) == self.policy.model_dump(exclude=excluded)

    def token(self) -> str:
        content = self.policy.model_dump(mode="json", exclude={"id", "reviewed_at"})
        content["behavior_fingerprints"] = self.behavior_fingerprints
        return hashlib.sha256(
            json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


class RoutineSourceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.agents = AgentRegistryService(db)

    @staticmethod
    def _human(ctx: AuthContext, trigger: AgentTrigger) -> None:
        if (
            ctx.organization_id != trigger.organization_id
            or ctx.user_id is None
            or ctx.user_id != trigger.created_by_user_id
            or not ctx.acts_in_person
            or current_impersonator() is not None
        ):
            raise AuthorizationError(message="Only the routine's owner can review its sources")

    async def _review(
        self,
        ctx: AuthContext,
        trigger: AgentTrigger,
        *,
        mode: RoutineSourceMode | None = None,
        version_id: UUID | None = None,
    ) -> RoutineSourceSnapshot:
        if mode is None:
            mode = (
                "follow_agent"
                if (trigger.approved_sources or {}).get("mode") == "follow_agent"
                else "restricted"
            )
        pinned = version_id or trigger.pinned_version_id
        if pinned is not None:
            _, spec, version = await self.agents.get_pinned_spec(ctx, trigger.agent_id, pinned)
        else:
            _, spec, version = await self.agents.get_runnable_spec(
                ctx, trigger.agent_id, environment_id=trigger.environment_id
            )
        project_hash = None
        if trigger.project_id is not None:
            project = await ProjectService(self.db).source_for_routine(ctx, trigger.project_id)
            project_hash = project_fingerprint(project)
        sources: dict[UUID, RoutineSourceAccount] = {}
        root_sources: set[UUID] = set()
        names: set[str] = set()
        unavailable: set[str] = set()
        requires_creator_identity = False
        optional_unavailable: set[str] = set()
        specs = [spec]
        spec_namespaces = ["root"]
        seen: set[UUID] = set()
        resources: set[str] = set()
        # The same sources, named: the ids above stay the review's identity.
        items: list[RoutineSourceItem] = []
        delegates: list[UUID] = []
        credentials: set[UUID] = set()
        for current in specs:
            resources.update(
                f"Knowledge · {identifier}" for identifier in current.served_collection_ids
            )
            resources.update(f"Context · {identifier}" for identifier in current.served_context_ids)
            resources.update(f"Skill · {identifier}" for identifier in current.served_skill_ids)
            resources.update(
                f"Capability · {binding.id}" for binding in current.capabilities if binding.enabled
            )
            resources.update(
                f"Table · {grant.table_id} · {'/'.join(operation.value for operation in grant.operations)}"
                for grant in current.table_bindings
            )
            for delegate in current.served_subagents:
                if delegate.agent_version_id in seen:
                    continue
                if len(seen) >= 64:
                    raise RoutineSourcesRequired(
                        message="A routine can review at most 64 delegate versions"
                    )
                seen.add(delegate.agent_version_id)
                # Published parents lend their pinned delegates. Requiring a new
                # direct run grant here would contradict the delegate runner.
                child_agent = await agent_repo.get(
                    self.db, delegate.agent_id, organization_id=ctx.organization_id
                )
                child_version = await agent_repo.get_version(
                    self.db, delegate.agent_version_id, organization_id=ctx.organization_id
                )
                if (
                    child_agent is None
                    or child_agent.status == "archived"
                    or child_version is None
                    or child_version.agent_id != delegate.agent_id
                ):
                    raise RoutineSourcesRequired()
                specs.append(AgentSpec.model_validate(child_version.spec))
                spec_namespaces.append(f"delegate:{delegate.agent_version_id}")
                resources.add(f"Delegate · {delegate.agent_id} · {delegate.agent_version_id}")
                delegates.append(delegate.agent_id)
        from app.agents.capabilities.mirage import MirageConfig, OrganizationAccount
        from app.repositories import channel_bot_repo, organization_secret_repo
        from app.repositories import telephony as phone_repo
        from app.schemas.telephony import PhoneCallsConfig
        from app.services.mcp_connection import account_client_identity
        from app.services.portals import google_oauth
        from app.services.telephony.policy import endpoint_fingerprint

        secret_sources: dict[UUID, UUID] = {}
        mirage_accounts: dict[UUID, UUID] = {}
        from app.core.exceptions import AppException
        from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService

        for candidate in specs:
            for binding in candidate.capabilities:
                if binding.enabled and binding.id in PRODUCTS:
                    try:
                        native_accounts = await IntegrationService(self.db).binding_accounts(
                            PRODUCTS[binding.id],
                            AccountSelection.model_validate(binding.config),
                            ctx,
                        )
                    except AppException:
                        unavailable.add(f"Integration account · {binding.id}")
                    else:
                        for native_account in native_accounts:
                            mirage_accounts[native_account.id] = (
                                native_account.authorization_generation
                            )
                            native_client = account_client_identity(native_account)
                            if native_client is not None:
                                secret_sources[native_client[1]] = native_client[2]
                            resources.add(
                                f"Integration account · {binding.id} · {native_account.label or native_account.name}"
                            )
                    continue
                if not binding.enabled or binding.id != "mirage":
                    continue
                config = MirageConfig.model_validate(binding.config)
                for mount in config.mounts:
                    accounts = []
                    if isinstance(mount.account, OrganizationAccount):
                        account = await mcp_connection_repo.get_account(
                            self.db, mount.account.connection_id
                        )
                        if account is not None and account.organization_id == ctx.organization_id:
                            accounts = [account]
                        else:
                            unavailable.add(f"Terminal account · {mount.account.connection_id}")
                    elif mount.account is not None:
                        accounts = await mcp_connection_repo.list_accounts(
                            self.db, provider=google_oauth.PROVIDER, user_id=ctx.subject_id
                        )
                        accounts = [
                            a
                            for a in accounts
                            if a.account_source_organization_id == ctx.organization_id
                        ]
                        if not accounts:
                            unavailable.add(f"Terminal account · {mount.path}")
                    for account in accounts:
                        client = account_client_identity(account)
                        if client is None or client[0] != ctx.organization_id:
                            unavailable.add(f"Terminal account · {account.id}")
                            continue
                        current_client = await organization_secret_repo.authorization_generation(
                            self.db, client[1], organization_id=ctx.organization_id
                        )
                        if not account.is_enabled or current_client != client[2]:
                            unavailable.add(f"Terminal account · {account.id}")
                            continue
                        mirage_accounts[account.id] = account.authorization_generation
                        secret_sources[client[1]] = client[2]
                        resources.add(f"Terminal account · {account.id}")
                        items.append(
                            RoutineSourceItem(
                                kind="terminal_account",
                                id=str(account.id),
                                name=account.label or account.name,
                            )
                        )
                    for identifier in mount.secrets.values():
                        generation = await organization_secret_repo.authorization_generation(
                            self.db, identifier, organization_id=ctx.organization_id
                        )
                        resources.add(f"Terminal credential · {identifier}")
                        credentials.add(identifier)
                        if generation is None:
                            unavailable.add(f"Terminal credential · {identifier}")
                        else:
                            secret_sources[identifier] = generation
        if len(secret_sources) > 100 or len(mirage_accounts) > 100:
            raise RoutineSourcesRequired()
        phone_sources: dict[UUID, str] = {}
        for candidate in specs:
            for binding in candidate.capabilities:
                if not binding.enabled or binding.id != "phone_calls":
                    continue
                config = PhoneCallsConfig.model_validate(binding.config)
                endpoint = await phone_repo.endpoint(
                    self.db, config.endpoint_id, organization_id=ctx.organization_id
                )
                bot = (
                    await channel_bot_repo.get_for_org(
                        self.db, endpoint.bot_id, organization_id=ctx.organization_id
                    )
                    if endpoint is not None
                    else None
                )
                resources.add(f"Telephone endpoint · {config.endpoint_id}")
                items.append(
                    RoutineSourceItem(
                        kind="phone",
                        id=str(config.endpoint_id),
                        name=None if bot is None else bot.name,
                    )
                )
                if (
                    endpoint is None
                    or not endpoint.enabled
                    or bot is None
                    or not bot.is_active
                    or bot.authorization_generation != endpoint.bot_generation
                ):
                    unavailable.add(f"Telephone endpoint · {config.endpoint_id}")
                else:
                    phone_sources[endpoint.id] = endpoint_fingerprint(endpoint, bot)
        external_sources: dict[UUID, str] = {}
        for ref in (ref for current in specs for ref in current.served_external_agents):
            remote = await external_repo.get(
                self.db, ref.external_agent_id, organization_id=ctx.organization_id
            )
            if remote is None:
                unavailable.add(f"Remote agent · {ref.external_agent_id}")
            else:
                external_sources[remote.id] = await external_fingerprint(self.db, remote)
                resources.add(f"Remote agent · {remote.name} · {remote.id}")
                items.append(
                    RoutineSourceItem(kind="remote_agent", id=str(remote.id), name=remote.name)
                )
        if len(external_sources) > 100:
            raise RoutineSourcesRequired(message="A routine can review at most 100 remote agents")
        required_unavailable = set(unavailable)
        for ref in (ref for current in specs for ref in current.mcp_servers):
            if isinstance(ref, PlatformMcpServerRef):
                resources.add("AgenticOS platform MCP")
                items.append(RoutineSourceItem(kind="platform"))
                if not trigger.runs_as_creator:
                    requires_creator_identity = True
                    unavailable.add(PLATFORM_NEEDS_CREATOR)
                    required_unavailable.add(PLATFORM_NEEDS_CREATOR)
                continue
            if isinstance(ref, OrgMcpServerRef):
                connection = await mcp_connection_repo.get_org_scoped_by_id(
                    self.db,
                    connection_id=ref.connection_id,
                    organization_id=ctx.organization_id,
                    fresh=True,
                )
                accounts = [] if connection is None else [connection]
                identities = {
                    account.id: McpSourceIdentity(
                        endpoint_hash=hashlib.sha256(account.url.encode()).hexdigest(),
                        authorization_generation=account.authorization_generation,
                        tool_prefix=tool_prefix(account.name),
                    )
                    for account in accounts
                }
                missing_name = str(ref.connection_id)
            elif isinstance(ref, PersonalMcpServerRef) and trigger.runs_as_creator:
                accounts = await mcp_connection_repo.list_user_scoped_by_catalog_key(
                    self.db, user_id=ctx.subject_id, catalog_key=ref.catalog_key, fresh=True
                )
                identities = reviewed_personal_sources(ref.catalog_key, accounts)
                missing_name = ref.catalog_key
            else:
                continue
            if not accounts:
                unavailable.add(missing_name)
                optional_unavailable.add(missing_name)
            for account in accounts:
                name = account.label or account.name
                names.add(f"{name} · {account.id}")
                items.append(RoutineSourceItem(kind="mcp_account", id=str(account.id), name=name))
                if not account.is_enabled or account.last_tools is None:
                    unavailable.add(name)
                    optional_unavailable.add(name)
                    continue
                try:
                    tools = _TOOLS.validate_python(account.last_tools)
                    allowed = {
                        tool.name
                        for tool in tools
                        if (
                            (ref.allowed_tools is None or tool.name in ref.allowed_tools)
                            and (
                                account.allowed_tools is None or tool.name in account.allowed_tools
                            )
                        )
                    }
                    previous = sources.get(account.id)
                    if previous is not None:
                        allowed.update(previous.tool_ids)
                    identity = identities[account.id]
                    candidate = RoutineSourceAccount(
                        endpoint_hash=identity.endpoint_hash,
                        authorization_generation=identity.authorization_generation,
                        tool_prefix=identity.tool_prefix,
                        tool_ids=tuple(sorted(allowed)),
                    )
                except ValidationError:
                    unavailable.add(name)
                    optional_unavailable.add(name)
                    continue
                if ref in spec.mcp_servers:
                    root_sources.add(account.id)
                sources[account.id] = candidate
        from app.services.channel_actions import grant_fingerprint, granted_connections

        channel_sources: dict[UUID, str] = {}
        for exposure, bot in (
            await granted_connections(
                self.db, organization_id=ctx.organization_id, agent_id=trigger.agent_id
            )
        ).values():
            resources.add(f"Chat connection · {bot.name}")
            items.append(
                RoutineSourceItem(kind="chat_connection", id=str(exposure.id), name=bot.name)
            )
            channel_sources[exposure.id] = grant_fingerprint(exposure, bot)
        input_source = None
        if trigger.source_id is not None:
            from app.services.event_sources import EventSourceService

            try:
                source = await EventSourceService(self.db).require_use(ctx, trigger.source_id)
            except NotFoundError:
                unavailable.add("event source")
                required_unavailable.add("event source")
            else:
                resources.add(f"Event source · {source.name} · {source.id}")
                items.append(
                    RoutineSourceItem(kind="event_source", id=str(source.id), name=source.name)
                )
        if trigger.connection_id is not None:
            connection = await mcp_connection_repo.get_by_id(
                self.db, trigger.connection_id, fresh=True
            )
            if (
                connection is not None
                and connection.purpose == "account"
                and connection.scope == "org"
            ):
                from app.services.integrations.authority import authorize

                # The input account can differ from all capability accounts above.
                try:
                    await authorize(self.db, connection, ctx)
                except AuthorizationError:
                    connection = None
            if (
                connection is None
                or not (
                    connection.organization_id == ctx.organization_id
                    or (
                        connection.purpose == "account"
                        and connection.user_id == ctx.subject_id
                        and connection.account_source_organization_id == ctx.organization_id
                    )
                )
                or not connection.is_enabled
            ):
                unavailable.add("event source")
                required_unavailable.add("event source")
            else:
                input_source = RoutineSourceAccount(
                    endpoint_hash=hashlib.sha256(connection.url.encode()).hexdigest(),
                    authorization_generation=connection.authorization_generation,
                )
                if connection.purpose == "account":
                    mirage_accounts[connection.id] = connection.authorization_generation
                    input_client = account_client_identity(connection)
                    if input_client is not None:
                        secret_sources[input_client[1]] = input_client[2]
                names.add(f"{connection.label or connection.name} · {connection.id}")
                items.append(
                    RoutineSourceItem(
                        kind="event_source",
                        id=str(connection.id),
                        name=connection.label or connection.name,
                    )
                )
        if len(sources) > 100:
            raise RoutineSourcesRequired(message="A routine can review at most 100 source accounts")
        behavior, compatible_behavior = await self._behavior(ctx, specs, spec_namespaces)
        return RoutineSourceSnapshot(
            behavior_fingerprints=behavior,
            compatible_behavior=compatible_behavior,
            compatible_spec_hashes=compatible_spec_fingerprints(spec),
            policy=RoutineSourcePolicy(
                mode=mode,
                id=uuid4(),
                consented_by=ctx.subject_id,
                reviewed_at=datetime.now(UTC),
                version_id=version,
                scope_hash=source_scope(trigger),
                spec_hash=spec_fingerprint(spec),
                behavior=behavior if mode == "follow_agent" else None,
                project_id=trigger.project_id,
                project_hash=project_hash,
                mcp_sources=sources,
                root_mcp_ids=tuple(sorted(root_sources)),
                external_sources=external_sources,
                phone_sources=phone_sources,
                channel_sources=channel_sources,
                secret_sources=secret_sources,
                mirage_accounts=mirage_accounts,
                input_connection_id=trigger.connection_id if input_source is not None else None,
                input_source=input_source,
            ),
            accounts=sorted(names),
            unavailable=sorted(unavailable),
            resources=sorted(resources),
            requires_creator_identity=requires_creator_identity,
            optional_unavailable=frozenset(optional_unavailable - required_unavailable),
            items=_distinct(
                [
                    *await self._named(
                        ctx,
                        specs,
                        delegates=delegates,
                        credentials=sorted(credentials),
                    ),
                    *items,
                ]
            ),
        )

    async def _behavior(
        self, ctx: AuthContext, specs: list[AgentSpec], namespaces: list[str]
    ) -> tuple[dict[str, str], dict[str, frozenset[str]]]:
        from app.agents.capabilities.context import context_config
        from app.agents.capabilities.subagents import SubagentsConfig
        from app.services.context import ContextService
        from app.services.skills import SkillService

        lists = {
            "capabilities",
            "mcp_servers",
            "skill_ids",
            "skill_bindings",
            "context_ids",
            "collection_ids",
            "table_bindings",
            "subagents",
            "external_agents",
        }
        metadata = {
            "spec_version",
            "name",
            "description",
            "starters",
            "model_profile_id",
            "model_settings",
        }
        result: dict[str, str] = {}
        compatible: dict[str, frozenset[str]] = {}
        for prefix, spec in zip(namespaces, specs, strict=True):
            material = spec.model_dump(mode="json", exclude=lists | metadata | _PRESENTATION_FIELDS)
            key = prefix + ":instructions"
            result[key] = _fingerprint(material)
            compatible[key] = frozenset(
                _fingerprint(value)
                for value in (
                    material,
                    {**material, "show_starters": True},
                    {**material, "show_starters": False},
                )
            )
            dumped = spec.model_dump(mode="json")
            # What a switched-off capability would reach is not behavior a run has.
            served = spec.model_copy(
                update={
                    "collection_ids": spec.served_collection_ids,
                    "subagents": spec.served_subagents,
                    "external_agents": spec.served_external_agents,
                }
            ).model_dump(mode="json", include={"collection_ids", "subagents", "external_agents"})
            dumped.update(served)
            for name in (
                "capabilities",
                "mcp_servers",
                "collection_ids",
                "table_bindings",
                "subagents",
                "external_agents",
            ):
                for value in dumped[name]:
                    if name == "capabilities" and value.get("enabled") is False:
                        continue
                    if name == "mcp_servers" and value.get("allowed_tools") == []:
                        continue
                    fingerprint = _fingerprint(value)
                    result[f"{prefix}:{name}:{fingerprint}"] = fingerprint
            resource_specs = [(prefix, spec)]
            for binding in spec.capabilities:
                if binding.id == "subagents" and binding.enabled:
                    resource_specs.extend(
                        (
                            f"{prefix}:inline:{inline.name}",
                            inline.to_agent_spec(fallback_model_profile_id=spec.model_profile_id),
                        )
                        for inline in SubagentsConfig.model_validate(binding.config).inline
                    )
            for resource_namespace, resource_spec in resource_specs:
                skills = await SkillService(self.db).resolve_for_agent(
                    ctx, resource_spec.served_skill_ids, bindings=resource_spec.skill_bindings
                )
                contexts = await ContextService(self.db).resolve_for_agent(
                    ctx,
                    resource_spec.served_context_ids,
                    config=context_config(resource_spec.capabilities),
                )
                result.update(materialized_behavior(skills, contexts, namespace=resource_namespace))
        return result, compatible

    async def require_behavior(
        self, ctx: AuthContext, trigger: AgentTrigger, policy: RoutineSourcePolicy
    ) -> None:
        if policy.mode != "follow_agent":
            return
        if policy.behavior is None or policy.approved_ceiling is None:
            raise RoutineSourcesRequired()
        try:
            current = await self._review(
                ctx, trigger, mode="follow_agent", version_id=policy.version_id
            )
        except BadRequestError, NotFoundError:
            raise RoutineSourcesRequired() from None
        if not _within_behavior(
            current.behavior_fingerprints, policy.behavior, current.compatible_behavior
        ):
            raise RoutineSourcesRequired()

    async def _named(
        self,
        ctx: AuthContext,
        specs: list[AgentSpec],
        *,
        delegates: list[UUID],
        credentials: list[UUID],
    ) -> list[RoutineSourceItem]:
        """The agent's own sources and its delegates', by name, each read in one query.

        A source that no longer exists, or that the reviewer may not view,
        keeps its id and has no name: running a shared agent does not reveal
        the name of a private skill, table or credential it uses, and never
        another organization's.
        """
        organization_id = ctx.organization_id
        skill_ids = sorted({identifier for spec in specs for identifier in spec.served_skill_ids})
        context_ids = sorted(
            {identifier for spec in specs for identifier in spec.served_context_ids}
        )
        collection_ids = sorted(
            {identifier for spec in specs for identifier in spec.served_collection_ids}
        )
        table_ids = sorted({grant.table_id for spec in specs for grant in spec.table_bindings})
        skills = await self._viewable(
            ctx,
            await skill_repo.get_many(self.db, skill_ids, organization_id=organization_id),
            SKILL,
        )
        contexts = await self._viewable(
            ctx,
            await context_repo.get_many(self.db, context_ids, organization_id=organization_id),
            CONTEXT,
        )
        found_collections = await knowledge_base_repo.get_by_ids(self.db, collection_ids)
        special_scopes = {KBScope.APP.value, KBScope.PERSONAL.value}
        collections = await self._viewable(
            ctx,
            {key: kb for key, kb in found_collections.items() if kb.scope not in special_scopes},
            COLLECTION,
        )
        # App/personal visibility is independent of organization grants and does no I/O.
        for key, kb in found_collections.items():
            if kb.scope in special_scopes and await readable_kb(self.db, ctx, kb):
                collections[key] = kb
        agents = await self._viewable(
            ctx,
            await agent_repo.get_many(self.db, delegates, organization_id=organization_id),
            AGENT,
        )
        secrets = await self._viewable(
            ctx,
            await organization_secret_repo.get_many(
                self.db, credentials, organization_id=organization_id
            ),
            SECRET,
        )
        found_tables: dict[UUID, VirtualTable] = {}
        for table_id in table_ids:
            table = await virtual_table_repo.get_table(
                self.db, table_id, organization_id=organization_id
            )
            if table is not None:
                found_tables[table_id] = table
        tables = await self._viewable(ctx, found_tables, TABLE)
        # A capability this deployment no longer ships keeps its id and no name.
        labels = {definition.id: definition.name for definition in all_capabilities()}
        named: list[RoutineSourceItem] = []
        for spec in specs:
            named.extend(
                RoutineSourceItem(kind="capability", id=binding.id, name=labels.get(binding.id))
                for binding in spec.capabilities
                if binding.enabled
            )
            for grant in spec.table_bindings:
                table = tables.get(grant.table_id)
                named.append(
                    RoutineSourceItem(
                        kind="table",
                        id=str(grant.table_id),
                        name=None if table is None else table.name,
                        detail="/".join(operation.value for operation in grant.operations),
                    )
                )
        for kind, identifiers, found in (
            ("skill", skill_ids, skills),
            ("context", context_ids, contexts),
            ("knowledge", collection_ids, collections),
            ("delegate", delegates, agents),
            ("terminal_credential", credentials, secrets),
        ):
            for identifier in identifiers:
                row = found.get(identifier)
                named.append(
                    RoutineSourceItem(
                        kind=kind,
                        id=str(identifier),
                        name=None if row is None else row.name,
                    )
                )
        return named

    async def _viewable[Row: OwnedResource](
        self, ctx: AuthContext, rows: Mapping[UUID, Row], resource_type: ResourceType
    ) -> dict[UUID, Row]:
        """The rows `ctx` may view, as the resource's own page decides it."""
        allowed = await accessible_ids(
            self.db, ctx, rows.values(), resource_type.view, resource_type=resource_type
        )
        return {identifier: row for identifier, row in rows.items() if row.id in allowed}

    async def initial(
        self, ctx: AuthContext, trigger: AgentTrigger, *, mode: RoutineSourceMode = "restricted"
    ) -> RoutineSourcePolicy:
        """Capture available sources under the chosen policy, never granting new access."""
        review = await self._review(ctx, trigger, mode=mode)
        self._require_available(review)
        return (
            review.policy.model_copy(update={"approved_ceiling": review.policy})
            if mode == "follow_agent"
            else review.policy
        )

    @staticmethod
    def _require_available(review: RoutineSourceSnapshot) -> None:
        unavailable = set(review.unavailable)
        if review.policy.mode == "follow_agent":
            unavailable -= review.optional_unavailable
        if unavailable:
            refusal = (
                PlatformRoutineIdentityRequired
                if review.requires_creator_identity
                else RoutineSourcesRequired
            )
            raise refusal(details={"unavailable_sources": sorted(unavailable)})

    async def snapshot(self, ctx: AuthContext, trigger: AgentTrigger) -> RoutineSourceSnapshot:
        """A single metadata snapshot for a console-owned preset confirmation."""
        self._human(ctx, trigger)
        return await self._review(ctx, trigger)

    async def options(self, ctx: AuthContext, trigger: AgentTrigger) -> RoutineSourceReview:
        review = await self.snapshot(ctx, trigger)
        try:
            previous = RoutineSourcePolicy.model_validate(trigger.approved_sources)
        except ValidationError:
            previous = None
        current = previous is not None and review.matches_restricted(previous)
        if previous is not None and previous.mode == "follow_agent":
            current = (
                previous.approved_ceiling is not None
                and previous.scope_hash == review.policy.scope_hash
                and _within_ceiling(
                    review.policy, previous.approved_ceiling, review.compatible_behavior
                )
            )
        required = set(review.unavailable) - review.optional_unavailable
        return RoutineSourceReview(
            required_unavailable_sources=sorted(required),
            mode=review.policy.mode,
            review_token=review.token(),
            version_id=review.policy.version_id,
            current=current
            and (
                not review.unavailable
                or (
                    review.policy.mode == "follow_agent"
                    and not (set(review.unavailable) - review.optional_unavailable)
                )
            ),
            accounts=review.accounts,
            resources=review.resources,
            unavailable_sources=review.unavailable,
            items=review.items,
        )

    async def replace(
        self, ctx: AuthContext, trigger: AgentTrigger, data: RoutineSourceConsent
    ) -> RoutineSourceReview:
        self._human(ctx, trigger)
        current = await agent_trigger_repo.get_by_id(
            self.db, trigger.id, fresh=True, for_update=True
        )
        if current is None:
            raise RoutineSourcesRequired()
        self._human(ctx, current)
        previous_review = await self._review(ctx, current)
        review = replace(
            previous_review,
            policy=previous_review.policy.model_copy(
                update={
                    "mode": data.mode,
                    "behavior": previous_review.behavior_fingerprints
                    if data.mode == "follow_agent"
                    else None,
                }
            ),
        )
        blocked = set(review.unavailable)
        if data.mode == "follow_agent":
            blocked -= review.optional_unavailable
        if blocked or data.review_token != previous_review.token():
            raise ConflictError(
                message="The routine or its sources changed. Review them again before consenting."
            )
        approved = (
            review.policy.model_copy(update={"approved_ceiling": review.policy})
            if data.mode == "follow_agent"
            else review.policy
        )
        await agent_trigger_repo.update(
            self.db,
            trigger=current,
            update_data={"approved_sources": approved.model_dump(mode="json")},
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="routine.sources_reviewed",
            target_type="agent",
            target_id=str(current.agent_id),
            details={
                "trigger_id": str(current.id),
                "version_id": str(review.policy.version_id),
                "accounts": len(review.policy.mcp_sources),
                "mode": data.mode,
            },
        )
        return await self.options(ctx, current)

    async def require_current(
        self, ctx: AuthContext, trigger: AgentTrigger, *, expected_id: UUID | None
    ) -> RoutineSourcePolicy:
        """Check metadata before opening a provider, preserving the admitted review."""
        policy, refreshed = await self.current(ctx, trigger, expected_id=expected_id)
        if refreshed:
            trigger.approved_sources = policy.model_dump(mode="json")
            await self.db.flush()
        return policy

    async def current(
        self, ctx: AuthContext, trigger: AgentTrigger, *, expected_id: UUID | None
    ) -> tuple[RoutineSourcePolicy, bool]:
        """The admitted review as a fire would use it, and whether it was refreshed.

        Writes nothing, so a read can ask whether the next fire would be admitted.
        A following review whose accounts were reconnected or rotated within its
        approved ceiling comes back refreshed; `require_current` stores that.

        Raises:
            RoutineSourcesRequired: The review is missing, stale or exceeded.
        """
        policy = read_policy(trigger.approved_sources)
        if (
            policy.id != expected_id
            or policy.consented_by != trigger.created_by_user_id
            or policy.scope_hash != source_scope(trigger)
        ):
            raise RoutineSourcesRequired()
        review = await self._review(ctx, trigger)
        self._require_available(review)
        if policy.mode == "follow_agent":
            if policy.approved_ceiling is None or not _within_ceiling(
                review.policy, policy.approved_ceiling, review.compatible_behavior
            ):
                raise RoutineSourcesRequired()
            if (
                policy.input_connection_id != review.policy.input_connection_id
                or policy.input_source != review.policy.input_source
            ):
                raise RoutineSourcesRequired()
            # Refresh only at admission. A parked run retains its own immutable
            # snapshot, so reconnecting or rotating an account cannot retarget it.
            excluded = {"id", "reviewed_at", "version_id", "approved_ceiling"}
            if policy.model_dump(exclude=excluded) == review.policy.model_dump(exclude=excluded):
                return policy, False
            return review.policy.model_copy(
                update={"id": policy.id, "approved_ceiling": policy.approved_ceiling}
            ), True
        if not review.matches_restricted(policy):
            raise RoutineSourcesRequired()
        if policy.spec_hash != review.policy.spec_hash:
            return policy.model_copy(update={"spec_hash": review.policy.spec_hash}), True
        return policy, False
