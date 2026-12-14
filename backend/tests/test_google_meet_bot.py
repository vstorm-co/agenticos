"""The Google Meet guest against a scripted page: how it joins, attends and leaves (#2093).

The page is a fake that answers the bot's own probes by the selector and pattern
each one looks for, and the clock only moves when the bot sleeps, so a two-minute wait in the
call runs in milliseconds and every exit is reached on purpose.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from app.db.models.meeting import MeetingLeaveReason
from app.services.meetings import _bot as core
from app.services.meetings import google_meet as gm
from app.services.meetings._bot import (
    BotSettings,
    CaptionBuffer,
    CaptionLine,
    ChatMessage,
    Reply,
    chat_messages,
    chat_text,
)
from app.services.meetings._camera import BotStatus, status_js
from app.services.meetings.google_meet import GoogleMeetBot, force_english_ui, meet_url
from tests import meeting_fakes
from tests.meeting_fakes import START, Clock, FakeSink, hide, p, reveal

pytestmark = pytest.mark.anyio

CAPTIONING = gm._CAPTIONS_SHOWING[0]
"""Meet's captions button reading pressed: captions are on."""

_SCRIPTS = {
    gm._OBSERVER_JS: "observer",
    core.DRAIN_JS: "drain",
    gm._ADMITTED_JS: "admitted",
    gm._DENIED_JS: "denied",
    gm._IN_CALL_JS: "in_call",
    gm._PEOPLE_JS: "people",
    gm._LEAVE_JS: "leave",
    GoogleMeetBot.chat.reader(): "chat",
    **{status_js(status): f"status:{status}" for status in BotStatus},
}


@dataclass
class FakePage(meeting_fakes.FakePage):
    """Meet's page: its scripts, and its join buttons, which leave the page once pressed."""

    scripts: dict[str, str] = field(default_factory=lambda: dict(_SCRIPTS))
    joins: set[str] = field(
        default_factory=lambda: {p(t) for t in (gm._JOIN_NOW, gm._ASK_TO_JOIN, *gm._JOIN_HERE_TOO)}
    )
    notice: bool | None = True
    """Whether the call's chat shows the notice, or `None` to post it through the chat panel this page draws."""


def bot(
    page: FakePage,
    sink: FakeSink,
    clock: Clock,
    *,
    max_seconds: int = 60,
    lobby: int = 300,
    language: str | None = None,
    signed_in: bool = False,
    audio_days: int | None = None,
    answers: bool = False,
    avatar: bool = False,
) -> GoogleMeetBot:
    settings = BotSettings(
        url="https://meet.google.com/abc-defg-hij?authuser=1&hl=pl",
        guest_name="Notes",
        max_seconds=max_seconds,
        lobby_timeout_seconds=lobby,
        caption_language=language,
        signed_in=signed_in,
        audio_days=audio_days,
        answers_chat=answers,
        avatar=avatar,
    )
    made = GoogleMeetBot(page, settings, sink, clock=clock, sleep=clock.sleep)
    if page.notice is not None:
        posted = page.notice

        async def post_notice() -> bool:
            return posted

        made._post_notice = post_notice
    return made


class TestLinks:
    @pytest.mark.parametrize(
        ("url", "canonical"),
        [
            ("https://meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij"),
            (
                " https://meet.google.com/abc-defg-hij?authuser=0 ",
                "https://meet.google.com/abc-defg-hij?authuser=0",
            ),
            ("https://MEET.google.com/ABC-DEFG-HIJ/#x", "https://meet.google.com/abc-defg-hij"),
            # The bot sets the interface language itself, so it never makes another call.
            (
                "https://meet.google.com/abc-defg-hij?hl=en&authuser=0",
                "https://meet.google.com/abc-defg-hij?authuser=0",
            ),
            (
                "https://meet.google.com/lookup/team-sync",
                "https://meet.google.com/lookup/team-sync",
            ),
        ],
    )
    def test_a_meeting_link_is_accepted_in_one_canonical_form(self, url, canonical):
        assert meet_url(url) == canonical

    @pytest.mark.parametrize(
        "url",
        [
            "https://meet.google.com/new",
            "http://meet.google.com/abc-defg-hij",
            "https://meet.google.com.evil.test/abc-defg-hij",
            "https://user@meet.google.com/abc-defg-hij",
            "https://meet.google.com:444/abc-defg-hij",
            "https://zoom.us/j/123",
            "https://meet.google.com/abc-defg-hij/../landing",
            "https://meet.google.com/abc-defg-hij/%2e%2e/landing",
            "https://meet.google.com/abc-defg-hij\\..\\landing",
            "https://meet.google.com/lookup/../abc-defg-hij",
            "https://meet.google.com/abc-defg-hij/extra",
            "https://[",
            # Each `ę` re-encodes as six characters, past what a meeting row stores.
            "https://meet.google.com/abc-defg-hij?x=" + "ę" * 400,
        ],
    )
    def test_anything_but_an_existing_meeting_is_refused(self, url):
        assert meet_url(url) is None

    def test_the_interface_language_is_forced_to_english_and_the_rest_kept(self):
        assert (
            force_english_ui("https://meet.google.com/abc-defg-hij?authuser=1&hl=pl")
            == "https://meet.google.com/abc-defg-hij?authuser=1&hl=en"
        )


def texts(lines: list[CaptionLine]) -> list[str]:
    return [line.text for line in lines]


