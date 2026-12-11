"""The platform characterization matrix, `docs/plans/authz/m0/matrices/platform.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module builds the rows a case
needs on the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML. A case pinned
`suspicious` asserts today's behaviour as well: the finding it names is what is
expected to change it, in a separate PR, together with the case.

The matrix collects organization administration and the other platform rules:
members, groups, organization settings, model profiles, onboarding, the change
feed, notifications, usage statistics, memory and the sandbox listing.

P-KEY-NARROW is a key P-ADMIN issues for the scopes a case names (its resource
says which), built through `ApiKeyService.create` and authenticated by
`ApiKeyService.authenticate`, the way the HTTP app and the change-feed socket
build a key's context. A key reaches a service method in this module only
where the route is public; a case that hands a key's context to a service the
public API does not expose says so in its `note`.

No case reaches a model or the network.
"""

import uuid
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal, cast
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select, update

from app.clients.redis import RedisClient
from app.core.audit import current_impersonator, record_audit
from app.core.exceptions import AuthorizationError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.core.security import create_access_token, create_refresh_token, verify_token
from app.db.models.agent import Agent
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.background_job import BackgroundJob
from app.db.models.channel_bot import ChannelBot
from app.db.models.conversation import Conversation
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.group import Group
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.skill import Skill
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus
from app.repositories import (
    deployment_settings_repo,
    discord_role_mapping_repo,
    group_repo,
    user_repo,
)
from app.schemas.change_event import ChangeAction, ChangeEvent, ChangeResource
from app.schemas.model_profile import ModelProfileUpdate
from app.schemas.onboarding import OnboardingScopeUpdate
from app.schemas.portability_operation import BundleUploadStart
from app.schemas.token_pricing import TokenPricing
from app.services import change_feed
from app.services.access import AGENT
from app.services.agent_presence import AgentPresenceService
from app.services.authz import PrincipalService
from app.services.dropbox_authorization import DropboxAuthorizationService
from app.services.dropbox_oauth import DropboxOAuth
from app.services.impersonation import ImpersonationService
from app.services.knowledge_gaps import KnowledgeGapService
from app.services.memory.facade import MemoryService
from app.services.ml.facade import MLService
from app.services.model_profile import ModelProfileService
from app.services.notification_center import NotificationCenterService
from app.services.notifications import NotificationService
from app.services.onboarding import OnboardingService
from app.services.portability.transfers import PortableTransferService
from app.services.pre_confirmation import PreConfirmationService
from app.services.resource_usage import groups_sharing
from app.services.sandbox_workspace import SandboxWorkspaceService
from app.services.session import SessionService
from app.services.shipped_agents import ShippedAgentService
from app.services.skill_versions import SkillVersionService
from app.services.stats import StatsService
from app.services.user import UserService
from tests.dropbox_fake import APP_KEY, APP_SECRET, DropboxAccount
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    Outcome,
    World,
    outcome,
    refused_with,
    session_context,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG
NARROW = "P-KEY-NARROW"
IMPERSONATED = "P-IMPERSONATED"

MATRIX = authz_matrix.load("platform")
SETUPS, case = authz_matrix.registry()


async def _narrow_key(w: World, *scopes: Perm) -> tuple[str, AuthContext]:
    """A key P-ADMIN issues for `scopes`: the raw key, and the context it authenticates as."""
    raw = await w.issue_key("P-ADMIN", list(scopes), name=NARROW)
    return raw, await w.authenticate_key(raw, as_principal=NARROW)


async def _group(w: World) -> Group:
    return await group_repo.create(
        w.db,
        organization_id=w.org_a.id,
        name=f"Dept {uuid.uuid4().hex[:6]}",
        description=None,
        created_by_user_id=w.users["P-OWNER"].id,
    )


async def _directory_mapped_group(w: World, role: str) -> Group:
    """A group a directory mapping places people in with `role`."""
    group = await _group(w)
    w.db.add(
        DirectoryGroupMapping(
            organization_id=w.org_a.id,
            external_group=f"cn={uuid.uuid4().hex[:6]}",
            role=role,
            group_id=group.id,
            created_by_user_id=w.users["P-OWNER"].id,
        )
    )
    await w.db.flush()
    return group


async def _discord_mapped_group(w: World) -> Group:
    """A group a Discord role mapping places people in (with no role of its own)."""
    bot = ChannelBot(
        organization_id=w.org_a.id, platform="discord", name="Guild", token_encrypted="sealed"
    )
    w.db.add(bot)
    await w.db.flush()
    group = await _group(w)
    await discord_role_mapping_repo.create(
        w.db,
        organization_id=w.org_a.id,
        channel_bot_id=bot.id,
        guild_id="G1",
        discord_role_id=f"R{uuid.uuid4().hex[:8]}",
        guild_name="Guild",
        discord_role_name="Staff",
        group_id=group.id,
        role=None,
        created_by_user_id=w.users["P-OWNER"].id,
    )
    return group


def _members_path(w: World) -> str:
    return f"/orgs/{w.org_a.id}/members"


def _org_path(w: World) -> str:
    return f"/orgs/{w.org_a.id}"


def _group_path(w: World, group: Group) -> str:
    return f"/orgs/{w.org_a.id}/groups/{group.id}"


def _mfa_listed(response: httpx.Response) -> object:
    """The member list answered with each member's two-step status, or without it."""
    if not response.is_success:
        return response
    items = response.json()["items"]
    assert items, "the member list is empty"
    included = all(item["totp_enabled"] is not None for item in items)
    return response if included else FILTERED_OUT


async def _conversation(w: World, owner: str) -> Conversation:
    row = Conversation(organization_id=w.org_a.id, user_id=w.users[owner].id, title="Chat")
    w.db.add(row)
    await w.db.flush()
    return row


