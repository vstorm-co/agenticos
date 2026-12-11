"""API keys and vault secrets in housekeeping, against a real database.

What a mock cannot show: that the key thresholds compare against the stored
last use and creation time, that only the key's owner is shown its suggestion,
that the unused-key policy warns once, revokes a week later at the earliest and
stops for a use, a Keep or being switched off - in its own organization only -
and that a secret anything refers to, by a column or inside a spec, is never
offered for deletion.
"""

import asyncio
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import Column, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, Perm
from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME
from app.db.base import Base
from app.db.locks import LockScope, hold_subject, try_hold_subject
from app.db.models.agent import AgentStatus, AgentVersion
from app.db.models.agent_run import AgentRun
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.db.models.event_source import EventSource, EventSourceCredential
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.oauth import OAuthClient, OAuthGrant
from app.db.models.organization_secret import OrganizationSecret
from app.repositories import agent_run_repo, member_repo, secret_references_repo
from app.schemas.housekeeping import (
    HousekeepingFindingList,
    HousekeepingKeepCreate,
    HousekeepingSettingsUpdate,
)
from app.schemas.local_target import LocalTarget, NativeConversationTarget
from app.services.api_key import ApiKeyService
from app.services.housekeeping import ApiKeyRevocationPolicy, HousekeepingService
from app.services.member import end_membership
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _key(
    tenant: Tenant,
    *,
    owner: AuthContext | None = None,
    created_days: int = 400,
    used_days: int | None = None,
    **fields: object,
) -> ApiKey:
    key = ApiKey(
        organization_id=tenant.org.id,
        user_id=(owner or tenant.owner).user_id,
        name=f"ci-{uuid.uuid4().hex[:6]}",
        prefix=uuid.uuid4().hex[:12],
        key_hash=uuid.uuid4().hex,
        scopes=["agents:run"],
        created_at=_days_ago(created_days),
        last_used_at=None if used_days is None else _days_ago(used_days),
        **fields,
    )
    tenant.db.add(key)
    await tenant.db.flush()
    return key


async def _secret(
    tenant: Tenant,
    *,
    created_days: int = 60,
    kind: str = "api_key",
    visibility: str = "org",
    owner: AuthContext | None = None,
    name: str | None = None,
    mcp_oauth_server: str | None = None,
) -> OrganizationSecret:
    secret = OrganizationSecret(
        organization_id=tenant.org.id,
        name=name or f"key-{uuid.uuid4().hex[:6]}",
        kind=kind,
        purpose="custom",
        owner_user_id=(owner or tenant.owner).user_id,
        visibility=visibility,
        mcp_oauth_server=mcp_oauth_server,
        sealed_secret="sealed",
        created_at=_days_ago(created_days),
    )
    tenant.db.add(secret)
    await tenant.db.flush()
    return secret


async def _policy(tenant: Tenant, *, days: int = 90, enabled: bool = True) -> None:
    await HousekeepingService(tenant.db).update_settings(
        tenant.owner,
        HousekeepingSettingsUpdate.model_validate(
            {"key_auto_revoke_policy": {"enabled": enabled, "days": days}}
        ),
    )


async def _notices(db: AsyncSession, key: ApiKey) -> list[dict[str, object]]:
    rows = await db.scalars(
        select(Notification.render_context)
        .where(
            Notification.event_type == NotificationEventType.API_KEY_REVOCATION.value,
            Notification.recipient_user_id == key.user_id,
            Notification.occurrence_id.startswith(str(key.id)),
        )
        .order_by(Notification.created_at)
    )
    return [context or {} for context in rows]


def _wordings(notices: list[dict[str, object]]) -> list[str]:
    return sorted(str(notice.get("wording")) for notice in notices)


def _worded(notices: list[dict[str, object]], wording: str) -> list[dict[str, object]]:
    return [notice for notice in notices if notice.get("wording") == wording]


