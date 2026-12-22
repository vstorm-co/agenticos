"""Public update inputs refuse ambiguous time and preserve explicit disable choices."""

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.memory import (
    MAX_MEMORY_VALUE_CHARS,
    MemoryClaimCorrect,
    MemoryClaimCreate,
    MemoryValue,
)
from app.schemas.watch import WatchUpdate


def test_a_claim_correction_rejects_a_timezone_less_timestamp() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        MemoryClaimCorrect.model_validate(
            {"statement": "Corrected fact", "effective_from": "2026-12-01T00:00:00"}
        )
    correction = MemoryClaimCorrect.model_validate(
        {"statement": "Corrected fact", "effective_from": "2026-12-01T00:00:00+02:00"}
    )
    assert correction.effective_from is not None
    offset = correction.effective_from.utcoffset()
    assert offset is not None and offset.total_seconds() == 7200


@pytest.mark.parametrize("schema", [MemoryClaimCreate, MemoryClaimCorrect])
def test_a_claim_s_text_value_is_as_short_as_its_statement(schema) -> None:
    # Codex on #3959: an unbounded text value let one request store tens of megabytes.
    fits = "x" * MAX_MEMORY_VALUE_CHARS
    assert schema.model_validate({"statement": "Plan", "value": fits}).value == fits
    assert schema.model_validate({"statement": "Plan", "value": 10**12}).value == 10**12
    with pytest.raises(ValidationError, match="at most 600"):
        schema.model_validate({"statement": "Plan", "value": fits + "x"})


def test_a_long_value_stored_before_the_bound_still_reads() -> None:
    long = "x" * (MAX_MEMORY_VALUE_CHARS + 1)
    assert TypeAdapter(MemoryValue).validate_python(long) == long


def test_a_watch_failure_limit_can_be_explicitly_disabled() -> None:
    update = WatchUpdate.model_validate({"max_failures": None})
    assert update.model_dump(exclude_unset=True) == {"max_failures": None}
    with pytest.raises(ValidationError):
        WatchUpdate.model_validate({"title": None})
