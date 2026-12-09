"""The Google Meet guest against a scripted page: how it joins, attends and leaves (#2093).

The page is a fake that answers the bot's own probes by the selector and pattern
each one looks for, and the clock only moves when the bot sleeps, so a two-minute wait in the
call runs in milliseconds and every exit is reached on purpose.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from app.db.models.meeting import MeetingLeaveReason
from app.services.meetings import google_meet as gm
from app.services.meetings.google_meet import (
    BotSettings,
    CaptionBuffer,
    CaptionLine,
    GoogleMeetBot,
    PageGone,
    force_english_ui,
    meet_url,
)

pytestmark = pytest.mark.anyio

START = 1_000.0
CAPTIONING = gm._CAPTIONS_SHOWING[0]
"""Meet's captions button reading pressed: captions are on."""
JOINS = {f"{t.css} :: {t.pattern}" for t in (gm._JOIN_NOW, gm._ASK_TO_JOIN, *gm._JOIN_HERE_TOO)}
"""Join buttons, which leave the page once a press reaches them."""

_SCRIPTS = {
    gm._OBSERVER_JS: "observer",
    gm._DRAIN_JS: "drain",
    gm._ADMITTED_JS: "admitted",
    gm._DENIED_JS: "denied",
    gm._IN_CALL_JS: "in_call",
    gm._PEOPLE_JS: "people",
    gm._LEAVE_JS: "leave",
}


@dataclass
class Clock:
    now: float = START
    events: list[tuple[float, Callable[[], None]]] = field(default_factory=list)

    def __call__(self) -> float:
        return self.now

    def at(self, offset: float, action: Callable[[], None]) -> None:
        self.events.append((START + offset, action))
        self.events.sort(key=lambda event: event[0])

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        while self.events and self.events[0][0] <= self.now:
            self.events.pop(0)[1]()


@dataclass
class FakePage:
    """Shows the targets in `shown`, keyed by the selector and regex each of the bot's probes carries."""

    shown: set[str] = field(default_factory=set)
    flicker: dict[str, int] = field(default_factory=dict)
    """A target found this many more times, then gone: the button that moved under the click."""
    on_click: dict[str, Callable[[], None]] = field(default_factory=dict)
    missed: dict[str, int] = field(default_factory=dict)
    """A join button whose next this-many presses miss it, so it stays on the page."""
    admitted: bool = False
    toolbar: bool = False
    denied: bool = False
    people: object = None
    """What Meet's People button counts; `None` while it shows no count."""
    counts: dict[str, object] = field(default_factory=dict)
    """How many of a target a count finds; one when it is shown and not listed here."""
    queue: object = field(default_factory=list)
    gone_on: set[str] = field(default_factory=set)
    bad_point: set[str] = field(default_factory=set)
    navigated: list[str] = field(default_factory=list)
    clicks: list[str] = field(default_factory=list)
    typed: list[str] = field(default_factory=list)
    hovers: int = 0
    ran: list[str] = field(default_factory=list)
    _aimed: str = ""

    async def navigate(self, url: str) -> None:
        if "navigate" in self.gone_on:
            raise PageGone("gone")
        self.navigated.append(url)

    async def evaluate(self, expression: str) -> object:
        script = _SCRIPTS.get(expression)
        if script is not None:
            self.ran.append(script)
            if script in self.gone_on:
                raise PageGone("gone")
            if script == "admitted":
                return self.admitted
            if script == "denied":
                return self.denied
            if script == "in_call":
                return self.toolbar
            if script == "people":
                return self.people
            if script == "drain":
                queued, self.queue = self.queue, []
                return queued
            return None
        spec = json.loads(expression[expression.rindex("})(") + 3 : expression.rindex(")")])
        pattern = key(spec["css"], spec["pattern"])
        if spec["count"]:
            return self.counts.get(pattern, int(pattern in self.shown))
        if pattern in self.bad_point:
            return {"x": "left", "y": 1}
        if pattern not in self.shown:
            return None
        if pattern in self.flicker:
            self.flicker[pattern] -= 1
            if self.flicker[pattern] <= 0:
                self.shown.discard(pattern)
        if spec["scroll"]:
            self._aimed = pattern
        return {"x": 10, "y": 20}

    async def click(self, x: float, y: float) -> None:
        assert (x, y) == (10.0, 20.0)
        self.clicks.append(self._aimed)
        if self.missed.get(self._aimed, 0) > 0:
            self.missed[self._aimed] -= 1
        elif self._aimed in JOINS:
            self.shown.discard(self._aimed)
        action = self.on_click.get(self._aimed)
        if action is not None:
            action()

    async def hover(self, x: float, y: float) -> None:
        self.hovers += 1

    async def replace_text(self, x: float, y: float, text: str) -> None:
        self.typed.append(text)


