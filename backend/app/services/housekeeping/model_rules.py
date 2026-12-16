"""The rules for model profiles nothing uses and for agents on a costlier model than their use needs."""

import math
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities.budget import price_request
from app.agents.model_resolver import is_decision_api, lacks_key
from app.db.models.credential import ModelProfile
from app.repositories import housekeeping_repo
from app.repositories.housekeeping import AgentSpendSplit, RunTokens
from app.schemas.token_pricing import TokenPricing
from app.services.currency import CurrencyService
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.model_catalog import curated_models
from app.services.model_outputs import listed_model_outputs

PATTERN_WINDOW = timedelta(days=30)
RARELY_USED_RUNS = 20
CENT = Decimal("0.01")
SMALLEST_SHOWN = Decimal("0.0001")
NOTICEABLE_REST = Decimal("0.1")


class ModelProfileUnused:
    """A model profile with no trace of use, older than the model threshold → suggest deleting.

    No trace is stricter than what deleting it refuses on: anything stored that names
    it, as an agent's model at any version, a workflow step's, a knowledge base's or the
    organization's, or a run that carried its label. A profile is usually created a
    moment before it is picked, so a young one is never flagged.
    """

    key = "model_profile_no_history"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.model_profile
        if not threshold.enabled:
            return []
        rows = await housekeeping_repo.never_used_model_profiles(
            rule_input.db,
            organization_id=rule_input.organization_id,
            cutoff=rule_input.now - timedelta(days=threshold.days),
        )
        return [
            Candidate(
                resource_type="model_profile",
                resource_id=profile_id,
                reason_key="model_never_used",
                params={
                    "since": created_at.isoformat(),
                    "days": (rule_input.now - created_at).days,
                },
            )
            for profile_id, created_at in rows
        ]


@dataclass(frozen=True)
class _Option:
    """A model an agent could run on: one of the organization's profiles, or a model to add."""

    label: str
    provider: str
    model: str
    profile_id: UUID | None
    pricing: TokenPricing | None
    rates: dict[str, Decimal]

    def cost(self, tokens: RunTokens) -> Decimal | None:
        return price_request(
            RunUsage(
                requests=tokens.runs,
                input_tokens=tokens.input_tokens,
                output_tokens=tokens.output_tokens,
                cache_read_tokens=tokens.cache_read_tokens,
                cache_write_tokens=tokens.cache_write_tokens,
            ),
            self.model,
            self.provider,
            custom_pricing=self.pricing,
            exchange_rates=self.rates,
        )


@dataclass(frozen=True)
class _Priced:
    profile: ModelProfile
    option: _Option
    output_per_million: Decimal


class AgentExpensiveModel:
    """A rarely used agent on one of the organization's costliest models → suggest a cheaper one.

    Over the last 30 days the agent had at most 20 counted runs on the model its served
    version names, and that model's output price is in the top quarter of the
    organization's priced chat models. A run records its tokens as one total, so an
    agent whose version also names another model - a reviewer's, a specialist's or a
    capability's - is left out: its runs' tokens are not all its own model's.

    The cheaper model comes from the first of these that has one answering the same
    tokens for less, and is the dearest such model, the smallest step down:

    1. another of the organization's models from the agent's own provider;
    2. a current model of that provider no profile names yet, on the agent's own key -
       never behind a custom endpoint, whose models the provider's list does not describe;
    3. one of the organization's models from another provider.

    Each is a chat model with a key and a known price, so the organization can run it.
    The finding names both models and what the counted runs' tokens cost on each, both
    rounded as the console shows money, and the saving is their difference. When the
    agent's recorded spend is a tenth or more above the counted runs because of runs that
    are no use of it or runs on other models, it says so: the Usage card counts those
    too. It never changes the agent.
    """

    key = "agent_expensive_model"
    # Findings and History entries recorded before the totals still hold per-run amounts.
    money_params: tuple[str, ...] = (
        "spent_usd",
        "cheaper_spent_usd",
        "recorded_usd",
        "per_run_usd",
        "cheaper_per_run_usd",
    )

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.agent_expensive_model.enabled:
            return []
        served = await housekeeping_repo.served_models(
            rule_input.db, organization_id=rule_input.organization_id
        )
        profiles = await housekeeping_repo.model_profiles(
            rule_input.db, organization_id=rule_input.organization_id
        )
        priced = await _priced_chat_models(rule_input, profiles)
        costliest = _top_quarter(priced)
        if not costliest:
            return []
        settled = rule_input.now - PATTERN_WINDOW
        judged = {
            agent_id: priced[model.profile_id]
            for agent_id, model in served.items()
            if model.profile_id is not None
            and model.profile_id in costliest
            and model.first_published <= settled
            and not model.names_other_models
        }
        tokens = await housekeeping_repo.labelled_run_tokens(
            rule_input.db,
            organization_id=rule_input.organization_id,
            labels={agent_id: current.profile.label for agent_id, current in judged.items()},
            since=settled,
        )
        splits = await housekeeping_repo.agent_spend_split(
            rule_input.db,
            organization_id=rule_input.organization_id,
            labels={agent_id: judged[agent_id].profile.label for agent_id in tokens},
            since=settled,
        )
        named = {(profile.provider, profile.model) for profile in profiles}
        found: list[Candidate] = []
        for agent_id, used in tokens.items():
            if used.runs > RARELY_USED_RUNS:
                continue
            current = judged[agent_id]
            others = [other for other in priced.values() if other.profile.id != current.profile.id]
            tiers = (
                [
                    other.option
                    for other in others
                    if other.profile.provider == current.profile.provider
                ],
                _unadded(current, named),
                [
                    other.option
                    for other in others
                    if other.profile.provider != current.profile.provider
                ],
            )
            candidate = _cheaper(agent_id, used, current, tiers, splits[agent_id])
            if candidate is not None:
                found.append(candidate)
        return found


