"""A listen-only Google Meet guest: join, wait to be admitted, read live captions, leave.

Ported from the Hermes Agent `google-meet` plugin (MIT, Nous Research): the same
guest join flow, admission and denial probes, caption observer and leave
conditions, driven over a sandboxed Chromium's DevTools protocol instead of
Playwright. What it does not port is Hermes' realtime speech: this bot never
unmutes, never speaks and never sends chat.

Every probe reads Meet's English UI (`hl=en` is forced on the URL), so a Meet
rewrite that renames a button breaks a step here before it breaks anything else.
Nothing in this module touches the database; :class:`MeetingSink` is how a run
reports, and how it learns that someone asked it to leave.

The ported parts are from https://github.com/NousResearch/hermes-official-plugins
(`google-meet`), under this notice:

    MIT License

    Copyright (c) 2026 Nous Research

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
"""

import contextlib
import json
import re
import time
import unicodedata
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import anyio

from app.db.models.meeting import MeetingLeaveReason

MEET_URL_RE = re.compile(
    r"^https://meet\.google\.com/"
    r"([a-z0-9]{3,}-[a-z0-9]{3,}-[a-z0-9]{3,}|lookup/[^/?#]+)"
    r"(?:[/?#].*)?$"
)
"""A meeting link: a code like `abc-defg-hij` or a `lookup/` alias. `new` is refused,
because it would start a call nobody else is in."""


def is_meet_url(url: str) -> bool:
    return MEET_URL_RE.match(url.strip()) is not None


