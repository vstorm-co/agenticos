"""The expensive-model rule's comparison when a run's tokens cannot be priced."""

import uuid
from decimal import Decimal

from app.db.models.credential import ModelProfile
from app.repositories.housekeeping import RunTokens, _uuid_or_none
from app.schemas.token_pricing import TokenPricing
from app.services.housekeeping.model_rules import _cheaper, _Priced

USD = {"USD": Decimal(1)}


def _priced(output: str) -> _Priced:
    pricing = TokenPricing.model_validate({"input": "1", "output": output})
    profile = ModelProfile(label=f"Model {output}", provider="openai", model="local-model")
    return _Priced(profile, pricing, USD, Decimal(output))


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

    assert _cheaper(uuid.uuid4(), unpriceable, _priced("15"), [_priced("1")]) is None


def test_without_another_model_there_is_nothing_to_compare() -> None:
    assert _cheaper(uuid.uuid4(), _tokens(), _priced("15"), []) is None


def test_a_model_name_that_is_not_an_id_is_no_model() -> None:
    assert _uuid_or_none("not-a-uuid") is None
    assert _uuid_or_none(None) is None


def test_a_model_no_cheaper_at_the_agents_tokens_is_not_offered() -> None:
    assert _cheaper(uuid.uuid4(), _tokens(), _priced("15"), [_priced("15"), _priced("20")]) is None