async def _workflow(w: World, owner: str, visibility: Visibility) -> Workflow:
    row = Workflow(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.users[owner].id,
        created_by_user_id=w.users[owner].id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name=f"Flow {uuid.uuid4().hex[:6]}",
        status=WorkflowStatus.DRAFT.value,
        visibility=visibility.value,
        draft_graph={},
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _notice(
    w: World,
    recipient: str,
    event: NotificationEventType,
    *,
    render_context: dict[str, str] | None = None,
) -> Notification:
    """One inbox row for `recipient` in org A, as `NotificationCenterService.write` leaves it."""
    row = Notification(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        recipient_user_id=w.users[recipient].id,
        event_type=event.value,
        occurrence_id=f"occ-{uuid.uuid4().hex[:8]}",
        summary="Something happened",
        render_context=render_context,
        in_app_visible=True,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _inbox_holds(
    w: World, ctx: AuthContext, target: Notification, *, control: Notification | None = None
) -> object:
    """Whether the caller's inbox lists `target`; a control row has to be there either way."""
    rows, _, _ = await NotificationCenterService(w.db).list_inbox(ctx, after=None, limit=50)
    listed = {row.id for row in rows}
    if control is not None:
        assert control.id in listed, "the control row is missing from the inbox"
    return rows if target.id in listed else FILTERED_OUT


def _event(
    w: World,
    resource: ChangeResource,
    *,
    row_id: UUID | None = None,
    action: ChangeAction = "updated",
    actor: str | None = "P-OWNER",
) -> ChangeEvent:
    return ChangeEvent(
        organization_id=w.org_a.id,
        resource=resource,
        id=row_id,
        action=action,
        surface="console",
        actor_user_id=w.users[actor].id if actor else None,
        actor_name="Ania" if actor else None,
    )


async def _hears(w: World, ctx: AuthContext, event: ChangeEvent) -> Outcome:
    async def heard() -> object:
        return event if await change_feed.visible(w.db, ctx, event) else FILTERED_OUT

    return await outcome(heard)


@case("M-PLT-001")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _listed_members(w.call("P-OWNER", "GET", _members_path(w))))


async def _listed_members(response: Awaitable[httpx.Response]) -> object:
    return _mfa_listed(await response)


@case("M-PLT-002")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _listed_members(w.call("P-MEMBER", "GET", _members_path(w))))


@case("M-PLT-003")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: _listed_members(w.call("P-APP-ADMIN-MEMBER", "GET", _members_path(w)))
    )


@case("M-PLT-004")
async def _(w: World) -> Outcome:
    raw, _ = await _narrow_key(w, Perm.MEMBERS_VIEW, Perm.ORG_SETTINGS)
    return await outcome(
        lambda: _listed_members(w.present(NARROW, raw, "GET", _members_path(w), org=None))
    )


_CUSTOM_LISTING = "/providers/zai/models?base_url=https://8.8.8.8/v1"


@case("M-PLT-005")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-OPERATOR", "GET", _CUSTOM_LISTING))


@case("M-PLT-006")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: w.call("P-BUILDER", "GET", _CUSTOM_LISTING), refused_by="Choose a vault key"
    )


@case("M-PLT-007")
async def _(w: World) -> Outcome:
    group = await _directory_mapped_group(w, OrgRoleName.ADMIN.value)
    return await outcome(lambda: w.call("P-ADMIN", "DELETE", _group_path(w, group)))


@case("M-PLT-008")
async def _(w: World) -> Outcome:
    group = await _directory_mapped_group(w, OrgRoleName.ADMIN.value)
    return await outcome(lambda: w.call("P-OWNER", "DELETE", _group_path(w, group)))


@case("M-PLT-009")
async def _(w: World) -> Outcome:
    group = await _discord_mapped_group(w)
    raw, _ = await _narrow_key(w, Perm.MEMBERS_MANAGE)
    return await outcome(lambda: w.present(NARROW, raw, "DELETE", _group_path(w, group), org=None))


@case("M-PLT-010")
async def _(w: World) -> Outcome:
    group = await _discord_mapped_group(w)
    return await outcome(lambda: w.call("P-OWNER", "DELETE", _group_path(w, group)))


@case("M-PLT-011")
async def _(w: World) -> Outcome:
    group = await _group(w)
    return await outcome(lambda: w.call("P-APP-ADMIN-NON-MEMBER", "DELETE", _group_path(w, group)))


@case("M-PLT-012")
async def _(w: World) -> Outcome:
    group = await _group(w)
    return await outcome(lambda: w.call("P-APP-ADMIN-MEMBER", "DELETE", _group_path(w, group)))


@case("M-PLT-013")
async def _(w: World) -> Outcome:
    body = {"name": f"Dept {uuid.uuid4().hex[:6]}"}
    return await outcome(
        lambda: w.call("P-APP-ADMIN-MEMBER", "POST", f"/orgs/{w.org_a.id}/groups", json=body)
    )


@case("M-PLT-014")
async def _(w: World) -> Outcome:
    body = {"name": f"Dept {uuid.uuid4().hex[:6]}"}
    return await outcome(
        lambda: w.call("P-APP-ADMIN-NON-MEMBER", "POST", f"/orgs/{w.org_a.id}/groups", json=body)
    )


@case("M-PLT-015")
async def _(w: World) -> Outcome:
    body = {"public_live_data": True}
    return await outcome(lambda: w.call("P-OWNER", "PATCH", _org_path(w), json=body))


@case("M-PLT-016")
async def _(w: World) -> Outcome:
    token = await w.impersonate(target="P-OWNER")
    body = {"public_live_data": True}
    return await outcome(lambda: w.present(IMPERSONATED, token, "PATCH", _org_path(w), json=body))


@case("M-PLT-017")
async def _(w: World) -> Outcome:
    token = await w.impersonate(target="P-OWNER")
    body = {"public_live_data": False}
    return await outcome(lambda: w.present(IMPERSONATED, token, "PATCH", _org_path(w), json=body))


async def _signed_in_with_second_factor(w: World, principal: str) -> str:
    """An access token bound to a session that passed two-step verification."""
    user_id = w.users[principal].id
    session = await SessionService(w.db).create_session(
        user_id=user_id, refresh_token=f"rt-{uuid.uuid4().hex}", signed_in=True, mfa_method="totp"
    )
    return create_access_token(str(user_id), sid=str(session.id))


async def _require_mfa(w: World, response: Awaitable[httpx.Response]) -> Outcome:
    """The policy edit's answer. The refusal for a missing second factor is a 403 with its own
    code, MFA_REQUIRED, which the harness has no outcome for; it is read as a refusal here,
    and only when it names the policy editor, so another second-factor demand cannot pass."""
    reply = await response
    if reply.status_code == 403 and reply.json()["error"]["code"] == "MFA_REQUIRED":
        assert reply.json()["error"]["details"]["reason"] == "mfa_policy_editor", reply.text
        return "authorization_error"

    async def answered() -> httpx.Response:
        return reply

    return await outcome(answered)


