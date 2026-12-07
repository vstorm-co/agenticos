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
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from app.core.audit import set_impersonator
from app.core.exceptions import AuthorizationError, MfaPolicyError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.core.security import verify_token
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.channel_bot import ChannelBot
from app.db.models.conversation import Conversation
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.group import Group
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.skill import Skill
from app.db.models.workflow import Workflow, WorkflowStatus
from app.repositories import discord_role_mapping_repo, group_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.change_event import ChangeAction, ChangeEvent, ChangeResource
from app.schemas.model_profile import ModelProfileUpdate
from app.schemas.onboarding import OnboardingScopeUpdate
from app.schemas.organization import OrganizationUpdate
from app.schemas.portability_operation import BundleUploadStart
from app.schemas.token_pricing import TokenPricing
from app.services import change_feed
from app.services.access import AGENT
from app.services.api_key import ApiKeyService
from app.services.impersonation import ImpersonationService
from app.services.knowledge_gaps import KnowledgeGapService
from app.services.memory.facade import MemoryService
from app.services.ml.facade import MLService
from app.services.model_profile import ModelProfileService
from app.services.notification_center import NotificationCenterService
from app.services.notifications import NotificationService
from app.services.onboarding import OnboardingService
from app.services.organization import OrganizationService
from app.services.portability.transfers import PortableTransferService
from app.services.resource_usage import groups_sharing
from app.services.sandbox_workspace import SandboxWorkspaceService
from app.services.skill_versions import SkillVersionService
from app.services.stats import StatsService
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG
NARROW = "P-KEY-NARROW"
IMPERSONATED = "P-IMPERSONATED"

MATRIX = authz_matrix.load("platform")
SETUPS, case = authz_matrix.registry()


# -- principals and rows -------------------------------------------------------------


async def _narrow_key(w: World, *scopes: Perm) -> tuple[str, AuthContext]:
    """A key P-ADMIN issues for `scopes`: the raw key, and the context it authenticates as."""
    keys = ApiKeyService(w.db)
    created = await keys.create(
        await w.setup_ctx("P-ADMIN"), ApiKeyCreate(name=NARROW, scopes=list(scopes))
    )
    caller = await keys.authenticate(created.key)
    w.acted_as.add(NARROW)
    return created.key, caller.context


async def _key_ctx(w: World, principal: str) -> AuthContext:
    """The context a key `w` holds authenticates as."""
    caller = await ApiKeyService(w.db).authenticate(w.keys[principal])
    w.acted_as.add(principal)
    return caller.context


@contextmanager
def _impersonation(admin: UUID):
    """What `ImpersonationService.verify` leaves on a request: the administrator acting."""
    set_impersonator(admin)
    try:
        yield
    finally:
        set_impersonator(None)


async def _impersonated_owner(w: World) -> tuple[AuthContext, UUID]:
    """P-OWNER's context under P-APP-ADMIN-NON-MEMBER's impersonation, and the administrator.

    The dependencies run in order: `verify` binds the impersonation, then the
    context comes from the target's rows. The caller opens `_impersonation`
    around the entry point.
    """
    token = await w.impersonate(target="P-OWNER")
    payload = verify_token(token)
    assert payload is not None
    owner = w.users["P-OWNER"]
    await ImpersonationService(w.db).verify(payload=payload, token=token, subject=str(owner.id))
    admin = w.users["P-APP-ADMIN-NON-MEMBER"].id
    w.acted_as.add(IMPERSONATED)
    ctx = await w.setup_ctx("P-OWNER")
    set_impersonator(None)
    return ctx, admin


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


# -- R-062: the member list's two-step columns ---------------------------------------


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


# -- R-063: a model listing from a caller-supplied endpoint --------------------------

_CUSTOM_LISTING = "/providers/zai/models?base_url=https://8.8.8.8/v1"


@case("M-PLT-005")
async def _(w: World) -> Outcome:
    return await outcome(lambda: w.call("P-OPERATOR", "GET", _CUSTOM_LISTING))


