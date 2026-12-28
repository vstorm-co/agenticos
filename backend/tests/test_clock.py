"""Tests for the clock capability.

It stopped being a tool and became instructions, and the tests changed shape
with it. What is worth pinning now is not that a function returns a dictionary
but that the line reaching the model is correct, is in the caller's timezone,
and is read once per run: fixed for the run so the prompt cache holds, and
read again by the next one rather than frozen when the agent was built.
"""

from datetime import UTC, datetime
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from app.agents.capabilities.clock import Clock, ClockConfig
from app.agents.capabilities.clock import _capability as clock_module


def _instruction(clock: Clock) -> str:
    """The line as the model would receive it."""
    ctx = MagicMock()
    ctx.run_id = None
    return clock.get_instructions()(ctx)


def _platform_context(run_id: str, started: datetime) -> MagicMock:
    """A request inside a platform run, whose deps carry the run's stored start."""
    ctx = MagicMock()
    ctx.run_id = run_id
    ctx.deps.run_started_at = started
    return ctx


class TestInstructions:
    def test_the_agent_is_told_the_time_without_having_to_ask(self):
        """The whole point: no tool call, no round trip, no chance to skip it."""
        assert "The current date and time is" in _instruction(Clock())

    def test_the_date_is_iso_so_the_model_can_do_arithmetic_on_it(self):
        """ "14 days from 2026-07-27" goes better than from "27 July 2026"."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")

        assert today in _instruction(Clock())

    def test_the_model_gets_the_weekday_alongside_the_date(self):
        started = datetime(2026, 12, 17, 8, 42, 30, tzinfo=UTC)
        line = Clock().get_instructions()(_platform_context("run", started))

        assert "Thursday, 2026-12-17 08:42:30 +0000 (UTC)" in line

    def test_the_zone_is_named_so_the_offset_is_not_a_guess(self):
        assert "(UTC)" in _instruction(Clock())

    def test_the_capability_contributes_no_tools(self):
        """A tool here would only offer the model a slower way to learn this."""
        assert Clock().get_toolset() is None


class TestTimezone:
    def test_a_configured_zone_is_what_the_agent_reads(self):
        warsaw = _instruction(Clock(timezone="Europe/Warsaw"))

        assert "Europe/Warsaw" not in warsaw  # the abbreviation, not the id
        assert "CET" in warsaw or "CEST" in warsaw

    def test_two_zones_can_disagree_about_what_day_it_is(self):
        """The reason this is configuration at all.

        Asserted at a fixed instant, not at "now": Auckland and Honolulu are
        22 hours apart, so they share a date for one hour in every 24 - and a
        test that reads the wall clock fails in exactly that hour, which is a
        flake I wrote and then hit.

        23:30 UTC is inside that gap for Warsaw too, which is the case worth
        protecting: an agent there reporting the UTC date is a day behind, and
        nobody notices until it schedules something.
        """
        instant = datetime(2026, 7, 27, 23, 30, tzinfo=UTC)

        warsaw = instant.astimezone(ZoneInfo("Europe/Warsaw"))
        auckland = instant.astimezone(ZoneInfo("Pacific/Auckland"))

        assert instant.date() != warsaw.date()
        assert instant.date() != auckland.date()
        assert Clock(timezone="Europe/Warsaw")._zone == ZoneInfo("Europe/Warsaw")

    def test_utc_is_the_default(self):
        assert Clock().now().utcoffset() == datetime.now(UTC).utcoffset()

    def test_an_unknown_zone_is_refused_at_build_time(self):
        """A bad zone should fail in the Builder, not mid-run in front of a user."""
        with pytest.raises(ValueError, match="Unknown timezone"):
            Clock(timezone="Mars/Olympus")

    def test_a_zone_that_is_not_a_zone_at_all_is_refused_the_same_way(self):
        """Configuration arrives as JSON; the annotation guarantees nothing."""
        with pytest.raises(ValueError, match="Unknown timezone"):
            Clock(timezone="../../etc/passwd")


def _context(run_id: str | None) -> MagicMock:
    ctx = MagicMock()
    ctx.run_id = run_id
    return ctx


class TestPerRun:
    def test_every_request_in_a_run_sees_the_same_line_so_the_prompt_cache_holds(self):
        """The instructions head the prompt cache; a line that moved every
        second rewrote the whole cached history on every step of a long run."""
        clock = Clock()
        line = clock.get_instructions()

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(clock, "now", lambda: datetime(2026, 7, 27, 9, 0, tzinfo=UTC))
            first = line(_context("run-1"))
            patched.setattr(clock, "now", lambda: datetime(2026, 7, 27, 9, 36, 12, tzinfo=UTC))
            later = line(_context("run-1"))

        assert first == later
        assert "09:00:00" in later

    def test_the_next_run_reads_the_time_again(self):
        """A conversation open for an hour must not keep repeating its first minute."""
        clock = Clock()
        line = clock.get_instructions()

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(clock, "now", lambda: datetime(2026, 7, 27, 9, 0, tzinfo=UTC))
            early = line(_context("run-1"))
            patched.setattr(clock, "now", lambda: datetime(2026, 7, 27, 10, 30, tzinfo=UTC))
            late = line(_context("run-2"))

        assert "09:00:00" in early
        assert "10:30:00" in late

    def test_a_request_with_no_run_id_reads_the_time_itself(self):
        clock = Clock()
        line = clock.get_instructions()

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(clock, "now", lambda: datetime(2026, 7, 27, 9, 0, tzinfo=UTC))
            early = line(_context(None))
            patched.setattr(clock, "now", lambda: datetime(2026, 7, 27, 10, 30, tzinfo=UTC))
            late = line(_context(None))

        assert "09:00:00" in early
        assert "10:30:00" in late

    def test_a_long_lived_agent_remembers_only_its_recent_runs(self):
        clock = Clock()
        line = clock.get_instructions()

        for index in range(clock_module._RUNS_REMEMBERED + 5):
            line(_context(f"run-{index}"))

        assert len(clock._lines) == clock_module._RUNS_REMEMBERED
        assert "run-0" not in clock._lines

    def test_a_parked_run_resumed_on_a_new_agent_keeps_its_line(self):
        """A run parked on an approval is rebuilt on resume, with a new Clock and a
        new model run id, maybe in another process. The platform run's stored
        start keeps the instructions identical, so the cached prefix still holds."""
        started = datetime(2026, 7, 27, 9, 0, tzinfo=UTC)
        before_park = Clock().get_instructions()(_platform_context("model-run-1", started))

        resumed = Clock()
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(resumed, "now", lambda: datetime(2026, 7, 27, 11, 45, tzinfo=UTC))
            after_resume = resumed.get_instructions()(_platform_context("model-run-2", started))

        assert after_resume == before_park
        assert "09:00:00" in after_resume

    def test_the_stored_start_is_shown_in_the_configured_zone(self):
        started = datetime(2026, 7, 27, 22, 30, tzinfo=UTC)
        line = Clock(timezone="Europe/Warsaw").get_instructions()(_platform_context("run", started))

        assert "Tuesday, 2026-07-28 00:30:00 +0200" in line

    def test_the_module_reads_a_real_clock(self):
        """Guards the substitution the test above relies on being a substitution."""
        assert clock_module.datetime is datetime


class TestConfig:
    def test_the_builder_passes_the_configured_zone_through(self):
        from app.agents.capabilities import CapabilityBinding, build

        built = build([CapabilityBinding(capability_id="clock", config={"timezone": "Asia/Tokyo"})])

        assert isinstance(built[0], Clock)
        assert built[0].timezone == "Asia/Tokyo"

    def test_no_config_means_utc(self):
        assert ClockConfig().timezone == "UTC"

    def test_a_zone_longer_than_any_real_one_is_refused_by_the_schema(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            ClockConfig(timezone="x" * 65)