_REQUIRE_MFA = {"require_mfa": True}


@case("M-PLT-018")
async def _(w: World) -> Outcome:
    token = await _signed_in_with_second_factor(w, "P-OWNER")
    return await _require_mfa(
        w, w.present("P-OWNER", token, "PATCH", _org_path(w), json=_REQUIRE_MFA)
    )


@case("M-PLT-019")
async def _(w: World) -> Outcome:
    return await _require_mfa(w, w.call("P-OWNER", "PATCH", _org_path(w), json=_REQUIRE_MFA))


@case("M-PLT-020")
async def _(w: World) -> Outcome:
    raw, _ = await _narrow_key(w, Perm.ORG_SETTINGS)
    return await _require_mfa(
        w, w.present(NARROW, raw, "PATCH", _org_path(w), json=_REQUIRE_MFA, org=None)
    )


@case("M-PLT-021")
async def _(w: World) -> Outcome:
    token = await w.impersonate(target="P-OWNER")
    return await _require_mfa(
        w, w.present(IMPERSONATED, token, "PATCH", _org_path(w), json=_REQUIRE_MFA)
    )


def _heard_with_actor(heard: ChangeEvent, sent: ChangeEvent) -> object:
    return heard if heard == sent else FILTERED_OUT


@case("M-PLT-022")
async def _(w: World) -> Outcome:
    _, ctx = await _narrow_key(w, Perm.AGENTS_VIEW)
    sent = _event(w, "member", row_id=w.users["P-MEMBER"].id)
    return await outcome(lambda: _as_heard(ctx, sent))


async def _as_heard(ctx: AuthContext, sent: ChangeEvent) -> object:
    return _heard_with_actor(change_feed.as_heard(ctx, sent), sent)


@case("M-PLT-023")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    sent = _event(w, "member", row_id=w.users["P-MEMBER"].id)
    return await outcome(lambda: _as_heard(ctx, sent))


@case("M-PLT-024")
async def _(w: World) -> Outcome:
    conversation = await _conversation(w, "P-MEMBER")
    ctx = await w.ctx("P-MEMBER")
    return await _hears(w, ctx, _event(w, "conversation", row_id=conversation.id, actor=None))


@case("M-PLT-025")
async def _(w: World) -> Outcome:
    conversation = await _conversation(w, "P-MEMBER")
    ctx = await w.key_context("P-KEY-FULL")
    return await _hears(w, ctx, _event(w, "conversation", row_id=conversation.id, actor=None))


@case("M-PLT-026")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    return await _hears(w, ctx, _event(w, "notification", actor="P-OWNER"))


@case("M-PLT-027")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    return await _hears(w, ctx, _event(w, "notification", actor="P-MEMBER"))


@case("M-PLT-028")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    return await _hears(w, ctx, _event(w, "invitation", row_id=uuid.uuid4()))


@case("M-PLT-029")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-ADMIN")
    return await _hears(w, ctx, _event(w, "invitation", row_id=uuid.uuid4()))


@case("M-PLT-030")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    return await _hears(w, ctx, _event(w, "agent", row_id=uuid.uuid4(), action="deleted"))


@case("M-PLT-031")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    event = _event(w, "agent", row_id=uuid.uuid4(), action="deleted", actor="P-MEMBER")
    return await _hears(w, ctx, event)


@case("M-PLT-032")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-ADMIN")
    return await _hears(w, ctx, _event(w, "agent", row_id=uuid.uuid4(), action="deleted"))


@case("M-PLT-033")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-MEMBER")
    return await _hears(w, ctx, _event(w, "knowledge_gap", row_id=uuid.uuid4()))


@case("M-PLT-034")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-BUILDER")
    return await _hears(w, ctx, _event(w, "knowledge_gap", row_id=uuid.uuid4()))


@case("M-PLT-035")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-OPERATOR")
    return await _hears(w, ctx, _event(w, "channel", row_id=uuid.uuid4()))


@case("M-PLT-036")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-ADMIN")
    return await _hears(w, ctx, _event(w, "channel", row_id=uuid.uuid4()))


async def _skill_people(w: World, ctx: AuthContext) -> Outcome:
    owner = w.users["P-OWNER"].id

    async def people() -> object:
        named = await SkillVersionService(w.db).people(ctx, [owner])
        return named if owner in named else FILTERED_OUT

    return await outcome(people)


@case("M-PLT-037")
async def _(w: World) -> Outcome:
    return await _skill_people(w, await w.ctx("P-MEMBER"))


@case("M-PLT-038")
async def _(w: World) -> Outcome:
    _, ctx = await _narrow_key(w, Perm.SKILLS_VIEW)
    return await _skill_people(w, ctx)


async def _shared_group_names(w: World, ctx: AuthContext, agent_id: UUID) -> Outcome:
    async def names() -> object:
        shared = await groups_sharing(w.db, ctx, resource_type=AGENT, resource_ids=[agent_id])
        return shared if shared[agent_id] else FILTERED_OUT

    return await outcome(names)


@case("M-PLT-039")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT.key, agent.id, ["P-MEMBER"], GrantLevel.READ)
    return await _shared_group_names(w, await w.ctx("P-MEMBER"), agent.id)


@case("M-PLT-040")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT.key, agent.id, ["P-MEMBER"], GrantLevel.READ)
    _, ctx = await _narrow_key(w, Perm.AGENTS_VIEW)
    return await _shared_group_names(w, ctx, agent.id)


async def _filtered_ml_calls(w: World, principal: str) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: MLService(w.db).call_records(
            ctx, service=None, skip=0, limit=10, agent_id=uuid.uuid4()
        )
    )


@case("M-PLT-041")
async def _(w: World) -> Outcome:
    return await _filtered_ml_calls(w, "P-MEMBER")


@case("M-PLT-042")
async def _(w: World) -> Outcome:
    return await _filtered_ml_calls(w, "P-OPERATOR")


_PRICES = TokenPricing(input=Decimal(1), output=Decimal(2))