async def _oauth_key(tenant: Tenant) -> ApiKey:
    client_id = f"c-{uuid.uuid4().hex[:8]}"
    tenant.db.add(OAuthClient(client_id=client_id, info={}))
    await tenant.db.flush()
    grant = OAuthGrant(
        client_id=client_id,
        user_id=tenant.owner.user_id,
        organization_id=tenant.org.id,
        scopes=["agents:run"],
    )
    tenant.db.add(grant)
    await tenant.db.flush()
    return await _key(tenant, used_days=300, oauth_grant_id=grant.id)


class TestUnusedKeys:
    async def test_a_key_unused_past_90_days_is_offered_for_revocation(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        early = await _key(tenant, used_days=89)
        due = await _key(tenant, used_days=90)
        late = await _key(tenant, used_days=91)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert ("api_key", due.id, "api_key_unused") in found
        assert ("api_key", late.id, "api_key_unused") in found
        assert ("api_key", early.id, "api_key_unused") not in found

    async def test_a_key_never_used_counts_from_its_creation_after_30_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        early = await _key(tenant, created_days=29)
        due = await _key(tenant, created_days=30)
        late = await _key(tenant, created_days=31)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert {resource_id for _, resource_id, _ in found} == {due.id, late.id}
        listed = await HousekeepingService(db).findings(tenant.owner, resource_type="api_key")
        reasons = {
            item.resource_id: (item.reason_key, item.params["days"]) for item in listed.items
        }
        assert reasons[late.id] == ("never_used", 31)
        assert early.id not in reasons

    async def test_platform_oauth_revoked_and_expired_keys_are_never_offered(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _key(tenant, internal=True)
        await _oauth_key(tenant)
        await _key(tenant, revoked_at=_days_ago(5))
        await _key(tenant, expires_at=_days_ago(1))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_switched_off_thresholds_offer_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _key(tenant, used_days=200)
        await _key(tenant, created_days=200)
        await HousekeepingService(db).update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {
                    "api_access_unused": {"enabled": False},
                    "api_access_never_used": {"enabled": False},
                }
            ),
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_only_the_keys_owner_sees_its_suggestion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        admin = await tenant.person("admin")
        key = await _key(tenant, owner=member, used_days=120)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        mine = await HousekeepingService(db).findings(member)
        assert [(item.resource_id, item.personal) for item in mine.items] == [(key.id, True)]
        assert mine.items[0].estimated_monthly_usd is None
        for other in (admin, tenant.owner):
            assert (await HousekeepingService(db).findings(other)).items == []
            assert (await HousekeepingService(db).summary(other)).items == []

    async def test_revoking_a_key_by_hand_closes_its_suggestion_at_once(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        key = await _key(tenant, used_days=120)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        await ApiKeyService(db).revoke(tenant.owner, key.id)

        assert (await HousekeepingService(db).findings(tenant.owner)).items == []
        assert await _open(db, tenant.org) == set()
        result = await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        assert result.closed == 0

    async def test_a_kept_key_is_not_offered(self, db: AsyncSession, tenant: Tenant) -> None:
        key = await _key(tenant, used_days=120)
        await HousekeepingService(db).record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="api_key", resource_id=key.id, reason="other", duration="3m"
            ),
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    @pytest.mark.security
    async def test_a_scoped_api_key_cannot_keep_its_issuers_key(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=120)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        through_key = replace(member, api_key_id=uuid.uuid4(), key_scopes=frozenset(Perm))

        assert (await HousekeepingService(db).findings(through_key)).items == []
        with pytest.raises(NotFoundError):
            await HousekeepingService(db).record_keep(
                through_key,
                HousekeepingKeepCreate(
                    resource_type="api_key", resource_id=key.id, reason="other", duration="never"
                ),
            )
        assert [
            item.resource_id for item in (await HousekeepingService(db).findings(member)).items
        ] == [key.id]

    async def test_a_key_behind_unfinished_work_is_neither_offered_nor_revoked(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=30)
        key = await _key(tenant, used_days=300)
        db.add(
            BackgroundJob(
                kind="run-agent",
                pool="agent",
                status="queued",
                max_attempts=3,
                organization_id=tenant.org.id,
                payload={"api_key_id": str(key.id)},
            )
        )
        await db.flush()

        policy = ApiKeyRevocationPolicy(db)
        first = await policy.apply(tenant.org.id, now=NOW)
        later = await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert (first.warned, later.warned, later.revoked) == (0, 0, 0)
        assert await _open(db, tenant.org) == set()
        await db.refresh(key)
        assert key.revoked_at is None


class TestRevocationPolicy:
    async def test_a_warned_key_lists_its_revocation_day_for_its_owner_and_key_managers(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=85)
        admin = await tenant.person("admin")
        colleague = await tenant.person("member")
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        service = HousekeepingService(db)

        for reader in (member, admin, tenant.owner):
            [planned] = (await service.planned_actions(reader, resource_type="api_key")).items
            assert (planned.kind, planned.resource_id) == ("revoke", key.id)
            assert planned.warned_at == NOW
            assert planned.due_at == NOW + timedelta(days=7)
        assert (await service.planned_actions(colleague, resource_type="api_key")).items == []
        assert (await service.planned_actions(member, resource_type="routine")).items == []

    async def test_a_key_manager_keeps_a_members_warned_key_without_seeing_its_suggestion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=95)
        admin = await tenant.person("admin")
        service = HousekeepingService(db)
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        await service.compute(tenant.org.id, now=NOW)
        assert (await service.findings(admin, resource_type="api_key")).items == []

        keep = await service.record_keep(
            admin,
            HousekeepingKeepCreate(
                resource_type="api_key", resource_id=key.id, reason="other", duration="3m"
            ),
        )

        assert (await service.planned_actions(member, resource_type="api_key")).items == []
        assert [
            item.id for item in (await service.keeps(admin, resource_type="api_key")).items
        ] == [keep.id]
        await service.revoke_keep(admin, keep.id)

    @pytest.mark.security
    async def test_a_member_cannot_keep_or_see_the_revocation_of_someone_elses_key(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        owner = await tenant.person("member")
        key = await _key(tenant, owner=owner, used_days=95)
        colleague = await tenant.person("editor")
        service = HousekeepingService(db)
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        through_key = replace(tenant.owner, api_key_id=uuid.uuid4(), key_scopes=frozenset(Perm))

        for reader in (colleague, through_key):
            assert (await service.planned_actions(reader, resource_type="api_key")).items == []
            with pytest.raises(NotFoundError):
                await service.record_keep(
                    reader,
                    HousekeepingKeepCreate(
                        resource_type="api_key", resource_id=key.id, reason="other", duration="3m"
                    ),
                )

    async def test_a_warned_key_kept_or_used_since_lists_no_revocation(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        kept = await _key(tenant, used_days=95)
        used = await _key(tenant, used_days=96)
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="api_key", resource_id=kept.id, reason="other", duration="3m"
            ),
        )
        used.last_used_at = NOW + timedelta(hours=1)
        await db.flush()

        assert (await service.planned_actions(tenant.owner, resource_type="api_key")).items == []
        cards = (await service.findings(tenant.owner, resource_type="api_key")).items
        assert [card.planned_action for card in cards if card.resource_id == used.id] == [None]

    async def test_warned_keys_are_listed_oldest_warning_first(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        later = await _key(tenant, used_days=85)
        earlier = await _key(tenant, used_days=86)
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        later.auto_revoke_warned_at = NOW
        earlier.auto_revoke_warned_at = NOW - timedelta(days=1)
        await db.flush()

        items = (
            await HousekeepingService(db).planned_actions(tenant.owner, resource_type="api_key")
        ).items
        assert [item.resource_id for item in items] == [earlier.id, later.id]

    async def test_the_policy_is_off_by_default(self, db: AsyncSession, tenant: Tenant) -> None:
        key = await _key(tenant, used_days=400)

        result = await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)

        assert (result.warned, result.revoked) == (0, 0)
        await db.refresh(key)
        assert key.revoked_at is None
        assert key.auto_revoke_warned_at is None

    async def test_warns_once_a_week_ahead_then_revokes_on_day_n(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        too_soon = await _key(tenant, used_days=82)
        key = await _key(tenant, used_days=83)
        policy = ApiKeyRevocationPolicy(db)

        first = await policy.apply(tenant.org.id, now=NOW)
        again = await policy.apply(tenant.org.id, now=NOW + timedelta(days=6))
        await db.refresh(too_soon)
        assert too_soon.auto_revoke_warned_at is not None
        assert (first.warned, again.warned, first.revoked + again.revoked) == (1, 1, 0)
        assert _wordings(await _notices(db, key)) == ["api_key_revocation_warning"]
        [summary] = await db.scalars(
            select(Notification.summary).where(Notification.occurrence_id.startswith(str(key.id)))
        )
        assert "A revoked key cannot be restored." in summary

        done = await policy.apply(tenant.org.id, now=NOW + timedelta(days=7))
        repeat = await policy.apply(tenant.org.id, now=NOW + timedelta(days=7))

        assert (done.revoked, repeat.revoked) == (1, 0)
        await db.refresh(key)
        await db.refresh(too_soon)
        assert key.revoked_at is not None
        assert too_soon.revoked_at is None
        notices = await _notices(db, key)
        assert _wordings(notices) == ["api_key_revocation_warning", "api_key_revoked"]
        [warning] = _worded(notices, "api_key_revocation_warning")
        assert warning["resolved"] == "done"
        audit = await db.scalar(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "api_key.revoked",
                AppAdminAuditLog.target_id == str(key.id),
            )
        )
        assert audit is not None
        assert audit.actor_user_id is None
        assert audit.details is not None
        assert audit.details["policy"] == "housekeeping.key_auto_revoke_policy"
        assert audit.details["unused_days"] == 90

    async def test_a_delayed_pass_dates_its_warning_when_it_runs(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        key = await _key(tenant, used_days=83)
        ran = NOW + timedelta(days=2)
        policy = ApiKeyRevocationPolicy(db)

        warned = await policy.apply(tenant.org.id, as_of=NOW, now=ran)
        await db.refresh(key)
        early = await policy.apply(tenant.org.id, now=ran + timedelta(days=6))
        late = await policy.apply(tenant.org.id, now=ran + timedelta(days=7))

        assert key.auto_revoke_warned_at == ran
        assert (warned.warned, early.revoked, late.revoked) == (1, 0, 1)

    async def test_a_key_past_the_limit_still_gets_a_full_week(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        key = await _key(tenant, used_days=300)
        await _policy(tenant, days=30)
        policy = ApiKeyRevocationPolicy(db)

        await policy.apply(tenant.org.id, now=NOW)
        early = await policy.apply(tenant.org.id, now=NOW + timedelta(days=6))
        late = await policy.apply(tenant.org.id, now=NOW + timedelta(days=7))

        assert (early.revoked, late.revoked) == (0, 1)
        [warning] = [
            notice
            for notice in await _notices(db, key)
            if notice["wording"] == "api_key_revocation_warning"
        ]
        assert warning["revoke_on"] == (NOW + timedelta(days=7)).date().isoformat()

    async def test_a_warned_key_is_offered_for_review_before_the_suggestion_threshold(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        key = await _key(tenant, used_days=83)

        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        listed = await HousekeepingService(db).findings(tenant.owner, resource_type="api_key")
        assert [(item.resource_id, item.params["days"]) for item in listed.items] == [(key.id, 83)]
        [warning] = await _notices(db, key)
        assert warning["days"] == 83
        assert warning["revoke_on"] == (NOW + timedelta(days=7)).date().isoformat()

    async def test_a_longer_limit_withdraws_the_warning_and_warns_again_before_the_new_date(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        key = await _key(tenant, used_days=85)
        policy = ApiKeyRevocationPolicy(db)
        await policy.apply(tenant.org.id, now=NOW)

        await _policy(tenant, days=365)
        moved = await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))
        await db.refresh(key)
        assert (moved.warned, moved.revoked) == (0, 0)
        assert key.auto_revoke_warned_at is None
        [withdrawn] = _worded(await _notices(db, key), "api_key_revocation_called_off")
        assert withdrawn["reason"] == "later"

        again = await policy.apply(tenant.org.id, now=NOW + timedelta(days=273))
        assert (again.warned, again.revoked) == (1, 0)
        warnings = [
            notice
            for notice in await _notices(db, key)
            if notice["wording"] == "api_key_revocation_warning"
        ]
        assert warnings[-1]["revoke_on"] == (NOW + timedelta(days=280)).date().isoformat()

    async def test_a_keep_recorded_during_a_revoking_pass_waits_for_it(
        self, engine: AsyncEngine, db: AsyncSession, tenant: Tenant
    ) -> None:
        """The pass takes the lock a Keep takes, before it reads the keeps or audits."""
        await _policy(tenant, days=30)
        await _key(tenant, used_days=300, auto_revoke_warned_at=_days_ago(8))

        result = await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)

        assert result.revoked == 1
        async with async_sessionmaker(engine)() as other:
            free = await try_hold_subject(
                other, LockScope.HOUSEKEEPING_PER_ORGANIZATION, tenant.org.id
            )
            await other.rollback()
        assert not free

    async def test_revoking_by_hand_during_a_pass_leaves_the_key_row_free_until_it_ends(
        self, engine: AsyncEngine, db: AsyncSession, tenant: Tenant
    ) -> None:
        """A pass holds the housekeeping lock and then locks key rows. Revoking by hand
        must wait for that lock before it touches the row, or the two deadlock."""
        key = await _key(tenant, used_days=120)
        await db.commit()
        sessions = async_sessionmaker(engine)
        async with sessions() as running_pass, sessions() as probe:
            await hold_subject(running_pass, LockScope.HOUSEKEEPING_PER_ORGANIZATION, tenant.org.id)
            revoking = asyncio.create_task(ApiKeyService(db).revoke(tenant.owner, key.id))
            for _ in range(500):
                if await probe.scalar(
                    text(
                        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
                    )
                ):
                    break
                await asyncio.sleep(0.02)
            else:
                pytest.fail("Revoking never waited for the housekeeping lock")

            locked = await probe.scalar(
                select(ApiKey.id).where(ApiKey.id == key.id).with_for_update(nowait=True)
            )
            await probe.rollback()
            await running_pass.rollback()
            revoked = await asyncio.wait_for(revoking, 10)

        assert locked == key.id
        assert revoked.revoked_at is not None

    async def test_removing_a_member_during_a_pass_leaves_their_key_rows_free_until_it_ends(
        self, engine: AsyncEngine, db: AsyncSession, tenant: Tenant
    ) -> None:
        """Ending a membership revokes the member's keys, so it waits for the lock a
        pass holds before it locks key rows, as revoking one by hand does."""
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=120)
        membership = await member_repo.get(
            db, organization_id=tenant.org.id, user_id=member.user_id
        )
        assert membership is not None
        await db.commit()
        sessions = async_sessionmaker(engine)
        async with sessions() as running_pass, sessions() as probe:
            await hold_subject(running_pass, LockScope.HOUSEKEEPING_PER_ORGANIZATION, tenant.org.id)
            ending = asyncio.create_task(
                end_membership(db, membership, actor_user_id=tenant.owner.user_id)
            )
            for _ in range(500):
                if await probe.scalar(
                    text(
                        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
                    )
                ):
                    break
                await asyncio.sleep(0.02)
            else:
                pytest.fail("Ending the membership never waited for the housekeeping lock")

            locked = await probe.scalar(
                select(ApiKey.id).where(ApiKey.id == key.id).with_for_update(nowait=True)
            )
            await probe.rollback()
            await running_pass.rollback()
            await asyncio.wait_for(ending, 10)

        assert locked == key.id
        await db.refresh(key)
        assert key.revoked_at is not None

    async def test_a_use_after_the_warning_starts_the_clock_again(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        key = await _key(tenant, used_days=85)
        policy = ApiKeyRevocationPolicy(db)
        await policy.apply(tenant.org.id, now=NOW)

        key.last_used_at = NOW + timedelta(days=1)
        await db.flush()
        result = await policy.apply(tenant.org.id, now=NOW + timedelta(days=10))

        assert (result.warned, result.revoked) == (0, 0)
        await db.refresh(key)
        assert key.revoked_at is None
        assert key.auto_revoke_warned_at is None
        notices = await _notices(db, key)
        [withdrawn] = _worded(notices, "api_key_revocation_called_off")
        assert withdrawn["reason"] == "used"
        [warning] = _worded(notices, "api_key_revocation_warning")
        assert warning["resolved"] == "called_off"

        await policy.apply(tenant.org.id, now=NOW + timedelta(days=86))
        await policy.apply(tenant.org.id, now=NOW + timedelta(days=200))
        await db.refresh(key)
        assert key.revoked_at is not None
        warnings = _worded(await _notices(db, key), "api_key_revocation_warning")
        assert sorted(str(warning["resolved"]) for warning in warnings) == ["called_off", "done"]

    async def test_a_keep_or_switching_the_policy_off_withdraws_the_warning(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        kept = await _key(tenant, used_days=85)
        other = await _key(tenant, used_days=85)
        policy = ApiKeyRevocationPolicy(db)
        await policy.apply(tenant.org.id, now=NOW)
        await HousekeepingService(db).record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="api_key", resource_id=kept.id, reason="other", duration="never"
            ),
        )

        held = await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))
        await _policy(tenant, enabled=False)
        off = await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))

        assert held.revoked == 1
        assert off.revoked == 0
        for key in (kept, other):
            await db.refresh(key)
        assert kept.revoked_at is None
        assert kept.auto_revoke_warned_at is None
        assert other.revoked_at is not None
        [withdrawn] = _worded(await _notices(db, kept), "api_key_revocation_called_off")
        assert withdrawn["reason"] == "kept"

    async def test_switching_the_policy_off_tells_the_warned_owner_and_no_one_else(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        warned = await _key(tenant, used_days=85)
        quiet = await _key(tenant, used_days=85, auto_revoke_warned_at=_days_ago(1))
        policy = ApiKeyRevocationPolicy(db)
        await policy.apply(tenant.org.id, now=NOW)

        await _policy(tenant, enabled=False)
        await policy.apply(tenant.org.id, now=NOW + timedelta(days=1))

        [withdrawn] = _worded(await _notices(db, warned), "api_key_revocation_called_off")
        assert withdrawn["reason"] == "policy_off"
        assert _worded(await _notices(db, quiet), "api_key_revocation_called_off") == []

    async def test_platform_and_oauth_keys_are_never_revoked(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=30)
        internal = await _key(tenant, used_days=300, internal=True)
        oauth = await _oauth_key(tenant)

        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW + timedelta(days=8))

        for key in (internal, oauth):
            await db.refresh(key)
            assert key.revoked_at is None
            assert key.auto_revoke_warned_at is None

    async def test_one_organizations_policy_never_touches_anothers_keys(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        await _policy(tenant, days=30)
        theirs = await _key(other, used_days=300)

        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW)
        await ApiKeyRevocationPolicy(db).apply(tenant.org.id, now=NOW + timedelta(days=8))
        unknown = await ApiKeyRevocationPolicy(db).apply(uuid.uuid4(), now=NOW)

        await db.refresh(theirs)
        assert theirs.revoked_at is None
        assert theirs.auto_revoke_warned_at is None
        assert (unknown.warned, unknown.revoked) == (0, 0)

    async def test_changing_the_policy_is_audited_with_its_values(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=120)

        entry = await db.scalar(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "housekeeping.settings_updated",
                AppAdminAuditLog.organization_id == tenant.org.id,
            )
        )
        assert entry is not None
        assert entry.actor_user_id == tenant.owner.user_id
        assert entry.details is not None
        assert entry.details["key_auto_revoke_policy"] == {"enabled": True, "days": 120}


