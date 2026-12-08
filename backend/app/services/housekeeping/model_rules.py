"""The rules for model profiles nothing uses and for agents on a costlier model than their use needs."""

import math
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities.budget import price_request
from app.agents.model_resolver import is_decision_api, lacks_key
from app.db.models.credential import ModelProfile
from app.repositories import housekeeping_repo
from app.repositories.housekeeping import RunTokens
from app.schemas.token_pricing import TokenPricing
from app.services.currency import CurrencyService
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.model_outputs import listed_model_outputs

PATTERN_WINDOW = timedelta(days=30)
RARELY_USED_RUNS = 20
MICRO = Decimal("0.000001")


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
class _Priced:
    profile: ModelProfile
    pricing: TokenPricing | None
    rates: dict[str, Decimal]
    output_per_million: Decimal

    def cost(self, tokens: RunTokens) -> Decimal | None:
        return price_request(
            RunUsage(
                requests=tokens.runs,
                input_tokens=tokens.input_tokens,
                output_tokens=tokens.output_tokens,
                cache_read_tokens=tokens.cache_read_tokens,
                cache_write_tokens=tokens.cache_write_tokens,
            ),
            self.profile.model,
            self.profile.provider,
            custom_pricing=self.pricing,
            exchange_rates=self.rates,
        )


class AgentExpensiveModel:
    """A rarely used agent on one of the organization's costliest models → suggest a look.

    Over the last 30 days the agent had at most 20 counted runs on the model its served
    version names, that model's output price is in the top quarter of the
    organization's priced chat models, and a model another published agent already
    runs on would have answered the same tokens for less. A run records its tokens
    as one total, so an agent whose version also names another model - a reviewer's,
    a specialist's or a capability's - is left out: its runs' tokens are not all its
    own model's. The finding names both models and what a run costs on each; it
    never changes the agent.
    """

    key = "agent_expensive_model"
    money_params: tuple[str, ...] = ("per_run_usd", "cheaper_per_run_usd")

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.agent_expensive_model.enabled:
            return []
        served = await housekeeping_repo.served_models(
            rule_input.db, organization_id=rule_input.organization_id
        )
        priced = await _priced_chat_models(rule_input)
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
        found: list[Candidate] = []
        for agent_id, used in tokens.items():
            if used.runs > RARELY_USED_RUNS:
                continue
            others = {
                model.profile_id
                for other, model in served.items()
                if other != agent_id and model.profile_id is not None
            }
            candidate = _cheaper(
                agent_id, used, judged[agent_id], [priced[i] for i in others if i in priced]
            )
            if candidate is not None:
                found.append(candidate)
        return found


async def _priced_chat_models(rule_input: RuleInput) -> dict[UUID, _Priced]:
    """The organization's chat models that have a key and a known output price."""
    priced: dict[UUID, _Priced] = {}
    currency = CurrencyService(rule_input.db)
    for profile in await housekeeping_repo.model_profiles(
        rule_input.db, organization_id=rule_input.organization_id
    ):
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
            priced[profile.id] = _Priced(profile, pricing, rates, Decimal(output))
    return priced


def _top_quarter(priced: dict[UUID, _Priced]) -> set[UUID]:
    """The most expensive quarter by output price, ties with its cheapest member included."""
    if len(priced) < 2:
        return set()
    prices = sorted((model.output_per_million for model in priced.values()), reverse=True)
    floor = prices[math.ceil(len(prices) / 4) - 1]
    return {profile_id for profile_id, model in priced.items() if model.output_per_million >= floor}


def _cheaper(
    agent_id: UUID, used: RunTokens, current: _Priced, others: list[_Priced]
) -> Candidate | None:
    """The suggestion for this agent, when another served model answers its tokens for less."""
    spent = current.cost(used)
    if spent is None:
        return None
    costs = [(cost, other) for other in others if (cost := other.cost(used)) is not None]
    if not costs:
        return None
    cheapest_cost, cheapest = min(costs, key=lambda pair: (pair[0], pair[1].profile.label))
    if cheapest_cost >= spent:
        return None
    return Candidate(
        resource_type="agent",
        resource_id=agent_id,
        reason_key="expensive_model",
        params={
            "runs": used.runs,
            "days": PATTERN_WINDOW.days,
            "profile": current.profile.label,
            "cheaper_profile": cheapest.profile.label,
            "per_run_usd": str((Decimal(spent) / used.runs).quantize(MICRO)),
            "cheaper_per_run_usd": str((Decimal(cheapest_cost) / used.runs).quantize(MICRO)),
        },
        estimated_monthly_usd=(Decimal(spent) - Decimal(cheapest_cost)).quantize(MICRO),
    )