async def _create_priced_profile(w: World, principal: str) -> Outcome:
    assert w.model_profile_a is not None
    secret_id = w.model_profile_a.secret_id
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: ModelProfileService(w.db).create_profile(
            ctx,
            label=f"Priced {uuid.uuid4().hex[:6]}",
            provider="openai",
            model="gpt-4o",
            secret_id=secret_id,
            custom_pricing=_PRICES,
        )
    )


@case("M-PLT-043")
async def _(w: World) -> Outcome:
    return await _create_priced_profile(w, "P-BUILDER")


@case("M-PLT-044")
async def _(w: World) -> Outcome:
    return await _create_priced_profile(w, "P-ADMIN")


@case("M-PLT-045")
async def _(w: World) -> Outcome:
    assert w.model_profile_a is not None
    profile_id = w.model_profile_a.id
    ctx = await w.ctx("P-BUILDER")
    changes = ModelProfileUpdate(custom_pricing=_PRICES)
    return await outcome(lambda: ModelProfileService(w.db).update_profile(ctx, profile_id, changes))


@case("M-PLT-046")
async def _(w: World) -> Outcome:
    assert w.model_profile_a is not None
    profile_id = w.model_profile_a.id
    ctx = await w.ctx("P-BUILDER")
    changes = ModelProfileUpdate(label=f"Renamed {uuid.uuid4().hex[:6]}")
    return await outcome(lambda: ModelProfileService(w.db).update_profile(ctx, profile_id, changes))


async def _prepare(w: World, principal: str) -> Outcome:
    assert w.model_profile_a is not None
    profile_id = w.model_profile_a.id
    # Every organization has AgenticOS as a draft before anyone prepares it; installing it
    # creates a platform skill, which only an administrator who edits shipped assistants may.
    await ShippedAgentService(w.db).starter(await w.setup_ctx("P-OWNER"))
    ctx = await w.ctx(principal)

    async def prepare() -> object:
        try:
            return await OnboardingService(w.db).prepare(ctx, profile_id)
        except AuthorizationError as refusal:
            # With AgenticOS installed, later checks refuse a Member too; only the gate says this.
            assert "cannot prepare an agent" in refusal.message, refusal.message
            raise

    return await outcome(prepare)


@case("M-PLT-047")
async def _(w: World) -> Outcome:
    return await _prepare(w, "P-MEMBER")


@case("M-PLT-048")
async def _(w: World) -> Outcome:
    return await _prepare(w, "P-BUILDER")


_FINISH = OnboardingScopeUpdate(completed=True)


async def _finish_scope(
    w: World, ctx: AuthContext, scope: Literal["organization", "deployment"]
) -> Outcome:
    return await outcome(lambda: OnboardingService(w.db).update_scope(ctx, scope, _FINISH))


@case("M-PLT-049")
async def _(w: World) -> Outcome:
    return await _finish_scope(w, await w.ctx("P-OWNER"), "organization")


@case("M-PLT-050")
async def _(w: World) -> Outcome:
    return await _finish_scope(w, await w.ctx("P-MEMBER"), "organization")


@case("M-PLT-051")
async def _(w: World) -> Outcome:
    _, ctx = await _narrow_key(w, Perm.ORG_SETTINGS)
    return await _finish_scope(w, ctx, "organization")


@case("M-PLT-052")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-ADMIN")
    await w.set_role("P-ADMIN", OrgRoleName.MEMBER)
    return await _finish_scope(w, ctx, "organization")


@case("M-PLT-053")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-ADMIN")
    await w.remove("P-ADMIN")
    return await _finish_scope(w, ctx, "organization")


@case("M-PLT-054")
async def _(w: World) -> Outcome:
    return await _finish_scope(w, await w.ctx("P-OWNER"), "deployment")


@case("M-PLT-055")
async def _(w: World) -> Outcome:
    return await _finish_scope(w, await w.ctx("P-APP-ADMIN-MEMBER"), "deployment")


async def _preview(w: World, principal: str) -> Outcome:
    ctx = await w.ctx(principal)
    teammate = w.users["P-MEMBER"].id
    return await outcome(lambda: OnboardingService(w.db).preview_member(ctx, teammate))


@case("M-PLT-056")
async def _(w: World) -> Outcome:
    return await _preview(w, "P-ADMIN")


@case("M-PLT-057")
async def _(w: World) -> Outcome:
    return await _preview(w, "P-BUILDER")


async def _start_upload(w: World, principal: str) -> Outcome:
    ctx = await w.ctx(principal)
    ticket = BundleUploadStart(request_id=uuid.uuid4(), filename="agents.zip", size_bytes=10)
    return await outcome(lambda: PortableTransferService(w.db).start_upload(ctx, ticket))


@case("M-PLT-058")
async def _(w: World) -> Outcome:
    return await _start_upload(w, "P-OPERATOR")


@case("M-PLT-059")
async def _(w: World) -> Outcome:
    return await _start_upload(w, "P-MEMBER")


async def _usage(w: World, principal: str, scope: Literal["org", "own"]) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: StatsService(w.db).usage(ctx, scope=scope))


@case("M-PLT-060")
async def _(w: World) -> Outcome:
    return await _usage(w, "P-MEMBER", "org")


@case("M-PLT-061")
async def _(w: World) -> Outcome:
    return await _usage(w, "P-OPERATOR", "org")


@case("M-PLT-062")
async def _(w: World) -> Outcome:
    return await _usage(w, "P-MEMBER", "own")


@case("M-PLT-063")
async def _(w: World) -> Outcome:
    hidden = await _workflow(w, "P-OWNER", PRIVATE)
    own = await _workflow(w, "P-MEMBER", PRIVATE)
    notice = await _notice(
        w,
        "P-MEMBER",
        NotificationEventType.WORKFLOW_LOG_ALERT,
        render_context={"workflow_id": str(hidden.id)},
    )
    control = await _notice(
        w,
        "P-MEMBER",
        NotificationEventType.WORKFLOW_LOG_ALERT,
        render_context={"workflow_id": str(own.id)},
    )
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: _inbox_holds(w, ctx, notice, control=control))


