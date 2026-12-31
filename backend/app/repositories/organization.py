"""Organization repository (PostgreSQL async)."""

import re
import uuid
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import ColumnElement, Select, Text, cast, func, null, select
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import JSONB, array, distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.chat_costs import ChatCostVisibility
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.organization import (
    Organization,
    OrganizationMember,
    OrgRole,
    ProactiveTiming,
)
from app.db.models.user import User
from app.repositories._search import contains_ci


def _slugify(text: str) -> str:
    slug = text.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug)
    return slug.strip("-")[:64] or "org"


async def get_by_id(db: AsyncSession, org_id: UUID) -> Organization | None:
    return await db.get(Organization, org_id)


def rooms_allowed(organization_id: UUID | InstrumentedAttribute[UUID]) -> ColumnElement[bool]:
    """A live policy predicate for a tenant id or a correlated resource column."""
    return (
        select(Organization.id)
        .where(Organization.id == organization_id, Organization.rooms_enabled)
        .correlate_except(Organization)
        .exists()
    )


async def rooms_enabled(db: AsyncSession, organization_id: UUID) -> bool:
    """Read current policy without reusing an organization from the identity map."""
    return bool(await db.scalar(select(rooms_allowed(organization_id))))


async def get_by_id_for_update(db: AsyncSession, org_id: UUID) -> Organization | None:
    """Fetch an organization row and acquire a SELECT FOR UPDATE lock."""
    result = await db.execute(
        select(Organization).where(Organization.id == org_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def get_by_id_for_no_key_update(db: AsyncSession, org_id: UUID) -> Organization | None:
    """Fetch an organization row and acquire a SELECT FOR NO KEY UPDATE lock.

    The lock an update of the row takes anyway, for an edit that keeps the row's
    key: it excludes another edit and the organization's deletion, which locks the
    row `FOR UPDATE`, but not the `FOR KEY SHARE` a write referencing the row takes
    through its foreign key. `key_share=True` is SQLAlchemy's spelling of FOR NO KEY
    UPDATE.
    """
    result = await db.execute(
        select(Organization).where(Organization.id == org_id).with_for_update(key_share=True)
    )
    return result.scalar_one_or_none()


async def hold_key_share(db: AsyncSession, org_id: UUID) -> None:
    """Take `FOR KEY SHARE` on the organization row.

    What a foreign key referencing the row takes on insert, taken earlier: a
    transaction about to lock a row inside the organization and then insert
    something referencing it holds the organization first, the order a
    teardown that locks the organization `FOR UPDATE` takes them in (#2682).
    An insert that also names a service connection takes this after
    `service_connection_repo.hold_key_share`: an organization's deletion locks
    its connections before the organization.
    """
    await db.execute(
        select(Organization.id)
        .where(Organization.id == org_id)
        .with_for_update(read=True, key_share=True)
    )


async def list_all(db: AsyncSession) -> list[Organization]:
    """Every organization on the deployment.

    Deliberately unscoped, and only for work that is *about* the deployment
    rather than about a tenant - the skill seed, which installs the same
    bundled library everywhere. Anything serving a member goes through
    :func:`list_for_user`. Grep for this function when auditing cross-tenant
    reads.
    """
    result = await db.execute(select(Organization).order_by(Organization.created_at))
    return list(result.scalars().all())


async def get_by_slug(db: AsyncSession, slug: str) -> Organization | None:
    result = await db.execute(select(Organization).where(Organization.slug == slug))
    return result.scalar_one_or_none()


async def list_by_ids(db: AsyncSession, org_ids: list[UUID]) -> list[Organization]:
    """The rows named by `org_ids`, in no particular order.

    For rendering a human-readable audience description (#1598, Decision 5)
    against ids an app admin already chose - not an access check, and not
    scoped to one tenant, since an announcement's whole point is addressing
    more than one.
    """
    if not org_ids:
        return []
    result = await db.execute(select(Organization).where(Organization.id.in_(org_ids)))
    return list(result.scalars().all())


async def get_personal_for_user(db: AsyncSession, user_id: UUID) -> Organization | None:
    result = await db.execute(
        select(Organization).where(
            Organization.created_by_user_id == user_id,
            Organization.is_personal.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def list_created_by(db: AsyncSession, user_id: UUID) -> list[Organization]:
    """Every organization this user created - the rows that block their deletion.

    `organizations.created_by_user_id` is `ON DELETE RESTRICT`, so each of these
    has to be handed on or removed before the user row can go (#9).
    """
    result = await db.execute(
        select(Organization)
        .where(Organization.created_by_user_id == user_id)
        .order_by(Organization.is_personal.desc(), Organization.created_at.asc())
    )
    return list(result.scalars().all())


async def reassign_creator(
    db: AsyncSession, *, org: Organization, new_creator_id: UUID
) -> Organization:
    org.created_by_user_id = new_creator_id
    await db.flush()
    await db.refresh(org)
    return org


async def list_for_user(db: AsyncSession, user_id: UUID) -> list[tuple[Organization, str]]:
    """Each organization the user belongs to, with the role their membership carries.

    The role comes off the same membership row the join already filters on, so a
    caller needs no second per-organization lookup to learn it (#953).
    """
    result = await db.execute(
        select(Organization, OrganizationMember.role)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.is_personal.desc(), Organization.created_at.asc())
    )
    return [(org, role) for org, role in result.all()]


async def member_counts_for(db: AsyncSession, org_ids: list[UUID]) -> dict[UUID, int]:
    """How many members each of the named organizations has, in one grouped query.

    One read for a whole page of organizations rather than a `count(*)` per row
    (#953). An organization absent from the result has no members; every id the
    caller passes for a listing has at least the caller, so in practice each is
    present.
    """
    if not org_ids:
        return {}
    result = await db.execute(
        select(OrganizationMember.organization_id, func.count(OrganizationMember.id))
        .where(OrganizationMember.organization_id.in_(org_ids))
        .group_by(OrganizationMember.organization_id)
    )
    return dict(result.all())


async def list_owned_by(db: AsyncSession, user_id: UUID) -> list[Organization]:
    """Non-personal organizations where the user holds an Owner membership.

    Distinct from `list_created_by`: ownership moves without the creator FK
    moving, so a user can be the sole Owner of an org they did not create - one
    `list_created_by` never returns, whose only owner would otherwise cascade
    away on the user's deletion and leave it ownerless (#1117).
    """
    result = await db.execute(
        select(Organization)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.role == OrgRoleName.OWNER.value,
            Organization.is_personal.is_(False),
        )
    )
    return list(result.scalars().all())


async def slug_exists(db: AsyncSession, slug: str) -> bool:
    result = await db.execute(select(func.count(Organization.id)).where(Organization.slug == slug))
    return (result.scalar() or 0) > 0


async def generate_unique_slug(db: AsyncSession, base: str) -> str:
    candidate = _slugify(base)
    if not await slug_exists(db, candidate):
        return candidate
    for i in range(2, 100):
        suffixed = _with_suffix(candidate, f"-{i}")
        if not await slug_exists(db, suffixed):
            return suffixed
    return _with_suffix(candidate, f"-{uuid.uuid4().hex[:6]}")


def _with_suffix(slug: str, suffix: str) -> str:
    """`slug` with `suffix`, cut first so the whole fits the column's 64 characters."""
    return slug[: 64 - len(suffix)].rstrip("-") + suffix


async def create(
    db: AsyncSession,
    *,
    name: str,
    slug: str,
    created_by_user_id: UUID,
    is_personal: bool = False,
    avatar_url: str | None = None,
    monthly_budget_usd: Decimal | None = None,
    reporting_quote: dict[str, JsonValue] | None = None,
) -> Organization:
    org = Organization(
        name=name,
        slug=slug,
        created_by_user_id=created_by_user_id,
        is_personal=is_personal,
        avatar_url=avatar_url,
        monthly_budget_usd=monthly_budget_usd,
        reporting_quote=reporting_quote or {"currency": "USD", "units_per_usd": "1"},
    )
    db.add(org)
    await db.flush()
    await db.refresh(org)
    return org


async def update(
    db: AsyncSession,
    org: Organization,
    *,
    name: str | None = None,
    avatar_url: str | None = None,
) -> Organization:
    if name is not None:
        org.name = name
    if avatar_url is not None:
        org.avatar_url = avatar_url
    await db.flush()
    await db.refresh(org)
    return org


async def lock_mcp_field_templates(db: AsyncSession, org_id: UUID) -> Organization | None:
    """Refresh after taking the lock. Authentication may already have loaded this row."""
    org = await get_by_id_for_update(db, org_id)
    if org is not None:
        await db.refresh(org, attribute_names=["mcp_field_templates"])
    return org


async def set_mcp_field_templates(
    db: AsyncSession, org: Organization, templates: dict[str, JsonValue]
) -> None:
    org.mcp_field_templates = templates or None
    await db.flush()


async def set_member_setup(
    db: AsyncSession, org: Organization, *, policy: dict[str, JsonValue] | None
) -> Organization:
    org.member_setup = policy
    await db.flush()
    await db.refresh(org)
    return org


async def set_required_mfa(db: AsyncSession, org: Organization, *, required: bool) -> Organization:
    org.require_mfa = required
    await db.flush()
    await db.refresh(org)
    return org


async def make_shared(db: AsyncSession, org: Organization, *, name: str, slug: str) -> Organization:
    """Turn a personal organization into an ordinary one called `name`."""
    org.name = name
    org.slug = slug
    org.is_personal = False
    await db.flush()
    await db.refresh(org)
    return org


async def set_proactive_limit(
    db: AsyncSession, org: Organization, *, limit_usd: Decimal
) -> Organization:
    """Set what background work may spend per person per month; zero switches it off (#2301)."""
    org.proactive_limit_usd = limit_usd
    await db.flush()
    await db.refresh(org)
    return org


async def set_proactivity(
    db: AsyncSession,
    org: Organization,
    *,
    enabled: bool,
    model_profile_id: UUID | None,
    days: list[int],
    hour: int,
    timing: ProactiveTiming,
) -> Organization:
    """Write whether the platform works on its own initiative here, on what and when (#2301)."""
    org.proactive_enabled = enabled
    org.proactive_model_profile_id = model_profile_id
    org.proactive_days = days
    org.proactive_hour = hour
    org.proactive_timing = timing
    await db.flush()
    await db.refresh(org)
    return org


async def set_watch_policy(
    db: AsyncSession,
    org: Organization,
    *,
    enabled: bool,
    min_minutes: int,
) -> Organization:
    """Write whether people here may watch their connections, and how often at most."""
    org.proactive_watches_enabled = enabled
    org.proactive_watch_min_minutes = min_minutes
    await db.flush()
    await db.refresh(org)
    return org


async def stop_proactivity_on(
    db: AsyncSession, *, organization_id: UUID, model_profile_id: UUID
) -> None:
    """Switch the organization's proactive work off if it runs on this model (#2301)."""
    await db.execute(
        sql_update(Organization)
        .where(
            Organization.id == organization_id,
            Organization.proactive_model_profile_id == model_profile_id,
        )
        .values(proactive_enabled=False, proactive_watches_enabled=False)
    )


async def set_max_agents_per_chat(
    db: AsyncSession, org: Organization, *, limit: int
) -> Organization:
    """Write how many agents may take part in one console chat."""
    org.max_agents_per_chat = limit
    await db.flush()
    await db.refresh(org)
    return org


async def set_welcome_dm(
    db: AsyncSession, org: Organization, *, enabled: bool, text: str | None
) -> Organization:
    """Write whether new members are greeted in the chat apps, and with what (#2301)."""
    org.welcome_dm_enabled = enabled
    org.welcome_dm_text = text
    await db.flush()
    await db.refresh(org)
    return org


async def set_monthly_budget(
    db: AsyncSession, org: Organization, *, limit_usd: Decimal | None
) -> Organization:
    """Set or remove the organization's monthly spending ceiling.

    Its own function rather than another keyword on :func:`update`, which skips
    any argument that is `None`. That convention cannot express clearing a
    nullable setting: "leave the cap alone" and "remove the cap" would both
    arrive as `None`, and the second is the one that costs money.
    """
    org.monthly_budget_usd = limit_usd
    await db.flush()
    await db.refresh(org)
    return org


async def set_avatar_color(
    db: AsyncSession, org: Organization, *, color: int | None
) -> Organization:
    """Set or clear the organization's default-avatar colour.

    Its own function for the same reason as :func:`set_monthly_budget`:
    :func:`update` skips a `None` argument, so it cannot express "reset to auto".
    """
    org.avatar_color = color
    await db.flush()
    await db.refresh(org)
    return org


async def set_chat_approval_waiver(
    db: AsyncSession, org: Organization, *, allowed: bool
) -> Organization:
    """Allow or forbid chat sessions here granting standing consent (#925).

    Its own function rather than a field on :func:`update`, which skips a `None`
    argument and so cannot express a boolean somebody deliberately set to false.
    """
    org.chat_may_waive_approvals = allowed
    await db.flush()
    await db.refresh(org)
    return org


async def set_routine_trust(db: AsyncSession, org: Organization, *, allowed: bool) -> Organization:
    """Allow or forbid routines here trusting their agent, for the reason above."""
    org.routines_may_trust_agent = allowed
    await db.flush()
    await db.refresh(org)
    return org


async def set_own_account_approvals(
    db: AsyncSession, org: Organization, *, allowed: bool
) -> Organization:
    """Allow or forbid members answering calls through their own accounts, as above."""
    org.members_approve_own_accounts = allowed
    await db.flush()
    await db.refresh(org)
    return org


async def set_public_agenticos_attribution(
    db: AsyncSession, org: Organization, *, enabled: bool
) -> Organization:
    """Set the footer preference shared by this organization's public viewers."""
    org.public_agenticos_attribution = enabled
    await db.flush()
    await db.refresh(org)
    return org


async def set_rooms_enabled(db: AsyncSession, org: Organization, *, enabled: bool) -> Organization:
    org.rooms_enabled = enabled
    await db.flush()
    await db.refresh(org)
    return org


async def set_public_live_data(
    db: AsyncSession, org: Organization, *, allowed: bool
) -> Organization:
    """Allow or forbid a page's data reaching anonymous visitors here (#1975).

    Its own function for the reason :func:`set_chat_approval_waiver` is.
    """
    org.public_live_data = allowed
    await db.flush()
    await db.refresh(org)
    return org


async def set_text_to_speech(
    db: AsyncSession, org: Organization, *, defaults: dict[str, str | bool | None] | None
) -> Organization:
    """Replace or clear the validated default voice atomically with its key reference."""
    org.text_to_speech = defaults
    await db.flush()
    await db.refresh(org)
    return org


async def set_speech_settings(
    db: AsyncSession,
    org: Organization,
    *,
    provider: str | None,
    model: str | None,
    secret_id: UUID | None,
    service_id: UUID | None,
    language: str | None,
    max_seconds: int,
) -> Organization:
    """Write all six speech settings at once (#1797).

    One setter for the six because they are validated together - the pair is
    both-or-neither and must be one the catalog offers, and its key goes with
    it - and because :func:`update` skips a `None` argument, so it cannot clear
    a provider, a key, a server or a language.
    """
    org.speech_to_text_provider = provider
    org.speech_to_text_model = model
    org.speech_to_text_secret_id = secret_id
    org.speech_to_text_service_id = service_id
    org.speech_to_text_language = language
    org.dictation_max_seconds = max_seconds
    await db.flush()
    await db.refresh(org)
    return org


async def hold_speech_settings(db: AsyncSession, org: Organization) -> Organization | None:
    """Lock the organization's row and re-read its speech settings under it.

    Re-read over the session's copy, which may predate a move or a deletion that
    unnamed the server: what the caller compares and writes against is then what
    the row holds, and nothing else changes it until the caller's commit. `None`
    when the organization was deleted since the session read it.

    `FOR NO KEY UPDATE`, not `FOR UPDATE`. It still excludes everything that changes
    these settings - another PATCH, a move or a deletion of a server unnaming it,
    both updates of the row - and the organization's deletion. What it no longer
    waits for is a write that only references the organization. A channel turn
    stores an attachment, which holds the row `FOR KEY SHARE` until the turn
    commits, and then writes its voice note's usage row, which waits for the server
    the PATCH already holds: under `FOR UPDATE` the PATCH waited for the turn, and
    the turn for the PATCH.
    """
    if await get_by_id_for_no_key_update(db, org.id) is None:
        return None
    await db.refresh(
        org,
        attribute_names=[
            "speech_to_text_provider",
            "speech_to_text_model",
            "speech_to_text_secret_id",
            "speech_to_text_service_id",
            "speech_to_text_language",
            "dictation_max_seconds",
        ],
    )
    return org


async def forget_speech_server(db: AsyncSession, service_id: UUID) -> list[UUID]:
    """Unname this `speech` connection from every organization's default; who named it.

    The pair stays, so the default reads as "choose a server", as it does when the
    connection is deleted and its reference set to NULL.
    """
    result = await db.execute(
        sql_update(Organization)
        .where(Organization.speech_to_text_service_id == service_id)
        .values(speech_to_text_service_id=None)
        .returning(Organization.id)
    )
    return list(result.scalars())


async def delete(db: AsyncSession, org: Organization) -> None:
    from app.db.models.deployment_settings import DeploymentSettings

    # Clear both sides of the custom default before the organization's
    # cascade reaches the restricted role reference.
    await db.execute(
        sql_update(DeploymentSettings)
        .where(
            DeploymentSettings.default_organization_id == org.id,
            DeploymentSettings.default_organization_custom_role_id.is_not(None),
        )
        .values(
            default_organization_id=None,
            default_organization_role="member",
            default_organization_custom_role_id=None,
        )
    )
    await db.delete(org)
    await db.flush()


async def count_owned_by(db: AsyncSession, user_id: UUID) -> int:
    """How many organizations this account owns, personal one included.

    Owned rather than joined: being invited into ten organizations is somebody
    else's decision, and a ceiling one person cannot control is a ceiling that
    locks them out of creating their own.
    """
    result = await db.execute(
        select(func.count(OrganizationMember.id)).where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.role == OrgRoleName.OWNER.value,
        )
    )
    return result.scalar() or 0


async def count_members(db: AsyncSession, org_id: UUID) -> int:
    result = await db.execute(
        select(func.count(OrganizationMember.id)).where(
            OrganizationMember.organization_id == org_id
        )
    )
    return result.scalar() or 0


type AdminOrganizationRow = tuple[Organization, int, int, UUID | None, str | None, str | None]


async def admin_list_with_counts(
    db: AsyncSession,
    *,
    skip: int = 0,
    limit: int = 50,
    search: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    kind: str = "all",
) -> tuple[list[AdminOrganizationRow], int]:
    """Every organization on the deployment, with its size and who answers for it.

    Deliberately cross-tenant, and only ever reached behind the `is_app_admin`
    gate: this is the one surface that answers "what tenants exist" at all.

    Narrowing, ordering and paging all happen here rather than in the page,
    which is the whole point - a client sort over one server page claims a
    whole-collection order that fifty rows cannot deliver, so the admin's list
    had no sort at all until this (#921).

    The owner is the earliest of them, because an organization can hold several
    and the founder is the one a deployment admin means; `DISTINCT ON` picks it
    in the same pass rather than in a query per row. Every owner field is
    nullable: an organization whose last owner left has none, which is a state
    the deployment admin is the one person able to fix.
    """
    member_counts = (
        select(
            OrganizationMember.organization_id,
            func.count(OrganizationMember.user_id).label("member_count"),
        )
        .group_by(OrganizationMember.organization_id)
        .subquery()
    )
    agent_counts = (
        select(Agent.organization_id, func.count(Agent.id).label("agent_count"))
        .group_by(Agent.organization_id)
        .subquery()
    )
    owners = (
        select(
            OrganizationMember.organization_id,
            User.id.label("owner_user_id"),
            User.email.label("owner_email"),
            User.full_name.label("owner_name"),
        )
        .join(User, User.id == OrganizationMember.user_id)
        .where(OrganizationMember.role == OrgRole.OWNER.value)
        .ext(distinct_on(OrganizationMember.organization_id))
        .order_by(OrganizationMember.organization_id, OrganizationMember.joined_at)
        .subquery()
    )
    member_count = func.coalesce(member_counts.c.member_count, 0).label("member_count")
    agent_count = func.coalesce(agent_counts.c.agent_count, 0).label("agent_count")

    def joined[*Ts](stmt: Select[*Ts]) -> Select[*Ts]:
        # The count query carries the same joins as the page query because the
        # search reaches the owner's address through one of them. None of the
        # three can multiply a row: each yields at most one per organization.
        return (
            stmt.outerjoin(member_counts, member_counts.c.organization_id == Organization.id)
            .outerjoin(agent_counts, agent_counts.c.organization_id == Organization.id)
            .outerjoin(owners, owners.c.organization_id == Organization.id)
        )

    query = joined(
        select(
            Organization,
            member_count,
            agent_count,
            owners.c.owner_user_id,
            owners.c.owner_email,
            owners.c.owner_name,
        )
    )
    count_query = joined(select(func.count()).select_from(Organization))

    conditions: list[ColumnElement[bool]] = []
    if search:
        # The three things a deployment admin has to go on: what the tenant is
        # called, what it is called in a URL, and who to ask about it.
        conditions.append(
            contains_ci(Organization.name, search)
            | contains_ci(Organization.slug, search)
            | contains_ci(owners.c.owner_email, search)
        )
    if kind == "personal":
        conditions.append(Organization.is_personal.is_(True))
    elif kind == "team":
        conditions.append(Organization.is_personal.is_(False))
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)

    sort_columns = {
        "name": Organization.name,
        "slug": Organization.slug,
        "members": member_count,
        "agents": agent_count,
        "created_at": Organization.created_at,
    }
    column = sort_columns.get(sort_by, Organization.created_at)
    ordered = column.desc() if sort_dir == "desc" else column.asc()
    # The id breaks the tie, so paging is stable: two organizations sharing a
    # name or a member count would otherwise be ordered by whatever the planner
    # returned, and a row could appear on two pages or on neither.
    query = query.order_by(ordered, Organization.id).offset(skip).limit(limit)

    total = await db.scalar(count_query) or 0
    rows = (await db.execute(query)).all()
    return [
        (organization, int(members), int(agents), owner_id, owner_email, owner_name)
        for organization, members, agents, owner_id, owner_email, owner_name in rows
    ], total


