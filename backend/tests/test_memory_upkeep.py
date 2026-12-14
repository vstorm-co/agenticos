"""Memory that settles itself: expiry from a stated last day, and a sourced change (#3959)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pydantic_ai.exceptions import ModelRetry

from app.services.memory import _claims, extraction

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)


def _item(**fields: object) -> extraction._Extracted:
    return extraction._Extracted(statement="Office closed", evidence="closed", **fields)


class TestExpiry:
    def test_an_end_date_needs_its_iso_date_in_the_quote(self) -> None:
        quote = "The office is closed until 2026-12-24."
        found = extraction._Extraction.model_validate(
            {"claims": [{"statement": quote, "evidence": quote, "until_date": "2026-12-25"}]}
        )

        with pytest.raises(ModelRetry, match="until_date"):
            extraction.require_grounded_claims(found, [quote])

    def test_a_fact_holds_through_its_last_day(self) -> None:
        start, end = extraction._validity(_item(until_date=date(2026, 12, 24)), NOW)

        assert start == NOW
        assert end == datetime(2026, 12, 25, tzinfo=UTC)

    def test_a_stated_start_is_kept(self) -> None:
        validity = extraction._validity(
            _item(effective_date=date(2026, 12, 20), until_date=date(2026, 12, 24)), NOW
        )

        assert validity == (
            datetime(2026, 12, 20, tzinfo=UTC),
            datetime(2026, 12, 25, tzinfo=UTC),
        )

    def test_an_open_ended_fact_is_as_before(self) -> None:
        assert extraction._validity(_item(), NOW) == (None, None)
        assert extraction._validity(_item(effective_date=date(2026, 12, 1)), NOW) == (
            datetime(2026, 12, 1, tzinfo=UTC),
            None,
        )

    def test_a_fact_already_over_is_not_remembered(self) -> None:
        assert extraction._validity(_item(until_date=date(2026, 12, 9)), NOW) is None
        assert (
            extraction._validity(
                _item(effective_date=date(2026, 12, 30), until_date=date(2026, 12, 20)), NOW
            )
            is None
        )


def _claim(statement: str, *, minutes_ago: int, sourced: bool, status: str = "disputed"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        agent_id=None,
        subject="channel",
        statement=statement,
        origin="agent",
        status=status,
        observed_at=NOW - timedelta(minutes=minutes_ago),
        source_run_id=uuid.uuid4() if sourced else None,
        source_conversation_id=None,
        observation_source=None,
        mail_event_id=None,
    )


class TestASourcedChangeSettlesADispute:
    @staticmethod
    async def _consolidate(
        *claims: SimpleNamespace, people: tuple[SimpleNamespace, ...] = ()
    ) -> tuple[_claims.Consolidation, AsyncMock]:
        set_status = AsyncMock()
        state = SimpleNamespace(
            revision=2,
            consolidated_revision=1,
            consolidating_revision=None,
            consolidation_cursor=None,
        )
        repo = _claims.claim_repo
        with (
            patch.object(_claims, "_hold_scope", AsyncMock()),
            patch.object(repo, "locked_state", AsyncMock(return_value=state)),
            patch.object(repo, "consolidation_subjects", AsyncMock(return_value=["channel"])),
            # Newest first, as the repository orders them.
            patch.object(repo, "consolidation_claims", AsyncMock(return_value=list(claims))),
            patch.object(repo, "person_claims_in_effect", AsyncMock(return_value=list(people))),
            patch.object(repo, "set_status", set_status),
            patch.object(repo, "advance_consolidation", AsyncMock()),
        ):
            result = await _claims.consolidate(
                AsyncMock(), organization_id=uuid.uuid4(), scope_key="person:x"
            )
        return result, set_status

    async def test_the_newest_sourced_claim_wins_and_the_rest_are_kept_superseded(self) -> None:
        newest = _claim("Phone", minutes_ago=1, sourced=True)
        older = _claim("Email", minutes_ago=60, sourced=True)

        result, set_status = await self._consolidate(newest, older)

        assert (result.superseded, result.disputed) == (1, 0)
        set_status.assert_any_await(
            set_status.await_args_list[0].args[0],
            older,
            "superseded",
            effective_to=newest.observed_at,
        )
        assert set_status.await_args_list[-1].args[1:] == (newest, "current")

    async def test_a_dated_correction_in_effect_keeps_differing_inferences_disputed(
        self,
    ) -> None:
        correction = _claim("Post", minutes_ago=600, sourced=False, status="current")
        correction.origin = "person"
        newest = _claim("Phone", minutes_ago=1, sourced=True, status="current")
        older = _claim("Email", minutes_ago=60, sourced=True)

        result, set_status = await self._consolidate(newest, older, people=(correction,))

        assert (result.superseded, result.disputed) == (0, 1)
        set_status.assert_awaited_once()
        assert set_status.await_args_list[0].args[1:] == (newest, "disputed")

    async def test_an_unsourced_newest_claim_leaves_the_dispute(self) -> None:
        result, set_status = await self._consolidate(
            _claim("Phone", minutes_ago=1, sourced=False, status="current"),
            _claim("Email", minutes_ago=60, sourced=True, status="current"),
        )

        assert (result.superseded, result.disputed) == (0, 2)
        assert {call.args[2] for call in set_status.await_args_list} == {"disputed"}

    async def test_a_tie_is_not_newer(self) -> None:
        first = _claim("Phone", minutes_ago=5, sourced=True)
        second = _claim("Email", minutes_ago=5, sourced=True)

        result, _ = await self._consolidate(first, second)

        assert result.superseded == 0

    async def test_a_newest_claim_already_current_is_left_alone(self) -> None:
        newest = _claim("Phone", minutes_ago=1, sourced=True, status="current")
        older = _claim("Email", minutes_ago=60, sourced=True)

        _, set_status = await self._consolidate(newest, older)

        assert [call.args[1] for call in set_status.await_args_list] == [older]