class TestCaptionBuffer:
    def test_a_growing_row_settles_once_into_its_final_wording(self):
        buffer = CaptionBuffer()

        assert buffer.add("r1", "Ann", "hello", 1.0) == []
        assert buffer.add("r1", "Ann", "hello how are", 2.0) == []
        assert buffer.add("r1", "Ann", "Hello, how are you?", 3.0) == []
        assert buffer.add("r1", "Ann", "hello how", 3.5) == []
        assert buffer.due(6.9) == []

        assert buffer.due(7.0) == [
            CaptionLine("Ann", "Hello, how are you?", datetime.fromtimestamp(1.0, UTC))
        ]
        assert buffer.add("r1", "Ann", "Hello, how are you?", 8.0) == []
        assert buffer.due(20.0) == []

    @pytest.mark.parametrize(
        ("growing", "added"),
        [
            (["你好", "你好世界", "你好世界\uff0c我们开始吧"], "我们开始吧"),
            (["こんにちは", "こんにちは皆さん", "こんにちは皆さん、始めましょう"], "始めましょう"),
            (["สวัสดี", "สวัสดีครับ", "สวัสดีครับ เริ่มกันเลย"], "เริ่มกันเลย"),
        ],
    )
    def test_a_row_growing_in_a_script_without_spaces_settles_once(self, growing, added):
        buffer = CaptionBuffer()
        for now, text in enumerate(growing[:-1], start=1):
            assert buffer.add("r1", "Ann", text, float(now)) == []

        assert texts(buffer.flush()) == [growing[-2]]
        buffer.add("r1", "Ann", growing[-1], 10.0)
        assert texts(buffer.flush()) == [added]

    def test_the_same_words_said_again_in_a_new_row_are_kept(self):
        """Yes / I agree / Yes: three things said, not one remembered and two dropped."""
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "Yes", 1.0)
        buffer.add("r2", "Bob", "I agree", 2.0)
        buffer.add("r3", "Ann", "Yes", 3.0)

        assert [(line.speaker, line.text) for line in buffer.flush()] == [
            ("Ann", "Yes"),
            ("Bob", "I agree"),
            ("Ann", "Yes"),
        ]

    def test_rows_reported_over_and_over_in_turn_are_not_fragmented(self):
        """The observer re-reports every row on each change: A, B, A again."""
        buffer = CaptionBuffer()
        released = []
        for now in (1.0, 2.0, 3.0):
            released += buffer.add("r1", "Ann", "We ship on Friday", now)
            released += buffer.add("r2", "Bob", "Sounds good", now)
            released += buffer.add("r3", "Ann", "Any questions", now)

        assert released == []
        assert texts(buffer.flush()) == ["We ship on Friday", "Sounds good", "Any questions"]

    def test_a_row_that_grows_past_its_release_releases_only_what_was_added(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "First point.", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "First point. Second point.", 11.0)

        assert texts(buffer.flush()) == ["Second point."]

    def test_repunctuating_released_words_does_not_repeat_them(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "ok so the plan", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "OK, so the plan is set. Next item", 11.0)

        assert texts(buffer.flush()) == ["is set. Next item"]

    def test_a_correction_of_released_words_releases_only_the_new_ones(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "the budget is twelve", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "the budget is 12 thousand", 11.0)

        assert texts(buffer.flush()) == ["thousand"]

    def test_words_meet_takes_back_before_they_settle_are_not_released(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "one two three four five", 1.0)
        buffer.due(10.0)
        buffer.add("r1", "Ann", "one two three four five six", 11.0)

        buffer.add("r1", "Ann", "one two three four fife", 12.0)

        assert buffer.flush() == []

    def test_a_long_row_that_lost_its_opening_is_placed_by_its_last_words(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "one two three four five six seven eight nine ten", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "five six seven eight nine ten eleven twelve", 11.0)

        assert texts(buffer.flush()) == ["eleven twelve"]

    def test_a_word_meet_rewrote_inside_released_text_does_not_repeat_it(self):
        """Heard live: "I walk away." released, then the row said "I'll walk away. Okay, ..."."""
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "I walk away.", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "I'll walk away. Okay, I'm talking right now.", 11.0)

        assert texts(buffer.flush()) == ["Okay, I'm talking right now."]

    def test_a_long_row_with_words_dropped_or_changed_in_its_middle_says_only_what_is_new(self):
        buffer = CaptionBuffer()
        buffer.add(
            "r1",
            "Ann",
            "I'll walk away. Okay, I'm talking right now. Can you? Read anything of my talk. "
            "I won't pop up. Are we talking about?",
            1.0,
        )
        buffer.due(10.0)

        buffer.add(
            "r1",
            "Ann",
            "I'll walk away. Okay, I'm talking right now. Read anything of my talk I will pop up. "
            "Are we talking about?",
            11.0,
        )
        assert buffer.flush() == []

        buffer.add(
            "r1",
            "Ann",
            "I'll walk away. Okay, I'm talking right now. Read anything of my talk I will pop up. "
            "Are we talking about? The budget.",
            12.0,
        )
        assert texts(buffer.flush()) == ["The budget."]

    def test_a_row_whose_last_released_word_was_rewritten_releases_only_what_followed(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "one two three four five six seven", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "one two 3 four five six heaven eight", 11.0)

        assert texts(buffer.flush()) == ["eight"]

    def test_a_long_row_scrolled_down_to_its_last_three_words_releases_only_what_followed(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "one two three four five six seven eight nine ten", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "eight nine ten eleven", 11.0)

        assert texts(buffer.flush()) == ["eleven"]

    def test_a_row_replaced_by_something_unrelated_releases_what_it_held(self):
        buffer = CaptionBuffer()
        buffer.add("region", "", "We ship on Friday", 1.0)

        released = buffer.add("region", "", "Any questions", 2.0)

        assert [(line.speaker, line.text) for line in released] == [
            ("Unknown", "We ship on Friday")
        ]
        assert texts(buffer.flush()) == ["Any questions"]

    def test_a_scrolled_row_whose_last_released_word_was_corrected_repeats_nothing(self):
        buffer = CaptionBuffer()
        said = [f"a{n}" for n in range(1, 21)]
        buffer.add("r1", "Ann", " ".join(said), 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", " ".join([*said[12:19], "x20", "n1", "n2", "n3"]), 11.0)

        assert texts(buffer.flush()) == ["n1 n2 n3"]

    def test_a_released_line_repeated_later_in_a_new_one_keeps_the_new_ones_words(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "I think we should ask legal.", 1.0)
        buffer.due(10.0)

        buffer.add(
            "r1",
            "Ann",
            "I guess we should ask legal after lunch. I think we should ask legal tomorrow",
            11.0,
        )

        assert texts(buffer.flush()) == [
            "I guess we should ask legal after lunch. I think we should ask legal tomorrow"
        ]

    def test_a_new_sentence_sharing_a_short_lines_words_keeps_that_line(self):
        buffer = CaptionBuffer()
        buffer.add("region", "", "I think so", 1.0)

        released = buffer.add(
            "region", "", "Yes, I think we should go with option B, so let's decide", 2.0
        )

        assert texts(released) == ["I think so"]
        assert texts(buffer.flush()) == ["Yes, I think we should go with option B, so let's decide"]

    def test_a_new_sentence_sharing_a_released_lines_words_is_kept_whole(self):
        buffer = CaptionBuffer()
        buffer.add("region", "", "I think so", 1.0)
        assert texts(buffer.due(10.0)) == ["I think so"]

        buffer.add("region", "", "Yes, I think we should go with option B, so let's decide", 12.0)

        assert texts(buffer.flush()) == ["Yes, I think we should go with option B, so let's decide"]

    def test_a_speaker_who_keeps_talking_is_released_while_the_row_grows(self):
        buffer = CaptionBuffer(hold_seconds=30)
        buffer.add("r1", "Ann", "one", 0.0)
        for second in range(1, 31):
            buffer.add("r1", "Ann", "one" + " more" * second, float(second))

        assert len(buffer.due(30.0)) == 1
        buffer.add("r1", "Ann", "one" + " more" * 30 + " last", 31.0)
        assert texts(buffer.flush()) == ["last"]

    def test_a_row_names_its_speaker_once_meet_shows_it(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "  ", "Hi", 2.0)
        buffer.add("r2", "Bob", "Morning", 1.0)
        buffer.add("r2", "Bob", "   ", 3.0)
        buffer.add("r1", "Cy", "Hi", 3.0)

        assert [(line.speaker, line.text) for line in buffer.flush()] == [
            ("Bob", "Morning"),
            ("Cy", "Hi"),
        ]

    def test_a_row_the_call_hands_to_the_next_speaker_keeps_their_words(self):
        """Bob's words repeat the start of Ann's released line, and are still his own."""
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "Yes I agree to the proposal", 1.0)
        assert texts(buffer.due(6.0)) == ["Yes I agree to the proposal"]

        assert buffer.add("r1", "Bob", "Yes I agree", 7.0) == []

        assert [(line.speaker, line.text) for line in buffer.flush()] == [("Bob", "Yes I agree")]

    def test_a_row_handed_over_with_the_same_words_waits_for_the_new_speaker_to_finish(self):
        """Bob opens with the very word Ann's row ended on; it settles from when he said it."""
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "Yes", 1.0)
        assert texts(buffer.due(6.0)) == ["Yes"]

        buffer.add("r1", "Bob", "Yes", 8.0)
        assert buffer.due(9.0) == []
        buffer.add("r1", "Bob", "Yes I agree", 10.0)

        assert [(line.speaker, line.text) for line in buffer.due(14.0)] == [("Bob", "Yes I agree")]

    def test_a_row_handed_over_mid_sentence_releases_the_first_speaker_s_words_as_theirs(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "We ship on Friday", 1.0)

        released = buffer.add("r1", "Bob", "We ship", 2.0)

        assert [(line.speaker, line.text) for line in released] == [("Ann", "We ship on Friday")]
        assert [(line.speaker, line.text) for line in buffer.flush()] == [("Bob", "We ship")]

    def test_a_row_gone_from_the_page_is_forgotten(self):
        buffer = CaptionBuffer(forget_seconds=60)
        buffer.add("r1", "Ann", "Done", 1.0)
        buffer.add("r2", "Bob", "Still here", 1.0)
        assert len(buffer.due(10.0)) == 2

        buffer.add("r2", "Bob", "Still here", 50.0)
        buffer.due(65.0)

        assert set(buffer._rows) == {"r2"}

    def test_a_row_that_only_repeats_its_released_text_with_punctuation_says_nothing(self):
        buffer = CaptionBuffer()
        buffer.add("r1", "Ann", "Done", 1.0)
        buffer.due(10.0)

        buffer.add("r1", "Ann", "Done", 11.0)
        buffer.add("r1", "Ann", "Done!", 11.5)

        assert buffer.flush() == []


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            "we ship on friday", "friday we will ship everything", id="too-few-words-in-order"
        ),
        pytest.param(
            "x a b c d e f g h i", "y a b c d e f z w v", id="lost-more-than-its-last-word"
        ),
    ],
)
def test_text_that_does_not_hold_what_a_row_said_counts_as_new(before: str, after: str):
    assert core.cut(before.split(), after.split()) == 0