@case("M-PLT-064")
async def _(w: World) -> Outcome:
    gone = {"workflow_id": str(uuid.uuid4())}
    notice = await _notice(
        w, "P-APP-ADMIN-MEMBER", NotificationEventType.WORKFLOW_LOG_ALERT, render_context=gone
    )
    member_notice = await _notice(
        w, "P-MEMBER", NotificationEventType.WORKFLOW_LOG_ALERT, render_context=gone
    )
    member_ctx = await w.setup_ctx("P-MEMBER")
    assert await outcome(lambda: _inbox_holds(w, member_ctx, member_notice)) == "filtered_out"
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    return await outcome(lambda: _inbox_holds(w, ctx, notice))


@case("M-PLT-065")
async def _(w: World) -> Outcome:
    notice = await _notice(w, "P-ADMIN", NotificationEventType.SECURITY_EVENT)
    hidden = await _notice(w, "P-ADMIN", NotificationEventType.USAGE_REPORT)
    _, ctx = await _narrow_key(w, Perm.AGENTS_VIEW)
    held = await outcome(lambda: _inbox_holds(w, ctx, notice))
    assert await outcome(lambda: _inbox_holds(w, ctx, hidden)) == "filtered_out"
    return held


@case("M-PLT-066")
async def _(w: World) -> Outcome:
    notice = await _notice(w, "P-MEMBER", NotificationEventType.SECURITY_EVENT)
    control = await _notice(w, "P-MEMBER", NotificationEventType.BUDGET_EXCEEDED)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: _inbox_holds(w, ctx, notice, control=control))


async def _skill(w: World, owner: str, visibility: Visibility) -> Skill:
    row = Skill(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.users[owner].id,
        visibility=visibility.value,
        name=f"skill-{uuid.uuid4().hex[:6]}",
        description="A skill",
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _owner_hears_name(w: World, skill: Skill) -> Outcome:
    """P-MEMBER owns the agent that reads `skill`; whether the notice they get names it."""
    agent = await w.agent("P-MEMBER", PRIVATE)
    w.as_user("P-MEMBER")
    await NotificationService(w.db).shared_change_applied(
        agent=agent, kind="skill", resource=skill, occurrence=uuid.uuid4().hex, actor_user_id=None
    )
    found = await w.db.execute(
        select(Notification).where(
            Notification.recipient_user_id == w.users["P-MEMBER"].id,
            Notification.event_type == NotificationEventType.SHARED_CHANGE_APPLIED.value,
        )
    )
    notice = found.scalar_one()
    return "allowed" if skill.name in notice.summary else "filtered_out"


@case("M-PLT-067")
async def _(w: World) -> Outcome:
    return await _owner_hears_name(w, await _skill(w, "P-OWNER", PRIVATE))


@case("M-PLT-068")
async def _(w: World) -> Outcome:
    return await _owner_hears_name(w, await _skill(w, "P-OWNER", ORG))


@case("M-PLT-069")
async def _(w: World) -> Outcome:
    return await _owner_hears_name(w, await _skill(w, "P-MEMBER", PRIVATE))


async def _private_conversation_workspace(w: World) -> AgentWorkspace:
    """A workspace of P-MEMBER's private conversation, as a run of theirs keeps it."""
    agent = await w.agent("P-MEMBER", PRIVATE)
    conversation = await _conversation(w, "P-MEMBER")
    row = AgentWorkspace(
        organization_id=w.org_a.id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        scope="conversation",
        scope_key=uuid.uuid4().hex,
        backend="state",
        files={},
        last_used_at=datetime.now(UTC),
    )
    w.db.add(row)
    await w.db.flush()
    return row


@case("M-PLT-070")
async def _(w: World) -> Outcome:
    row = await _private_conversation_workspace(w)
    ctx = await w.ctx("P-BUILDER")

    async def listing() -> object:
        listed = await SandboxWorkspaceService(w.db).visible_to(ctx)
        return listed if row.id in {item.row.id for item in listed} else FILTERED_OUT

    return await outcome(listing)


@case("M-PLT-071")
async def _(w: World) -> Outcome:
    row = await _private_conversation_workspace(w)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: SandboxWorkspaceService(w.db).files_of(ctx, row.id))


@case("M-PLT-072")
async def _(w: World) -> Outcome:
    kb = KnowledgeBase(
        id=uuid.uuid4(),
        name="Docs",
        scope=KBScope.ORG.value,
        collection_name=f"kb_{uuid.uuid4().hex[:12]}",
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        visibility=ORG.value,
        owner_user_id=w.users["P-OWNER"].id,
        organization_id=w.org_a.id,
    )
    w.db.add(kb)
    await w.db.flush()
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    principal = PrincipalService(w.db).request_facts(
        user=w.users["P-APP-ADMIN-MEMBER"],
        admitted=ctx,
        impersonator_id=current_impersonator(),
        deployment_admin_granted=False,
    )
    result = await refused_with(
        lambda: KnowledgeGapService(w.db).classify(principal, kb.id),
        "runs:view",
    )
    queued = await w.db.scalars(
        select(BackgroundJob.id).where(
            BackgroundJob.organization_id == w.org_a.id,
            BackgroundJob.kind == "classify-gaps",
            BackgroundJob.dedupe_key == f"classify-knowledge-gaps:{kb.id}",
        )
    )
    assert queued.all() == []
    return result


@case("M-PLT-073")
async def _(w: World) -> Outcome:
    person = w.as_user("P-APP-ADMIN-MEMBER")
    return await refused_with(
        lambda: KnowledgeGapService(w.db).classify_direct_batch(
            organization_id=w.org_a.id, user_id=person.id, knowledge_base_id=uuid.uuid4()
        ),
        "runs:view",
    )


@case("M-PLT-074")
async def _(w: World) -> Outcome:
    me = w.users["P-MEMBER"].id
    return await outcome(lambda: w.call("P-MEMBER", "DELETE", f"/memory/person/{me}"))


@case("M-PLT-075")
async def _(w: World) -> Outcome:
    me = w.users["P-MEMBER"].id
    return await outcome(lambda: w.call("P-KEY-FULL", "DELETE", f"/memory/person/{me}", org=None))


@case("M-PLT-076")
async def _(w: World) -> Outcome:
    _, ctx = await _narrow_key(w, Perm.AGENTS_VIEW)
    own = ctx.user_id
    assert own is not None
    return await outcome(lambda: MemoryService(w.db).forget_person(ctx, own))


