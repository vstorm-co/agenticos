"""Where a member's own activity is recorded, and the write that records it.

Against Postgres: the conditional update and the membership each auth path reads
are the database's answers, not a mock's.
"""

import uuid
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api.deps import get_active_organization, get_auth_context, get_path_org_context
from app.core.audit import set_impersonator
from app.core.permissions import AuthContext, Perm
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import member as member_repo
from app.schemas.api_key import ApiKeyCreate
from app.services import member_activity
from app.services.api_key import ApiKeyService
from app.services.channels.router import ChannelMessageRouter

pytestmark = pytest.mark.anyio


@contextmanager
def _stamps() -> Iterator[list[tuple[uuid.UUID, uuid.UUID]]]:
    """The stamps queued while the block runs, as (organization, user) pairs."""
    queued: list[tuple[uuid.UUID, uuid.UUID]] = []

    def spawn(_db: object, coro: Coroutine[Any, Any, Any], *, name: str) -> None:
        frame = coro.cr_frame
        assert frame is not None
        queued.append((frame.f_locals["organization_id"], frame.f_locals["user_id"]))
        coro.close()

    with patch.object(member_activity, "spawn_after_commit", side_effect=spawn):
        yield queued


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


async def _person(db: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    return user


async def _organization(db: AsyncSession, founder: User) -> Organization:
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=founder.id
    )
    db.add(organization)
    await db.flush()
    return organization


async def _join(
    db: AsyncSession,
    organization: Organization,
    user: User,
    *,
    role: str = "owner",
    last_active_at: datetime | None = None,
) -> OrganizationMember:
    membership = OrganizationMember(
        organization_id=organization.id, user_id=user.id, role=role, last_active_at=last_active_at
    )
    db.add(membership)
    await db.flush()
    return membership


async def _last_active(db: AsyncSession, membership: OrganizationMember) -> datetime | None:
    await db.refresh(membership)
    return membership.last_active_at


class TestTheWrite:
    async def test_a_member_never_seen_is_stamped(self, db: AsyncSession) -> None:
        person = await _person(db)
        membership = await _join(db, await _organization(db, person), person)
        at = datetime.now(UTC)

        await member_repo.stamp_active(
            db,
            organization_id=membership.organization_id,
            user_id=person.id,
            at=at,
            stale_before=at - timedelta(hours=1),
        )

        assert await _last_active(db, membership) == at

    async def test_a_fresh_stamp_is_kept(self, db: AsyncSession) -> None:
        person = await _person(db)
        fresh = datetime.now(UTC) - timedelta(minutes=10)
        membership = await _join(db, await _organization(db, person), person, last_active_at=fresh)
        at = datetime.now(UTC)

        await member_repo.stamp_active(
            db,
            organization_id=membership.organization_id,
            user_id=person.id,
            at=at,
            stale_before=at - timedelta(hours=1),
        )

        assert await _last_active(db, membership) == fresh

    async def test_a_stale_stamp_moves_forward_in_its_own_organization_only(
        self, db: AsyncSession
    ) -> None:
        person = await _person(db)
        stale = datetime.now(UTC) - timedelta(days=3)
        here = await _join(db, await _organization(db, person), person, last_active_at=stale)
        elsewhere = await _join(db, await _organization(db, person), person, last_active_at=stale)
        at = datetime.now(UTC)

        await member_repo.stamp_active(
            db,
            organization_id=here.organization_id,
            user_id=person.id,
            at=at,
            stale_before=at - timedelta(hours=1),
        )

        assert await _last_active(db, here) == at
        assert await _last_active(db, elsewhere) == stale


