"""OrganizationMember repository (PostgreSQL async)."""

from datetime import datetime, timedelta
from typing import Any, Literal, NamedTuple
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import ColumnElement, and_, cast, func, null, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ROLE_PERMS, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.custom_role import CustomRole
from app.db.models.organization import (
    MembershipSource,
    Organization,
    OrganizationMember,
    OrgRole,
    ProactiveTiming,
)
from app.db.models.suggestion import Suggestion, SuggestionKind, SuggestionStatus
from app.db.models.user import User


async def get(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    for_update: bool = False,
) -> OrganizationMember | None:
    """The membership, optionally locked for the rest of the transaction.

    `for_update` takes a row lock, so a caller that decides something from the
    role it reads and then writes it back cannot be overtaken by a concurrent
    change to that same row - the classic read-check-write race under
    `READ COMMITTED`. Left off by default: a lock costs a caller that only reads.
    """
    query = select(OrganizationMember).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.user_id == user_id,
    )
    if for_update:
        query = query.with_for_update(of=OrganizationMember).execution_options(
            populate_existing=True
        )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_with_organization(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> tuple[OrganizationMember, Organization] | None:
    """The membership and its organization, in one query: what every request reads."""
    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
    )
    row = result.tuples().one_or_none()
    return None if row is None else (row[0], row[1])


async def stamp_active(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    at: datetime,
    stale_before: datetime,
) -> None:
    """Record that the member acted at `at`, unless a stamp newer than `stale_before` is there."""
    await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
            or_(
                OrganizationMember.last_active_at.is_(None),
                OrganizationMember.last_active_at < stale_before,
            ),
        )
        .values(last_active_at=at)
    )


async def inactive_since(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime
) -> list[OrganizationMember]:
    """The members of the organization who joined and last acted here no later than `cutoff`.

    A member nothing has stamped yet is judged from when they joined.
    """
    last_seen = func.coalesce(OrganizationMember.last_active_at, OrganizationMember.joined_at)
    result = await db.execute(
        select(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.joined_at <= cutoff,
            last_seen <= cutoff,
        )
        .order_by(OrganizationMember.id)
    )
    return list(result.scalars().all())


async def get_active(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    for_update: bool = False,
) -> OrganizationMember | None:
    """The membership, but only while the account behind it can still sign in.

    Deactivating a user leaves their membership row exactly where it was, so
    anything reading a role off `get` alone answers with the authority of an account
    that is refused everywhere a person signs in. That is only a difference on the
    paths where nobody is signed in: `PrincipalService.for_public_surface`, the reason this
    exists, and the channel router's `_membership_context`, which reads a linked
    sender's own role off a chat account that stays linked after the deactivation.

    Joined rather than a second read: it is answered on every turn a public surface
    takes, and two round trips for one decision is one of them that can be true
    while the other is stale.

    `for_update` locks the membership row, as :func:`get` does; the user row is
    only read.
    """
    query = (
        select(OrganizationMember)
        .execution_options(populate_existing=True)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
            User.is_active.is_(True),
        )
    )
    if for_update:
        query = query.with_for_update(of=OrganizationMember)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_active_with_user(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> tuple[OrganizationMember, User] | None:
    """`get_active`'s membership with the account behind it, in one query."""
    result = await db.execute(
        select(OrganizationMember, User)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
            User.is_active.is_(True),
        )
    )
    row = result.one_or_none()
    return None if row is None else (row[0], row[1])


class SweepCandidate(NamedTuple):
    """A person the nightly look may reach, with what decides when it does (#2301)."""

    organization_id: UUID
    user_id: UUID
    time_zone: str | None
    working_hours: dict[str, Any] | None
    days: list[int]
    hour: int
    timing: ProactiveTiming


async def sweep_candidates(db: AsyncSession, *, agent_slug: str) -> list[SweepCandidate]:
    """Every active member of an organization that turned proactivity on, with a model
    to run it on and a published starter agent, who has not opted out (#2301)."""
    result = await db.execute(
        select(
            OrganizationMember.organization_id,
            OrganizationMember.user_id,
            User.time_zone,
            User.working_hours,
            Organization.proactive_days,
            Organization.proactive_hour,
            Organization.proactive_timing,
        )
        .join(User, User.id == OrganizationMember.user_id)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .join(
            Agent,
            and_(
                Agent.organization_id == OrganizationMember.organization_id,
                Agent.slug == agent_slug,
                Agent.current_version_id.is_not(None),
            ),
        )
        .where(
            User.is_active.is_(True),
            User.proactive_opt_out.is_(False),
            Organization.proactive_enabled.is_(True),
            Organization.proactive_model_profile_id.is_not(None),
        )
    )
    return [SweepCandidate(*row) for row in result.all()]