@case("M-PLT-077")
async def _(w: World) -> Outcome:
    _, ctx = await _narrow_key(w, Perm.AGENTS_VIEW)
    other = w.users["P-MEMBER"].id
    return await outcome(lambda: MemoryService(w.db).forget_person(ctx, other))


async def _refused_as_key(request: Awaitable[httpx.Response]) -> Outcome:
    """The outcome of a request a key makes to a route outside the public API.

    The key gate in `deps.py` answers it. The refusal message is asserted because the service
    behind the route would refuse a key too, so the status alone could not tell the two apart.
    """
    response = await request
    assert "API keys are not accepted on this endpoint" in response.text, response.text

    async def answered() -> httpx.Response:
        return response

    return await outcome(answered)


@case("M-PLT-078")
async def _(w: World) -> Outcome:
    raw, _ = await _narrow_key(w, Perm.AGENTS_VIEW)
    return await _refused_as_key(w.present(NARROW, raw, "GET", "/notifications", org=None))


@case("M-PLT-079")
async def _(w: World) -> Outcome:
    raw, _ = await _narrow_key(w, Perm.ORG_SETTINGS)
    body = {"completed": True}
    return await _refused_as_key(
        w.present(NARROW, raw, "PATCH", "/me/onboarding/scopes/organization", json=body, org=None)
    )


class _PendingStates:
    """The calls the Dropbox flow makes of Redis, kept in memory."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(self, key: str, value: str, ttl: int | None = None, nx: bool = False) -> bool:
        self.values[key] = value
        return True

    async def getdel(self, key: str) -> str | None:
        return self.values.pop(key, None)

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete_if_equals(self, key: str, value: str) -> bool:
        if self.values.get(key) != value:
            return False
        del self.values[key]
        return True


_BROWSER = "n" * 43


async def _started_dropbox_authorization(
    w: World,
) -> tuple[DropboxAuthorizationService, DropboxAccount, str, str]:
    """A new Dropbox credential P-MEMBER has started: the service, the fake account, state and code.

    The token exchange goes to `DropboxAccount`'s mock transport, the way
    `tests/test_dropbox_authorization.py` injects it, and the pending state waits in memory.
    `complete` checks the permission before it exchanges the code, so the refused cases never reach
    the transport.
    """
    account = DropboxAccount()
    service = DropboxAuthorizationService(
        w.db,
        cast(RedisClient, _PendingStates()),
        oauth_factory=lambda: DropboxOAuth(httpx.MockTransport(account.handler)),
    )
    url = await service.start_create(
        await w.setup_ctx("P-MEMBER"),
        browser_nonce=_BROWSER,
        app_key=APP_KEY,
        app_secret=SecretStr(APP_SECRET),
        name=f"Dropbox {uuid.uuid4().hex[:6]}",
        description=None,
        visibility=PRIVATE,
    )
    query = parse_qs(urlsplit(url).query)
    account.issue_code("the-code", query["code_challenge"][0])
    return service, account, query["state"][0], "the-code"


async def _complete_dropbox(
    w: World, principal: str, ctx: AuthContext, *, browser_nonce: str = _BROWSER
) -> Outcome:
    """Finish P-MEMBER's started authorization as `ctx`, with the undo it queues set aside.

    The hold queues an undo that would revoke the grant at Dropbox if the world's transaction
    rolled back; it is closed unrun so nothing reaches the network.
    """
    service, _, state, code = await _started_dropbox_authorization(w)
    w.acted_as.add(principal)
    undone: list[Coroutine[object, object, None]] = []

    def set_aside(_session: object, coro: Coroutine[object, object, None], *, name: str) -> None:
        undone.append(coro)

    try:
        with patch("app.services.dropbox_authorization.spawn_after_rollback", new=set_aside):
            return await outcome(
                lambda: service.complete(ctx, state=state, code=code, browser_nonce=browser_nonce),
                refused_by="expired",
            )
    finally:
        for coro in undone:
            coro.close()


@case("M-PLT-080")
async def _(w: World) -> Outcome:
    started = await _started_dropbox_authorization(w)
    await w.set_role("P-MEMBER", OrgRoleName.VIEWER)
    ctx = await w.ctx("P-MEMBER")
    service, _, state, code = started

    async def finish() -> object:
        try:
            return await service.complete(ctx, state=state, code=code, browser_nonce=_BROWSER)
        except AuthorizationError as exc:
            assert exc.details == {"code": "permission"}, exc
            raise

    return await outcome(finish)


@case("M-PLT-081")
async def _(w: World) -> Outcome:
    return await _complete_dropbox(w, "P-MEMBER", await w.setup_ctx("P-MEMBER"))


@case("M-PLT-082")
async def _(w: World) -> Outcome:
    service, _, state, code = await _started_dropbox_authorization(w)
    token = await w.impersonate(target="P-MEMBER")
    payload = verify_token(token)
    assert payload is not None
    member = w.users["P-MEMBER"]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(member.id))
    ctx = await session_context(w.db, member, w.org_a)
    w.acted_as.add(IMPERSONATED)

    async def finish() -> object:
        try:
            return await service.complete(ctx, state=state, code=code, browser_nonce=_BROWSER)
        except AuthorizationError as exc:
            assert "Authorizing Dropbox" in exc.message, exc
            raise

    return await outcome(finish)


@case("M-PLT-083")
async def _(w: World) -> Outcome:
    return await _complete_dropbox(w, "P-ADMIN", await w.ctx("P-ADMIN"))


@case("M-PLT-084")
async def _(w: World) -> Outcome:
    return await _complete_dropbox(
        w, "P-MEMBER", await w.setup_ctx("P-MEMBER"), browser_nonce="o" * 43
    )


async def _require_confirmed_addresses(w: World) -> None:
    await deployment_settings_repo.upsert(w.db, update_data={"email_confirmation_required": True})


async def _held_back_or_not(w: World, principal: str) -> Outcome:
    """The account's own console session, on the deployment that requires a confirmed address.

    The refusal is a 403 with its own code, EMAIL_CONFIRMATION_REQUIRED, which the harness has no
    outcome for; it is read as a refusal here, and only with the unconfirmed-address reason.
    """
    return await _held_back(await w.call(principal, "GET", "/notifications"))


async def _held_back(reply: httpx.Response) -> Outcome:
    """`reply` read for the unconfirmed-address refusal, which only a case about it may pass as one."""
    if reply.status_code == 403 and reply.json()["error"]["code"] == "EMAIL_CONFIRMATION_REQUIRED":
        assert reply.json()["error"]["details"]["reason"] == "email_unconfirmed", reply.text
        return "authorization_error"

    async def answered() -> httpx.Response:
        return reply

    return await outcome(answered)


@case("M-PLT-085")
async def _(w: World) -> Outcome:
    await _require_confirmed_addresses(w)
    return await _held_back_or_not(w, "P-MEMBER")


@case("M-PLT-086")
async def _(w: World) -> Outcome:
    await _require_confirmed_addresses(w)
    return await _held_back_or_not(w, "P-APP-ADMIN-MEMBER")


@case("M-PLT-087")
async def _(w: World) -> Outcome:
    await _require_confirmed_addresses(w)
    w.users["P-MEMBER"].email_verified_at = datetime.now(UTC)
    await w.db.flush()
    return await _held_back_or_not(w, "P-MEMBER")


async def _confirmed_sign_in() -> None:
    """The step-up `delete_own` waits for, which the route supplies from the session."""


@case("M-PLT-088")
async def _(w: World) -> Outcome:
    person = w.as_user("P-APP-ADMIN-MEMBER")
    return await outcome(
        lambda: UserService(w.db).delete_own(person.id, verify_sign_in=_confirmed_sign_in)
    )


@case("M-PLT-089")
async def _(w: World) -> Outcome:
    person = w.as_user("P-MEMBER")
    return await outcome(
        lambda: UserService(w.db).delete_own(person.id, verify_sign_in=_confirmed_sign_in)
    )


@case("M-PLT-090")
async def _(w: World) -> Outcome:
    person = w.as_user("P-MEMBER")
    await w.db.execute(
        update(User)
        .where(User.id == person.id)
        .values(is_app_admin=True)
        .execution_options(synchronize_session=False)
    )
    assert person.is_app_admin is False
    return await outcome(
        lambda: UserService(w.db).delete_own(person.id, verify_sign_in=_confirmed_sign_in)
    )


async def _refresh_token(w: World, principal: str) -> httpx.Response:
    """Exchange a refresh token of `principal`'s own session, as the console does."""
    user = w.users[principal]
    token = create_refresh_token(str(user.id), credential_version=user.credential_version)
    await SessionService(w.db).create_session(user_id=user.id, refresh_token=token, signed_in=True)
    return await w.present(
        principal, "unused", "POST", "/auth/refresh", json={"refresh_token": token}
    )


