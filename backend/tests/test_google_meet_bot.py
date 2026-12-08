"""The Google Meet guest against a scripted page: how it joins, attends and leaves (#2093).

The page is a fake that answers the bot's own probes by the pattern each one looks
for, and the clock only moves when the bot sleeps, so a two-minute wait in the
call runs in milliseconds and every exit is reached on purpose.
"""

import json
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
    is_meet_url,
)

pytestmark = pytest.mark.anyio

START = 1_000.0

_SCRIPTS = {
    gm._OBSERVER_JS: "observer",
    gm._DRAIN_JS: "drain",
    gm._ADMITTED_JS: "admitted",
    gm._DENIED_JS: "denied",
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
    """Shows the targets in `shown`, keyed by the regex each of the bot's probes carries."""

    shown: set[str] = field(default_factory=set)
    flicker: dict[str, int] = field(default_factory=dict)
    """A target found this many more times, then gone: the button that moved under the click."""
    on_click: dict[str, Callable[[], None]] = field(default_factory=dict)
    admitted: bool = False
    denied: bool = False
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
            if script == "drain":
                queued, self.queue = self.queue, []
                return queued
            return None
        spec = json.loads(expression[expression.rindex("})(") + 3 : expression.rindex(")")])
        pattern = spec["pattern"]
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
    beats: int = 0

    async def waiting(self) -> None:
        self.events.append("waiting")

    async def admitted(self) -> None:
        self.events.append("admitted")

    async def captions(self, *, on: bool, language_applied: bool) -> None:
        self.captions_reported.append((on, language_applied))

    async def beat(self, lines: list[CaptionLine]) -> bool:
        self.beats += 1
        self.lines.extend(lines)
        return self.stop_after is not None and self.beats >= self.stop_after


def p(target: gm._Target) -> str:
    return target.pattern


def bot(
    page: FakePage,
    sink: FakeSink,
    clock: Clock,
    *,
    max_seconds: int = 60,
    lobby: int = 300,
    language: str | None = None,
) -> GoogleMeetBot:
    settings = BotSettings(
        url="https://meet.google.com/abc-defg-hij?authuser=1&hl=pl",
        guest_name="Notes",
        max_seconds=max_seconds,
        lobby_timeout_seconds=lobby,
        caption_language=language,
    )
    return GoogleMeetBot(page, settings, sink, clock=clock, sleep=clock.sleep)


def reveal(page: FakePage, *targets: gm._Target) -> Callable[[], None]:
    return lambda: page.shown.update(p(target) for target in targets)


def hide(page: FakePage, *targets: gm._Target) -> Callable[[], None]:
    return lambda: page.shown.difference_update(p(target) for target in targets)


class TestLinks:
    @pytest.mark.parametrize(
        "url",
        [
            "https://meet.google.com/abc-defg-hij",
            " https://meet.google.com/abc-defg-hij?authuser=0 ",
            "https://meet.google.com/lookup/team-sync",
        ],
    )
    def test_a_meeting_link_is_accepted(self, url):
        assert is_meet_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://meet.google.com/new",
            "http://meet.google.com/abc-defg-hij",
            "https://meet.google.com.evil.test/abc-defg-hij",
            "https://zoom.us/j/123",
        ],
    )
    def test_anything_but_an_existing_meeting_is_refused(self, url):
        assert not is_meet_url(url)

    def test_the_interface_language_is_forced_to_english_and_the_rest_kept(self):
        assert (
            force_english_ui("https://meet.google.com/abc-defg-hij?authuser=1&hl=pl")
            == "https://meet.google.com/abc-defg-hij?authuser=1&hl=en"
        )