BRIEFING_EVERY = timedelta(hours=20)
"""How long after one morning briefing the next may look again: the sweep's
window passes the same hour several times, and the next morning is a day on."""


async def briefing_candidates(db: AsyncSession, *, now: datetime) -> list[SweepCandidate]:
    """Active members a morning briefing may have something to say to.

    Members of organizations with watches on who have a finding that is still
    open, was not sent at once, and is in no earlier briefing (#2301); and, in
    an organization with Daily briefing & suggestions on, members who have not
    opted out and were not briefed in the last `BRIEFING_EVERY` (#3959). The
    job decides whether anything waits.
    """
    waiting = (
        select(Suggestion.id)
        .where(
            Suggestion.organization_id == OrganizationMember.organization_id,
            Suggestion.user_id == OrganizationMember.user_id,
            Suggestion.kind == SuggestionKind.FINDING.value,
            Suggestion.status == SuggestionStatus.OPEN.value,
            Suggestion.urgent.is_(False),
            Suggestion.briefed_at.is_(None),
        )
        .exists()
    )
    result = await db.execute(
        select(
            OrganizationMember.organization_id,
            OrganizationMember.user_id,
            User.time_zone,
            User.working_hours,
            Organization.proactive_days,
            Organization.proactive_hour,
            Organization.proactive_timing,
        )
        .join(User, User.id == OrganizationMember.user_id)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(
            User.is_active.is_(True),
            or_(
                and_(Organization.proactive_watches_enabled.is_(True), waiting),
                and_(
                    Organization.proactive_enabled.is_(True),
                    User.proactive_opt_out.is_(False),
                    or_(
                        OrganizationMember.briefed_at.is_(None),
                        OrganizationMember.briefed_at <= now - BRIEFING_EVERY,
                    ),
                ),
            ),
        )
    )
    return [SweepCandidate(*row) for row in result.all()]


async def mark_briefed(db: AsyncSession, member: OrganizationMember, *, at: datetime) -> None:
    """Record that the member's morning briefing looked at `at`."""
    member.briefed_at = at
    await db.flush()


async def list_for_org(
    db: AsyncSession,
    organization_id: UUID,
    *,
    skip: int = 0,
    limit: int = 100,
) -> list[tuple[OrganizationMember, str, str | None, str | None, int | None]]:
    """Return (member, email, full_name, avatar_url, avatar_color) tuples by join date.

    `id` breaks the tie, and it is what makes paging through this safe. Two people
    invited in one request share a `joined_at`, Postgres is free to return tied
    rows in either order, and a page boundary falling inside a tie then shows one
    member twice and another never - the same defect the sessions listing has its
    own tie-breaker for. `useMembers` reads every page to fill the conversation
    share picker, so an unstable order there is a colleague who cannot be shared
    with (#931).
    """
    result = await db.execute(
        select(
            OrganizationMember,
            User.email,
            User.full_name,
            User.avatar_url,
            User.avatar_color,
        )
        .join(User, User.id == OrganizationMember.user_id)
        .where(OrganizationMember.organization_id == organization_id)
        .order_by(OrganizationMember.joined_at.asc(), OrganizationMember.id)
        .offset(skip)
        .limit(limit)
    )
    return [(row[0], row[1], row[2], row[3], row[4]) for row in result.all()]


class MemberZone(NamedTuple):
    """An active member with what decides when a weekly message reaches them."""

    organization_id: UUID
    organization_name: str
    user_id: UUID
    role: str
    is_app_admin: bool
    time_zone: str | None
    locale: str | None
    custom_role: CustomRole | None = None


async def _member_zones(db: AsyncSession, *where: ColumnElement[bool]) -> list[MemberZone]:
    result = await db.execute(
        select(
            OrganizationMember.organization_id,
            Organization.name,
            User.id,
            OrganizationMember.role,
            User.is_app_admin,
            User.time_zone,
            User.locale,
            CustomRole,
        )
        .join(User, User.id == OrganizationMember.user_id)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .outerjoin(CustomRole, CustomRole.id == OrganizationMember.custom_role_id)
        .where(User.is_active.is_(True), *where)
        .order_by(OrganizationMember.organization_id, User.id)
    )
    return [MemberZone(*row) for row in result.all()]