class TestJoining:
    async def test_join_now_mutes_the_microphone_and_reads_captions_until_the_stay_ends(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(gm._MICROPHONE_ON), p(CAPTIONING)},
            admitted=True,
            queue=[
                {"row": "r1", "speaker": "Ann", "text": "Hello there"},
                {"row": "r2", "speaker": "Bob", "text": 3},
                {"speaker": "Cy", "text": "no row"},
                "noise",
            ],
        )
        page.on_click[p(gm._MICROPHONE_ON)] = hide(page, gm._MICROPHONE_ON)
        sink = FakeSink()

        outcome = await bot(page, sink, clock, max_seconds=10).run()

        assert outcome == core.BotOutcome(MeetingLeaveReason.DURATION)
        assert page.navigated == ["https://meet.google.com/abc-defg-hij?authuser=1&hl=en"]
        assert page.clicks == [p(gm._MICROPHONE_ON), p(gm._JOIN_NOW)]
        assert sink.events == ["admitted"]
        assert sink.captions_reported == [(True, False)]
        assert sink.lines == [
            CaptionLine(
                "Ann", "Hello there", datetime.fromtimestamp(START + core.PRESSED_SECONDS, UTC)
            )
        ]
        assert page.ran.count("observer") == 1
        assert page.ran[-1] == "leave"

    async def test_a_page_reloaded_under_the_bot_gets_its_observer_back(self):
        """A new document has no observer; captions said after the reload are still read."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, toolbar=True)

        def reload() -> None:
            page.observing = False
            page.queue = [{"row": "r9", "speaker": "Ann", "text": "After the reload"}]

        clock.at(20, reload)
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=60).run()

        assert [line.text for line in sink.lines] == ["After the reload"]
        assert page.ran.count("observer") == 2

    async def test_ask_to_join_waits_in_the_lobby_then_leaves_when_the_call_ends(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._NAME_FIELD), p(gm._ASK_TO_JOIN), p(gm._TURN_CAPTIONS_ON)},
        )
        page.on_click[p(gm._ASK_TO_JOIN)] = lambda: (
            page.shown.discard(p(gm._ASK_TO_JOIN)),
            page.shown.add(p(gm._LOBBY)),
        )
        page.on_click[p(gm._TURN_CAPTIONS_ON)] = lambda: (
            page.shown.discard(p(gm._TURN_CAPTIONS_ON)),
            page.shown.add(p(CAPTIONING)),
        )

        def admit() -> None:
            page.shown.discard(p(gm._LOBBY))
            page.admitted = True

        clock.at(7, admit)
        clock.at(30, reveal(page, gm._RETURN_HOME))
        sink = FakeSink()

        outcome = await bot(page, sink, clock, max_seconds=600).run()

        assert outcome.reason is MeetingLeaveReason.CALL_ENDED
        assert page.typed == ["Notes"]
        assert sink.events == ["waiting", "admitted"]
        assert sink.as_account == [False]
        assert sink.captions_reported == [(True, False)]

    async def test_a_signed_in_bot_meet_shows_the_account_to_reports_joining_as_it(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=10, signed_in=True).run()

        assert page.typed == []
        assert sink.as_account == [True]

    async def test_join_here_too_is_pressed_and_a_removal_ends_the_visit(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_HERE_TOO[0])}, admitted=True)
        clock.at(5, reveal(page, gm._REMOVED))
        sink = FakeSink()

        outcome = await bot(page, sink, clock).run()

        assert outcome.reason is MeetingLeaveReason.REMOVED
        assert page.clicks[0] == p(gm._JOIN_HERE_TOO[0])
        assert p(gm._SWITCH_HERE) not in page.clicks

    async def test_switch_here_is_never_pressed_and_the_other_ways_menu_is_used_instead(self):
        clock = Clock()
        menu_item = gm._JOIN_HERE_TOO[1]
        page = FakePage(shown={p(gm._SWITCH_HERE), p(gm._OTHER_WAYS)}, admitted=True)
        page.on_click[p(gm._OTHER_WAYS)] = lambda: clock.at(
            clock.now - START + 0.5,
            lambda: (
                page.shown.difference_update({p(gm._SWITCH_HERE)}),
                page.shown.add(p(menu_item)),
            ),
        )
        clock.at(10, reveal(page, gm._CALL_ENDED))
        sink = FakeSink()

        outcome = await bot(page, sink, clock).run()

        assert outcome.reason is MeetingLeaveReason.CALL_ENDED
        assert page.clicks[:2] == [p(gm._OTHER_WAYS), p(menu_item)]
        assert p(gm._SWITCH_HERE) not in page.clicks

    async def test_a_menu_that_never_offers_join_here_too_gives_up_at_the_join_deadline(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._NAME_FIELD), p(gm._SWITCH_HERE), p(gm._OTHER_WAYS)}, denied=True
        )
        sink = FakeSink()

        outcome = await bot(page, sink, clock).run()

        assert outcome.reason is MeetingLeaveReason.DENIED
        assert page.typed == ["Notes"]
        assert p(gm._SWITCH_HERE) not in page.clicks
        assert clock.now >= START + core.JOIN_SECONDS

    async def test_buttons_that_vanish_under_the_click_are_retried_until_the_deadline(self):
        clock = Clock()
        page = FakePage(
            shown={
                p(gm._JOIN_NOW),
                p(gm._JOIN_HERE_TOO[0]),
                p(gm._SWITCH_HERE),
                p(gm._OTHER_WAYS),
            },
            flicker={
                p(gm._JOIN_NOW): 1,
                p(gm._JOIN_HERE_TOO[0]): 1,
                p(gm._OTHER_WAYS): 1,
            },
            bad_point={p(gm._NAME_FIELD)},
        )
        sink = FakeSink()

        outcome = await bot(page, sink, clock, lobby=40).run()

        assert outcome.reason is MeetingLeaveReason.LOBBY_TIMEOUT
        assert outcome.error == (
            "The bot found no join button it could press within 40 seconds, so it never asked to join."
        )
        assert page.clicks == []
        assert page.typed == []

    @pytest.mark.parametrize("button", [gm._JOIN_NOW, gm._JOIN_HERE_TOO[0]])
    async def test_a_join_press_that_missed_the_button_is_pressed_again(self, button):
        clock = Clock()
        page = FakePage(shown={p(button)}, missed={p(button): 1}, admitted=True)

        outcome = await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert page.clicks[:2] == [p(button), p(button)]
        assert p(button) not in page.shown

    async def test_a_device_notice_is_closed_so_the_next_press_reaches_its_button(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(gm._CAMERA_ON), p(gm._CLOSE_NOTICE)}, admitted=True
        )
        page.on_click[p(gm._CAMERA_ON)] = hide(page, gm._CAMERA_ON)
        page.on_click[p(gm._CLOSE_NOTICE)] = hide(page, gm._CLOSE_NOTICE)

        await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert page.clicks[:3] == [p(gm._CAMERA_ON), p(gm._CLOSE_NOTICE), p(gm._JOIN_NOW)]

    async def test_a_guest_continues_as_a_guest_before_it_is_asked_its_name(self):
        clock = Clock()
        page = FakePage(shown={p(gm._CONTINUE_AS_GUEST)})
        page.on_click[p(gm._CONTINUE_AS_GUEST)] = lambda: (
            page.shown.discard(p(gm._CONTINUE_AS_GUEST)),
            page.shown.update({p(gm._NAME_FIELD), p(gm._ASK_TO_JOIN)}),
        )
        page.on_click[p(gm._ASK_TO_JOIN)] = lambda: (
            page.shown.discard(p(gm._ASK_TO_JOIN)),
            setattr(page, "admitted", True),
        )

        await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert page.clicks[:2] == [p(gm._CONTINUE_AS_GUEST), p(gm._ASK_TO_JOIN)]
        assert page.typed == ["Notes"]

    async def test_a_name_the_field_did_not_keep_is_typed_again_before_asking_to_join(self):
        """Meet draws its name field before it takes typing, and Ask to join stays off while it is empty."""
        clock = Clock()
        page = FakePage(
            shown={p(gm._NAME_FIELD), p(gm._ASK_TO_JOIN)}, dropped={p(gm._NAME_FIELD): 1}
        )
        page.joins.discard(p(gm._ASK_TO_JOIN))

        def ask() -> None:
            if p(gm._NAME_FIELD) in page.filled:
                page.shown.discard(p(gm._ASK_TO_JOIN))
                page.admitted = True

        page.on_click[p(gm._ASK_TO_JOIN)] = ask
        sink = FakeSink()

        outcome = await bot(page, sink, clock, max_seconds=5).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert page.typed == ["Notes", "Notes"]
        assert sink.as_account == [False]

    async def test_a_name_the_field_keeps_is_not_typed_again(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._NAME_FIELD), p(gm._ASK_TO_JOIN)}, missed={p(gm._ASK_TO_JOIN): 2}
        )
        page.on_click[p(gm._ASK_TO_JOIN)] = lambda: setattr(
            page, "admitted", not page.missed[p(gm._ASK_TO_JOIN)]
        )

        await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert page.clicks.count(p(gm._ASK_TO_JOIN)) == 3
        assert page.typed == ["Notes"]

    @pytest.mark.parametrize(
        ("signed_in", "asked_for_a_name", "error"),
        [
            (False, True, gm.GUEST_REFUSED),
            (True, False, gm.SIGNED_IN_REFUSED),
        ],
    )
    async def test_a_refusal_says_whether_the_kept_sign_in_still_works(
        self, signed_in, asked_for_a_name, error
    ):
        clock = Clock()
        shown = {p(gm._ASK_TO_JOIN)} | ({p(gm._NAME_FIELD)} if asked_for_a_name else set())
        page = FakePage(shown=shown)
        page.on_click[p(gm._ASK_TO_JOIN)] = lambda: setattr(page, "denied", True)

        outcome = await bot(page, FakeSink(), clock, signed_in=signed_in).run()

        assert outcome.reason is MeetingLeaveReason.DENIED
        assert outcome.error == error

    @pytest.mark.parametrize("target", [gm._NAME_FIELD, gm._CONTINUE_AS_GUEST])
    async def test_an_expired_organization_sign_in_never_asks_to_join_as_guest(
        self, target: core.Target
    ) -> None:
        page = FakePage(shown={p(target), p(gm._ASK_TO_JOIN)})
        outcome = await bot(page, FakeSink(), Clock(), signed_in=True).run()
        assert outcome.reason is MeetingLeaveReason.ERROR
        assert outcome.error and "reconnect" in outcome.error
        assert page.clicks == page.typed == []

    async def test_an_unanswered_request_is_a_lobby_timeout(self) -> None:
        page = FakePage(shown={p(gm._ASK_TO_JOIN)}, denied="unanswered")
        outcome = await bot(page, FakeSink(), Clock()).run()
        assert outcome.reason is MeetingLeaveReason.LOBBY_TIMEOUT
        assert outcome.error and "nobody answered" in outcome.error

    async def test_the_no_devices_dialog_is_declined(self):
        clock = Clock()
        page = FakePage(shown={p(gm._NO_DEVICES), p(gm._JOIN_NOW)}, admitted=True)
        page.on_click[p(gm._NO_DEVICES)] = hide(page, gm._NO_DEVICES)

        await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert page.clicks[:2] == [p(gm._NO_DEVICES), p(gm._JOIN_NOW)]


class TestLeaving:
    async def test_a_guest_left_alone_after_others_were_there_leaves_after_the_grace(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True)
        for at, people in ((10, 2), (20, 1), (60, 3), (70, 1)):
            clock.at(at, lambda people=people: setattr(page, "people", people))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert (
            START + 70 + core.ALONE_GRACE_SECONDS
            <= clock.now
            < START + 70 + core.ALONE_GRACE_SECONDS + 5
        )

    async def test_meet_saying_the_guest_is_the_only_one_here_counts_as_alone(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True, people=2)
        clock.at(30, reveal(page, gm._ALONE))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert clock.now < START + 30 + core.ALONE_GRACE_SECONDS + 5

    async def test_a_count_meet_draws_late_is_not_taken_for_others_having_been_there(self):
        """The People button shows no count at first, then one: nobody else ever came."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True)
        clock.at(30, lambda: setattr(page, "people", 1))

        outcome = await bot(page, FakeSink(), clock, max_seconds=600).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_a_call_nobody_speaks_in_once_captions_are_on_is_left_as_silent(self):
        """Other notetakers keep Meet's count above one, and never speak."""
        clock = Clock()
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, toolbar=True, people=3
        )

        outcome = await bot(page, FakeSink(), clock, max_seconds=3600).run()

        assert outcome.reason is MeetingLeaveReason.SILENT
        assert START + core.SILENCE_SECONDS <= clock.now < START + core.SILENCE_SECONDS + 10

    async def test_a_caption_starts_the_silence_over(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, toolbar=True)
        clock.at(
            600,
            lambda: setattr(page, "queue", [{"row": "r1", "speaker": "Ann", "text": "Still here"}]),
        )

        outcome = await bot(page, FakeSink(), clock, max_seconds=3600).run()

        assert outcome.reason is MeetingLeaveReason.SILENT
        assert (
            START + 600 + core.SILENCE_SECONDS <= clock.now < START + 600 + core.SILENCE_SECONDS + 5
        )

    async def test_captions_gone_from_the_page_are_not_counted_as_silence(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, toolbar=True, people=2
        )
        clock.at(15, hide(page, CAPTIONING))
        sink = FakeSink()

        outcome = await bot(page, sink, clock, max_seconds=int(core.SILENCE_SECONDS) + 120).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert sink.captions_reported == [(True, False), (False, False)]

    async def test_silence_is_not_counted_while_captions_are_off(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True)

        outcome = await bot(
            page, FakeSink(), clock, max_seconds=int(core.SILENCE_SECONDS) + 60
        ).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_a_guest_counted_alone_by_meets_people_button_leaves_after_the_grace(self):
        """Meet no longer says "You're the only one here"; its People button reads 1."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True, people=2)
        clock.at(30, lambda: setattr(page, "people", 1))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert (
            START + 30 + core.ALONE_GRACE_SECONDS
            <= clock.now
            < START + 30 + core.ALONE_GRACE_SECONDS + 5
        )

    @pytest.mark.parametrize("people", [None, True, 2])
    async def test_a_people_button_without_a_count_of_one_keeps_the_guest_in(self, people):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True, people=people)

        outcome = await bot(page, FakeSink(), clock, max_seconds=400).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_a_stop_request_read_on_a_heartbeat_leaves(self):
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True)

        outcome = await bot(page, FakeSink(stop_after=3), Clock()).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert page.ran[-1] == "leave"

    async def test_a_stop_requested_while_the_browser_opened_never_asks_to_join(self):
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)

        outcome = await bot(page, FakeSink(stop_after=1), Clock()).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert page.clicks == [] and "leave" not in page.ran

    async def test_a_stop_requested_while_it_looks_for_a_join_button_never_presses_one(self):
        """Meet draws its join buttons late; a leave asked for meanwhile is read before a press."""
        clock = Clock()
        page = FakePage(admitted=True)
        clock.at(7, reveal(page, gm._JOIN_NOW))
        sink = FakeSink(stop_after=2)

        outcome = await bot(page, sink, clock).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert page.clicks == [] and "leave" not in page.ran
        assert sink.beats == 2

    async def test_captions_read_before_the_notice_are_never_kept_on_a_recall(self):
        page = FakePage(shown={p(gm._JOIN_NOW), p(gm._MICROPHONE_ON)}, admitted=True)
        page.observing = True
        page.queue = [{"row": "r1", "speaker": "Ann", "text": "Before anyone was told"}]
        sink = FakeSink(stop_after=2)

        outcome = await bot(page, sink, Clock()).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert sink.notices == [] and sink.lines == []

    async def test_captions_read_in_the_lobby_are_dropped_and_later_ones_kept(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, toolbar=True)
        page.queue = [{"row": "r1", "speaker": "Ann", "text": "Before anyone was told"}]
        clock.at(10, lambda: setattr(page, "admitted", True))
        clock.at(
            30,
            lambda: setattr(page, "queue", [{"row": "r2", "speaker": "Ann", "text": "After"}]),
        )
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=60).run()

        assert sink.notices and [line.text for line in sink.lines] == ["After"]

    async def test_a_stop_requested_while_joining_leaves_before_telling_the_call_anything(self):
        page = FakePage(shown={p(gm._JOIN_NOW), p(gm._MICROPHONE_ON)}, admitted=True)
        sink = FakeSink(stop_after=2)

        outcome = await bot(page, sink, Clock()).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert "admitted" not in sink.events and sink.notices == []
        assert page.ran[-1] == "leave"

    async def test_a_page_that_stops_showing_the_call_is_left_as_lost(self):
        """A blank or error page in the bot's tab: no toolbar, and no ending the bot knows."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, toolbar=True)
        clock.at(15, lambda: setattr(page, "toolbar", False))
        clock.at(40, lambda: setattr(page, "toolbar", True))
        clock.at(50, lambda: setattr(page, "toolbar", False))

        outcome = await bot(page, FakeSink(), clock, max_seconds=600).run()

        assert outcome.reason is MeetingLeaveReason.PAGE_CLOSED
        assert START + 50 + core.GONE_SECONDS <= clock.now < START + 50 + core.GONE_SECONDS + 5

    async def test_a_stay_that_runs_out_in_the_lobby_is_a_lobby_timeout(self):
        clock = Clock()
        page = FakePage(shown={p(gm._ASK_TO_JOIN)})
        page.on_click[p(gm._ASK_TO_JOIN)] = lambda: (
            page.shown.discard(p(gm._ASK_TO_JOIN)),
            page.shown.add(p(gm._LOBBY)),
        )

        outcome = await bot(page, FakeSink(), clock, max_seconds=60, lobby=300).run()

        assert outcome.reason is MeetingLeaveReason.LOBBY_TIMEOUT
        assert outcome.error == "The bot's whole stay ran out before anyone let it in."

    async def test_a_lost_page_ends_without_trying_to_leave_and_still_reports(self):
        page = FakePage(gone_on={"navigate"})
        sink = FakeSink()

        outcome = await bot(page, sink, Clock()).run()

        assert outcome.reason is MeetingLeaveReason.PAGE_CLOSED
        assert "leave" not in page.ran
        assert sink.beats == 1

    async def test_a_page_lost_while_leaving_is_not_an_error(self):
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, gone_on={"leave"})

        outcome = await bot(page, FakeSink(), Clock(), max_seconds=5).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_held_captions_are_flushed_when_the_bot_leaves(self):
        page = FakePage(
            shown={p(gm._JOIN_NOW)},
            admitted=True,
            toolbar=True,
            queue=[{"row": "r1", "speaker": "Ann", "text": "Last words"}],
        )
        # Before joining, at admission, then in the call.
        sink = FakeSink(stop_after=3)

        await bot(page, sink, Clock()).run()

        assert [line.text for line in sink.lines] == ["Last words"]

    async def test_words_like_meets_own_are_not_an_ending_while_the_toolbar_is_there(self):
        """Someone saying "the call has ended" in the captions does not end the visit."""
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(gm._CALL_ENDED), p(gm._REMOVED)},
            admitted=True,
            toolbar=True,
        )

        outcome = await bot(page, FakeSink(), Clock(), max_seconds=30).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    def test_a_probe_for_meets_words_never_reads_the_captions(self):
        script = gm._CALL_ENDED.script(scroll=False)
        spec = json.loads(script[script.rindex("})(") + 3 : script.rindex(")")])

        assert spec["exclude"] == gm._SAID and spec["text"] is True

    async def test_what_was_said_after_the_last_read_is_kept_when_the_bot_leaves(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)
        clock.at(5, lambda: setattr(page, "queue", [{"row": "r", "speaker": "Ann", "text": "Bye"}]))
        sink = FakeSink()

        outcome = await bot(page, sink, clock, max_seconds=5).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert texts(sink.lines) == ["Bye"]
        assert page.ran[-2:] == ["drain", "leave"]

    async def test_captions_turned_off_in_the_call_are_turned_back_on(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True)
        page.on_click[p(gm._TURN_CAPTIONS_ON)] = lambda: (
            page.shown.discard(p(gm._TURN_CAPTIONS_ON)),
            page.shown.add(p(CAPTIONING)),
        )
        clock.at(
            12,
            lambda: (
                page.shown.discard(p(CAPTIONING)),
                page.shown.add(p(gm._TURN_CAPTIONS_ON)),
            ),
        )
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=30).run()

        assert page.clicks.count(p(gm._TURN_CAPTIONS_ON)) == 1
        assert p(CAPTIONING) in page.shown
        assert sink.captions_reported == [(True, False), (False, False), (True, False)]

    async def test_captions_are_turned_on_inside_meets_captions_panel(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(gm._CAPTIONS_PANEL)}, admitted=True)
        page.on_click[p(gm._CAPTIONS_PANEL)] = lambda: clock.at(
            clock.now - START + 0.5, reveal(page, gm._TURN_CAPTIONS_ON)
        )
        page.on_click[p(gm._TURN_CAPTIONS_ON)] = lambda: (
            page.shown.discard(p(gm._TURN_CAPTIONS_ON)),
            page.shown.add(p(CAPTIONING)),
        )
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=30).run()

        assert page.clicks[-2:] == [p(gm._CAPTIONS_PANEL), p(gm._TURN_CAPTIONS_ON)]
        assert sink.captions_reported == [(True, False)]

    async def test_a_notice_left_open_is_closed_before_the_captions_panel_is_opened(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(gm._CAPTIONS_PANEL), p(gm._CLOSE_NOTICE)}, admitted=True
        )
        closed = 0

        def close() -> None:
            # "Microphone not found" comes back once after the chat step closed it.
            nonlocal closed
            closed += 1
            if closed > 1:
                page.shown.discard(p(gm._CLOSE_NOTICE))

        page.on_click[p(gm._CLOSE_NOTICE)] = close
        with_chat(page)
        page.on_click[p(gm._CAPTIONS_PANEL)] = reveal(page, gm._TURN_CAPTIONS_ON)
        page.on_click[p(gm._TURN_CAPTIONS_ON)] = lambda: (
            page.shown.discard(p(gm._TURN_CAPTIONS_ON)),
            page.shown.add(p(CAPTIONING)),
        )

        await bot(page, FakeSink(), clock, max_seconds=30).run()

        assert page.clicks.count(p(gm._CLOSE_NOTICE)) == 2
        assert page.clicks[-3:] == [
            p(gm._CLOSE_NOTICE),
            p(gm._CAPTIONS_PANEL),
            p(gm._TURN_CAPTIONS_ON),
        ]

    async def test_a_panel_whose_toggle_comes_late_is_not_closed_again(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(gm._CAPTIONS_PANEL)}, admitted=True)
        page.on_click[p(gm._CAPTIONS_PANEL)] = lambda: clock.at(
            clock.now - START + 3, reveal(page, gm._TURN_CAPTIONS_ON)
        )
        page.on_click[p(gm._TURN_CAPTIONS_ON)] = lambda: (
            page.shown.discard(p(gm._TURN_CAPTIONS_ON)),
            page.shown.add(p(CAPTIONING)),
        )
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=30).run()

        assert page.clicks.count(p(gm._CAPTIONS_PANEL)) == 1
        assert page.clicks[-1] == p(gm._TURN_CAPTIONS_ON)
        assert sink.captions_reported == [(True, False)]

    async def test_a_queue_that_is_not_a_list_is_ignored(self):
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, queue={"speaker": "Ann"})
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=5).run()

        assert sink.lines == []