class TestTheConsole:
    async def test_a_request_stamps_the_member_in_the_active_organization(
        self, db: AsyncSession
    ) -> None:
        person = await _person(db)
        organization = await _organization(db, person)
        await _join(db, organization, person)
        request = _request()
        org = await get_active_organization(request, person, db, x_organization_id=organization.id)

        with _stamps() as queued:
            await get_auth_context(request, person, org, db)

        assert queued == [(organization.id, person.id)]

    async def test_a_request_inside_the_window_queues_nothing(self, db: AsyncSession) -> None:
        person = await _person(db)
        organization = await _organization(db, person)
        await _join(db, organization, person, last_active_at=datetime.now(UTC))
        request = _request()
        org = await get_active_organization(request, person, db, x_organization_id=organization.id)

        with _stamps() as queued:
            await get_auth_context(request, person, org, db)

        assert queued == []

    async def test_an_impersonated_request_is_not_the_members_activity(
        self, db: AsyncSession
    ) -> None:
        person = await _person(db)
        organization = await _organization(db, person)
        await _join(db, organization, person)
        request = _request()
        org = await get_active_organization(request, person, db, x_organization_id=organization.id)

        set_impersonator(uuid.uuid4())
        try:
            with _stamps() as queued:
                await get_auth_context(request, person, org, db)
        finally:
            set_impersonator(None)

        assert queued == []

    async def test_a_page_naming_the_organization_stamps_it(self, db: AsyncSession) -> None:
        person = await _person(db)
        organization = await _organization(db, person)
        await _join(db, organization, person)

        with _stamps() as queued:
            await get_path_org_context(organization.id, _request(), person, db)

        assert queued == [(organization.id, person.id)]

    async def test_a_deployment_admin_outside_the_organization_stamps_nothing(
        self, db: AsyncSession
    ) -> None:
        founder = await _person(db)
        organization = await _organization(db, founder)
        admin = await _person(db)
        admin.is_app_admin = True
        await db.flush()

        with _stamps() as queued:
            await get_path_org_context(organization.id, _request(), admin, db)

        assert queued == []


class TestKeys:
    async def test_a_key_the_member_issued_stamps_its_organization(self, db: AsyncSession) -> None:
        person = await _person(db)
        organization = await _organization(db, person)
        await _join(db, organization, person)
        ctx = AuthContext(user_id=person.id, organization_id=organization.id, role="owner")
        created = await ApiKeyService(db).create(
            ctx, ApiKeyCreate(name="script", scopes=[Perm.AGENTS_VIEW])
        )

        with _stamps() as queued:
            await ApiKeyService(db).authenticate(created.key)

        assert queued == [(organization.id, person.id)]

    async def test_a_key_the_platform_minted_is_not_the_person(self, db: AsyncSession) -> None:
        person = await _person(db)
        organization = await _organization(db, person)
        await _join(db, organization, person)
        raw, _row = await ApiKeyService(db)._mint(
            organization_id=organization.id,
            user_id=person.id,
            name="Platform assistant",
            scopes=[],
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            oauth_grant_id=None,
            internal=True,
        )

        with _stamps() as queued:
            await ApiKeyService(db).authenticate(raw)

        assert queued == []


class TestChatAccounts:
    async def _bot_and_identity(
        self, db: AsyncSession, linked: User | None
    ) -> tuple[ChannelBot, ChannelIdentity]:
        founder = await _person(db)
        organization = await _organization(db, founder)
        bot = ChannelBot(
            organization_id=organization.id, platform="slack", name="Bot", token_encrypted="x"
        )
        identity = ChannelIdentity(
            platform="slack",
            platform_user_id=uuid.uuid4().hex,
            user_id=None if linked is None else linked.id,
        )
        db.add_all([bot, identity])
        await db.flush()
        return bot, identity

    async def test_a_linked_members_message_stamps_the_bots_organization(
        self, db: AsyncSession
    ) -> None:
        person = await _person(db)
        bot, identity = await self._bot_and_identity(db, person)
        organization = await db.get(Organization, bot.organization_id)
        assert organization is not None
        await _join(db, organization, person, role="member")

        with _stamps() as queued:
            ChannelMessageRouter()._note_sender_activity(db, bot, identity)

        assert queued == [(bot.organization_id, person.id)]

    async def test_an_unlinked_sender_stamps_nothing(self, db: AsyncSession) -> None:
        bot, identity = await self._bot_and_identity(db, None)

        with _stamps() as queued:
            ChannelMessageRouter()._note_sender_activity(db, bot, identity)

        assert queued == []