async def list_member_zones(db: AsyncSession, *, organization_id: UUID) -> list[MemberZone]:
    """Every active member of an organization, with their own time zone."""
    return await _member_zones(db, OrganizationMember.organization_id == organization_id)


async def list_member_zones_across_organizations(db: AsyncSession) -> list[MemberZone]:
    """Every active member of every organization, for a schedule that plans across tenants."""
    return await _member_zones(db)


class MemberIdentity(NamedTuple):
    """What a listing shows about a person: their address and their face."""

    email: str | None
    avatar_url: str | None


async def get_active_ids(
    db: AsyncSession, *, organization_id: UUID, user_ids: list[UUID]
) -> dict[UUID, UUID]:
    """Map user id -> the id of their active membership, for those who have one.

    The batch form of `get_active`, for a listing that must tell whose membership is
    still the one a stored id names.
    """
    if not user_ids:
        return {}
    result = await db.execute(
        select(OrganizationMember.user_id, OrganizationMember.id)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id.in_(user_ids),
            User.is_active.is_(True),
        )
    )
    return dict(result.all())


async def get_identities_for_users(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_ids: list[UUID],
) -> dict[UUID, MemberIdentity]:
    """Map user id -> email and avatar for members of one organization.

    The same tenant restriction as `get_emails_for_users`, and for the same
    reason: a grant list must not become a way to resolve people outside it.
    Separate from that function rather than replacing it because most callers
    want a name and would carry an avatar they never render.
    """
    if not user_ids:
        return {}
    result = await db.execute(
        select(OrganizationMember.user_id, User.email, User.avatar_url)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id.in_(user_ids),
        )
    )
    return {
        user_id: MemberIdentity(email=email, avatar_url=avatar_url)
        for user_id, email, avatar_url in result.all()
    }


async def get_emails_for_users(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_ids: list[UUID],
) -> dict[UUID, str | None]:
    """Map user id -> email for members of one organization.

    Restricted to members so a grant list cannot be used to resolve the email of
    someone outside the tenant.
    """
    if not user_ids:
        return {}
    result = await db.execute(
        select(OrganizationMember.user_id, User.email)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id.in_(user_ids),
        )
    )
    return {row[0]: row[1] for row in result.all()}


async def roles_in(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID | None = None
) -> dict[UUID, str]:
    """Everybody's role in the organization, or only this person's."""
    query = select(OrganizationMember.user_id, OrganizationMember.role).where(
        OrganizationMember.organization_id == organization_id
    )
    if user_id is not None:
        query = query.where(OrganizationMember.user_id == user_id)
    return dict((await db.execute(query)).all())


async def list_member_ids_for(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_ids: list[UUID],
    hold_membership: bool = False,
) -> set[UUID]:
    """Which of `user_ids` are active members of this organization.

    The membership join is the security property, not an optimisation. These
    ids come from an agent's spec - `AlertSpec.user_ids`, written by whoever
    may edit the agent - so without the join an author could name a user id
    from another organization and have them notified of the agent's name,
    their organization's name and what a run spent. `get_emails_for_users`
    above carries the same restriction for the same reason, but this is
    identity-only (#1598): a channel's preference is applied afterward, per
    recipient, not folded into who is a candidate at all.

    Also filters on `is_active`: a deactivated member contributes nothing
    rather than raising - a spec naming one person who has left must not
    silence the rest of the audience.
    """
    if not user_ids:
        return set()
    query = (
        select(User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id.in_(user_ids),
            User.is_active.is_(True),
        )
    )
    if hold_membership:
        # Keep the membership until the admission commits. Departures take the
        # corresponding write lock before enumerating this person's rooms.
        query = query.order_by(OrganizationMember.user_id).with_for_update(
            read=True, key_share=True, of=OrganizationMember
        )
    result = await db.execute(query)
    return {row[0] for row in result.all()}


async def list_user_ids(db: AsyncSession, *, organization_id: UUID) -> list[UUID]:
    """Every member's user id, active or not, for teardown that must reach them all."""
    result = await db.execute(
        select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == organization_id
        )
    )
    return list(result.scalars().all())


