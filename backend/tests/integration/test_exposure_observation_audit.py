"""Saving automatic channel participation writes its audit entry on a real database (#3862).

The update puts the caller's id and a fresh generation into the changes it records. Both
are UUIDs, and the audit details are JSONB, so the save failed for every caller until the
details were encoded. The unit suite mocks `record_audit` and could not see it.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent_exposure import AgentExposure
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.channel_bot import ChannelBot
from app.schemas.agent_exposure import ExposureUpdate
from app.schemas.channel_observer import ChannelObservationConfig
from app.services.agent_exposure import AgentExposureService
from tests.integration.test_platform_flows import (
    Tenant,
    _keyed_model_profile,
    _published_agent,
    _tenant,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _observing_binding(db: AsyncSession) -> tuple[Tenant, AgentExposure, uuid.UUID]:
    """An owner's Slack binding that already joins conversations on its own."""
    tenant = await _tenant(db, name="Shop")
    profile = await _keyed_model_profile(db, tenant)
    agent = await _published_agent(
        db, tenant, spec=AgentSpec(name=f"Helper {uuid.uuid4().hex[:6]}")
    )
    bot = ChannelBot(
        organization_id=tenant.organization.id,
        platform="slack",
        name="Team",
        token_encrypted="unused",
        is_active=True,
    )
    db.add(bot)
    await db.flush()
    exposure = AgentExposure(
        organization_id=tenant.organization.id,
        agent_id=agent.id,
        channel_bot_id=bot.id,
        surface="slack",
        is_active=True,
        created_by_user_id=tenant.user.id,
        observation_user_id=tenant.user.id,
        observation_generation=uuid.uuid4(),
        observation=ChannelObservationConfig(enabled=True, model_profile_id=profile.id).model_dump(
            mode="json"
        ),
    )
    db.add(exposure)
    await db.flush()
    return tenant, exposure, profile.id


async def _recorded_changes(db: AsyncSession, tenant: Tenant, action: str) -> dict[str, object]:
    """The `changes` of the one audit entry the update wrote, as stored in JSONB."""
    entry = (
        await db.scalars(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.organization_id == tenant.organization.id,
                AppAdminAuditLog.action == action,
            )
        )
    ).one()
    assert entry.details is not None
    return entry.details["changes"]


@pytest.mark.parametrize("enabled", [True, False], ids=["switch-on", "switch-off"])
async def test_saving_participation_records_the_member_and_generation_as_text(
    db: AsyncSession, enabled: bool
) -> None:
    tenant, exposure, profile_id = await _observing_binding(db)
    before = exposure.observation_generation
    config = ChannelObservationConfig(
        enabled=enabled, model_profile_id=profile_id if enabled else None
    )

    updated = await AgentExposureService(db).update(
        tenant.ctx, exposure.agent_id, exposure.id, ExposureUpdate(observation=config)
    )

    assert isinstance(updated, AgentExposure)
    assert updated.observation == config.model_dump(mode="json")
    assert updated.observation_generation != before
    changes = await _recorded_changes(db, tenant, "agent.exposure_updated")
    assert changes["observation_user_id"] == str(tenant.user.id)
    assert changes["observation_generation"] == str(updated.observation_generation)


async def test_pausing_an_observing_binding_records_the_new_generation_as_text(
    db: AsyncSession,
) -> None:
    tenant, exposure, _ = await _observing_binding(db)
    before = exposure.observation_generation

    updated = await AgentExposureService(db).update(
        tenant.ctx, exposure.agent_id, exposure.id, ExposureUpdate(is_active=False)
    )

    assert isinstance(updated, AgentExposure)
    assert updated.is_active is False and updated.observation_generation != before
    changes = await _recorded_changes(db, tenant, "agent.exposure_paused")
    assert changes == {
        "is_active": False,
        "observation_generation": str(updated.observation_generation),
    }