async def admin_get_with_counts(db: AsyncSession, org_id: UUID) -> AdminOrganizationRow | None:
    """One organization with the size, agents and owner `admin_list_with_counts` carries.

    The per-tenant view behind the deployment admin's listing (#1245): cross-tenant
    by construction and reached only behind the `is_app_admin` gate, it answers
    "what is this tenant" for an admin who belongs to none of them. It reaches the
    same three facts the listing does - member count, agent count, the earliest
    owner - and nothing a tenant keeps to itself.
    """
    member_counts = (
        select(
            OrganizationMember.organization_id,
            func.count(OrganizationMember.user_id).label("member_count"),
        )
        .where(OrganizationMember.organization_id == org_id)
        .group_by(OrganizationMember.organization_id)
        .subquery()
    )
    agent_counts = (
        select(Agent.organization_id, func.count(Agent.id).label("agent_count"))
        .where(Agent.organization_id == org_id)
        .group_by(Agent.organization_id)
        .subquery()
    )
    owners = (
        select(
            OrganizationMember.organization_id,
            User.id.label("owner_user_id"),
            User.email.label("owner_email"),
            User.full_name.label("owner_name"),
        )
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == org_id,
            OrganizationMember.role == OrgRole.OWNER.value,
        )
        .ext(distinct_on(OrganizationMember.organization_id))
        .order_by(OrganizationMember.organization_id, OrganizationMember.joined_at)
        .subquery()
    )
    row = (
        await db.execute(
            select(
                Organization,
                func.coalesce(member_counts.c.member_count, 0),
                func.coalesce(agent_counts.c.agent_count, 0),
                owners.c.owner_user_id,
                owners.c.owner_email,
                owners.c.owner_name,
            )
            .outerjoin(member_counts, member_counts.c.organization_id == Organization.id)
            .outerjoin(agent_counts, agent_counts.c.organization_id == Organization.id)
            .outerjoin(owners, owners.c.organization_id == Organization.id)
            .where(Organization.id == org_id)
        )
    ).first()
    if row is None:
        return None
    organization, members, agents, owner_id, owner_email, owner_name = row
    return organization, int(members), int(agents), owner_id, owner_email, owner_name