def _secret_columns() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if any(key.column.table.name == "organization_secrets" for key in column.foreign_keys):
                found.add((table.name, column.name))
    return found


def _counted(columns: tuple[InstrumentedAttribute[uuid.UUID | None], ...]) -> set[tuple[str, str]]:
    counted: set[tuple[str, str]] = set()
    for attribute in columns:
        column = attribute.expression
        assert isinstance(column, Column)
        assert column.table is not None
        counted.add((column.table.name, column.name))
    return counted


@pytest.mark.security
class TestUnreferencedSecrets:
    def test_every_column_referring_to_a_secret_is_counted(self) -> None:
        """A new foreign key to a secret must be added to the bindings or the history."""
        counted = _counted(secret_references_repo.BINDINGS) | _counted(
            secret_references_repo.HISTORY
        )

        assert _secret_columns() == counted

    def test_every_stored_local_target_is_read_for_references(self) -> None:
        """A native runtime's vault Gemini key lives in a local target, by id."""
        holding = {
            table.name for table in Base.metadata.tables.values() if "local_target" in table.c
        }
        scanned = {model.__tablename__ for model in secret_references_repo.DOCUMENT_MODELS}

        assert holding
        assert holding <= scanned

    async def test_a_secret_nothing_refers_to_is_offered_after_30_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        early = await _secret(tenant, created_days=29)
        due = await _secret(tenant, created_days=31)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert found == {("secret", due.id, "secret_unreferenced")}
        listed = await HousekeepingService(db).findings(tenant.owner, resource_type="secret")
        assert [(item.resource_id, item.reason_key) for item in listed.items] == [
            (due.id, "unreferenced")
        ]
        assert early.id not in {item.resource_id for item in listed.items}

    async def test_its_threshold_moves_and_it_can_be_switched_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        secret = await _secret(tenant, created_days=20)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"vault_key": {"days": 14}})
        )
        await service.compute(tenant.org.id, now=NOW)
        assert await _open(db, tenant.org) == {("secret", secret.id, "secret_unreferenced")}

        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"vault_key": {"enabled": False}}),
        )
        await service.compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    @pytest.mark.parametrize(
        "where",
        [
            "draft_spec",
            "version_spec",
            "workflow_graph",
            "embedding",
            "ingestion",
            "run",
            "organization",
            "routine_native_runtime",
        ],
    )
    async def test_any_one_reference_keeps_a_secret_off_the_list(
        self, db: AsyncSession, tenant: Tenant, where: str
    ) -> None:
        secret = await _secret(tenant)
        binding = {"capabilities": [{"type": "web_search", "secret_id": str(secret.id)}]}
        if where == "draft_spec":
            agent = await tenant.agent()
            agent.draft_spec = binding
        elif where == "version_spec":
            agent = await tenant.agent(status=AgentStatus.PUBLISHED, published=True)
            version = await db.get(AgentVersion, agent.current_version_id)
            assert version is not None
            version.spec = {"observability": {"token_secret_id": str(secret.id)}}
        elif where == "workflow_graph":
            workflow = await tenant.workflow()
            workflow.draft_graph = {"nodes": [{"config": {"smtp_secret_id": str(secret.id)}}]}
        elif where in ("embedding", "ingestion"):
            parser = {"pdf_parser": "llamaparse", "llamaparse_secret_id": str(secret.id)}
            db.add(
                KnowledgeBase(
                    name="Handbook",
                    scope="org",
                    collection_name=f"kb_{uuid.uuid4().hex[:8]}",
                    embedding_model="m",
                    embedding_dim=3,
                    embedding_provider="openrouter",
                    organization_id=tenant.org.id,
                    owner_user_id=tenant.owner.user_id,
                    visibility="org",
                    embedding_secret_id=secret.id if where == "embedding" else None,
                    ingestion_config=parser if where == "ingestion" else {},
                )
            )
        elif where == "run":
            run = await _paid_run(db, tenant)
            run.secret_id = secret.id
        elif where == "routine_native_runtime":
            runtime = NativeConversationTarget(
                harness="external",
                session_epoch=uuid.uuid4(),
                access="edit",
                registration_id="antigravity",
                secret_id=secret.id,
            )
            await tenant.routine(
                await tenant.agent(),
                local_target=LocalTarget(
                    folder="/work", mode="full_access", conversation_runtime=runtime
                ).model_dump(mode="json"),
            )
        else:
            tenant.org.speech_to_text_provider = "openai"
            tenant.org.speech_to_text_model = "whisper-1"
            tenant.org.speech_to_text_secret_id = secret.id
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_a_secret_referred_to_after_the_pass_drops_out_at_once(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        secret = await _secret(tenant)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        [finding] = (await service.findings(tenant.owner, resource_type="secret")).items

        tenant.org.speech_to_text_provider = "openai"
        tenant.org.speech_to_text_model = "whisper-1"
        tenant.org.speech_to_text_secret_id = secret.id
        await db.flush()

        assert (await service.findings(tenant.owner)).items == []
        assert (await service.summary(tenant.owner)).items == []
        with pytest.raises(NotFoundError):
            await service.snooze(tenant.owner, finding.id, "1w")
        assert (await service.compute(tenant.org.id, now=NOW)).closed == 1

    async def test_secrets_found_by_kind_or_name_are_never_offered(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _secret(tenant, kind="google_oauth_app")
        await _secret(tenant, kind="mcp_oauth_client", mcp_oauth_server="https://mcp.example.test")
        await _secret(tenant, name=LOCAL_SANDBOX_TOKEN_NAME)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_an_event_source_holds_back_the_keys_it_may_verify_with(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        api_key = await _secret(tenant)
        git = await _secret(tenant, kind="git_token")
        credential = EventSourceCredential(
            organization_id=tenant.org.id, sealed_secret="sealed", secret_key_version=1
        )
        db.add(credential)
        await db.flush()
        db.add(
            EventSource(
                organization_id=tenant.org.id,
                owner_user_id=tenant.owner.user_id,
                name="GitHub",
                provider="github",
                auth={},
                secret_id=credential.id,
            )
        )
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == {("secret", git.id, "secret_unreferenced")}
        assert api_key.id not in {resource_id for _, resource_id, _ in await _open(db, tenant.org)}

    async def test_a_private_secret_goes_to_its_owner_and_a_shared_one_to_its_editors(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        admin = await tenant.person("admin")
        private = await _secret(tenant, visibility="private", owner=member)
        shared = await _secret(tenant)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        def ids(listed: HousekeepingFindingList) -> set[uuid.UUID]:
            return {item.resource_id for item in listed.items}

        assert ids(await HousekeepingService(db).findings(member)) == {private.id}
        assert ids(await HousekeepingService(db).findings(admin)) == {shared.id}
        assert ids(await HousekeepingService(db).findings(tenant.owner)) == {shared.id}

    async def test_another_organizations_reference_does_not_count(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        secret = await _secret(tenant)
        agent = await other.agent()
        agent.draft_spec = {"capabilities": [{"secret_id": str(secret.id)}]}
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        await HousekeepingService(db).compute(other.org.id, now=NOW)

        assert await _open(db, tenant.org) == {("secret", secret.id, "secret_unreferenced")}
        assert await _open(db, other.org) == set()


async def _paid_run(db: AsyncSession, tenant: Tenant) -> AgentRun:
    agent = await tenant.agent()
    return await agent_run_repo.create_run(
        db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface="web",
        model_label=None,
        started_at=_days_ago(400),
    )
