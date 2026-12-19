"""What a running run is doing right now, as the process executing it knows it."""

import uuid

import pytest

from app.core import run_progress
from app.core.run_progress import STEP_MAX_LENGTH, RunProgress


def test_no_tool_running_is_the_models_own_turn() -> None:
    progress = RunProgress()

    assert progress.step is None
    assert progress.since is None


def test_the_step_is_the_latest_tool_still_running() -> None:
    progress = RunProgress()

    with progress.running("search_knowledge"):
        first_since = progress.since
        with progress.running("web_fetch"):
            assert progress.step == "web_fetch"
        assert progress.step == "search_knowledge"
        assert progress.since == first_since

    assert progress.step is None


def test_parallel_calls_end_in_any_order() -> None:
    """A model calls tools at once; the one ending first is not always the last started."""
    progress = RunProgress()
    first = progress.running("read_file")
    second = progress.running("grep")
    first.__enter__()
    second.__enter__()

    first.__exit__(None, None, None)
    assert progress.step == "grep"
    second.__exit__(None, None, None)
    assert progress.step is None


def test_a_failing_tool_still_ends_its_step() -> None:
    def fail() -> None:
        raise RuntimeError("boom")

    progress = RunProgress()

    with pytest.raises(RuntimeError, match="boom"), progress.running("run_python"):
        fail()

    assert progress.step is None


def test_every_change_wakes_the_heartbeat() -> None:
    progress = RunProgress()

    with progress.running("search_knowledge"):
        assert progress.changed.is_set()
        progress.changed.clear()
    assert progress.changed.is_set()


def test_a_long_tool_name_is_cut_to_the_column() -> None:
    progress = RunProgress()

    with progress.running("x" * (STEP_MAX_LENGTH + 40)):
        assert progress.step == "x" * STEP_MAX_LENGTH


def test_a_run_is_known_only_while_it_is_tracked() -> None:
    run_id = uuid.uuid4()

    with run_progress.tracking(run_id) as progress:
        assert run_progress.progress_of(run_id) is progress
    assert run_progress.progress_of(run_id) is None
    assert run_progress.progress_of(None) is None


def test_a_newer_tracking_of_the_same_run_survives_the_older_ending() -> None:
    """A resumed run beats again under the same id; the old beat ending must not
    unregister the new one."""
    run_id = uuid.uuid4()
    older = run_progress.tracking(run_id)
    older.__enter__()
    with run_progress.tracking(run_id) as newer:
        older.__exit__(None, None, None)
        assert run_progress.progress_of(run_id) is newer
