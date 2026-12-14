"""The Microsoft Teams guest against a scripted page: how it joins, attends and leaves (#2093).

What it shares with the Meet bot - the stay, the caption buffer, the notice - is
covered in `test_google_meet_bot.py`; this is what Teams does its own way.
"""

import json
import re
from dataclasses import dataclass, field

import pytest

from app.db.models.meeting import MeetingLeaveReason
from app.services.meetings import _bot as core
from app.services.meetings import service, teams
from app.services.meetings._bot import BotSettings
from app.services.meetings._camera import BotStatus, status_js
from app.services.meetings.service import meeting_link
from app.services.meetings.teams import TEAMS_REFUSED, TeamsBot, teams_url
from tests import meeting_fakes
from tests.meeting_fakes import Clock, FakeSink, hide, p, reveal

pytestmark = pytest.mark.anyio

THREAD = "19%3ameeting_NjE5YmQ5ZjgtNDM2Mi00ZDlhLWE4YjEtYzQ3MWRjNWQxOTk0%40thread.v2"
LINK = f"https://teams.microsoft.com/l/meetup-join/{THREAD}/0?context=%7b%22Tid%22%3a%22t%22%7d"

_SCRIPTS = {
    teams._OBSERVER_JS: "observer",
    core.DRAIN_JS: "drain",
    teams._ADMITTED_JS: "admitted",
    teams._DENIED_JS: "denied",
    teams._IN_CALL_JS: "in_call",
    teams._PEOPLE_JS: "people",
    teams._LEAVE_JS: "leave",
    **{status_js(status): f"status:{status}" for status in BotStatus},
}
CAPTIONING = teams._CAPTIONS_SHOWING[0]
"""The Captions toggle reading on."""


@dataclass
class FakePage(meeting_fakes.FakePage):
    """Teams' page: its scripts, and Join now, which leaves the page once pressed."""

    scripts: dict[str, str] = field(default_factory=lambda: dict(_SCRIPTS))
    joins: set[str] = field(default_factory=lambda: {p(teams._JOIN)})
    notice: bool | None = True
    """Whether the call's chat shows the notice, or `None` to post it through the chat panel this page draws."""


@dataclass
class RecordingPage(FakePage):
    """Keeps every probe for words on the page the bot made."""

    probes: list[dict[str, object]] = field(default_factory=list)

    async def evaluate(self, expression: str) -> object:
        if expression.startswith(core._FIND_JS[:40]):
            spec = json.loads(expression[expression.rindex("})(") + 3 : expression.rindex(")")])
            if spec["text"]:
                self.probes.append(spec)
        return await super().evaluate(expression)


def bot(
    page: FakePage,
    sink: FakeSink,
    clock: Clock,
    *,
    max_seconds: int = 60,
    lobby: int = 300,
    avatar: bool = False,
) -> TeamsBot:
    settings = BotSettings(
        url=LINK,
        guest_name="Notes",
        max_seconds=max_seconds,
        lobby_timeout_seconds=lobby,
        caption_language="Polish",
        avatar=avatar,
    )
    made = TeamsBot(page, settings, sink, clock=clock, sleep=clock.sleep)
    if page.notice is not None:
        posted = page.notice

        async def post_notice() -> bool:
            return posted

        made._post_notice = post_notice
    return made


def joined(**overrides: object) -> FakePage:
    """The pre-join screen with its name field and Join now, then the call."""
    page = FakePage(shown={p(teams._NAME_FIELD), p(teams._JOIN), p(CAPTIONING)}, admitted=True)
    for name, value in overrides.items():
        setattr(page, name, value)
    return page


