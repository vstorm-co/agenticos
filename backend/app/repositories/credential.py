"""Credential and ModelProfile repositories (PostgreSQL async).

`organization_id` is a required keyword on every function here - a provider
key is the last thing that should leak across tenants, and a forgotten filter
must not look like an ordinary call (see tests/test_org_scope_regression.py).
"""

from collections.abc import Collection
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.credential import ModelProfile


async def get_profile(
    db: AsyncSession, profile_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> ModelProfile | None:
    """One profile in its organization.

    `for_update` locks the row until the transaction ends, for a read that the
    same transaction validates and then writes: two edits each validating their
    own stale copy could otherwise leave a profile no edit would have allowed.
    """
    statement = select(ModelProfile).where(
        ModelProfile.id == profile_id,
        ModelProfile.organization_id == organization_id,
    )
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def get_profile_by_label(
    db: AsyncSession, label: str, *, organization_id: UUID
) -> ModelProfile | None:
    result = await db.execute(
        select(ModelProfile).where(
            ModelProfile.label == label,
            ModelProfile.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def get_profiles_by_ids(
    db: AsyncSession, profile_ids: list[UUID], *, organization_id: UUID
) -> dict[UUID, ModelProfile]:
    """Fetch several profiles at once - used to resolve a fallback chain."""
    if not profile_ids:
        return {}
    result = await db.execute(
        select(ModelProfile).where(
            ModelProfile.id.in_(profile_ids),
            ModelProfile.organization_id == organization_id,
        )
    )
    return {profile.id: profile for profile in result.scalars().all()}


async def list_profiles(db: AsyncSession, *, organization_id: UUID) -> list[ModelProfile]:
    result = await db.execute(
        select(ModelProfile)
        .where(ModelProfile.organization_id == organization_id)
        .order_by(ModelProfile.label.asc())
    )
    return list(result.scalars().all())


async def custom_priced_secret_ids(
    db: AsyncSession, *, organization_id: UUID, secret_ids: Collection[UUID]
) -> set[UUID]:
    """Keys used by at least one custom-priced profile in this organization."""
    if not secret_ids:
        return set()
    result = await db.scalars(
        select(ModelProfile.secret_id)
        .where(
            ModelProfile.organization_id == organization_id,
            ModelProfile.secret_id.in_(secret_ids),
            ModelProfile.custom_pricing.is_not(None),
        )
        .distinct()
    )
    return {secret_id for secret_id in result if secret_id is not None}


async def oldest_profile(db: AsyncSession, *, organization_id: UUID) -> ModelProfile | None:
    """The organization's first model profile, by creation and then id.

    A rule rather than a pick, so the profile a seeded agent publishes on is the
    same whichever request seeds it.
    """
    result = await db.execute(
        select(ModelProfile)
        .where(ModelProfile.organization_id == organization_id)
        .order_by(ModelProfile.created_at.asc(), ModelProfile.id.asc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def create_profile(
    db: AsyncSession,
    *,
    organization_id: UUID,
    label: str,
    provider: str,
    model: str,
    secret_id: UUID | None,
    base_url: str | None = None,
    api: str | None = None,
    region: str | None = None,
    params: dict | None = None,
    fallback_profile_ids: list[str] | None = None,
    context_length: int | None = None,
    runs_without_key: bool = False,
    custom_pricing: dict[str, str | None] | None = None,
    member_assertion: dict[str, Any] | None = None,
) -> ModelProfile:
    profile = ModelProfile(
        organization_id=organization_id,
        label=label,
        provider=provider,
        model=model,
        secret_id=secret_id,
        base_url=base_url,
        api=api,
        region=region,
        params=params or {},
        fallback_profile_ids=fallback_profile_ids or [],
        context_length=context_length,
        runs_without_key=runs_without_key,
        custom_pricing=custom_pricing,
        member_assertion=member_assertion,
    )
    db.add(profile)
    await db.flush()
    await db.refresh(profile)
    return profile


async def update_profile(
    db: AsyncSession,
    *,
    organization_id: UUID,
    profile: ModelProfile,
    update_data: dict[str, Any],
) -> ModelProfile:
    """Write changed columns onto a profile, by an `UPDATE` scoped to its organization.

    The row is the one the service read; the statement still names the tenant, so
    a profile handed in from elsewhere matches nothing rather than being written.
    """
    await db.execute(
        update(ModelProfile)
        .where(ModelProfile.id == profile.id, ModelProfile.organization_id == organization_id)
        .values(**update_data)
    )
    await db.flush()
    await db.refresh(profile)
    return profile


async def delete_profile(db: AsyncSession, profile_id: UUID, *, organization_id: UUID) -> None:
    await db.execute(
        delete(ModelProfile).where(
            ModelProfile.id == profile_id, ModelProfile.organization_id == organization_id
        )
    )
    await db.flush()