async def _priced_chat_models(
    rule_input: RuleInput, profiles: list[ModelProfile]
) -> dict[UUID, _Priced]:
    """The organization's chat models that have a key and a known output price."""
    priced: dict[UUID, _Priced] = {}
    currency = CurrencyService(rule_input.db)
    for profile in profiles:
        if (
            is_decision_api(profile.provider, profile.api)
            or not listed_model_outputs(
                profile.provider, profile.model, base_url=profile.base_url
            ).chat
            or lacks_key(
                profile.provider,
                secret_id=profile.secret_id,
                base_url=profile.base_url,
                runs_without_key=profile.runs_without_key,
            )
        ):
            continue
        pricing = (
            None
            if profile.custom_pricing is None
            else TokenPricing.model_validate(profile.custom_pricing)
        )
        rates = await currency.rates_for(pricing)
        output = price_request(
            RequestUsage(output_tokens=1_000_000),
            profile.model,
            profile.provider,
            custom_pricing=pricing,
            exchange_rates=rates,
        )
        if output is not None:
            option = _Option(
                label=profile.label,
                provider=profile.provider,
                model=profile.model,
                profile_id=profile.id,
                pricing=pricing,
                rates=rates,
            )
            priced[profile.id] = _Priced(profile, option, Decimal(output))
    return priced


def _unadded(current: _Priced, named: set[tuple[str, str]]) -> list[_Option]:
    """The provider's current chat models no profile names, to run on the agent's own key."""
    profile = current.profile
    if profile.base_url is not None or profile.runs_without_key:
        return []
    return [
        _Option(
            label=model.name,
            provider=profile.provider,
            model=model.id,
            profile_id=None,
            pricing=None,
            rates={},
        )
        for model in curated_models(profile.provider)
        if (profile.provider, model.id) not in named
        and listed_model_outputs(profile.provider, model.id).chat
    ]


def _top_quarter(priced: dict[UUID, _Priced]) -> set[UUID]:
    """The most expensive quarter by output price, ties with its cheapest member included."""
    if len(priced) < 2:
        return set()
    prices = sorted((model.output_per_million for model in priced.values()), reverse=True)
    floor = prices[math.ceil(len(prices) / 4) - 1]
    return {profile_id for profile_id, model in priced.items() if model.output_per_million >= floor}


def _shown(amount: Decimal) -> Decimal:
    """An amount rounded as the console prints money: cents, four places under a cent."""
    return amount.quantize(CENT if abs(amount) >= CENT else SMALLEST_SHOWN)


def _rest(split: AgentSpendSplit) -> dict[str, JsonValue]:
    """What else the agent's recorded spend holds, when it is a noticeable part of it."""
    if split.uncounted + split.other_models < max(CENT, split.recorded * NOTICEABLE_REST):
        return {}
    kinds = [
        kind
        for kind, amount in (("test", split.uncounted), ("models", split.other_models))
        if amount > 0
    ]
    return {
        "recorded_usd": str(_shown(split.recorded)),
        "rest": "both" if len(kinds) == 2 else kinds[0],
    }


def _cheaper(
    agent_id: UUID,
    used: RunTokens,
    current: _Priced,
    tiers: tuple[list[_Option], ...],
    split: AgentSpendSplit,
) -> Candidate | None:
    """The suggestion for this agent: the first tier's dearest model that still costs less.

    The last tier holds other providers' models; every one before it, the agent's own.
    A model costs less only when it does as printed, so the saving is never shown as nothing.
    """
    price = current.option.cost(used)
    if price is None:
        return None
    spent = _shown(Decimal(price))
    for tier, options in enumerate(tiers):
        costs = [
            (cost, option)
            for option in options
            if (priced := option.cost(used)) is not None
            and (cost := _shown(Decimal(priced))) < spent
        ]
        if not costs:
            continue
        cost, chosen = max(costs, key=lambda pair: (pair[0], pair[1].label))
        target: dict[str, JsonValue] = (
            {"cheaper_profile_id": str(chosen.profile_id)}
            if chosen.profile_id is not None
            else {"cheaper_model": chosen.model, "cheaper_provider": chosen.provider}
        )
        return Candidate(
            resource_type="agent",
            resource_id=agent_id,
            reason_key="expensive_model",
            params={
                "runs": used.runs,
                "days": PATTERN_WINDOW.days,
                "profile": current.profile.label,
                "cheaper_profile": chosen.label,
                **target,
                "same_provider": tier < len(tiers) - 1,
                "spent_usd": str(spent),
                "cheaper_spent_usd": str(cost),
                **_rest(split),
            },
            estimated_monthly_usd=spent - cost,
        )
    return None