@case("M-PLT-091")
async def _(w: World) -> Outcome:
    token = await w.impersonate(target="P-MEMBER")
    await _require_confirmed_addresses(w)
    return await _held_back(await w.present(IMPERSONATED, token, "GET", "/notifications"))


@case("M-PLT-092")
async def _(w: World) -> Outcome:
    await _require_confirmed_addresses(w)
    return await _held_back(await w.call("P-KEY-FULL", "GET", "/agents"))


@case("M-PLT-093")
async def _(w: World) -> Outcome:
    raw = await w.run_key("P-MEMBER")
    await _require_confirmed_addresses(w)
    return await _held_back(await w.present("P-KEY-INTERNAL", raw, "GET", "/agents", org=None))


@case("M-PLT-094")
async def _(w: World) -> Outcome:
    await _require_confirmed_addresses(w)
    return await _held_back(await _refresh_token(w, "P-MEMBER"))


@case("M-PLT-095")
async def _(w: World) -> Outcome:
    await _require_confirmed_addresses(w)
    w.users["P-MEMBER"].email_verified_at = datetime.now(UTC)
    await w.db.flush()
    return await _held_back(await _refresh_token(w, "P-MEMBER"))


async def _open_review(w: World, principal: str, *, seat: str = "A") -> User:
    """`principal`'s account with a review opened after everything they created so far."""
    user = w.as_user(principal)
    await user_repo.update(
        w.db,
        db_user=user,
        update_data={"pre_confirmation_cutoff": datetime.now(UTC) + timedelta(minutes=1)},
    )
    return user


async def _review_shows(w: World, user: User, organization_id: UUID) -> Outcome:
    async def listed() -> object:
        answer = await PreConfirmationService(w.db).list_for(user.id)
        shown = {item.id for item in answer.items if item.kind == "organization"}
        return answer if organization_id in shown else FILTERED_OUT

    return await outcome(listed)


async def _leave_organization_b(w: World) -> User:
    user = await _open_review(w, "P-OTHER-ORG-OWNER")
    await w.db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == w.org_b.id,
            OrganizationMember.user_id == user.id,
        )
    )
    return user


@case("M-PLT-096")
async def _(w: World) -> Outcome:
    user = await _open_review(w, "P-OWNER")
    return await _review_shows(w, user, w.org_a.id)


@case("M-PLT-097")
async def _(w: World) -> Outcome:
    user = await _leave_organization_b(w)
    return await _review_shows(w, user, w.org_b.id)


@case("M-PLT-098")
async def _(w: World) -> Outcome:
    user = await _leave_organization_b(w)
    return await outcome(
        lambda: PreConfirmationService(w.db).act(
            user.id, kind="organization", item_id=w.org_b.id, action="delete"
        )
    )


@case("M-PLT-099")
async def _(w: World) -> Outcome:
    user = await _open_review(w, "P-OWNER")
    return await outcome(
        lambda: PreConfirmationService(w.db).act(
            user.id, kind="organization", item_id=w.org_a.id, action="delete"
        ),
        refused_by="cannot be done",
    )


async def _first_proof(w: World, *, keeps_access: bool) -> tuple[User, bool]:
    user = w.as_user("P-MEMBER")
    ended = await UserService(w.db).prove_address(
        user, email=user.email, method="sign_in_link", keeps_access=keeps_access
    )
    return user, ended


@case("M-PLT-100")
async def _(w: World) -> Outcome:
    async def proof() -> object:
        user, ended = await _first_proof(w, keeps_access=False)
        assert ended and user.pre_confirmation_cutoff is not None, "earlier access did not end"
        return ended

    return await outcome(proof)