class TestLinks:
    @pytest.mark.parametrize(
        ("url", "canonical"),
        [
            (LINK, LINK),
            (
                " https://TEAMS.microsoft.com/l/meetup-join/19%3Ameeting_abcDEF123%40thread.v2/7#x ",
                "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abcDEF123%40thread.v2/7",
            ),
            (
                "https://teams.microsoft.com/l/meetup-join/19:meeting_abcDEF123-_+=@thread.v2/0/",
                "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abcDEF123-_+=%40thread.v2/0",
            ),
            (
                "https://teams.live.com/meet/9876543210?p=passcode",
                "https://teams.live.com/meet/9876543210?p=passcode",
            ),
            (
                "https://teams.microsoft.com/meet/123456789/",
                "https://teams.microsoft.com/meet/123456789",
            ),
        ],
    )
    def test_a_meeting_link_is_accepted_in_one_canonical_form(self, url, canonical):
        assert teams_url(url) == canonical

    @pytest.mark.parametrize(
        "url",
        [
            "http://teams.microsoft.com/meet/123456789",
            "https://teams.microsoft.com.evil.test/meet/123456789",
            "https://user@teams.microsoft.com/meet/123456789",
            "https://teams.microsoft.com/meet/abc",
            "https://teams.microsoft.com/meet/123456789/../../v2",
            f"https://teams.microsoft.com/l/meetup-join/{THREAD}/0/extra",
            f"https://teams.microsoft.com/l/meetup-join/{THREAD}/../0",
            "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%2fdefghi%40thread.v2/0",
            "https://teams.microsoft.com/meet/123456789\\..\\v2",
            "https://teams.microsoft.com/v2/",
            "https://meet.google.com/abc-defg-hij",
            # Not even a URL: the host's bracket is never closed.
            "https://[teams.microsoft.com/meet/123456789",
        ],
    )
    def test_anything_but_a_meeting_is_refused(self, url):
        assert teams_url(url) is None
        assert "google" in url or meeting_link(url) is None

    def test_a_link_whose_canonical_form_is_longer_than_a_meeting_keeps_is_refused(
        self, monkeypatch
    ):
        url = "https://teams.microsoft.com/meet/123456789"
        assert meeting_link(url) == ("teams", url)

        monkeypatch.setattr(service, "LINK_MAX", len(url) - 1)

        assert meeting_link(url) is None


class TestJoin:
    async def test_the_guest_is_named_and_joins_on_the_web_without_devices(self):
        page = joined()
        page.shown |= {p(teams._IN_BROWSER), p(teams._NO_DEVICES)}
        page.on_click[p(teams._IN_BROWSER)] = hide(page, teams._IN_BROWSER)
        page.on_click[p(teams._NO_DEVICES)] = hide(page, teams._NO_DEVICES)
        sink = FakeSink()

        outcome = await bot(page, sink, Clock(), max_seconds=10).run()

        assert outcome.reason is MeetingLeaveReason.DURATION
        assert page.navigated == [LINK]
        assert page.typed[0] == "Notes"
        assert page.clicks[:3] == [p(teams._IN_BROWSER), p(teams._NO_DEVICES), p(teams._JOIN)]
        assert sink.events == ["admitted"]
        assert sink.as_account == [False]

    async def test_join_now_waits_for_the_guest_name_field_teams_renders_late(self):
        clock = Clock()
        page = FakePage(shown={p(teams._JOIN), p(CAPTIONING)}, admitted=True)
        clock.at(2, reveal(page, teams._NAME_FIELD))

        await bot(page, FakeSink(), clock, max_seconds=10).run()

        assert page.typed[0] == "Notes"
        assert page.clicks[0] == p(teams._JOIN)

    async def test_join_now_waits_until_the_name_field_keeps_the_name(self):
        clock = Clock()
        page = FakePage(
            shown={p(teams._NAME_FIELD), p(teams._JOIN), p(CAPTIONING)},
            dropped={p(teams._NAME_FIELD): 1},
            admitted=True,
        )

        await bot(page, FakeSink(), clock, max_seconds=10).run()

        assert page.typed[:2] == ["Notes", "Notes"]
        assert page.clicks.count(p(teams._JOIN)) == 1

    async def test_a_join_button_that_never_enables_is_given_up_at_the_deadline(self):
        clock = Clock()
        page = FakePage(shown={p(teams._NAME_FIELD)})

        outcome = await bot(page, FakeSink(), clock, lobby=40).run()

        assert outcome.reason is MeetingLeaveReason.LOBBY_TIMEOUT
        assert page.typed == ["Notes"]
        assert p(teams._JOIN) not in page.clicks

    async def test_a_stop_requested_while_the_join_screen_renders_never_presses_join(self):
        """Teams draws Join now late; a leave asked for meanwhile is read before a press."""
        clock = Clock()
        page = FakePage(shown={p(teams._JOIN), p(CAPTIONING)}, admitted=True)
        clock.at(7, reveal(page, teams._NAME_FIELD))
        sink = FakeSink(stop_after=2)

        outcome = await bot(page, sink, clock).run()

        assert outcome.reason is MeetingLeaveReason.REQUESTED
        assert p(teams._JOIN) not in page.clicks and "leave" not in page.ran

    async def test_a_lobby_shown_after_join_now_is_reported_as_waiting_once(self):
        clock = Clock()
        page = joined(admitted=False)
        page.shown.add(p(teams._LOBBY))
        clock.at(20, lambda: (page.shown.discard(p(teams._LOBBY)), setattr(page, "admitted", True)))
        sink = FakeSink()

        await bot(page, sink, clock, max_seconds=40).run()

        assert sink.events == ["waiting", "admitted"]

    async def test_the_lobby_is_believed_over_a_leave_button_it_shows(self):
        page = joined()
        page.shown.add(p(teams._LOBBY))

        outcome = await bot(page, FakeSink(), Clock(), lobby=20).run()

        assert outcome.reason is MeetingLeaveReason.LOBBY_TIMEOUT

    async def test_a_refusal_says_why_teams_turns_a_guest_away(self):
        page = joined(admitted=False, denied=True)

        outcome = await bot(page, FakeSink(), Clock()).run()

        assert outcome == core.BotOutcome(MeetingLeaveReason.DENIED, TEAMS_REFUSED)

    async def test_a_camera_or_microphone_on_in_the_call_is_turned_off(self):
        page = joined()
        page.shown |= {p(teams._CAMERA_ON), p(teams._MICROPHONE_ON)}
        page.on_click[p(teams._CAMERA_ON)] = hide(page, teams._CAMERA_ON)
        page.on_click[p(teams._MICROPHONE_ON)] = hide(page, teams._MICROPHONE_ON)

        await bot(page, FakeSink(), Clock(), max_seconds=5).run()

        assert p(teams._CAMERA_ON) in page.clicks and p(teams._MICROPHONE_ON) in page.clicks

    async def test_a_bot_showing_its_avatar_turns_its_camera_on_and_only_mutes(self):
        page = joined()
        page.shown |= {p(teams._CAMERA_ON), p(teams._CAMERA_OFF), p(teams._MICROPHONE_ON)}

        await bot(page, FakeSink(), Clock(), max_seconds=5, avatar=True).run()

        assert p(teams._CAMERA_OFF) in page.clicks and p(teams._MICROPHONE_ON) in page.clicks
        assert p(teams._CAMERA_ON) not in page.clicks