@dataclass
class FakeSink:
    stop_after: int | None = None
    events: list[str] = field(default_factory=list)
    lines: list[CaptionLine] = field(default_factory=list)
    captions_reported: list[tuple[bool, bool]] = field(default_factory=list)
    notices: list[bool] = field(default_factory=list)
    as_account: list[bool] = field(default_factory=list)
    beats: int = 0

    async def waiting(self) -> None:
        self.events.append("waiting")

    async def admitted(self, *, as_account: bool) -> None:
        self.events.append("admitted")
        self.as_account.append(as_account)

    async def captions(self, *, on: bool, language_applied: bool) -> None:
        self.captions_reported.append((on, language_applied))

    async def noticed(self, *, sent: bool) -> None:
        self.notices.append(sent)

    async def beat(self, lines: list[CaptionLine]) -> bool:
        self.beats += 1
        self.lines.extend(lines)
        return self.stop_after is not None and self.beats >= self.stop_after


def key(css: str, pattern: str) -> str:
    return f"{css} :: {pattern}"


def p(target: gm._Target) -> str:
    return key(target.css, target.pattern)


def bot(
    page: FakePage,
    sink: FakeSink,
    clock: Clock,
    *,
    max_seconds: int = 60,
    lobby: int = 300,
    language: str | None = None,
    signed_in: bool = False,
) -> GoogleMeetBot:
    settings = BotSettings(
        url="https://meet.google.com/abc-defg-hij?authuser=1&hl=pl",
        guest_name="Notes",
        max_seconds=max_seconds,
        lobby_timeout_seconds=lobby,
        caption_language=language,
        signed_in=signed_in,
    )
    return GoogleMeetBot(page, settings, sink, clock=clock, sleep=clock.sleep)


def reveal(page: FakePage, *targets: gm._Target) -> Callable[[], None]:
    return lambda: page.shown.update(p(target) for target in targets)


def hide(page: FakePage, *targets: gm._Target) -> Callable[[], None]:
    return lambda: page.shown.difference_update(p(target) for target in targets)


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
    assert gm._cut(before.split(), after.split()) == 0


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

        assert outcome == gm.BotOutcome(MeetingLeaveReason.DURATION)
        assert page.navigated == ["https://meet.google.com/abc-defg-hij?authuser=1&hl=en"]
        assert page.clicks == [p(gm._MICROPHONE_ON), p(gm._JOIN_NOW)]
        assert sink.events == ["admitted"]
        assert sink.captions_reported == [(True, False)]
        assert sink.lines == [
            CaptionLine(
                "Ann", "Hello there", datetime.fromtimestamp(START + gm._PRESSED_SECONDS, UTC)
            )
        ]
        assert page.ran.count("observer") == 1
        assert page.ran[-1] == "leave"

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

    async def test_a_signed_in_bot_meet_asks_for_a_guest_name_reports_joining_as_a_guest(self):
        """A kept sign-in Google no longer honours: Meet treats the browser as a guest."""
        clock = Clock()
        page = FakePage(shown={p(gm._NAME_FIELD), p(gm._JOIN_NOW)}, admitted=True)
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=10, signed_in=True).run()

        assert page.typed == ["Notes"]
        assert sink.as_account == [False]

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
        assert clock.now >= START + gm._JOIN_SECONDS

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
        assert outcome.error == "Nobody let the bot in within 40 seconds."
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

    async def test_the_no_devices_dialog_is_declined(self):
        clock = Clock()
        page = FakePage(shown={p(gm._NO_DEVICES), p(gm._JOIN_NOW)}, admitted=True)
        page.on_click[p(gm._NO_DEVICES)] = hide(page, gm._NO_DEVICES)

        await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert page.clicks[:2] == [p(gm._NO_DEVICES), p(gm._JOIN_NOW)]