async def list_organization_ids(db: AsyncSession, *, user_id: UUID) -> list[UUID]:
    """Every organization the user is a member of, for teardown that must reach them all."""
    result = await db.execute(
        select(OrganizationMember.organization_id).where(OrganizationMember.user_id == user_id)
    )
    return list(result.scalars().all())


async def list_member_ids_by_role(
    db: AsyncSession,
    *,
    organization_id: UUID,
    roles: list[str],
    with_app_admins: bool = False,
) -> list[UUID]:
    """User ids of the members holding one of `roles`, and the app admins among
    the members when `with_app_admins` asks for them.

    Identity only, no preference filter (#1598): a notification write happens
    once per resolved *person*, and a channel's preference is applied
    afterward, per recipient - never folded into who is a candidate at all.
    """
    result = await db.execute(
        select(User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            OrganizationMember.organization_id == organization_id,
            or_(OrganizationMember.role.in_(roles), User.is_app_admin.is_(True))
            if with_app_admins
            else OrganizationMember.role.in_(roles),
            User.is_active.is_(True),
        )
    )
    return [row[0] for row in result.all()]


def holding(perm: Perm, *, scope: Scope | None = None) -> ColumnElement[bool]:
    """Memberships whose role holds `perm`, at `scope` or wider when given.

    A built-in role by its catalog entry, a custom role by its stored
    permissions, so a query naming who may do something never has to list role
    names - which a custom role could never appear in.
    """
    floor = scope or Scope.OWN
    builtin = [
        name
        for name, perms in ROLE_PERMS.items()
        if perms.get(perm, Scope.NONE) is not Scope.NONE and perms[perm] >= floor
    ]
    wide_enough = [held.value for held in Scope if held is not Scope.NONE and held >= floor]
    custom = select(CustomRole.id).where(CustomRole.permissions[perm.value].astext.in_(wide_enough))
    return or_(OrganizationMember.role.in_(builtin), OrganizationMember.custom_role_id.in_(custom))


async def list_member_ids_holding(
    db: AsyncSession,
    *,
    organization_id: UUID,
    perm: Perm,
    scope: Scope | None = None,
    with_app_admins: bool = False,
) -> list[UUID]:
    """User ids of the active members holding `perm` (see :func:`holding`), and the app
    admins among the members when `with_app_admins` asks for them.

    Identity only, no preference filter, for the same reason
    `list_member_ids_by_role` is (#1598).
    """
    held = holding(perm, scope=scope)
    result = await db.execute(
        select(User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            OrganizationMember.organization_id == organization_id,
            or_(held, User.is_app_admin.is_(True)) if with_app_admins else held,
            User.is_active.is_(True),
        )
    )
    return [row[0] for row in result.all()]


async def list_app_admin_ids(db: AsyncSession) -> list[UUID]:
    """User ids of the deployment's app admins.

    Identity only, no preference filter, for the same reason
    `list_member_ids_by_role` is (#1598).
    """
    result = await db.execute(
        select(User.id).where(User.is_app_admin.is_(True), User.is_active.is_(True))
    )
    return [row[0] for row in result.all()]


async def has_membership_in_any(
    db: AsyncSession,
    *,
    user_id: UUID,
    organization_ids: list[UUID],
    roles: list[str] | None = None,
) -> bool:
    """Whether `user_id` currently belongs to any of `organization_ids`.

    `roles`, when given, narrows to holding one of them - an announcement's
    audience can be narrowed to owners and admins (Decision 5), and a member
    demoted out of every named role no longer qualifies even though their
    plain membership survives.
    """
    conditions = [
        OrganizationMember.user_id == user_id,
        OrganizationMember.organization_id.in_(organization_ids),
    ]
    if roles is not None:
        conditions.append(OrganizationMember.role.in_(roles))
    return (await db.scalar(select(OrganizationMember.id).where(*conditions).limit(1))) is not None


async def has_any_membership(
    db: AsyncSession,
    *,
    user_id: UUID,
    roles: list[str] | None = None,
) -> bool:
    """Whether `user_id` currently belongs to any organization at all.

    The "all organizations" half of an announcement's audience (Decision 5):
    reaching everybody means everybody who is currently a member of something,
    not a hardcoded list of organizations that existed when it was sent.
    """
    conditions = [OrganizationMember.user_id == user_id]
    if roles is not None:
        conditions.append(OrganizationMember.role.in_(roles))
    return (await db.scalar(select(OrganizationMember.id).where(*conditions).limit(1))) is not None


