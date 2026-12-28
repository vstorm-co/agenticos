"""The expensive-model rule's comparison of the agent's model with the cheaper ones."""

import uuid
from decimal import Decimal

from app.db.models.credential import ModelProfile
from app.repositories.housekeeping import AgentSpendSplit, RunTokens, _uuid_or_none
from app.schemas.token_pricing import TokenPricing
from app.services.housekeeping.model_rules import _cheaper, _Option, _Priced

USD = {"USD": Decimal(1)}
NOTHING_ELSE = AgentSpendSplit(recorded=Decimal(0), uncounted=Decimal(0), other_models=Decimal(0))


def _priced(output: str) -> _Priced:
    pricing = TokenPricing.model_validate({"input": "1", "output": output})
    profile = ModelProfile(
        id=uuid.uuid4(), label=f"Model {output}", provider="openai", model="local-model"
    )
    option = _Option(
        label=profile.label,
        provider="openai",
        model="local-model",
        profile_id=profile.id,
        pricing=pricing,
        rates=USD,
    )
    return _Priced(profile, option, Decimal(output))


def _tier(*outputs: str) -> list[_Option]:
    return [_priced(output).option for output in outputs]


def _tokens(*, input_tokens: int = 1000, cache_read_tokens: int = 0) -> RunTokens:
    return RunTokens(
        runs=2,
        input_tokens=input_tokens,
        output_tokens=1000,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=0,
    )


def test_tokens_no_price_applies_to_raise_nothing() -> None:
    unpriceable = _tokens(input_tokens=10, cache_read_tokens=100)

    assert _cheaper(uuid.uuid4(), unpriceable, _priced("15"), (_tier("1"),), NOTHING_ELSE) is None


def test_without_another_model_there_is_nothing_to_compare() -> None:
    assert _cheaper(uuid.uuid4(), _tokens(), _priced("15"), ([], [], []), NOTHING_ELSE) is None


def test_a_model_name_that_is_not_an_id_is_no_model() -> None:
    assert _uuid_or_none("not-a-uuid") is None
    assert _uuid_or_none(None) is None


def test_a_model_no_cheaper_at_the_agents_tokens_is_not_offered() -> None:
    assert (
        _cheaper(uuid.uuid4(), _tokens(), _priced("15"), (_tier("15", "20"),), NOTHING_ELSE) is None
    )


def test_the_next_step_down_is_offered_and_a_later_tier_only_without_one() -> None:
    tiers = (_tier("20"), _tier("1", "8", "4"))
    step = _cheaper(uuid.uuid4(), _tokens(), _priced("15"), tiers, NOTHING_ELSE)
    first = _cheaper(uuid.uuid4(), _tokens(), _priced("15"), (_tier("8"), _tier("1")), NOTHING_ELSE)

    assert step is not None and step.params["cheaper_profile"] == "Model 8"
    assert step.params["same_provider"] is False
    assert first is not None and first.params["cheaper_profile"] == "Model 8"
    assert first.params["same_provider"] is True
    spent = Decimal(str(step.params["spent_usd"]))
    cheaper = Decimal(str(step.params["cheaper_spent_usd"]))
    assert cheaper < spent
    assert step.estimated_monthly_usd == spent - cheaper
    assert "recorded_usd" not in step.params