@case("M-PLT-101")
async def _(w: World) -> Outcome:
    async def proof() -> object:
        user, ended = await _first_proof(w, keeps_access=True)
        assert user.pre_confirmation_cutoff is None, "a proof that keeps access opened a review"
        return ended or FILTERED_OUT

    return await outcome(proof)


async def _requires_mfa_deployment(w: World) -> None:
    await deployment_settings_repo.upsert(w.db, update_data={"require_mfa": True})


async def _mfa_refusal(reply: httpx.Response, scope: str) -> Outcome:
    """`reply` read for the second-factor refusal of `scope`, which has its own code."""
    if reply.status_code == 403 and reply.json()["error"]["code"] == "MFA_REQUIRED":
        assert reply.json()["error"]["details"]["scope"] == scope, reply.text
        return "authorization_error"

    async def answered() -> httpx.Response:
        return reply

    return await outcome(answered)


@case("M-PLT-102")
async def _(w: World) -> Outcome:
    await _requires_mfa_deployment(w)
    return await _mfa_refusal(await w.call("P-OWNER", "GET", "/users/me/preferences"), "deployment")


@case("M-PLT-103")
async def _(w: World) -> Outcome:
    await _requires_mfa_deployment(w)
    return await _mfa_refusal(await w.call("P-OWNER", "GET", "/notifications"), "deployment")


@case("M-PLT-104")
async def _(w: World) -> Outcome:
    w.org_a.require_mfa = True
    await w.db.flush()
    return await _mfa_refusal(
        await w.call("P-MEMBER", "GET", "/users/me/preferences"), "organization"
    )


@case("M-PLT-105")
async def _(w: World) -> Outcome:
    w.org_a.require_mfa = True
    await w.db.flush()
    return await _mfa_refusal(
        await w.call("P-MEMBER", "PATCH", "/users/me/agent-context", json={"job_title": "x"}),
        "organization",
    )


async def _trust_toggle(w: World, *scopes: Perm) -> Outcome:
    raw, _ = await _narrow_key(w, *scopes)
    reply = await w.present(
        NARROW, raw, "PATCH", _org_path(w), json={"routines_may_trust_agent": True}, org=None
    )
    if reply.status_code == 403:
        assert "approvals:decide" in reply.text, f"refused by another rule: {reply.text}"

    async def answered() -> httpx.Response:
        return reply

    return await outcome(answered)


@case("M-PLT-106")
async def _(w: World) -> Outcome:
    return await _trust_toggle(w, Perm.ORG_SETTINGS)


@case("M-PLT-107")
async def _(w: World) -> Outcome:
    return await _trust_toggle(w, Perm.ORG_SETTINGS, Perm.APPROVALS_DECIDE)


def _pin_path(agent_id: UUID) -> str:
    return f"/agents/{agent_id}/pin"


@case("M-PLT-108")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    return await outcome(
        lambda: w.call("P-MEMBER", "PUT", _pin_path(agent.id), json={"pinned": True})
    )


@case("M-PLT-109")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    return await outcome(
        lambda: w.call("P-MEMBER", "PUT", _pin_path(agent.id), json={"pinned": True})
    )


async def _pin_with_key(w: World, scope: Perm) -> Outcome:
    agent = await w.agent("P-MEMBER", ORG)
    _, ctx = await _narrow_key(w, scope)
    return await outcome(lambda: AgentPresenceService(w.db).set_pin(ctx, agent.id, pinned=True))


@case("M-PLT-110")
async def _(w: World) -> Outcome:
    return await _pin_with_key(w, Perm.RUNS_VIEW)


@case("M-PLT-111")
async def _(w: World) -> Outcome:
    return await _pin_with_key(w, Perm.AGENTS_VIEW)


async def _presence_lists(w: World, agent_id: UUID) -> Outcome:
    async def listing() -> object:
        reply = await w.call("P-MEMBER", "GET", "/agents/presence")
        assert reply.is_success, reply.text
        shown = {item["agent_id"] for item in reply.json()["items"]}
        return reply if str(agent_id) in shown else FILTERED_OUT

    return await outcome(listing)


async def _pinned_by_member(w: World) -> Agent:
    agent = await w.agent("P-BUILDER", ORG)
    pinned = await w.call("P-MEMBER", "PUT", _pin_path(agent.id), json={"pinned": True})
    assert pinned.is_success, pinned.text
    w.acted_as.clear()
    return agent


@case("M-PLT-112")
async def _(w: World) -> Outcome:
    agent = await _pinned_by_member(w)
    agent.visibility = PRIVATE.value
    await w.db.flush()
    return await _presence_lists(w, agent.id)


@case("M-PLT-113")
async def _(w: World) -> Outcome:
    agent = await _pinned_by_member(w)
    return await _presence_lists(w, agent.id)


@case("M-PLT-114")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-OWNER", "GET", "/audit/member-accounts"))


@case("M-PLT-115")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-ADMIN", "GET", "/audit/member-accounts"))


async def _account_activity_of(w: World, subject: str) -> Outcome:
    entry = await record_audit(
        w.db, actor_user_id=w.users[subject].id, action="user.password_changed"
    )
    entry.created_at = datetime.now(UTC) + timedelta(minutes=1)
    await w.db.flush()

    async def listing() -> object:
        reply = await w.call("P-ADMIN", "GET", f"/audit/member-accounts/{w.users[subject].id}")
        assert reply.is_success, reply.text
        return reply if reply.json()["items"] else FILTERED_OUT

    return await outcome(listing)


@case("M-PLT-116")
async def _(w: World) -> Outcome:
    return await _account_activity_of(w, "P-MEMBER")


@case("M-PLT-117")
async def _(w: World) -> Outcome:
    return await _account_activity_of(w, "P-OTHER-ORG-OWNER")


def _confirmation_path(w: World) -> str:
    return f"/admin/users/{w.users['P-MEMBER'].id}/email-confirmation"


@case("M-PLT-118")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: w.call(
            "P-APP-ADMIN-NON-MEMBER",
            "PUT",
            _confirmation_path(w),
            json={"confirmed": True},
            org=None,
        )
    )


@case("M-PLT-119")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: w.call("P-OWNER", "PUT", _confirmation_path(w), json={"confirmed": True})
    )


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_platform_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in platform.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