async def list_member_ids_for_audience(
    db: AsyncSession,
    *,
    organization_ids: list[UUID] | Literal["all"],
    roles: list[str] | None = None,
) -> set[UUID]:
    """Every active member currently matching an announcement's audience
    spec (#1598, Decision 5) - resolved fresh at send time, the same
    membership `has_any_membership`/`has_membership_in_any` re-check at read
    time. `"all organizations"` means everybody who is currently a member of
    something, not a snapshot of who belonged when it was sent; a
    role-narrowed spec matches only those roles, in any of the named
    organizations (or in any organization at all, for `"all"`). `roles` is a
    set of names rather than one, because an `"admin"` audience means owners
    too - `announcement_audience_roles` is the single place that widening is
    decided, read by the read-time gate as well, so the two ends of a send
    cannot disagree about who was in the audience.

    Identity only, no preference filter - the same split every other
    audience resolver in this feature draws (Decision 4): a channel's
    preference is applied afterward, per recipient, never folded into who is
    a candidate at all.
    """
    if organization_ids != "all" and not organization_ids:
        return set()
    conditions = [User.is_active.is_(True)]
    if organization_ids != "all":
        conditions.append(OrganizationMember.organization_id.in_(organization_ids))
    if roles is not None:
        conditions.append(OrganizationMember.role.in_(roles))
    result = await db.execute(
        select(User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(*conditions)
        .distinct()
    )
    return {row[0] for row in result.all()}


async def count_for_org(db: AsyncSession, organization_id: UUID) -> int:
    result = await db.execute(
        select(func.count(OrganizationMember.id)).where(
            OrganizationMember.organization_id == organization_id
        )
    )
    return result.scalar() or 0


async def count_active_for_org(db: AsyncSession, organization_id: UUID) -> int:
    """Members whose account can still sign in - what a per-member allowance scales by.

    Joined against `User.is_active`, the same test `get_active` reads a single membership
    through: a deactivated account cannot write, so counting its row would inflate a budget
    nothing is producing traffic against. Used by the Virtual Tables retention sweep to size
    one organization's daily removal budget off how many members could actually be writing,
    rather than assuming exactly one.
    """
    result = await db.execute(
        select(func.count(OrganizationMember.id))
        .join(User, User.id == OrganizationMember.user_id)
        .where(OrganizationMember.organization_id == organization_id, User.is_active.is_(True))
    )
    return result.scalar() or 0


async def first_owner_id(
    db: AsyncSession, *, organization_id: UUID, lock_user: bool = False
) -> UUID | None:
    """The earliest-joined owner - who system-made rows are attributed to.

    Lock the user with KEY SHARE before writing rows that will reference them.
    If deletion won the lock first, the join can select the next owner.
    """
    query = (
        select(OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role == OrgRole.OWNER.value,
        )
        .order_by(OrganizationMember.joined_at.asc())
    )
    if lock_user:
        query = query.join(User, User.id == OrganizationMember.user_id).with_for_update(
            of=User, read=True, key_share=True
        )
    return await db.scalar(query.limit(1))


async def other_owner_id(
    db: AsyncSession, *, organization_id: UUID, exclude_user_id: UUID
) -> UUID | None:
    """The earliest-joined owner who is not this user - who a shared org is handed
    to when its creator's account is deleted (#9)."""
    return await db.scalar(
        select(OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role == OrgRole.OWNER.value,
            OrganizationMember.user_id != exclude_user_id,
        )
        .order_by(OrganizationMember.joined_at.asc())
        .limit(1)
    )


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    role: str = OrgRole.MEMBER.value,
    custom_role_id: UUID | None = None,
    invited_by_user_id: UUID | None = None,
    source: MembershipSource = MembershipSource.MANUAL,
) -> OrganizationMember:
    member = OrganizationMember(
        organization_id=organization_id,
        user_id=user_id,
        role=role,
        custom_role_id=custom_role_id,
        invited_by_user_id=invited_by_user_id,
        source=source.value,
    )
    db.add(member)
    await db.flush()
    await db.refresh(member)
    return member