class TestCaptionLanguage:
    def _page(self) -> FakePage:
        page = FakePage(shown={p(gm._JOIN_NOW), p(gm._TURN_CAPTIONS_ON)}, admitted=True)
        page.on_click[p(gm._TURN_CAPTIONS_ON)] = lambda: (
            page.shown.discard(p(gm._TURN_CAPTIONS_ON)),
            page.shown.add(p(CAPTIONING)),
        )
        return page

    @staticmethod
    def _option(language: str) -> str:
        return p(gm._language_option(language))

    @pytest.mark.parametrize(
        ("language", "option"),
        [
            ("Polish", "Polish (Poland)"),
            ("polish", "Polish (Poland)"),
            ("Polish (Poland)", "Polish (Poland)"),
            ("Ukrainian", "Ukrainian (Ukraine) BETA"),
            ("German", "German"),
            (" Hindi ", "Hindi BETA"),
        ],
    )
    def test_a_language_finds_the_option_meet_names_with_its_region(self, language, option):
        assert re.search(gm._language_option(language).pattern, option, re.IGNORECASE)

    @pytest.mark.parametrize(
        ("language", "option"),
        [
            ("English", "Englishman"),
            ("Arabic", "Chinese, Arabic (Egypt)"),
            ("Polish (Poland)", "Polish"),
        ],
    )
    def test_a_language_does_not_find_another(self, language, option):
        assert not re.search(gm._language_option(language).pattern, option, re.IGNORECASE)

    async def test_the_language_is_chosen_through_caption_settings_before_reading(self):
        page = self._page()
        page.shown.add(p(gm._CAPTION_REGION))
        option = self._option("Polish")
        page.on_click[p(gm._CAPTION_SETTINGS)] = reveal(page, gm._LANGUAGE_BOX)
        page.shown.add(p(gm._CAPTION_SETTINGS))
        page.on_click[p(gm._LANGUAGE_BOX)] = lambda: page.shown.add(option)
        page.on_click[option] = reveal(page, gm._language_chosen("Polish"))
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, language="Polish").run()

        assert page.clicks[-3:] == [p(gm._CAPTION_SETTINGS), p(gm._LANGUAGE_BOX), option]
        assert page.hovers == 1
        assert sink.captions_reported == [(True, True)]
        assert page.ran.index("observer") > page.ran.index("admitted")

    async def test_an_option_already_open_is_chosen_directly(self):
        page = self._page()
        page.shown.add(self._option("German"))
        page.on_click[self._option("German")] = reveal(page, gm._language_chosen("German"))

        sink = FakeSink()
        await bot(page, sink, Clock(), max_seconds=30, language="German").run()

        assert page.clicks[-1] == self._option("German")
        assert sink.captions_reported == [(True, True)]

    async def test_a_language_meet_already_captions_in_is_not_chosen_again(self):
        page = self._page()
        page.shown.add(p(gm._language_chosen("Polish")))
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, language="Polish").run()

        assert self._option("Polish") not in page.clicks
        assert p(gm._LANGUAGE_BOX) not in page.clicks
        assert sink.captions_reported == [(True, True)]

    async def test_an_option_pressed_that_meet_does_not_show_as_chosen_is_not_applied(self):
        """A click that landed on the next option down picked another language."""
        page = self._page()
        page.shown.add(self._option("Polish"))
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=60, language="Polish").run()

        assert page.clicks.count(self._option("Polish")) == gm._LANGUAGE_ATTEMPTS
        assert sink.captions_reported == [(True, False)]

    async def test_a_language_meet_will_not_take_is_given_up_and_captions_read_anyway(self):
        page = self._page()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=60, language="Klingon").run()

        assert sink.captions_reported == [(True, False)]
        assert "observer" in page.ran

    @pytest.mark.parametrize("stuck", ["box_never_opens", "box_moves", "option_never_shows"])
    async def test_each_step_of_the_settings_dialog_that_fails_counts_as_an_attempt(self, stuck):
        page = self._page()
        page.shown.add(p(gm._CAPTION_SETTINGS))
        if stuck == "box_moves":
            page.shown.add(p(gm._LANGUAGE_BOX))
            page.flicker[p(gm._LANGUAGE_BOX)] = 1
        elif stuck == "option_never_shows":
            page.shown.add(p(gm._LANGUAGE_BOX))
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=60, language="Polish").run()

        assert sink.captions_reported == [(True, False)]