class TestCaptionBuffer:
    def test_a_growing_caption_settles_once_into_its_final_wording(self):
        buffer = CaptionBuffer()

        assert buffer.add("Ann", "hello", 1.0) == []
        assert buffer.add("Ann", "hello how are", 2.0) == []
        assert buffer.add("Ann", "Hello, how are you?", 3.0) == []
        assert buffer.add("Ann", "hello how", 3.5) == []
        assert buffer.due(6.9) == []

        assert buffer.due(7.0) == [
            CaptionLine("Ann", "Hello, how are you?", datetime.fromtimestamp(1.0, UTC))
        ]
        assert buffer.add("Ann", "Hello, how are you?", 8.0) == []
        assert buffer.due(20.0) == []

    def test_a_new_sentence_releases_the_last_one(self):
        buffer = CaptionBuffer()
        buffer.add("Ann", "We ship on Friday", 1.0)

        released = buffer.add("Ann", "Any questions", 2.0)

        assert [line.text for line in released] == ["We ship on Friday"]
        assert [line.text for line in buffer.flush()] == ["Any questions"]

    def test_a_correction_near_the_end_replaces_the_held_wording(self):
        buffer = CaptionBuffer()
        buffer.add("Ann", "the budget is twelve", 1.0)

        buffer.add("Ann", "the budget is 12 thousand", 2.0)

        assert [line.text for line in buffer.flush()] == ["the budget is 12 thousand"]

    def test_a_row_that_grows_past_a_settled_line_releases_only_what_was_added(self):
        buffer = CaptionBuffer()
        buffer.add("Ann", "First point.", 1.0)
        buffer.due(10.0)

        buffer.add("Ann", "First point. Second point.", 11.0)

        assert [line.text for line in buffer.flush()] == ["Second point."]

    def test_a_stale_prefix_of_a_settled_line_is_dropped(self):
        buffer = CaptionBuffer()
        buffer.add("Ann", "Thanks everyone", 1.0)
        buffer.add("Bob", "Bye", 1.0)
        buffer.due(10.0)

        assert buffer.add("Ann", "Thanks", 11.0) == []
        assert buffer.flush() == []

    def test_speakers_are_held_apart_and_flushed_in_the_order_they_spoke(self):
        buffer = CaptionBuffer()
        buffer.add("  ", "Hi", 2.0)
        buffer.add("Bob", "Morning", 1.0)
        buffer.add("Bob", "   ", 3.0)

        assert [(line.speaker, line.text) for line in buffer.flush()] == [
            ("Bob", "Morning"),
            ("Unknown", "Hi"),
        ]

    def test_only_the_last_settled_lines_are_remembered(self):
        buffer = CaptionBuffer(remembered=1)
        buffer.add("Ann", "One sentence here", 1.0)
        buffer.due(10.0)
        buffer.add("Ann", "Another one there", 11.0)
        buffer.due(20.0)

        buffer.add("Ann", "One sentence here", 21.0)

        assert [line.text for line in buffer.flush()] == ["One sentence here"]

    def test_a_held_caption_takes_meets_later_punctuation(self):
        buffer = CaptionBuffer()
        buffer.add("Ann", "hello there", 1.0)
        buffer.add("Ann", "hello there", 1.5)
        buffer.add("Ann", "Hello there!", 2.0)

        assert [line.text for line in buffer.flush()] == ["Hello there!"]

    def test_a_row_that_only_repeats_its_settled_text_with_punctuation_says_nothing(self):
        buffer = CaptionBuffer()
        buffer.add("Ann", "Done", 1.0)
        buffer.due(10.0)

        buffer.add("Ann", "Done", 11.0)
        buffer.add("Ann", "Done!", 11.5)

        assert buffer.flush() == []


class TestJoining:
    async def test_join_now_mutes_the_microphone_and_reads_captions_until_the_stay_ends(self):
        clock = Clock()
        page = FakePage(
            shown={p(gm._JOIN_NOW), p(gm._MICROPHONE_ON), p(gm._TURN_CAPTIONS_OFF)},
            admitted=True,
            queue=[
                {"speaker": "Ann", "text": "Hello there"},
                {"speaker": "Bob", "text": 3},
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
        assert sink.lines == [CaptionLine("Ann", "Hello there", datetime.fromtimestamp(START, UTC))]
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
            page.shown.add(p(gm._TURN_CAPTIONS_OFF)),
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
        assert sink.captions_reported == [(True, False)]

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

    async def test_the_no_devices_dialog_is_declined(self):
        clock = Clock()
        page = FakePage(shown={p(gm._NO_DEVICES), p(gm._JOIN_NOW)}, admitted=True)
        page.on_click[p(gm._NO_DEVICES)] = hide(page, gm._NO_DEVICES)

        await bot(page, FakeSink(), clock, max_seconds=5).run()

        assert page.clicks[:2] == [p(gm._NO_DEVICES), p(gm._JOIN_NOW)]


class TestLeaving:
    async def test_a_guest_left_alone_after_others_were_there_leaves_after_the_grace(self):
        clock = Clock()
        page = FakePage(shown={p(gm._JOIN_NOW), p(gm._ALONE)}, admitted=True)
        clock.at(10, hide(page, gm._ALONE))
        clock.at(20, reveal(page, gm._ALONE))
        clock.at(60, hide(page, gm._ALONE))
        clock.at(70, reveal(page, gm._ALONE))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE
        assert (
            START + 70 + gm.ALONE_GRACE_SECONDS
            <= clock.now
            < START + 70 + gm.ALONE_GRACE_SECONDS + 5
        )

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
            queue=[{"speaker": "Ann", "text": "Last words"}],
        )
        sink = FakeSink(stop_after=1)

        await bot(page, sink, Clock()).run()

        assert [line.text for line in sink.lines] == ["Last words"]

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
            page.shown.add(p(gm._TURN_CAPTIONS_OFF)),
        )
        return page

    @staticmethod
    def _option(language: str) -> str:
        return f"^\\s*{language}\\s*$"

    async def test_the_language_is_chosen_through_caption_settings_before_reading(self):
        page = self._page()
        page.shown.add(p(gm._CAPTION_REGION))
        option = self._option("Polish")
        page.on_click[p(gm._CAPTION_SETTINGS)] = reveal(page, gm._LANGUAGE_BOX)
        page.shown.add(p(gm._CAPTION_SETTINGS))
        page.on_click[p(gm._LANGUAGE_BOX)] = lambda: page.shown.add(option)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=30, language="Polish").run()

        assert page.clicks[-3:] == [p(gm._CAPTION_SETTINGS), p(gm._LANGUAGE_BOX), option]
        assert page.hovers == 1
        assert sink.captions_reported == [(True, True)]
        assert page.ran.index("observer") > page.ran.index("admitted")

    async def test_an_option_already_open_is_chosen_directly(self):
        page = self._page()
        page.shown.add(self._option("German"))

        sink = FakeSink()
        await bot(page, sink, Clock(), max_seconds=30, language="German").run()

        assert page.clicks[-1] == self._option("German")
        assert sink.captions_reported == [(True, True)]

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
