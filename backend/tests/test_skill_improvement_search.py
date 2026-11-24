"""What a skill session's start accepts about a search, before anything is read or priced."""

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.improvement import SearchOptions
from app.schemas.skill_improvement import SkillImprovementTarget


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