NOTICE = core.notice_text("Notes", "Meet")
POSTED = gm._text(f"^\\s*{re.escape(NOTICE)}\\s*$")


def chat_page(*, chat_on: bool = True, shows_posted: bool = True) -> FakePage:
    """A call whose chat panel opens on its toolbar button, and whose chat may be off."""
    page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True)
    return with_chat(page, chat_on=chat_on, shows_posted=shows_posted)


def with_chat(page: FakePage, *, chat_on: bool = True, shows_posted: bool = True) -> FakePage:
    """The page's chat drawn for the bot to post its notice through."""
    page.notice = None
    page.shown.add(p(gm._CHAT_PANEL))
    if chat_on:
        page.on_click[p(gm._CHAT_PANEL)] = reveal(page, gm._CHAT_BOX, gm._SEND, gm._CHAT_OPEN)
    else:
        page.on_click[p(gm._CHAT_PANEL)] = reveal(page, gm._CHAT_OPEN)
    if shows_posted:
        page.on_click[p(gm._SEND)] = reveal(page, POSTED)
    page.on_click[p(gm._CHAT_OPEN)] = hide(page, gm._CHAT_BOX, gm._SEND, gm._CHAT_OPEN)
    return page


class TestChatNotice:
    async def test_the_notice_is_written_in_the_chat_once_let_in_and_the_panel_closed(self):
        page = chat_page()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [True]
        assert page.typed == [NOTICE]
        assert page.clicks[1:] == [p(gm._CHAT_PANEL), p(gm._SEND), p(gm._CHAT_OPEN)]
        assert p(gm._CHAT_BOX) not in page.shown
        assert sink.captions_reported == [(True, False)]

    async def test_the_notice_says_who_is_transcribing_and_that_it_does_not_speak(self):
        assert NOTICE.startswith("Notes: this call is being transcribed")
        assert "don't record audio" in NOTICE
        assert "won't speak" in NOTICE
        assert re.fullmatch(POSTED.pattern, f"  {NOTICE} ", re.IGNORECASE)

    async def test_a_recording_bots_notice_says_it_records_for_how_long_and_why(self):
        notice = core.notice_text("Notes", "Meet", audio_days=7)

        assert notice.startswith("Notes: this call is being transcribed for the person who sent me")
        assert "an audio recording kept 7 days only to transcribe it" in notice
        assert "don't record audio" not in notice
        assert "won't speak" in notice

    @pytest.mark.parametrize("platform", ["Meet", "Teams"])
    async def test_the_longest_notice_a_member_can_set_fits_the_chat(self, platform):
        longest = core.notice_text("N" * 100, platform, audio_days=90, answers=True)

        assert len(longest) <= gm.GoogleMeetBot.chat.limit

    async def test_a_recording_bot_writes_the_recording_notice_into_the_chat(self):
        page = chat_page()
        page.shown.discard(p(POSTED))
        recording = gm._text(f"^\\s*{re.escape(core.notice_text('Notes', 'Meet', 7))}\\s*$")
        page.on_click[p(gm._SEND)] = reveal(page, recording)

        await bot(page, FakeSink(), Clock(), max_seconds=30, audio_days=7).run()

        assert page.typed == [core.notice_text("Notes", "Meet", 7)]

    async def test_a_chat_panel_already_open_is_written_in_without_pressing_its_button(self):
        page = chat_page()
        reveal(page, gm._CHAT_BOX, gm._SEND, gm._CHAT_OPEN)()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [True]
        assert p(gm._CHAT_PANEL) not in page.clicks

    async def test_a_guest_in_a_call_whose_host_turned_chat_off_leaves_unannounced_too(self):
        """A guest name the agent chose need not say a bot is listening."""
        page = chat_page(chat_on=False)
        sink = FakeSink()

        outcome = await bot(page, sink, Clock(), max_seconds=30).run()

        assert outcome.reason is MeetingLeaveReason.NO_CHAT_NOTICE
        assert sink.notices == [False] and sink.as_account == [False]
        assert page.typed == []
        assert sink.captions_reported == []

    async def test_a_notice_the_chat_never_shows_is_reported_unsent(self):
        page = chat_page(shows_posted=False)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == [NOTICE]
        assert page.clicks[-1] == p(gm._CHAT_OPEN)

    async def test_a_send_pressed_before_the_page_took_the_words_is_pressed_again(self):
        """Seen live: the notice stayed in the field after the first press of Send."""
        page = chat_page(shows_posted=False)
        presses = iter([lambda: None, reveal(page, POSTED)])
        page.on_click[p(gm._SEND)] = lambda: next(presses)()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=60).run()

        assert sink.notices == [True]
        assert page.typed == [NOTICE]
        assert page.clicks.count(p(gm._SEND)) == 2

    async def test_a_chat_slow_to_show_a_sent_notice_is_not_sent_it_again(self):
        page = chat_page(shows_posted=False)
        page.on_click[p(gm._SEND)] = hide(page, gm._SEND)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=60).run()

        assert sink.notices == [False]
        assert page.clicks.count(p(gm._SEND)) == 1

    async def test_a_send_button_that_never_turns_on_reports_the_notice_unsent(self):
        page = chat_page()
        page.on_click[p(gm._CHAT_PANEL)] = reveal(page, gm._CHAT_BOX, gm._CHAT_OPEN)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == [NOTICE]
        assert p(gm._SEND) not in page.clicks

    async def test_send_is_looked_for_only_while_it_is_enabled(self):
        assert ":not([disabled])" in gm._SEND.css
        assert ':not([aria-disabled="true"])' in gm._SEND.css

    async def test_a_notice_already_in_the_chat_does_not_count_as_this_one(self):
        """Sent into the same call again: its earlier notice is still in the chat."""
        page = chat_page(shows_posted=False)
        reveal(page, POSTED)()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == [NOTICE]

    async def test_a_second_copy_of_the_notice_counts_as_sent(self):
        page = chat_page()
        page.counts[p(POSTED)] = 1
        page.on_click[p(gm._SEND)] = lambda: page.counts.update({p(POSTED): 2})
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [True]

    async def test_a_count_the_page_does_not_answer_with_a_number_is_none(self):
        page = chat_page()
        page.counts[p(POSTED)] = True
        page.on_click[p(gm._SEND)] = lambda: None
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]

    async def test_a_call_with_no_chat_button_reports_the_notice_unsent(self):
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, notice=None)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == []

    async def test_a_bot_in_as_the_member_s_account_without_its_notice_leaves_before_any_caption(
        self,
    ):
        """The member's name tells nobody a bot is listening, so the notice is the only word of it."""
        page = chat_page(chat_on=False)
        # Meet already showed captions while the bot tried to post its notice.
        page.queue = [{"row": "r1", "speaker": "Alice", "text": "Our numbers are bad."}]
        sink = FakeSink()

        outcome = await bot(page, sink, Clock(), max_seconds=30, signed_in=True).run()

        assert outcome == core.BotOutcome(
            MeetingLeaveReason.NO_CHAT_NOTICE, core.NO_CHAT_NOTICE_ERROR
        )
        assert sink.as_account == [True] and sink.notices == [False]
        assert sink.captions_reported == [] and sink.lines == []
        assert page.ran[-1] == "leave"

    async def test_a_bot_in_as_the_member_s_account_with_its_notice_stays(self):
        page = chat_page()
        sink = FakeSink()

        outcome = await bot(page, sink, Clock(), max_seconds=30, signed_in=True).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert sink.notices == [True] and sink.captions_reported == [(True, False)]

    async def test_a_chat_field_gone_before_it_is_typed_in_reports_the_notice_unsent(self):
        page = chat_page()
        reveal(page, gm._CHAT_BOX)()
        page.flicker[p(gm._CHAT_BOX)] = 1
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == []


ASKING = core.notice_text("Notes", "Meet", answers=True)
REPLY_ID = __import__("uuid").uuid4()


def said(text: str) -> core.Target:
    return gm._text(f"^\\s*{re.escape(text)}\\s*$")


def answering_page(*, reply_shows: bool = True) -> FakePage:
    """A call whose chat stays open after the notice, and shows each message the bot sends."""
    page = chat_page()
    posted = [said(ASKING)] + ([said("The budget is 5k.")] if reply_shows else [])

    def send() -> None:
        if posted:
            reveal(page, posted.pop(0))()

    page.on_click[p(gm._SEND)] = send
    return page


class TestChatAnswers:
    async def test_a_bot_that_answers_keeps_the_chat_open_and_writes_each_reply(self):
        page = answering_page()
        page.chat = [{"sender": "Bob", "text": "@Notes before you came?"}]
        send_notice = page.on_click[p(gm._SEND)]

        def asked_at_once() -> None:
            # Asked the moment the notice shows, before the bot first reads the chat itself.
            send_notice()
            page.chat = [
                {"sender": " Ann ", "text": "@Notes what is   the budget?"},
                {"sender": "You", "text": ASKING},
            ]
            page.on_click[p(gm._SEND)] = send_notice

        page.on_click[p(gm._SEND)] = asked_at_once
        sink = FakeSink(pending=[Reply(REPLY_ID, "The budget\nis 5k.")])

        await bot(page, sink, Clock(), max_seconds=30, answers=True).run()

        assert sink.notices == [True]
        assert page.typed == [ASKING, "The budget is 5k."]
        assert p(gm._CHAT_OPEN) not in page.clicks
        assert sink.chats[0] == [ChatMessage("Ann", "@Notes what is the budget?")]
        assert sink.replied_with == [(Reply(REPLY_ID, "The budget\nis 5k."), "The budget is 5k.")]
        assert all(chats == [] for chats in sink.chats[1:])

    async def test_its_notice_says_how_to_ask_it(self):
        assert ASKING.endswith("To ask me, write @Notes here; everyone reads my answer.")

    async def test_a_reply_the_chat_never_shows_is_reported_unsent(self):
        page = answering_page(reply_shows=False)
        sink = FakeSink(pending=[Reply(REPLY_ID, "The budget is 5k.")])

        await bot(page, sink, Clock(), max_seconds=30, answers=True).run()

        assert sink.replied_with == [(Reply(REPLY_ID, "The budget is 5k."), None)]

    async def test_a_reply_opens_the_chat_again_when_somebody_closed_it(self):
        page = answering_page()
        sink = FakeSink()

        def close_and_answer() -> None:
            hide(page, gm._CHAT_BOX, gm._SEND, gm._CHAT_OPEN)()
            sink.pending = [Reply(REPLY_ID, "The budget is 5k.")]

        clock = Clock()
        clock.at(12, close_and_answer)

        await bot(page, sink, clock, max_seconds=30, answers=True).run()

        assert page.clicks.count(p(gm._CHAT_PANEL)) == 2
        assert sink.replied_with[0][1] == "The budget is 5k."

    async def test_its_avatar_shows_listening_thinking_answering_and_listening_again(self):
        page = answering_page()
        sink = FakeSink(open_questions=True)

        def answered() -> None:
            sink.open_questions = False
            sink.pending = [Reply(REPLY_ID, "The budget is 5k.")]

        clock = Clock()
        clock.at(12, answered)

        await bot(page, sink, clock, max_seconds=30, answers=True, avatar=True).run()

        assert [run for run in page.ran if run.startswith("status:")] == [
            "status:listening",
            "status:thinking",
            "status:answering",
            "status:listening",
        ]

    async def test_a_bot_without_an_avatar_tells_no_camera_anything(self):
        page = answering_page()
        sink = FakeSink(open_questions=True, pending=[Reply(REPLY_ID, "The budget is 5k.")])

        await bot(page, sink, Clock(), max_seconds=30, answers=True).run()

        assert not [run for run in page.ran if run.startswith("status:")]

    async def test_a_bot_showing_its_avatar_turns_its_camera_on_and_only_mutes(self):
        page = FakePage(
            shown={
                p(gm._JOIN_NOW),
                p(CAPTIONING),
                p(gm._CAMERA_ON),
                p(gm._CAMERA_OFF),
                p(gm._MICROPHONE_ON),
            },
            admitted=True,
        )
        page.on_click[p(gm._MICROPHONE_ON)] = hide(page, gm._MICROPHONE_ON)

        await bot(page, FakeSink(), Clock(), max_seconds=30, avatar=True).run()

        assert page.clicks[:2] == [p(gm._MICROPHONE_ON), p(gm._CAMERA_OFF)]
        assert p(gm._CAMERA_ON) not in page.clicks

    async def test_a_bot_that_does_not_answer_never_reads_the_chat(self):
        page = chat_page()
        page.chat = [{"sender": "Ann", "text": "@Notes hello?"}]
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert "chat" not in page.ran and sink.chats == []

    def test_what_a_chat_reader_returns_is_kept_only_where_it_is_a_message(self):
        raw = [
            "not a message",
            {"sender": None, "text": "  hi  "},
            {"sender": "Bo", "text": 3},
            {"sender": "Bo", "text": "   "},
            {"sender": "Bo", "text": "mine"},
            {"sender": "x" * 300, "text": "y" * 3000},
        ]

        messages = chat_messages(raw, mine={"mine"}, heard=set())

        assert messages[0] == ChatMessage(None, "hi")
        assert (len(messages[1].sender or ""), len(messages[1].text)) == (200, core.CHAT_TEXT_CHARS)
        assert len(messages) == 2
        assert chat_messages(None, mine=set(), heard=set()) == []

    def test_a_message_the_platform_names_is_handed_on_once(self):
        heard: set[str] = set()
        asked = {"id": "m1", "sender": "Ann", "text": "@Notes budget?"}

        assert chat_messages([asked], mine=set(), heard=heard) == [
            ChatMessage("Ann", "@Notes budget?")
        ]
        # The same question asked again is a new message with an id of its own.
        again = {**asked, "id": "m2"}
        assert chat_messages([asked, again], mine=set(), heard=heard) == [
            ChatMessage("Ann", "@Notes budget?")
        ]
        assert heard == {"m1", "m2"}
        # Without an id nothing tells it apart from a question asked again.
        unnamed = {"id": None, "sender": "Ann", "text": "@Notes budget?"}
        assert len(chat_messages([unnamed], mine=set(), heard=heard)) == 1

    async def test_history_drawn_late_after_a_reload_is_not_asked_again(self):
        page = answering_page()
        sink = FakeSink()
        asked = {"id": "m1", "sender": "Ann", "text": "@Notes budget?"}
        clock = Clock()

        def ask() -> None:
            page.chat = [asked]

        def reload() -> None:
            # A new document: the first read marks an empty panel.
            page.chat_reads, page.chat = 0, []

        def history() -> None:
            page.chat = [asked, {**asked, "id": "m2"}]

        clock.at(6, ask)
        clock.at(12, reload)
        clock.at(18, history)

        await bot(page, sink, clock, max_seconds=30, answers=True).run()

        heard = [message for chats in sink.chats for message in chats]
        assert heard == [ChatMessage("Ann", "@Notes budget?")] * 2

    def test_a_reply_is_one_line_cut_to_what_the_chat_takes(self):
        assert chat_text("a\n b", 10) == "a b"
        assert chat_text("word " * 10, 12) == "word word w…"

    def test_the_reader_carries_the_platforms_selectors(self):
        script = GoogleMeetBot.chat.reader()

        assert '"key": "data-message-id"' in script and '"box": "textarea"' in script