def force_english_ui(url: str) -> str:
    """The URL with `hl=en`, because every probe below reads Meet's English labels."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "hl"]
    query.append(("hl", "en"))
    return urlunsplit(parts._replace(query=urlencode(query)))


class MeetPage(Protocol):
    """The tab the bot drives. Clicks are trusted input events, not DOM `click()`."""

    async def navigate(self, url: str) -> None: ...

    async def evaluate(self, expression: str) -> object:
        """Run `expression` and return its JSON value; raises :class:`PageGone` if the tab is."""
        ...

    async def click(self, x: float, y: float) -> None: ...

    async def hover(self, x: float, y: float) -> None: ...

    async def replace_text(self, x: float, y: float, text: str) -> None:
        """Focus the field at `(x, y)`, select what it holds and type `text` over it."""
        ...


class PageGone(Exception):
    """The tab, its browser or the connection to it ended."""


@dataclass(frozen=True)
class CaptionLine:
    speaker: str
    text: str
    spoken_at: datetime


class MeetingSink(Protocol):
    """Where a run reports. Each call is its own short transaction."""

    async def waiting(self) -> None:
        """The bot asked to join and waits for the host."""
        ...

    async def admitted(self) -> None: ...

    async def captions(self, *, on: bool, language_applied: bool) -> None: ...

    async def beat(self, lines: list[CaptionLine]) -> bool:
        """Store `lines`, stamp the heartbeat, and say whether the bot was asked to leave."""
        ...


@dataclass(frozen=True)
class BotSettings:
    url: str
    guest_name: str
    max_seconds: int
    lobby_timeout_seconds: int
    caption_language: str | None


@dataclass(frozen=True)
class BotOutcome:
    reason: MeetingLeaveReason
    error: str | None = None


_OBSERVER_JS = r"""
(() => {
  if (window.__agenticosMeetInstalled) return;
  window.__agenticosMeetInstalled = true;
  window.__agenticosMeetQueue = [];
  const captionSelector = '[role="region"][aria-label*="aption" i], div[jsname="YSxPC"], div[jsname="tgaKEf"]';
  function push(speaker, text) {
    if (!text || !text.trim()) return;
    if (window.__agenticosMeetQueue.length > 2000) window.__agenticosMeetQueue.shift();
    window.__agenticosMeetQueue.push({speaker: (speaker || '').trim(), text: text.trim()});
  }
  function scan(root) {
    if (!root) return;
    const rows = root.querySelectorAll('div[jsname="dsyhDe"], div.CNusmb, div.TBMuR');
    if (rows.length) {
      rows.forEach((row) => {
        const who = row.querySelector('div.KcIKyf, div.zs7s8d, span[jsname="YSxPC"]');
        const said = row.querySelector('div.bh44bd, span[jsname="tgaKEf"], div.iTTPOb');
        push(who ? who.innerText : '', said ? said.innerText : row.innerText);
      });
      return;
    }
    push('', (root.innerText || '').split('\n').filter(Boolean).pop());
  }
  let region;
  const observer = new MutationObserver(() => scan(region));
  function attach() {
    const el = document.querySelector(captionSelector);
    if (el === region) return;
    observer.disconnect();
    region = el;
    if (!region) return;
    observer.observe(region, {childList: true, subtree: true, characterData: true});
    scan(region);
  }
  attach();
  setInterval(attach, 1500);
  window.__agenticosMeetDrain = () => {
    const out = window.__agenticosMeetQueue;
    window.__agenticosMeetQueue = [];
    return out;
  };
})()
"""

_DRAIN_JS = "window.__agenticosMeetDrain ? window.__agenticosMeetDrain() : []"

_ADMITTED_JS = r"""
(() => {
  if (document.querySelector('button[aria-label*="eave call" i]')) return true;
  if (window.__agenticosMeetInstalled && document.querySelector(
      '[role="region"][aria-label*="aption" i], div[jsname="YSxPC"], div[jsname="tgaKEf"]')) return true;
  return !!document.querySelector('[aria-label*="articipants" i]');
})()
"""

_DENIED_JS = r"""
(() => {
  const text = document.body ? document.body.innerText || '' : '';
  return /You can[\u2019']t join this (?:video )?call|You were removed from the meeting|No one responded to your request to join/i.test(text);
})()
"""

_LEAVE_JS = (
    "(() => { const b = document.querySelector('button[aria-label*=\"eave call\" i]');"
    " if (b) b.click(); })()"
)

_FIND_JS = r"""
((spec) => {
  const re = new RegExp(spec.pattern, 'i');
  const shown = (el) => {
    const box = el.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) return false;
    const style = getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none' && style.opacity !== '0';
  };
  let found = null;
  if (spec.text) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (re.test(node.nodeValue || '') && node.parentElement && shown(node.parentElement)) {
        found = node.parentElement;
        break;
      }
    }
  } else {
    for (const el of document.querySelectorAll(spec.css)) {
      const name = (el.getAttribute('aria-label') || el.innerText || el.textContent || '').trim();
      if (shown(el) && re.test(name)) { found = el; break; }
    }
  }
  if (!found) return null;
  if (spec.scroll) found.scrollIntoView({block: 'center', inline: 'center'});
  const box = found.getBoundingClientRect();
  return {x: box.left + box.width / 2, y: box.top + box.height / 2};
})(%s)
"""

_BUTTON = 'button, [role="button"]'


@dataclass(frozen=True)
class _Target:
    css: str = ""
    pattern: str = ".*"
    text: bool = False

    def script(self, *, scroll: bool) -> str:
        spec = {"css": self.css, "pattern": self.pattern, "text": self.text, "scroll": scroll}
        return _FIND_JS % json.dumps(spec)


def _button(label: str) -> _Target:
    return _Target(css=_BUTTON, pattern=label)


def _text(pattern: str) -> _Target:
    return _Target(pattern=pattern, text=True)


_NAME_FIELD = _Target(css="input", pattern="name")
_JOIN_NOW = _button("Join now")
_ASK_TO_JOIN = _button("Ask to join")
_JOIN_HERE_TOO = (
    _button("Join here too"),
    _Target(css='[role="menuitem"]', pattern="Join here too"),
)
_SWITCH_HERE = _button("Switch here")
_OTHER_WAYS = _button("Other ways to join")
_NO_DEVICES = _button("Continue without (?:microphone|camera)")
_CAMERA_ON = _button("Turn off camera")
_MICROPHONE_ON = _button("Turn off microphone")
_TURN_CAPTIONS_ON = _button("Turn on captions")
_TURN_CAPTIONS_OFF = _button("Turn off captions")
_LOBBY = _text(
    "Asking to join|when someone lets you in|until a meeting host brings you into the call"
)
_REMOVED = _text("You were removed from the meeting|You[\u2019']ve been removed from the meeting")
_CALL_ENDED = _text(
    "You left the meeting|You[\u2019']ve left the meeting|(?:The|This) (?:call|meeting) has ended|"
    "ended the meeting for everyone"
)
_RETURN_HOME = _button("Return to home screen")
_ALONE = _text("You[\u2019']re the only one here")
_CAPTION_REGION = _Target(css='[role="region"]', pattern="aption")
_CAPTION_SETTINGS = _button("Open caption settings")
_LANGUAGE_BOX = _Target(css='[role="combobox"]', pattern="Meeting language")

ALONE_GRACE_SECONDS = 120.0
"""Everyone else gone this long ends the meeting for the bot; a brief drop-out does not."""

_TICK_SECONDS = 1.0
_PROBE_SECONDS = 3.0
_CAPTIONS_SECONDS = 5.0
_BEAT_SECONDS = 5.0
_JOIN_SECONDS = 30.0
_LANGUAGE_ATTEMPTS = 4


def _normalized(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in folded).split())


@dataclass
class _Pending:
    text: str
    key: str
    first_seen: float
    changed: float
    base: str = ""
    """The settled text this one grows out of: a speaker who paused and went on in the same row."""


@dataclass(frozen=True)
class _Settled:
    speaker: str
    key: str
    text: str


@dataclass
class CaptionBuffer:
    """Turns the caption observer's stream of snapshots into settled lines.

    Meet rewrites a speaker's caption as it hears more - `hello` becomes `hello
    how are you`, then `Hello, how are you?` - and the observer reports every
    visible row on every change. A line is held per speaker while it keeps
    growing or being corrected and is released when that speaker starts a
    different sentence, when it has not changed for `settle_seconds`, or on
    :meth:`flush`. A row reported again after it settled is dropped, and a row
    that grows past a settled line releases only what was added to it.
    """

    settle_seconds: float = 4.0
    remembered: int = 200
    _pending: dict[str, _Pending] = field(default_factory=dict)
    _settled: deque[_Settled] = field(default_factory=deque)

    def add(self, speaker: str, text: str, now: float) -> list[CaptionLine]:
        speaker = speaker.strip()[:200] or "Unknown"
        text = text.strip()
        key = _normalized(text)
        if not key:
            return []
        held = self._pending.get(speaker)
        if held is None:
            return self._start(speaker, text, key, now)
        if key == held.key:
            if text != held.text:
                held.text, held.changed = text, now
            return []
        if held.key.startswith(key):
            return []
        if _continues(held.key, key):
            held.text, held.key, held.changed = text, key, now
            return []
        released = self._settle(speaker, self._pending.pop(speaker))
        return released + self._start(speaker, text, key, now)

    def due(self, now: float) -> list[CaptionLine]:
        """Lines whose speaker has not changed them for `settle_seconds`."""
        quiet = [
            speaker
            for speaker, held in self._pending.items()
            if now - held.changed >= self.settle_seconds
        ]
        return [
            line for speaker in quiet for line in self._settle(speaker, self._pending.pop(speaker))
        ]

    def flush(self) -> list[CaptionLine]:
        held = sorted(self._pending.items(), key=lambda item: item[1].first_seen)
        self._pending.clear()
        return [line for speaker, pending in held for line in self._settle(speaker, pending)]

    def _start(self, speaker: str, text: str, key: str, now: float) -> list[CaptionLine]:
        base = ""
        for settled in reversed(self._settled):
            if settled.speaker != speaker:
                continue
            if settled.key.startswith(key):
                return []
            if key.startswith(settled.key):
                base = settled.text
                break
        self._pending[speaker] = _Pending(text, key, now, now, base)
        return []

    def _settle(self, speaker: str, held: _Pending) -> list[CaptionLine]:
        self._settled.append(_Settled(speaker, held.key, held.text))
        while len(self._settled) > self.remembered:
            self._settled.popleft()
        said = held.text
        if held.base and said.startswith(held.base):
            # Not empty: `_start` takes a base only for a row whose words go past it.
            said = said[len(held.base) :].lstrip(" ,;:")
        return [CaptionLine(speaker, said, datetime.fromtimestamp(held.first_seen, UTC))]


def _continues(before: str, after: str) -> bool:
    """`after` is `before` grown, or corrected near its end, rather than a new sentence."""
    if after.startswith(before):
        return True
    shared = next(
        (at for at, (left, right) in enumerate(zip(before, after, strict=False)) if left != right),
        min(len(before), len(after)),
    )
    return shared >= 8 and shared >= 0.6 * len(before)


@dataclass
class GoogleMeetBot:
    """One attendance. :meth:`run` returns why it left; it never raises for Meet's reasons."""

    page: MeetPage
    settings: BotSettings
    sink: MeetingSink
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep
    buffer: CaptionBuffer = field(default_factory=CaptionBuffer)
    _unsent: list[CaptionLine] = field(default_factory=list)

    async def run(self) -> BotOutcome:
        started = self.clock()
        try:
            await self.page.navigate(force_english_ui(self.settings.url))
            asked_to_wait = await self._join(started + _JOIN_SECONDS)
            if asked_to_wait:
                await self.sink.waiting()
            if not self.settings.caption_language:
                await self.page.evaluate(_OBSERVER_JS)
            outcome = await self._attend(started)
        except PageGone:
            outcome = BotOutcome(MeetingLeaveReason.PAGE_CLOSED)
        self._unsent.extend(self.buffer.flush())
        if outcome.reason is not MeetingLeaveReason.PAGE_CLOSED:
            # Leaving is a courtesy to the others in the call; the browser ends either way.
            with contextlib.suppress(PageGone):
                await self.page.evaluate(_LEAVE_JS)
        await self.sink.beat(self._take_unsent())
        return outcome

    async def _find(self, target: _Target, *, scroll: bool = False) -> tuple[float, float] | None:
        found = await self.page.evaluate(target.script(scroll=scroll))
        if not isinstance(found, dict):
            return None
        x, y = found.get("x"), found.get("y")
        if not isinstance(x, int | float) or not isinstance(y, int | float):
            return None
        return float(x), float(y)

    async def _shown(self, target: _Target) -> bool:
        return await self._find(target) is not None

    async def _press(self, target: _Target) -> bool:
        point = await self._find(target, scroll=True)
        if point is None:
            return False
        await self.page.click(*point)
        return True

    async def _deny_devices_dialog(self) -> None:
        """Meet asks for a camera and microphone the sandbox does not have; decline."""
        await self._press(_NO_DEVICES)

    async def _mute(self) -> None:
        """Turn the camera and microphone off where Meet offers to; never turns one on."""
        for device in (_CAMERA_ON, _MICROPHONE_ON):
            await self._press(device)

    async def _join(self, deadline: float) -> bool:
        """Name the guest and press Join, Ask to join or Join here too. True when it must wait.

        Meet renders the pre-join buttons late, so this polls until `deadline`
        rather than looking once. `Switch here` is never pressed: it moves the
        call away from another session of the same account.
        """
        named = False
        while True:
            await self._deny_devices_dialog()
            if not named:
                field_at = await self._find(_NAME_FIELD, scroll=True)
                if field_at is not None:
                    await self.page.replace_text(*field_at, self.settings.guest_name)
                    named = True
            for target, waits in ((_JOIN_NOW, False), (_ASK_TO_JOIN, True)):
                if await self._shown(target):
                    await self._mute()
                    if await self._press(target):
                        return waits
            if await self._join_here_too():
                return False
            if await self._shown(_SWITCH_HERE) and await self._shown(_OTHER_WAYS):
                await self._mute()
                if await self._press(_OTHER_WAYS):
                    menu_deadline = min(deadline, self.clock() + 5.0)
                    while self.clock() < menu_deadline:
                        if await self._join_here_too():
                            return False
                        await self.sleep(0.25)
            if self.clock() >= deadline:
                return False
            await self.sleep(0.5)

    async def _join_here_too(self) -> bool:
        for target in _JOIN_HERE_TOO:
            if await self._shown(target):
                await self._mute()
                return await self._press(target)
        return False

    async def _attend(self, started: float) -> BotOutcome:
        """Wait for admission, keep captions on, read them, and decide when to leave."""
        settings = self.settings
        deadline = started + settings.max_seconds
        lobby_deadline = started + settings.lobby_timeout_seconds
        in_call = captions_on = False
        language = settings.caption_language or ""
        language_attempts = 0
        others_seen = False
        alone_since: float | None = None
        last_probe = last_captions = last_beat = 0.0
        while True:
            now = self.clock()
            if now >= deadline:
                return BotOutcome(MeetingLeaveReason.DURATION)
            if in_call and now - last_probe >= _PROBE_SECONDS:
                last_probe = now
                left = await self._out_of_call()
                if left is not None:
                    return BotOutcome(left)
                if not await self._shown(_ALONE):
                    others_seen, alone_since = True, None
                elif others_seen:
                    alone_since = alone_since or now
                    if now - alone_since >= ALONE_GRACE_SECONDS:
                        return BotOutcome(MeetingLeaveReason.ALONE)
            if not in_call and now - last_probe >= _PROBE_SECONDS:
                last_probe = now
                if not await self._shown(_LOBBY) and await self.page.evaluate(_ADMITTED_JS) is True:
                    await self._mute()
                    in_call = True
                    await self.sink.admitted()
                elif now >= lobby_deadline:
                    return BotOutcome(
                        MeetingLeaveReason.LOBBY_TIMEOUT,
                        f"Nobody let the bot in within {settings.lobby_timeout_seconds} seconds.",
                    )
                elif await self.page.evaluate(_DENIED_JS) is True:
                    return BotOutcome(
                        MeetingLeaveReason.DENIED,
                        "Meet refused the join: the host denied it, or Google turned the guest away.",
                    )
            if (
                in_call
                and (not captions_on or language)
                and now - last_captions >= _CAPTIONS_SECONDS
            ):
                last_captions = now
                captions_on, language, language_attempts = await self._captions(
                    language, language_attempts
                )
            await self._read_captions(now)
            if now - last_beat >= _BEAT_SECONDS:
                last_beat = now
                if await self.sink.beat(self._take_unsent()):
                    return BotOutcome(MeetingLeaveReason.REQUESTED)
            await self.sleep(_TICK_SECONDS)

    async def _captions(self, language: str, attempts: int) -> tuple[bool, str, int]:
        """Turn captions on, then pick the caption language. Returns `(on, language left, attempts)`.

        The toggle is pressed only while it offers to turn captions on; its label
        reads "Turn off captions" once they are. A language Meet would not take
        after a few tries is given up, and Meet's current one is kept.
        """
        if not await self._shown(_TURN_CAPTIONS_OFF):
            await self._press(_TURN_CAPTIONS_ON)
            return False, language, attempts
        if not language:
            await self.sink.captions(on=True, language_applied=False)
            return True, "", attempts
        attempts += 1
        applied = await self._pick_language(language)
        if applied or attempts >= _LANGUAGE_ATTEMPTS:
            await self.page.evaluate(_OBSERVER_JS)
            await self.sink.captions(on=True, language_applied=applied)
            return True, "", attempts
        return True, language, attempts

    async def _pick_language(self, language: str) -> bool:
        option = _Target(css='[role="option"]', pattern=f"^\\s*{re.escape(language)}\\s*$")
        if await self._shown(option):
            return await self._press(option)
        if not await self._shown(_LANGUAGE_BOX):
            region = await self._find(_CAPTION_REGION)
            if region is not None:
                await self.page.hover(*region)
            if not await self._press(_CAPTION_SETTINGS):
                return False
            if not await self._wait_for(_LANGUAGE_BOX):
                return False
        if not await self._press(_LANGUAGE_BOX):
            return False
        if not await self._wait_for(option):
            return False
        return await self._press(option)

    async def _wait_for(self, target: _Target, seconds: float = 2.0) -> bool:
        until = self.clock() + seconds
        while True:
            if await self._shown(target):
                return True
            if self.clock() >= until:
                return False
            await self.sleep(0.25)

    async def _out_of_call(self) -> MeetingLeaveReason | None:
        if await self._shown(_REMOVED):
            return MeetingLeaveReason.REMOVED
        if await self._shown(_CALL_ENDED) or await self._shown(_RETURN_HOME):
            return MeetingLeaveReason.CALL_ENDED
        return None

    async def _read_captions(self, now: float) -> None:
        queued = await self.page.evaluate(_DRAIN_JS)
        for entry in queued if isinstance(queued, list) else ():
            if isinstance(entry, dict):
                speaker, text = entry.get("speaker"), entry.get("text")
                if isinstance(speaker, str) and isinstance(text, str):
                    self._unsent.extend(self.buffer.add(speaker, text, now))
        self._unsent.extend(self.buffer.due(now))

    def _take_unsent(self) -> list[CaptionLine]:
        lines, self._unsent = self._unsent, []
        return lines