class TestLeaving:
    async def test_a_guest_left_alone_after_others_were_there_leaves_after_the_grace(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)
        for at, people in ((10, 2), (20, 1), (60, 3), (70, 1)):
            clock.at(at, lambda people=people: setattr(page, "people", people))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert (
            START + 70 + gm.ALONE_GRACE_SECONDS
            <= clock.now
            < START + 70 + gm.ALONE_GRACE_SECONDS + 5
        )

    async def test_meet_saying_the_guest_is_the_only_one_here_counts_as_alone(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, people=2)
        clock.at(30, reveal(page, gm._ALONE))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert clock.now < START + 30 + gm.ALONE_GRACE_SECONDS + 5

    async def test_a_count_meet_draws_late_is_not_taken_for_others_having_been_there(self):
        """The People button shows no count at first, then one: nobody else ever came."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)
        clock.at(30, lambda: setattr(page, "people", 1))

        outcome = await bot(page, FakeSink(), clock, max_seconds=600).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_a_call_nobody_speaks_in_once_captions_are_on_is_left_as_silent(self):
        """Other notetakers keep Meet's count above one, and never speak."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, people=3)

        outcome = await bot(page, FakeSink(), clock, max_seconds=3600).run()

        assert outcome.reason is MeetingLeaveReason.SILENT
        assert START + gm.SILENCE_SECONDS <= clock.now < START + gm.SILENCE_SECONDS + 10

    async def test_a_caption_starts_the_silence_over(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True)
        clock.at(
            600,
            lambda: setattr(page, "queue", [{"row": "r1", "speaker": "Ann", "text": "Still here"}]),
        )

        outcome = await bot(page, FakeSink(), clock, max_seconds=3600).run()

        assert outcome.reason is MeetingLeaveReason.SILENT
        assert START + 600 + gm.SILENCE_SECONDS <= clock.now < START + 600 + gm.SILENCE_SECONDS + 5

    async def test_captions_gone_from_the_page_are_not_counted_as_silence(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True, people=2)
        clock.at(15, hide(page, CAPTIONING))
        sink = FakeSink()

        outcome = await bot(page, sink, clock, max_seconds=int(gm.SILENCE_SECONDS) + 120).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert sink.captions_reported == [(True, False), (False, False)]

    async def test_silence_is_not_counted_while_captions_are_off(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)

        outcome = await bot(page, FakeSink(), clock, max_seconds=int(gm.SILENCE_SECONDS) + 60).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_a_guest_counted_alone_by_meets_people_button_leaves_after_the_grace(self):
        """Meet no longer says "You're the only one here"; its People button reads 1."""
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, people=2)
        clock.at(30, lambda: setattr(page, "people", 1))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert (
            START + 30 + gm.ALONE_GRACE_SECONDS
            <= clock.now
            < START + 30 + gm.ALONE_GRACE_SECONDS + 5
        )

    @pytest.mark.parametrize("people", [None, True, 2])
    async def test_a_people_button_without_a_count_of_one_keeps_the_guest_in(self, people):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True, people=people)

        outcome = await bot(page, FakeSink(), clock, max_seconds=400).run()

        assert outcome.reason is MeetingLeaveReason.DURATION

    async def test_a_stop_request_read_on_a_heartbeat_leaves(self):
        page = FakePage(shown={p(gm._JOIN_NOW)}, admitted=True)

        outcome = await bot(page, FakeSink(stop_after=2), Clock()).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert page.ran[-1] == "leave"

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
            queue=[{"row": "r1", "speaker": "Ann", "text": "Last words"}],
        )
        sink = FakeSink(stop_after=1)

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


NOTICE = gm.notice_text("Notes")
POSTED = gm._text(f"^\\s*{re.escape(NOTICE)}\\s*$")


def chat_page(*, chat_on: bool = True, shows_posted: bool = True) -> FakePage:
    """A call whose chat panel opens on its toolbar button, and whose chat may be off."""
    page = FakePage(shown={p(gm._JOIN_NOW), p(gm._CHAT_PANEL), p(CAPTIONING)}, admitted=True)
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

    async def test_a_chat_panel_already_open_is_written_in_without_pressing_its_button(self):
        page = chat_page()
        reveal(page, gm._CHAT_BOX, gm._SEND, gm._CHAT_OPEN)()
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [True]
        assert p(gm._CHAT_PANEL) not in page.clicks

    async def test_a_chat_the_host_turned_off_reports_the_notice_unsent(self):
        page = chat_page(chat_on=False)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == []
        assert sink.captions_reported == [(True, False)]

    async def test_a_notice_the_chat_never_shows_is_reported_unsent(self):
        page = chat_page(shows_posted=False)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == [NOTICE]
        assert page.clicks[-1] == p(gm._CHAT_OPEN)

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
        page = FakePage(shown={p(gm._JOIN_NOW), p(CAPTIONING)}, admitted=True)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == []

    async def test_a_chat_field_gone_before_it_is_typed_in_reports_the_notice_unsent(self):
        page = chat_page()
        reveal(page, gm._CHAT_BOX)()
        page.flicker[p(gm._CHAT_BOX)] = 1
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30).run()

        assert sink.notices == [False]
        assert page.typed == []