@case("M-PLT-006")
async def _(w: World) -> Outcome:
    return await outcome(
        lambda: w.call("P-BUILDER", "GET", _CUSTOM_LISTING), refused_by="Choose a vault key"
    )


# -- R-065, F-208: deleting and creating groups --------------------------------------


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


# -- R-075, R-076: organization settings ---------------------------------------------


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


async def _set_mfa_policy(
    w: World, requester: str, *, key_scopes: frozenset[Perm] | None, mfa_verified: bool
) -> Outcome:
    """`OrganizationService.update` asked for `require_mfa`; the policy refusal is a 403."""
    owner = w.users[requester]

    async def update() -> object:
        try:
            return await OrganizationService(w.db).update(
                w.org_a.id,
                OrganizationUpdate(require_mfa=True),
                owner.id,
                key_scopes=key_scopes,
                mfa_verified=mfa_verified,
            )
        except MfaPolicyError as exc:
            raise AuthorizationError(message=exc.message, details=exc.details) from exc

    return await outcome(update)


@case("M-PLT-018")
async def _(w: World) -> Outcome:
    w.acted_as.add("P-OWNER")
    return await _set_mfa_policy(w, "P-OWNER", key_scopes=None, mfa_verified=True)


@case("M-PLT-019")
async def _(w: World) -> Outcome:
    w.acted_as.add("P-OWNER")
    return await _set_mfa_policy(w, "P-OWNER", key_scopes=None, mfa_verified=False)


@case("M-PLT-020")
async def _(w: World) -> Outcome:
    _, ctx = await _narrow_key(w, Perm.ORG_SETTINGS)
    return await _set_mfa_policy(w, "P-ADMIN", key_scopes=ctx.key_scopes, mfa_verified=True)


@case("M-PLT-021")
async def _(w: World) -> Outcome:
    _, admin = await _impersonated_owner(w)
    with _impersonation(admin):
        return await _set_mfa_policy(w, "P-OWNER", key_scopes=None, mfa_verified=True)


# -- R-307, R-308: the change feed ----------------------------------------------------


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
    ctx = await _key_ctx(w, "P-KEY-FULL")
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


# -- R-221, R-336: names behind members:view -----------------------------------------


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


# -- R-324: who an ML service call came from ------------------------------------------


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


# -- R-325: custom prices on a model profile ------------------------------------------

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


# -- R-328, R-330, R-331: onboarding ---------------------------------------------------


async def _prepare(w: World, principal: str) -> Outcome:
    assert w.model_profile_a is not None
    profile_id = w.model_profile_a.id
    ctx = await w.ctx(principal)
    return await outcome(lambda: OnboardingService(w.db).prepare(ctx, profile_id))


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


# -- R-334: resource transfers ---------------------------------------------------------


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


# -- R-338: usage statistics ------------------------------------------------------------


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


# -- R-043, F-207: the notification inbox ------------------------------------------------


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
    hidden = await _workflow(w, "P-OWNER", PRIVATE)
    notice = await _notice(
        w,
        "P-APP-ADMIN-MEMBER",
        NotificationEventType.WORKFLOW_LOG_ALERT,
        render_context={"workflow_id": str(hidden.id)},
    )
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


# -- R-046: the name in a shared-change notice ------------------------------------------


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


# -- F-203: the sandbox listing against the read by id ----------------------------------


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


# -- F-102: an app admin member's request against the work it queues --------------------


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
    return await outcome(lambda: KnowledgeGapService(w.db).classify(ctx, kb.id))


@case("M-PLT-073")
async def _(w: World) -> Outcome:
    person = w.as_user("P-APP-ADMIN-MEMBER")
    service = KnowledgeGapService(w.db)

    async def queued_check() -> object:
        ctx = await service.acting_as(organization_id=w.org_a.id, user_id=person.id)
        assert ctx is not None
        return await service.classify_batch(ctx, uuid.uuid4(), message_ids=None)

    return await outcome(queued_check)


# -- F-201: erasing one's own memory ------------------------------------------------------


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


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_platform_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in platform.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