class TestCaptions:
    async def test_captions_already_on_are_reported_without_a_language_change(self):
        """The spoken language is the meeting's: the bot never changes it for everyone."""
        sink = FakeSink()

        await bot(joined(), sink, Clock(), max_seconds=10).run()

        assert sink.captions_reported == [(True, False)]

    async def test_a_pinned_toggle_that_reads_off_is_pressed(self):
        page = joined()
        page.shown.discard(p(CAPTIONING))
        page.shown.add(p(teams._CAPTIONS_OFF))
        page.on_click[p(teams._CAPTIONS_OFF)] = lambda: (
            page.shown.discard(p(teams._CAPTIONS_OFF)),
            page.shown.add(p(CAPTIONING)),
        )
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=15).run()

        assert page.clicks.count(p(teams._CAPTIONS_OFF)) == 1
        assert p(teams._MORE) not in page.clicks
        assert sink.captions_reported == [(True, False)]

    async def test_a_toggle_in_the_more_menu_is_pressed_and_the_menu_closed(self):
        page = joined()
        page.shown.discard(p(CAPTIONING))
        page.shown.add(p(teams._MORE))
        page.on_click[p(teams._MORE)] = reveal(page, teams._MORE_OPEN, teams._CAPTIONS_OFF)
        page.on_click[p(teams._CAPTIONS_OFF)] = lambda: (
            page.shown.discard(p(teams._CAPTIONS_OFF)),
            page.shown.add(p(CAPTIONING)),
        )
        page.on_click[p(teams._MORE_OPEN)] = hide(page, teams._MORE_OPEN)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=15).run()

        assert page.clicks[1:4] == [p(teams._MORE), p(teams._CAPTIONS_OFF), p(teams._MORE_OPEN)]
        assert sink.captions_reported == [(True, False)]

    async def test_the_older_layout_reaches_the_toggle_through_language_and_speech(self):
        page = joined()
        page.shown.discard(p(CAPTIONING))
        page.shown |= {p(teams._MORE_OPEN), p(teams._LANGUAGE_AND_SPEECH)}
        page.on_click[p(teams._LANGUAGE_AND_SPEECH)] = reveal(page, teams._CAPTIONS_OFF)
        page.on_click[p(teams._CAPTIONS_OFF)] = lambda: (
            page.shown.discard(p(teams._CAPTIONS_OFF)),
            page.shown.add(p(CAPTIONING)),
        )
        page.on_click[p(teams._MORE_OPEN)] = hide(page, teams._MORE_OPEN)

        await bot(page, FakeSink(), Clock(), max_seconds=15).run()

        assert p(teams._MORE) not in page.clicks
        assert page.clicks[1:4] == [
            p(teams._LANGUAGE_AND_SPEECH),
            p(teams._CAPTIONS_OFF),
            p(teams._MORE_OPEN),
        ]

    async def test_a_more_menu_without_a_toggle_is_closed_again(self):
        page = joined()
        page.shown.discard(p(CAPTIONING))
        page.shown.add(p(teams._MORE))
        page.on_click[p(teams._MORE)] = reveal(page, teams._MORE_OPEN)
        page.on_click[p(teams._MORE_OPEN)] = hide(page, teams._MORE_OPEN)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=8).run()

        assert page.clicks[1:3] == [p(teams._MORE), p(teams._MORE_OPEN)]
        assert sink.captions_reported == []

    async def test_no_toggle_and_no_more_menu_leaves_captions_to_the_next_check(self):
        page = joined()
        page.shown.discard(p(CAPTIONING))
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=8).run()

        assert page.clicks == [p(teams._JOIN)]
        assert sink.captions_reported == []

    def test_a_toggle_that_reads_on_is_never_the_one_pressed_to_turn_captions_on(self):
        for state in (
            "data-tid='closed-captions-button-on'",
            "aria-checked='true'",
            "aria-pressed='true'",
        ):
            assert f":not([{state}])" in teams._CAPTIONS_OFF.css

    def test_the_observer_tries_each_caption_layout_in_turn(self):
        assert json.dumps(teams._RENDERERS) in teams._OBSERVER_JS
        assert "__agenticosMeetDrain" in teams._OBSERVER_JS


