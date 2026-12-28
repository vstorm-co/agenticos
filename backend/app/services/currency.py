"""Resolve deployment defaults and tenant overrides without changing old money."""

from collections.abc import Iterable
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.currency import CurrencySettings, ReportingQuote
from app.core.exceptions import NotFoundError
from app.core.field_errors import refused_field
from app.db.locks import LockScope, hold_subject, hold_subject_shared
from app.db.models.deployment_settings import DeploymentSettings
from app.repositories import deployment_settings_repo, organization_repo
from app.schemas.currency import CurrencyContext
from app.schemas.token_pricing import TokenPricing

_DEPLOYMENT = UUID(int=0)
_CENT = Decimal("0.01")


class CurrencyService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def settings(self) -> CurrencySettings:
        return self.effective(await deployment_settings_repo.get(self.db))

    @staticmethod
    def effective(row: DeploymentSettings | None) -> CurrencySettings:
        if row is not None and row.currency_settings is not None:
            return CurrencySettings.model_validate(row.currency_settings)
        return CurrencyService.environment()

    @staticmethod
    def environment() -> CurrencySettings:
        return CurrencySettings(
            default_currency=settings.DEFAULT_ORG_CURRENCY, rates=settings.CURRENCY_RATES
        )

    async def rates_for(
        self, pricing: TokenPricing | None, *, include_provider_rates: bool = False
    ) -> dict[str, Decimal]:
        """Snapshot rates for custom pricing and any independently billed currency."""
        if not include_provider_rates and (pricing is None or pricing.currency == "USD"):
            return {"USD": Decimal(1)}
        return dict((await self.settings()).rates)

    async def validate_pricing(self, pricing: TokenPricing) -> None:
        """Keep a selected conversion available through the profile write's commit."""
        if pricing.currency == "USD":
            return
        await hold_subject_shared(self.db, LockScope.DEPLOYMENT_CURRENCY, _DEPLOYMENT)
        if pricing.currency not in (await self.settings()).rates:
            raise refused_field(
                "custom_pricing.currency",
                "Configure an exchange rate for this currency before setting model prices",
            )

    async def validate_settings(self, selected: CurrencySettings) -> None:
        """Do not remove a rate while any tenant still prices future model calls with it."""
        await hold_subject(self.db, LockScope.DEPLOYMENT_CURRENCY, _DEPLOYMENT)
        removed = (await self.settings()).rates.keys() - selected.rates.keys()
        if not removed:
            return
        used = await deployment_settings_repo.used_model_pricing_currencies(self.db, removed)
        if used:
            raise refused_field(
                "currency_settings.rates",
                "Keep exchange rates used by custom-priced model profiles: "
                + ", ".join(sorted(used)),
            )

    async def context(self, organization_id: UUID) -> CurrencyContext:
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            raise NotFoundError(
                message="Organization not found", details={"organization_id": organization_id}
            )
        deployment = await self.settings()
        quote = ReportingQuote.model_validate(organization.reporting_quote)
        return CurrencyContext(
            currency=quote.currency,
            default_currency=deployment.default_currency,
            inherited=organization.currency is None,
            rates=dict(deployment.rates),
            reporting_units_per_usd=quote.units_per_usd,
        )

    async def inherited_quotes(self, *, settings: CurrencySettings | None = None) -> int:
        """Reconcile a deliberate deployment default change, never a rate-only edit.

        Called on startup for environment changes and on administrator writes.
        GETs and model resolution never mutate or refresh a reporting quote.
        """
        selected = settings or await self.settings()
        quote = ReportingQuote.from_settings(selected)
        changed = 0
        for organization in await organization_repo.inherited_reporting_quotes(self.db):
            current = ReportingQuote.model_validate(organization.reporting_quote)
            if current.currency != quote.currency:
                await organization_repo.set_reporting_quote(
                    self.db, organization, quote=quote.model_dump(mode="json")
                )
                changed += 1
        return changed

    async def reporting_quote(self, organization_id: UUID) -> ReportingQuote:
        """Read the tenant's persisted reporting snapshot without consulting live rates."""
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            raise NotFoundError(
                message="Organization not found", details={"organization_id": organization_id}
            )
        return ReportingQuote.model_validate(organization.reporting_quote)

    @staticmethod
    def reported_sum(quote: ReportingQuote, usd: Iterable[Decimal]) -> Decimal | None:
        """Amounts added up in the reporting currency as they are shown: each converted and
        rounded to the cent first, so a total equals the sum of the parts printed beside it.

        None when the organization's quote has no rate.
        """
        if quote.units_per_usd is None:
            return None
        rate = quote.units_per_usd
        return sum(
            ((amount * rate).quantize(_CENT, rounding=ROUND_HALF_EVEN) for amount in usd),
            Decimal(0),
        )

    @staticmethod
    def reported(quote: ReportingQuote, amount: Decimal | None) -> str:
        """An English delivery amount already in the reporting currency, such as a
        `reported_sum`."""
        if amount is None or not amount.is_finite():
            return f"{quote.currency} amount unavailable"
        symbol = "$" if quote.currency == "USD" else f"{quote.currency} "
        return f"{symbol}{amount:.2f}"

    @staticmethod
    def amount(quote: ReportingQuote, usd: Decimal | None) -> str:
        """An English delivery amount; the console localizes the retained quote separately."""
        if usd is None or not usd.is_finite() or quote.units_per_usd is None:
            return f"{quote.currency} amount unavailable"
        with localcontext() as context:
            context.prec = 128
            amount = usd * quote.units_per_usd
            symbol = "$" if quote.currency == "USD" else f"{quote.currency} "
            if amount and abs(amount) < Decimal("0.000000000001"):
                comparison = "> -" if amount < 0 else "< "
                return f"{comparison}{symbol}0.000000000001"
            digits = (
                min(12, max(4, 1 - amount.copy_abs().adjusted()))
                if amount and abs(amount) < Decimal("0.01")
                else 2
            )
            return f"{symbol}{amount:.{digits}f}"
