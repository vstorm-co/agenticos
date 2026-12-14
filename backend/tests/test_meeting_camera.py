"""The meeting bot's camera: its agent's blob, seeded as the console seeds it (#2093)."""

import json

import pytest

from app.services.meetings._camera import (
    DUSK_PASTELS,
    LABELS,
    SLOT_COLORS,
    Avatar,
    BotStatus,
    avatar_for,
    camera_js,
    status_js,
)


@pytest.mark.parametrize(
    ("slug", "expected"),
    [
        # What `blobLook` in frontend/src/lib/avatar-blob.ts draws for these slugs.
        ("agenticos", Avatar("#bbd1ff", 1.08, 1.08, -3)),
        ("support", Avatar("#9db4ff", 1.08, 0.96, 3)),
        ("sales-bot", Avatar("#f3c6e3", 1.04, 0.96, 1.5)),
        ("zażółć-🙂", Avatar("#9db4ff", 0.9, 1, -3)),
    ],
)
def test_an_agent_wears_the_blob_the_console_draws_for_its_slug(slug, expected):
    assert avatar_for(slug, None) == expected


@pytest.mark.parametrize(("slot", "chosen"), [(3, True), (10, True), (0, False), (11, False)])
def test_a_chosen_colour_slot_colours_the_blob_and_any_other_is_the_seeds(slot, chosen):
    look = avatar_for("agenticos", slot)

    assert look.body == (SLOT_COLORS[slot - 1] if chosen else DUSK_PASTELS[0])
    assert (look.scale_x, look.eye_shift) == (1.08, -3)


def test_the_camera_script_carries_the_look_the_name_and_every_label():
    script = camera_js(Avatar("#bbd1ff", 1, 1, 0), "AgenticOS")

    spec = json.loads(script[script.rindex("})(") + 3 : -1])
    assert spec["body"] == "#bbd1ff" and spec["name"] == "AgenticOS"
    assert spec["labels"] == {status.value: LABELS[status] for status in BotStatus}
    assert set(spec["paths"]) == {"body", "sheen", "left", "right"}
    assert "getUserMedia" in script and "captureStream" in script


def test_a_status_is_told_to_the_camera_by_its_value():
    assert status_js(BotStatus.THINKING) == (
        '!!(window.__agenticosCamera && window.__agenticosCamera.set("thinking"))'
    )
