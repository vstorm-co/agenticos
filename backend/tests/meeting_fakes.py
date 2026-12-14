"""A scripted meeting page, clock and sink for the meeting bots' tests (#2093).

The page answers the bot's own probes by the selector and pattern each one looks
for, and the clock only moves when the bot sleeps, so a two-minute wait in the
call runs in milliseconds and every exit is reached on purpose.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.services.meetings import _audio
from app.services.meetings._audio import AudioClip
from app.services.meetings._bot import (
    DRAIN_JS,
    CaptionLine,
    ChatMessage,
    ChatTurn,
    PageGone,
    Reply,
    Target,
)

START = 1_000.0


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
    """Shows the targets in `shown`, keyed by the selector and regex each of the bot's probes carries.

    `scripts` names the platform's own scripts, which it answers from the fields
    below; `joins` are its join buttons, which leave the page once a press reaches them.
    """

    scripts: dict[str, str] = field(default_factory=dict)
    joins: set[str] = field(default_factory=set)

    shown: set[str] = field(default_factory=set)
    flicker: dict[str, int] = field(default_factory=dict)
    """A target found this many more times, then gone: the button that moved under the click."""
    on_click: dict[str, Callable[[], None]] = field(default_factory=dict)
    missed: dict[str, int] = field(default_factory=dict)
    """A join button whose next this-many presses miss it, so it stays on the page."""
    admitted: bool = False
    toolbar: bool = False
    denied: bool | Literal["unanswered"] = False
    people: object = None
    """What the call's People button counts; `None` while it shows no count."""
    counts: dict[str, object] = field(default_factory=dict)
    """How many of a target a count finds; one when it is shown and not listed here."""
    queue: object = field(default_factory=list)
    gone_on: set[str] = field(default_factory=set)
    bad_point: set[str] = field(default_factory=set)
    navigated: list[str] = field(default_factory=list)
    clicks: list[str] = field(default_factory=list)
    typed: list[str] = field(default_factory=list)
    filled: set[str] = field(default_factory=set)
    """Fields holding text, once typed into."""
    dropped: dict[str, int] = field(default_factory=dict)
    """A field whose next this-many typings it does not keep, as a page still drawing it."""
    hovers: int = 0
    ran: list[str] = field(default_factory=list)
    observing: bool = False
    """The caption observer runs in the current document: until it is installed, or after a
    reload replaced the document, a drain finds none."""
    recorder: object = True
    """What starting the audio recorder answers: false where the browser has no `MediaRecorder`."""
    audio: list[object] = field(default_factory=list)
    """Segments the recorder finished, handed over by the next drain."""
    audio_left: object = field(default_factory=list)
    """What stopping the recorder hands over: the minute it was in the middle of."""
    chat: object = field(default_factory=list)
    chat_reads: int = 0
    """Messages written in the call's chat since the chat reader last read it."""
    _aimed: str = ""

    async def navigate(self, url: str) -> None:
        if "navigate" in self.gone_on:
            raise PageGone("gone")
        self.navigated.append(url)

    async def evaluate(self, expression: str) -> object:
        recording = {
            _audio.START_JS: "audio_start",
            _audio.STOP_JS: "audio_stop",
            _audio.drain_js(): "audio_drain",
        }.get(expression)
        if recording is not None:
            self.ran.append(recording)
            if recording in self.gone_on:
                raise PageGone("gone")
            if recording == "audio_start":
                return self.recorder
            if recording == "audio_stop":
                return self.audio_left
            drained, self.audio = self.audio, []
            return drained
        script = self.scripts.get(expression) or ({DRAIN_JS: "drain"}).get(expression)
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
            if script == "observer":
                self.observing = True
            if script == "drain":
                if not self.observing:
                    return None
                queued, self.queue = self.queue, []
                return queued
            if script == "chat":
                # The first read only marks what the chat already holds, as the page's does.
                written, self.chat = self.chat, []
                self.chat_reads += 1
                return written if self.chat_reads > 1 else []
            return None
        spec = json.loads(expression[expression.rindex("})(") + 3 : expression.rindex(")")])
        pattern = key(spec["css"], spec["pattern"])
        if spec["count"]:
            return self.counts.get(pattern, int(pattern in self.shown))
        if spec["filled"]:
            return {"x": 10, "y": 20} if pattern in self.shown and pattern in self.filled else None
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
        elif self._aimed in self.joins:
            self.shown.discard(self._aimed)
        action = self.on_click.get(self._aimed)
        if action is not None:
            action()

    async def hover(self, x: float, y: float) -> None:
        self.hovers += 1

    async def replace_text(self, x: float, y: float, text: str) -> None:
        self.typed.append(text)
        if self.dropped.get(self._aimed, 0) > 0:
            self.dropped[self._aimed] -= 1
        else:
            self.filled.add(self._aimed)


@dataclass
class FakeSink:
    stop_after: int | None = None
    events: list[str] = field(default_factory=list)
    lines: list[CaptionLine] = field(default_factory=list)
    captions_reported: list[tuple[bool, bool]] = field(default_factory=list)
    notices: list[bool] = field(default_factory=list)
    as_account: list[bool] = field(default_factory=list)
    recordings: list[tuple[list[AudioClip], bool]] = field(default_factory=list)
    beats: int = 0
    chats: list[list[ChatMessage]] = field(default_factory=list)
    pending: list[Reply] = field(default_factory=list)
    """Replies handed to the bot on its next chat read."""
    replied_with: list[tuple[Reply, str | None]] = field(default_factory=list)
    open_questions: bool = False
    """Whether a question is still with the agent, as the sink reports on each chat read."""

    async def waiting(self) -> None:
        self.events.append("waiting")

    async def admitted(self, *, as_account: bool) -> None:
        self.events.append("admitted")
        self.as_account.append(as_account)

    async def captions(self, *, on: bool, language_applied: bool) -> None:
        self.captions_reported.append((on, language_applied))

    async def noticed(self, *, sent: bool) -> None:
        self.notices.append(sent)

    async def recorded(self, clips: list[AudioClip], *, captioned: bool) -> None:
        self.recordings.append((clips, captioned))
        self.events.append("recorded")

    async def beat(self, lines: list[CaptionLine]) -> bool:
        self.beats += 1
        self.lines.extend(lines)
        return self.stop_after is not None and self.beats >= self.stop_after

    async def chat(self, messages: list[ChatMessage]) -> ChatTurn:
        self.chats.append(messages)
        due, self.pending = self.pending, []
        return ChatTurn(due, waiting=self.open_questions)

    async def replied(self, reply: Reply, *, said: str | None) -> None:
        self.replied_with.append((reply, said))


def key(css: str, pattern: str) -> str:
    return f"{css} :: {pattern}"


def p(target: Target) -> str:
    return key(target.css, target.pattern)


def reveal(page: FakePage, *targets: Target) -> Callable[[], None]:
    return lambda: page.shown.update(p(target) for target in targets)


def hide(page: FakePage, *targets: Target) -> Callable[[], None]:
    return lambda: page.shown.difference_update(p(target) for target in targets)