def clip(started: int = 1_765_000_000_000) -> dict[str, object]:
    return {
        "data": "AAEC",
        "mime": "audio/webm;codecs=opus",
        "started": started,
        "duration": 60_000,
    }


def recording_page(**changes: object) -> FakePage:
    page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True)
    for name, value in changes.items():
        setattr(page, name, value)
    return page


class TestRecording:
    async def test_a_bot_that_records_starts_only_once_its_notice_is_in_the_chat(self):
        page = recording_page()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, audio_days=7).run()

        assert page.ran.index("audio_start") > 0
        assert sink.notices == [True]
        assert "audio_drain" in page.ran
        assert page.ran[-2:] == ["audio_stop", "leave"]

    async def test_drained_minutes_go_to_the_sink_marked_captioned_while_captions_show(self):
        page = recording_page(audio=[clip()], audio_left=[clip(1_765_000_060_000)])
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, audio_days=7).run()

        [(first, captioned), (last, captioned_last)] = sink.recordings
        assert captioned and captioned_last
        assert first[0].content == b"\x00\x01\x02"
        assert first[0].mime_type == "audio/webm;codecs=opus"
        assert first[0].duration_ms == 60_000
        assert first[0].started_at == datetime(2025, 12, 6, 5, 46, 40, tzinfo=UTC)
        assert last[0].started_at == datetime(2025, 12, 6, 5, 47, 40, tzinfo=UTC)

    async def test_minutes_recorded_while_the_call_shows_no_captions_are_marked_for_transcription(
        self,
    ):
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, audio=[clip()])
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, audio_days=7).run()

        assert sink.recordings and not sink.recordings[0][1]

    async def test_audio_drained_after_captions_dropped_and_returned_is_heard(self):
        meeting_bot = bot(recording_page(), FakeSink(), Clock(), max_seconds=30, audio_days=7)
        # Captions went at one check and were back by the next, before the drain.
        meeting_bot._captioned = True
        meeting_bot._caption_gap = True

        assert meeting_bot._drained_captioned() is False
        # The next stretch starts captioned, and stays so while no check finds them gone.
        assert meeting_bot._drained_captioned() is True

    async def test_a_page_reloaded_under_a_recording_bot_starts_recording_again(self):
        clock = Clock()
        page = recording_page()
        clock.at(20, lambda: setattr(page, "observing", False))

        await bot(page, FakeSink(), clock, max_seconds=60, audio_days=7).run()

        restarted = [i for i, step in enumerate(page.ran) if step == "audio_start"]
        assert len(restarted) == 2
        # Drained again from the new document's recorder.
        assert "audio_drain" in page.ran[restarted[1] :]

    async def test_a_bot_that_does_not_record_never_starts_the_recorder(self):
        page = recording_page(audio=[clip()])
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert not {"audio_start", "audio_drain", "audio_stop"} & set(page.ran)
        assert sink.recordings == []

    async def test_a_browser_without_a_recorder_is_never_drained(self):
        page = recording_page(recorder=False, audio=[clip()])
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, audio_days=7).run()

        assert "audio_start" in page.ran
        assert not {"audio_drain", "audio_stop"} & set(page.ran)
        assert sink.recordings == []

    async def test_a_bot_that_left_unannounced_never_recorded(self):
        page = recording_page(notice=False, audio=[clip()])
        sink = FakeSink()

        outcome = await bot(page, sink, Clock(), max_seconds=30, audio_days=7).run()

        assert outcome.reason is MeetingLeaveReason.NO_CHAT_NOTICE
        assert "audio_start" not in page.ran
        assert sink.recordings == []

    async def test_a_page_that_closes_as_the_recorder_stops_keeps_what_was_drained(self):
        page = recording_page(audio=[clip()], gone_on={"audio_stop"})
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, audio_days=7).run()

        assert len(sink.recordings) == 1
        assert "leave" not in page.ran