class TestLeaving:
    async def test_being_removed_is_reported_as_removed(self):
        clock = Clock()
        page = joined(toolbar=True)
        clock.at(10, lambda: (setattr(page, "toolbar", False), page.shown.add(p(teams._REMOVED))))

        outcome = await bot(page, FakeSink(), clock).run()

        assert outcome.reason is MeetingLeaveReason.REMOVED

    async def test_a_rejoin_button_means_the_call_is_over(self):
        clock = Clock()
        page = joined(toolbar=True)
        clock.at(10, lambda: (setattr(page, "toolbar", False), page.shown.add(p(teams._REJOIN))))

        outcome = await bot(page, FakeSink(), clock).run()

        assert outcome.reason is MeetingLeaveReason.CALL_ENDED

    async def test_waiting_for_others_counts_as_alone(self):
        clock = Clock()
        page = joined(toolbar=True, people=3)
        clock.at(20, reveal(page, teams._ALONE))

        outcome = await bot(page, FakeSink(), clock, max_seconds=1000).run()

        assert outcome.reason is MeetingLeaveReason.ALONE

    async def test_the_alone_check_never_reads_what_people_wrote_in_the_chat(self):
        meeting_bot = bot(joined(), FakeSink(), Clock())

        alone = meeting_bot._outside_chat(teams._ALONE)

        assert alone.exclude == f"{teams._SAID}, {teams.TeamsBot.chat.message}"
        assert (alone.css, alone.pattern) == (teams._ALONE.css, teams._ALONE.pattern)
        # A control is found by its own element, never in the chat's text.
        assert meeting_bot._outside_chat(teams._JOIN) is teams._JOIN

    async def test_leaving_never_ends_the_meeting_for_everyone(self):
        page = joined()

        await bot(page, FakeSink(), Clock(), max_seconds=5).run()

        assert page.ran[-2:] == ["drain", "leave"]
        assert "end-meeting" not in teams._LEAVE_JS


NOTICE = core.notice_text("Notes", "Teams")


class TestChatNotice:
    async def test_the_notice_is_typed_in_the_teams_chat_and_counted_once_sent(self):
        page = joined(notice=None)
        chat = teams._CHAT
        page.shown.add(p(chat.panel))
        page.on_click[p(chat.panel)] = reveal(page, chat.box, chat.send, chat.opened)
        posted = core.Target(pattern=f"^\\s*{re.escape(NOTICE)}\\s*$", text=True)
        page.on_click[p(chat.send)] = reveal(page, posted)
        page.on_click[p(chat.opened)] = hide(page, chat.box, chat.send, chat.opened)
        sink = FakeSink()

        await bot(page, sink, Clock(), max_seconds=10).run()

        assert sink.notices == [True]
        assert page.typed == ["Notes", NOTICE]

    async def test_the_words_still_in_the_message_box_are_not_taken_for_the_sent_notice(self):
        """Teams' message box is rich text, so the typed notice is text on the page until sent."""
        page = RecordingPage(
            shown={p(teams._NAME_FIELD), p(teams._JOIN), p(CAPTIONING)}, admitted=True, notice=None
        )
        page.shown |= {p(teams._CHAT.box), p(teams._CHAT.send)}

        await bot(page, FakeSink(), Clock(), max_seconds=10).run()

        notice = [spec for spec in page.probes if re.escape(NOTICE) in str(spec["pattern"])]
        assert notice
        assert all(teams._CHAT.box.css in str(spec["exclude"]) for spec in notice)
        assert all(teams._SAID in str(spec["exclude"]) for spec in notice)
