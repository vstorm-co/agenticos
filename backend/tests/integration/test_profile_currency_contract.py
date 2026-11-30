"""Current custom prices require a live rate; historical monetary snapshots stay frozen."""

import asyncio
from collections.abc import Coroutine
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.currency import CurrencySettings
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.credential import ModelProfile
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.organization import Organization
from app.repositories import deployment_settings_repo
from app.schemas.deployment_settings import DeploymentSettingsUpdate
from app.schemas.model_profile import ModelProfileUpdate
from app.schemas.token_pricing import TokenPricing
from app.services import deployment_settings as deployment_module
from app.services.currency import CurrencyService
from app.services.deployment_settings import DeploymentSettingsService
from app.services.model_profile import ModelProfileService
from tests.integration.test_profile_pricing import tenant

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture(autouse=True)
def isolated_currency_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DEFAULT_ORG_CURRENCY", "USD")
    monkeypatch.setattr(settings, "CURRENCY_RATES", {"USD": Decimal(1)})
    monkeypatch.setattr(ModelProfileService, "_listed_model", AsyncMock(return_value=None))

    def dropped(_db: AsyncSession, coro: Coroutine[object, object, None], *, name: str) -> None:
        coro.close()

    monkeypatch.setattr(deployment_module, "spawn_after_commit", dropped)


async def configured(db: AsyncSession) -> DeploymentSettings:
    row = DeploymentSettings(
        currency_settings=CurrencySettings(
            rates={"USD": Decimal(1), "EUR": Decimal("0.9"), "PLN": Decimal(4)}
        ).model_dump(mode="json")
    )
    db.add(row)
    await db.flush()
    return row


async def profile(
    db: AsyncSession,
    ctx: AuthContext,
    currency: str | None,
) -> ModelProfile:
    return await ModelProfileService(db).create_profile(
        ctx,
        label=uuid4().hex,
        provider="ollama",
        model="test-model",
        secret_id=None,
        base_url="http://localhost:11434/v1",
        custom_pricing=None
        if currency is None
        else TokenPricing(currency=currency, input=9, output=1),
    )


def replacement(reset: bool) -> DeploymentSettingsUpdate:
    return DeploymentSettingsUpdate(
        currency_settings=None if reset else CurrencySettings(rates={"USD": Decimal(1)})
    )


@pytest.mark.parametrize("operation", ["create", "update"])
async def test_unknown_custom_currency_is_refused_before_profile_or_price_write(
    db: AsyncSession,
    operation: str,
) -> None:
    ctx = await tenant(db)
    service = ModelProfileService(db)
    existing = await profile(db, ctx, None) if operation == "update" else None
    with pytest.raises(BadRequestError, match="exchange rate"):
        if existing is None:
            await profile(db, ctx, "EUR")
        else:
            await service.update_profile(
                ctx,
                existing.id,
                ModelProfileUpdate(custom_pricing=TokenPricing(currency="EUR", input=9, output=1)),
            )
    assert await db.scalar(select(func.count()).select_from(ModelProfile)) == (
        0 if existing is None else 1
    )
    if existing is not None:
        assert existing.custom_pricing is None


async def test_usd_and_catalog_prices_need_no_conversion_and_can_be_reset(
    db: AsyncSession,
) -> None:
    ctx = await tenant(db)
    for currency in (None, "USD"):
        saved = await profile(db, ctx, currency)
        assert (saved.custom_pricing is None) is (currency is None)
        await ModelProfileService(db).update_profile(
            ctx, saved.id, ModelProfileUpdate(custom_pricing=None)
        )
        assert saved.custom_pricing is None