async def list_for_user_by_source(
    db: AsyncSession, *, user_id: UUID, source: MembershipSource
) -> list[OrganizationMember]:
    """Every membership of one person that one writer maintains, by organization id.

    The order is the order a caller locking each membership takes its locks in, so
    two writers ending the same memberships cannot wait on each other.
    """
    result = await db.execute(
        select(OrganizationMember)
        .where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.source == source.value,
        )
        .order_by(OrganizationMember.organization_id)
    )
    return list(result.scalars().all())


async def set_personal_starters(
    db: AsyncSession, member: OrganizationMember, *, starters: list[str], at: datetime
) -> OrganizationMember:
    """Keep the first messages written for this person in this organization."""
    member.personal_starters = starters
    member.personal_starters_at = at
    await db.flush()
    await db.refresh(member)
    return member


async def update_role(
    db: AsyncSession,
    member: OrganizationMember,
    *,
    role: str,
    custom_role_id: UUID | None = None,
    source: MembershipSource | None = None,
) -> OrganizationMember:
    """Change a membership's role, and who maintains it when `source` is given.

    `custom_role_id` goes with the role `custom`; giving a built-in role clears it.
    """
    member.role = role
    member.custom_role_id = custom_role_id
    if source is not None:
        member.source = source.value
    await db.flush()
    await db.refresh(member)
    return member


async def delete(db: AsyncSession, member: OrganizationMember) -> None:
    await db.delete(member)
    await db.flush()


async def get_names_for_users(
    db: AsyncSession, *, organization_id: UUID, user_ids: list[UUID]
) -> dict[UUID, str]:
    """Resolve reviewer display names only while they remain members of this tenant."""
    if not user_ids:
        return {}
    rows = await db.execute(
        select(
            OrganizationMember.user_id,
            func.coalesce(func.nullif(func.trim(User.full_name), ""), User.email),
        )
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id.in_(user_ids),
        )
    )
    return dict(rows.all())


async def find_active(
    db: AsyncSession, *, organization_id: UUID, term: str
) -> list[tuple[UUID, str, str | None]]:
    """The active members whose address or full name is `term`, ignoring case, as
    `(user_id, email, full_name)` - more than one when a name is shared."""
    wanted = term.lower()  # as Postgres `lower()` folds it, not `casefold()`
    result = await db.execute(
        select(User.id, User.email, User.full_name)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            OrganizationMember.organization_id == organization_id,
            User.is_active.is_(True),
            or_(func.lower(User.email) == wanted, func.lower(User.full_name) == wanted),
        )
        .order_by(User.email)
    )
    return [(row[0], row[1], row[2]) for row in result.all()]


async def set_console_preferences(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    changes: dict[str, bool | None] | None,
) -> OrganizationMember:
    """Atomically patch one membership; null clears inheritance overrides."""
    value = (
        null()
        if changes is None
        else func.jsonb_strip_nulls(
            func.coalesce(OrganizationMember.chat_home_preferences, cast({}, JSONB)).op("||")(
                cast(changes, JSONB)
            )
        )
    )
    result = await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
        .values(chat_home_preferences=value)
        .returning(OrganizationMember)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one()


async def set_onboarding_reminders(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    changes: dict[str, bool | int | None] | None,
) -> OrganizationMember:
    """Atomically patch one membership; null clears inheritance overrides."""
    value = (
        null()
        if changes is None
        else func.jsonb_strip_nulls(
            func.coalesce(OrganizationMember.onboarding_reminders, cast({}, JSONB)).op("||")(
                cast(changes, JSONB)
            )
        )
    )
    result = await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
        .values(onboarding_reminders=value)
        .returning(OrganizationMember)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one()


async def set_chat_cost_preference(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, visible: bool | None
) -> OrganizationMember | None:
    result = await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
        .values(chat_costs_visible=visible)
        .returning(OrganizationMember)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one_or_none()


async def set_console_presentation(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    changes: dict[str, JsonValue] | None,
) -> OrganizationMember | None:
    value = (
        null()
        if changes is None
        else func.jsonb_strip_nulls(
            func.coalesce(OrganizationMember.console_preferences, cast({}, JSONB)).op("||")(
                cast(changes, JSONB)
            )
        )
    )
    result = await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
        .values(console_preferences=value)
        .returning(OrganizationMember)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one_or_none()