async def set_chat_home_defaults(
    db: AsyncSession,
    org: Organization,
    *,
    changes: dict[str, bool | None] | None,
) -> Organization:
    """Patch only named console defaults without overwriting concurrent choices."""
    value = (
        null()
        if changes is None
        else func.jsonb_strip_nulls(
            func.coalesce(Organization.chat_home_defaults, cast({}, JSONB)).op("||")(
                cast(changes, JSONB)
            )
        )
    )
    result = await db.execute(
        sql_update(Organization)
        .where(Organization.id == org.id)
        .values(chat_home_defaults=value)
        .returning(Organization)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one()


async def set_onboarding_reminders(
    db: AsyncSession,
    org: Organization,
    *,
    changes: dict[str, bool | int | None] | None,
) -> Organization:
    """Patch only named console defaults without overwriting concurrent choices."""
    value = (
        null()
        if changes is None
        else func.jsonb_strip_nulls(
            func.coalesce(Organization.onboarding_reminders, cast({}, JSONB)).op("||")(
                cast(changes, JSONB)
            )
        )
    )
    result = await db.execute(
        sql_update(Organization)
        .where(Organization.id == org.id)
        .values(onboarding_reminders=value)
        .returning(Organization)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one()


async def set_currency(
    db: AsyncSession,
    org: Organization,
    *,
    currency: str | None,
    reporting_quote: dict[str, JsonValue],
) -> Organization:
    org.currency = currency
    org.reporting_quote = reporting_quote
    await db.flush()
    await db.refresh(org)
    return org


async def set_attachment_reader(
    db: AsyncSession, org: Organization, *, reader: str, connection_id: UUID | None
) -> Organization:
    org.attachment_reader = reader
    org.attachment_reader_connection_id = connection_id
    await db.flush()
    await db.refresh(org)
    return org


async def set_chat_cost_visibility(
    db: AsyncSession, org: Organization, *, policy: ChatCostVisibility | None
) -> Organization:
    org.chat_cost_visibility = policy
    await db.flush()
    await db.refresh(org)
    return org


async def set_console_role_defaults(
    db: AsyncSession,
    org: Organization,
    *,
    changes: dict[str, dict[str, JsonValue] | None] | None,
) -> Organization:
    """Patch role fields atomically; clearing one role never replaces its neighbours."""
    value = func.coalesce(Organization.console_role_defaults, cast({}, JSONB))
    if changes is not None:
        for role, fields in changes.items():
            if fields is None:
                value = value.op("-")(role)
            else:
                merged = func.jsonb_strip_nulls(
                    func.coalesce(value.op("->")(role), cast({}, JSONB)).op("||")(
                        cast(fields, JSONB)
                    )
                )
                value = func.jsonb_set(value, array([role], type_=Text), merged, True)
    result = await db.execute(
        sql_update(Organization)
        .where(Organization.id == org.id)
        .values(console_role_defaults=null() if changes is None else value)
        .returning(Organization)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one()


async def set_console_notices(
    db: AsyncSession,
    org: Organization,
    *,
    changes: dict[str, JsonValue] | None,
) -> Organization:
    value = (
        null()
        if changes is None
        else func.jsonb_strip_nulls(
            func.coalesce(Organization.console_notices, cast({}, JSONB)).op("||")(
                cast(changes, JSONB)
            )
        )
    )
    result = await db.execute(
        sql_update(Organization)
        .where(Organization.id == org.id)
        .values(console_notices=value)
        .returning(Organization)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one()


async def inherited_reporting_quotes(db: AsyncSession) -> list[Organization]:
    """Lock inherited display quotes during an explicit default-currency change."""
    result = await db.execute(
        select(Organization)
        .where(Organization.currency.is_(None))
        .order_by(Organization.id)
        .with_for_update()
    )
    return list(result.scalars().all())


async def set_reporting_quote(
    db: AsyncSession, org: Organization, *, quote: dict[str, JsonValue]
) -> None:
    org.reporting_quote = quote
    await db.flush()