async def test_environment_rates_are_effective_before_a_settings_row_exists(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CURRENCY_RATES", {"USD": Decimal(1), "EUR": Decimal("0.9")})
    ctx = await tenant(db)
    saved = await profile(db, ctx, "EUR")
    assert saved.custom_pricing is not None and saved.custom_pricing["currency"] == "EUR"
    assert await deployment_settings_repo.get(db) is None


@pytest.mark.parametrize("reset", [False, True], ids=["replacement", "environment-reset"])
async def test_admin_cannot_remove_a_rate_used_by_another_tenants_profile(
    db: AsyncSession,
    reset: bool,
) -> None:
    owner, other = await tenant(db), await tenant(db)
    assert owner.user_id is not None
    row = await configured(db)
    original = dict(row.currency_settings or {})
    saved = await profile(db, other, "EUR")
    with pytest.raises(BadRequestError, match="EUR"):
        await DeploymentSettingsService(db).update(
            actor_user_id=owner.user_id, data=replacement(reset)
        )
    assert row.currency_settings == original
    assert saved.custom_pricing is not None and saved.custom_pricing["currency"] == "EUR"


async def test_rate_edits_and_unused_rate_removal_preserve_frozen_quotes_and_old_prices(
    db: AsyncSession,
) -> None:
    ctx = await tenant(db)
    assert ctx.user_id is not None
    await configured(db)
    saved = await profile(db, ctx, "EUR")
    organization = await db.get(Organization, ctx.organization_id)
    assert organization is not None
    organization.currency = "EUR"
    organization.reporting_quote = {"currency": "EUR", "units_per_usd": "0.9"}
    await db.flush()
    before = await ModelProfileService(db).resolve(ctx, profile_id=saved.id)
    service = DeploymentSettingsService(db)
    await service.update(
        actor_user_id=ctx.user_id,
        data=DeploymentSettingsUpdate(
            currency_settings=CurrencySettings(rates={"USD": Decimal(1), "EUR": Decimal("0.8")})
        ),
    )
    after = await ModelProfileService(db).resolve(ctx, profile_id=saved.id)
    assert before.credential.exchange_rates["EUR"] == Decimal("0.9")
    assert after.credential.exchange_rates["EUR"] == Decimal("0.8")
    assert organization.reporting_quote == {"currency": "EUR", "units_per_usd": "0.9"}
    await ModelProfileService(db).update_profile(
        ctx, saved.id, ModelProfileUpdate(custom_pricing=None)
    )
    await service.update(actor_user_id=ctx.user_id, data=replacement(True))
    assert (await CurrencyService(db).settings()).rates == {"USD": Decimal(1)}
    assert organization.reporting_quote == {"currency": "EUR", "units_per_usd": "0.9"}


async def test_global_rate_reference_query_keeps_legacy_usd_and_ignores_catalog_profiles(
    db: AsyncSession,
) -> None:
    first, second = await tenant(db), await tenant(db)
    await configured(db)
    legacy = await profile(db, first, "USD")
    legacy.custom_pricing = {"input": "1", "output": "1"}
    await profile(db, second, "EUR")
    await profile(db, second, None)
    await db.flush()
    assert await deployment_settings_repo.used_model_pricing_currencies(
        db, {"USD", "EUR", "PLN"}
    ) == {"USD", "EUR"}
    assert await deployment_settings_repo.used_model_pricing_currencies(db, {"PLN"}) == set()


@pytest.mark.parametrize("reset", [False, True], ids=["replacement", "environment-reset"])
@pytest.mark.parametrize("profile_first", [False, True], ids=["rate-first", "profile-first"])
async def test_rate_removal_and_profile_creation_serialize_through_commit(
    db: AsyncSession,
    engine: AsyncEngine,
    reset: bool,
    profile_first: bool,
) -> None:
    ctx = await tenant(db)
    assert ctx.user_id is not None
    await configured(db)
    await db.commit()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    first_written, second_entered, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def create() -> str:
        async with sessions.begin() as session:
            # Hold the old ORM instance across a wait on the rate writer. A SELECT
            # after the shared lock must refresh it, rather than accept stale EUR.
            cached = await session.scalar(select(DeploymentSettings))
            assert cached is not None
            if not profile_first:
                second_entered.set()
            try:
                await profile(session, ctx, "EUR")
            except BadRequestError:
                return "refused"
            if profile_first:
                first_written.set()
                await release.wait()
            return "created"

    async def remove() -> str:
        async with sessions.begin() as session:
            if profile_first:
                second_entered.set()
            try:
                await DeploymentSettingsService(session).update(
                    actor_user_id=ctx.user_id, data=replacement(reset)
                )
            except BadRequestError:
                return "refused"
            if not profile_first:
                first_written.set()
                await release.wait()
            return "removed"

    first = asyncio.create_task(create() if profile_first else remove())
    second: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(first_written.wait(), 10)
        second = asyncio.create_task(remove() if profile_first else create())
        await asyncio.wait_for(second_entered.wait(), 10)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(second), 0.1)
        release.set()
        assert await asyncio.wait_for(first, 10) == ("created" if profile_first else "removed")
        assert await asyncio.wait_for(second, 10) == "refused"
    finally:
        release.set()
        first.cancel()
        if second is not None:
            second.cancel()
        await asyncio.gather(first, *([] if second is None else [second]), return_exceptions=True)
    async with sessions() as session:
        current = await CurrencyService(session).settings()
        saved = list((await session.scalars(select(ModelProfile))).all())
        assert ("EUR" in current.rates) is profile_first
        assert len(saved) == (1 if profile_first else 0)


async def test_existing_catalog_profile_can_select_a_configured_custom_currency(
    db: AsyncSession,
) -> None:
    ctx = await tenant(db)
    await configured(db)
    saved = await profile(db, ctx, None)
    pricing = TokenPricing(currency="EUR", input=9, output=1)
    changed = await ModelProfileService(db).update_profile(
        ctx, saved.id, ModelProfileUpdate(custom_pricing=pricing)
    )
    assert changed.custom_pricing == pricing.model_dump(mode="json")
    await db.refresh(changed)
    assert changed.custom_pricing == pricing.model_dump(mode="json")


async def test_legacy_unknown_currency_does_not_block_unrelated_rate_removal(
    db: AsyncSession,
) -> None:
    ctx = await tenant(db)
    assert ctx.user_id is not None
    await configured(db)
    saved = await profile(db, ctx, None)
    saved.custom_pricing = TokenPricing(currency="ZZZ", input=9, output=1).model_dump(mode="json")
    await db.flush()
    await DeploymentSettingsService(db).update(actor_user_id=ctx.user_id, data=replacement(False))
    assert (await CurrencyService(db).settings()).rates == {"USD": Decimal(1)}
    assert saved.custom_pricing["currency"] == "ZZZ"
