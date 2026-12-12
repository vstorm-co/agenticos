"""What the bot's tab hands over as recorded minutes, read defensively (#2093).

The page is the meeting's own, so what its recorder returns is parsed like any
other input: a malformed entry is skipped, never raised past the bot's loop.
"""

import base64
from datetime import UTC, datetime

import pytest

from app.services.meetings import _audio
from app.services.meetings._audio import MAX_SEGMENT_BYTES, clips, drain_js

STARTED = 1_765_000_000_000


def entry(**changes: object) -> dict[str, object]:
    row: dict[str, object] = {
        "data": base64.b64encode(b"opus").decode(),
        "mime": "audio/webm;codecs=opus",
        "started": STARTED,
        "duration": 59_500.7,
    }
    row.update(changes)
    return row


def test_a_finished_minute_is_read_with_its_start_and_length() -> None:
    [minute] = clips([entry()])

    assert minute.content == b"opus"
    assert minute.mime_type == "audio/webm;codecs=opus"
    assert minute.started_at == datetime(2025, 12, 6, 5, 46, 40, tzinfo=UTC)
    assert minute.duration_ms == 59_500


@pytest.mark.parametrize(
    "value",
    [
        None,
        "not a list",
        ["not an entry"],
        [entry(data=7)],
        [entry(data="")],
        [entry(data="not base64!")],
        [entry(mime="video/webm")],
        [entry(mime=None)],
        [entry(started=True)],
        [entry(started="soon")],
        [entry(started=10**20)],
        [entry(duration=False)],
        [entry(duration=-1)],
        [entry(duration=None)],
        [entry(data="A" * (MAX_SEGMENT_BYTES * 4 // 3 + 8))],
    ],
)
def test_anything_but_a_recorded_minute_is_skipped(value: object) -> None:
    assert clips(value) == []


def test_a_bad_entry_does_not_cost_the_good_ones_beside_it() -> None:
    assert [minute.content for minute in clips([entry(mime="text/plain"), entry()])] == [b"opus"]


def test_the_drain_asks_for_a_cut_after_the_minute_in_milliseconds() -> None:
    assert "drain(60000)" in drain_js()
    assert "drain(5000)" in drain_js(5)
    assert _audio.START_JS.startswith("window.__agenticosAudio ?")
