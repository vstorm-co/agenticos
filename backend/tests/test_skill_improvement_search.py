"""What a skill session's start accepts about a search, before anything is read or priced."""

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.improvement import SearchOptions
from app.schemas.skill_improvement import SkillImprovementTarget

pytestmark = pytest.mark.anyio


def test_search_options_go_with_the_search_mode_and_only_with_it() -> None:
    options = SearchOptions(budget_usd=Decimal("1"))

    assert SkillImprovementTarget(mode="search", search=options).search == options
    with pytest.raises(ValidationError, match="go with the search mode"):
        SkillImprovementTarget(mode="search")
    with pytest.raises(ValidationError, match="go with the search mode"):
        SkillImprovementTarget(search=options)


def test_an_agent_to_search_with_is_refused_without_a_search() -> None:
    with pytest.raises(ValidationError, match="search mode only"):
        SkillImprovementTarget(search_agent_id=uuid.uuid4())


async def test_a_variant_query_naming_no_attempt_or_both_is_refused() -> None:
    from unittest.mock import AsyncMock

    from app.repositories import improvement_repo

    db = AsyncMock()
    for owners in ({}, {"iteration_id": uuid.uuid4(), "skill_iteration_id": uuid.uuid4()}):
        with pytest.raises(ValueError, match="exactly one attempt"):
            await improvement_repo.list_variants(db, organization_id=uuid.uuid4(), **owners)
        with pytest.raises(ValueError, match="exactly one attempt"):
            await improvement_repo.add_variants(
                db, organization_id=uuid.uuid4(), generation=0, variants=[], **owners
            )
    db.execute.assert_not_awaited()
