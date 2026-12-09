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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import anyio

from app.db.models.meeting import MeetingLeaveReason

_MEET_HOST = "meet.google.com"
_MEET_PATH = re.compile(
    r"/([a-z0-9]{3,}-[a-z0-9]{3,}-[a-z0-9]{3,})/?|/lookup/([a-z0-9_-]{1,128})/?", re.I
)
"""A meeting code like `abc-defg-hij`, or a `lookup/` alias, and nothing else in the path.
`new` is refused, because it would start a call nobody else is in."""


def meet_url(url: str) -> str | None:
    """The meeting link in one canonical form, or `None` when `url` is not one.

    The path is matched whole after parsing, so a dot segment, an escape or a
    backslash - which a browser would resolve to another page of the host - is
    refused rather than read past. The code is lower-cased, the query kept and
    the fragment dropped, so the same call sent twice is recognized as one.
    """
    raw = url.strip()
    if "\\" in raw or "%" in raw.split("?", 1)[0]:
        return None
    parts = urlsplit(raw)
    if parts.scheme != "https" or parts.netloc.lower() != _MEET_HOST:
        return None
    match = _MEET_PATH.fullmatch(parts.path)
    if match is None:
        return None
    code, alias = match.groups()
    path = f"/{code.lower()}" if code else f"/lookup/{alias}"
    return urlunsplit(("https", _MEET_HOST, path, parts.query, ""))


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

    async def admitted(self, *, as_account: bool) -> None:
        """Let in; `as_account` when Meet showed the member's account rather than asking for a guest name."""
        ...

    async def captions(self, *, on: bool, language_applied: bool) -> None: ...

    async def noticed(self, *, sent: bool) -> None:
        """Whether the call's chat shows the bot's transcription notice."""
        ...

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
    signed_in: bool = False
    """The browser holds the member's Google sign-in, so Meet shows their account, not a guest."""


GUEST_REFUSED = (
    "Meet refused the join: the host denied it, or Google turned the guest away. Google refuses "
    "most automated guests; sign in to Google in the agent's web browser in a private chat, keep "
    "the sign-in, and send the bot from that chat to join as that account."
)
SIGNED_IN_REFUSED = "Meet refused the join: the host denied it, or Google refused the account."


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
  const install = Math.random().toString(36).slice(2);
  const rowIds = new WeakMap();
  const reported = new WeakMap();
  let rows = 0;
  function push(row, speaker, text) {
    if (!text || !text.trim()) return;
    const said = (speaker || '').trim() + '\n' + text.trim();
    if (reported.get(row) === said) return;
    reported.set(row, said);
    if (!rowIds.has(row)) rowIds.set(row, install + ':' + (++rows));
    if (window.__agenticosMeetQueue.length > 2000) window.__agenticosMeetQueue.shift();
    window.__agenticosMeetQueue.push({row: rowIds.get(row), speaker: (speaker || '').trim(), text: text.trim()});
  }
  // A row is the speaker's picture and name, then what they said. Meet renames its
  // classes, so a row it no longer names is still found by that shape.
  function rowsOf(root) {
    const named = root.querySelectorAll('div.nMcdL, div[jsname="dsyhDe"], div.CNusmb, div.TBMuR');
    if (named.length) return [...named];
    return [...root.children].filter((el) => el.children.length >= 2 && el.firstElementChild.querySelector('img'));
  }
  function scan(root) {
    if (!root) return;
    const rows = rowsOf(root);
    if (rows.length) {
      rows.forEach((row) => {
        const who = row.querySelector('span.NWpY1d, div.KcIKyf, div.zs7s8d, span[jsname="YSxPC"]') || row.firstElementChild;
        const said = row.querySelector('div.ygicle, div.bh44bd, span[jsname="tgaKEf"], div.iTTPOb') || row.lastElementChild;
        push(row, who.innerText, said.innerText);
      });
      return;
    }
    push(root, '', (root.innerText || '').split('\n').filter(Boolean).pop());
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

_IN_CALL_JS = "!!document.querySelector('button[aria-label*=\"eave call\" i]')"
"""Whether the in-call toolbar is there, hidden or not: while it is, the bot is in the call."""

_DENIED_JS = r"""
(() => {
  const text = document.body ? document.body.innerText || '' : '';
  return /You can[\u2019']t join this (?:video )?call|You were removed from the meeting|No one responded to your request to join/i.test(text);
})()
"""

_PEOPLE_JS = r"""
(() => {
  for (const el of document.querySelectorAll('button, [role="button"]')) {
    const ids = (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
    const name = el.getAttribute('aria-label') || ids.map((id) => (document.getElementById(id) || {}).textContent || '').join(' ');
    if (!/^\s*People\b/i.test(name)) continue;
    const count = (el.innerText || '').match(/\d+/);
    if (count) return Number(count[0]);
  }
  return null;
})()
"""
"""How many people Meet counts in the call, from its People button; `null` when it shows no count."""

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
  let count = 0;
  if (spec.text) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (parent && parent.closest(spec.exclude)) continue;
      if (re.test(node.nodeValue || '') && parent && shown(parent)) {
        found = found || parent;
        count += 1;
        if (!spec.count) break;
      }
    }
  } else {
    for (const el of document.querySelectorAll(spec.css)) {
      const name = (el.getAttribute('aria-label') || el.innerText || el.textContent || '').trim();
      if (shown(el) && re.test(name)) {
        found = found || el;
        count += 1;
        if (!spec.count) break;
      }
    }
  }
  if (spec.count) return count;
  if (!found) return null;
  // Instant: a smooth scroll still moving would put the click on whatever slid under it.
  if (spec.scroll) found.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
  const box = found.getBoundingClientRect();
  return {x: box.left + box.width / 2, y: box.top + box.height / 2};
})(%s)
"""

_BUTTON = 'button, [role="button"]'
_SAID = '[role="region"][aria-label*="aption" i], div[jsname="YSxPC"], div[jsname="tgaKEf"]'
"""What people said - the caption region - which a probe for Meet's own words never reads:
someone saying "you left the meeting" must not end the bot's visit."""


@dataclass(frozen=True)
class _Target:
    css: str = ""
    pattern: str = ".*"
    text: bool = False

    def script(self, *, scroll: bool = False, count: bool = False) -> str:
        spec = {
            "css": self.css,
            "pattern": self.pattern,
            "text": self.text,
            "exclude": _SAID,
            "scroll": scroll,
            "count": count,
        }
        return _FIND_JS % json.dumps(spec)


def _button(label: str) -> _Target:
    return _Target(css=_BUTTON, pattern=label)


def _text(pattern: str) -> _Target:
    return _Target(pattern=pattern, text=True)


_CONTINUE_AS_GUEST = _button("Continue as guest")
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
_CLOSE_NOTICE = _button("^Close$")
"""The close button of a notice Meet lays over the page, such as "Microphone not found"."""
_TURN_CAPTIONS_ON = _button("Turn on (?:live )?captions")
_CAPTIONS_PANEL = _button("^Captions and translation")
"""The toolbar button that opens the panel Meet keeps the captions toggle in."""
_CAPTIONS_SHOWING = (
    _Target(css='button[aria-pressed="true"]', pattern="^Captions"),
    _button("Turn off (?:live )?captions"),
)
"""Captions are on: the panel's toolbar button reads pressed, or a toggle offers to turn them off."""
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
_CHAT_PANEL = _button("^Chat with everyone")
_CHAT_OPEN = _Target(css='button[aria-pressed="true"]', pattern="^Chat with everyone")
_CHAT_BOX = _Target(css="textarea")
"""The chat's message field: Meet shows it disabled, or not at all, when the host turned chat off."""
_SEND = _button("^Send (?:a )?message")
_CAPTION_SETTINGS = _button("Open caption settings")
_LANGUAGE_BOX = _Target(css='[role="combobox"]', pattern="Meeting language")


def notice_text(guest_name: str) -> str:
    """What the bot writes in the call's chat once it is let in."""
    return (
        f"{guest_name}: this call is being transcribed from Meet's live captions for the "
        "person who sent me. I don't record audio and I won't speak. If you object, ask "
        "them or the host to remove me."
    )


def _language_option(language: str) -> _Target:
    """The caption language option for `language`, with or without the region Meet names it by.

    Meet lists "Polish (Poland)" and "German", and tags some "BETA", so "Polish"
    finds "Polish (Poland)". Its bare "English" or "French" comes before the
    regional ones, so those find the bare option.
    """
    return _Target(css='[role="option"]', pattern=_language_name(language))


def _language_chosen(language: str) -> _Target:
    """The language box once it shows `language` as the one Meet captions in."""
    return _Target(
        css='[role="combobox"][aria-label="Meeting language"] [aria-label]',
        pattern=_language_name(language),
    )


def _language_name(language: str) -> str:
    return f"^\\s*{re.escape(language.strip())}(?:\\s*\\([^)]*\\))?(?:\\s+BETA)?\\s*$"


ALONE_GRACE_SECONDS = 120.0
"""Everyone else gone this long ends the meeting for the bot; a brief drop-out does not."""

SILENCE_SECONDS = 900.0
"""No caption for this long, once captions are on, ends the meeting for the bot.

Meet's People count includes other notetakers, which never speak: a call left
to them never counts one, but it goes quiet."""

_TICK_SECONDS = 1.0
_PROBE_SECONDS = 3.0
_CAPTIONS_SECONDS = 5.0
_BEAT_SECONDS = 5.0
_JOIN_SECONDS = 30.0
_PRESSED_SECONDS = 1.0
_LANGUAGE_ATTEMPTS = 4
_NOTICE_SECONDS = 5.0


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch if ch.isalnum() else " " for ch in folded).split()


def _after_words(text: str, count: int) -> str:
    """`text` from its `count`+1-th word on, as Meet wrote it; empty when it has no more."""
    seen, in_word = 0, False
    for at, char in enumerate(text):
        alnum = any(part.isalnum() for part in unicodedata.normalize("NFKC", char))
        if alnum and not in_word:
            if seen == count:
                return text[at:]
            seen += 1
        in_word = alnum
    return ""


_OVERLAP_WORDS = 3
"""The fewest words a scrolled row must still share with what it said before."""

_REWRITE_LEAD = 2
"""The most words a rewrite may add before, and beyond, what the row said."""


def _cut(before: list[str], after: list[str]) -> int:
    """How many of `after`'s words were already in `before`; 0 when `after` is something new.

    `after` grown from `before` keeps all of them. One corrected near its end - Meet
    rewrites its last words as it hears more - keeps most of its opening and counts
    as all of `before`. One with words rewritten anywhere - "I walk away" heard
    again as "I'll walk away" - still holds most of `before` in order up to its
    end, and is cut where that end now is. One that lost its opening, as a long
    row scrolls, is placed by the end of `before` it now starts with.
    """
    if not before:
        return 0
    if after[: len(before)] == before:
        return len(before)
    shared = next(
        (at for at, (left, right) in enumerate(zip(before, after, strict=False)) if left != right),
        min(len(before), len(after)),
    )
    if shared >= 2 and shared >= 0.6 * len(before):
        return min(len(before), len(after))
    rewritten = _rewritten(before, after)
    if rewritten:
        return rewritten
    for overlap in range(min(len(before), len(after)), _OVERLAP_WORDS - 1, -1):
        if before[-overlap:] == after[:overlap]:
            return overlap
        # Scrolled, and its last released word corrected as Meet heard more.
        if overlap > _OVERLAP_WORDS and before[-overlap:-1] == after[: overlap - 1]:
            return overlap
    return 0


def _rewritten(before: list[str], after: list[str]) -> int:
    """Where `before` ends in `after` once Meet rewrote some of its words; 0 when it does not."""
    blocks = [
        block
        for block in SequenceMatcher(None, before, after, autojunk=False).get_matching_blocks()
        if block.size
    ]
    if not blocks:
        return 0
    first, last = blocks[0], blocks[-1]
    unmatched_tail = len(before) - (last.a + last.size)
    if sum(block.size for block in blocks) < max(2, 0.6 * len(before)) or unmatched_tail > 1:
        return 0
    # A rewrite starts where `before` did and stays about as long. A new sentence that
    # merely shares a few of a short line's words - "I think so" in "Yes, I think we
    # should go with option B, so let's decide" - is not one, and placing it as one
    # would drop the words between them.
    spread = last.b + last.size - first.b
    if first.b > _REWRITE_LEAD or spread > len(before) + max(_REWRITE_LEAD, len(before) // 2):
        return 0
    return min(len(after), last.b + last.size + unmatched_tail)


@dataclass
class _Row:
    """One caption row on the page, and how much of it is already in the transcript."""

    speaker: str
    text: str = ""
    words: list[str] = field(default_factory=list)
    released: list[str] = field(default_factory=list)
    since: float | None = None
    """When the words not yet released first showed; `None` while there are none."""
    changed: float = 0.0
    seen: float = 0.0


@dataclass
class CaptionBuffer:
    """Turns the caption observer's reports into settled transcript lines.

    The observer names each caption row it reports, and Meet rewrites a row as it
    hears more: `hello` becomes `hello how are you`, then `Hello, how are you?`,
    and a speaker who goes on grows the same row. A row's new words are held
    until it has not changed for `settle_seconds`, or has held them for
    `hold_seconds` while its speaker kept talking, or until :meth:`flush`; only
    words past what the row already released are released again. Rows are kept
    apart, so two people taking turns, or one person saying the same thing
    twice, each make their own lines.
    """

    settle_seconds: float = 4.0
    hold_seconds: float = 30.0
    forget_seconds: float = 600.0
    """A row that has released everything and not been reported for this long is gone from the page."""
    _rows: dict[str, _Row] = field(default_factory=dict)

    def add(self, row: str, speaker: str, text: str, now: float) -> list[CaptionLine]:
        text = text.strip()
        words = _words(text)
        if not words:
            return []
        speaker = speaker.strip()[:200]
        held = self._rows.get(row)
        if held is None:
            held = self._rows[row] = _Row(speaker or "Unknown")
        held.seen = now
        if held.words[: len(words)] == words and len(words) < len(held.words):
            # An older, shorter snapshot of the row reported late.
            return []
        released: list[CaptionLine] = []
        if held.since is not None and _cut(held.words, words) == 0:
            # The row now says something unrelated: what it held was a sentence of its own.
            released = self._release([held])
            held.released = []
        if speaker:
            held.speaker = speaker
        if text != held.text:
            held.text, held.words, held.changed = text, words, now
        if held.since is None and _cut(held.released, words) < len(words):
            held.since = now
        return released

    def due(self, now: float) -> list[CaptionLine]:
        """Lines whose row went quiet, or has been holding them long enough."""
        ready = [
            held
            for held in self._rows.values()
            if held.since is not None
            and (now - held.changed >= self.settle_seconds or now - held.since >= self.hold_seconds)
        ]
        lines = self._release(ready)
        for key in [
            key
            for key, held in self._rows.items()
            if held.since is None and now - held.seen >= self.forget_seconds
        ]:
            del self._rows[key]
        return lines

    def flush(self) -> list[CaptionLine]:
        return self._release([held for held in self._rows.values() if held.since is not None])

    def _release(self, rows: list[_Row]) -> list[CaptionLine]:
        lines = []
        for held in sorted(rows, key=lambda row: row.since or 0.0):
            cut = _cut(held.released, held.words)
            said = _after_words(held.text, cut).strip() if cut else held.text
            if said:
                spoken = datetime.fromtimestamp(held.since or held.changed, UTC)
                lines.append(CaptionLine(held.speaker, said, spoken))
            held.released, held.since = held.words, None
        return lines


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
    _named: bool = False
    _language_applied: bool = False
    """Meet asked for a guest name, so the bot is a guest even with a sign-in."""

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
        if outcome.reason is not MeetingLeaveReason.PAGE_CLOSED:
            with contextlib.suppress(PageGone):
                # What was said since the last read, then leave: a courtesy to the
                # others in the call, since the browser ends either way.
                await self._read_captions(self.clock())
                await self.page.evaluate(_LEAVE_JS)
        self._unsent.extend(self.buffer.flush())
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

    async def _count(self, target: _Target) -> int:
        count = await self.page.evaluate(target.script(count=True))
        return count if isinstance(count, int) and not isinstance(count, bool) else 0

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
        """Turn the camera and microphone off where Meet offers to; never turns one on.

        With no such device in the sandbox, the press opens a "not found" notice
        whose next outside click only closes it, so the notice is closed here and
        the click after this one reaches its button.
        """
        for device in (_CAMERA_ON, _MICROPHONE_ON):
            if await self._press(device):
                await self._press(_CLOSE_NOTICE)

    async def _join(self, deadline: float) -> bool:
        """Name the guest and press Join, Ask to join or Join here too. True when it must wait.

        Meet renders the pre-join buttons late, so this polls until `deadline`
        rather than looking once. Meet may first offer to sign in or *Continue as
        guest*; the bot continues as a guest. `Switch here` is never pressed: it
        moves the call away from another session of the same account.
        """
        named = False
        while True:
            await self._deny_devices_dialog()
            if not named:
                await self._press(_CONTINUE_AS_GUEST)
                field_at = await self._find(_NAME_FIELD, scroll=True)
                if field_at is not None:
                    await self.page.replace_text(*field_at, self.settings.guest_name)
                    named = self._named = True
            for target, waits in ((_JOIN_NOW, False), (_ASK_TO_JOIN, True)):
                if await self._shown(target):
                    await self._mute()
                    if await self._pressed(target):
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
                return await self._pressed(target)
        return False

    async def _pressed(self, target: _Target) -> bool:
        """Press a join button and say whether it went.

        A click while Meet still animates the button in - the menu that holds
        `Join here too` - can miss it, and the bot would then wait for a call it
        never asked to join. A button still there after the press was missed.
        """
        if not await self._press(target):
            return False
        await self.sleep(_PRESSED_SECONDS)
        return not await self._shown(target)

    async def _attend(self, started: float) -> BotOutcome:
        """Wait for admission, keep captions on, read them, and decide when to leave."""
        settings = self.settings
        deadline = started + settings.max_seconds
        lobby_deadline = started + settings.lobby_timeout_seconds
        in_call = captions_on = False
        language = settings.caption_language or ""
        language_attempts = 0
        others_seen = captions_lost = False
        alone_since: float | None = None
        heard: float | None = None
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
                company = await self._company()
                if company:
                    others_seen, alone_since = True, None
                elif company is False and others_seen:
                    alone_since = alone_since or now
                    if now - alone_since >= ALONE_GRACE_SECONDS:
                        return BotOutcome(MeetingLeaveReason.ALONE)
            if not in_call and now - last_probe >= _PROBE_SECONDS:
                last_probe = now
                if not await self._shown(_LOBBY) and await self.page.evaluate(_ADMITTED_JS) is True:
                    await self._mute()
                    in_call = True
                    await self.sink.admitted(as_account=settings.signed_in and not self._named)
                    await self.sink.noticed(sent=await self._post_notice())
                elif now >= lobby_deadline:
                    return BotOutcome(
                        MeetingLeaveReason.LOBBY_TIMEOUT,
                        f"Nobody let the bot in within {settings.lobby_timeout_seconds} seconds.",
                    )
                elif await self.page.evaluate(_DENIED_JS) is True:
                    return BotOutcome(
                        MeetingLeaveReason.DENIED,
                        SIGNED_IN_REFUSED if settings.signed_in else GUEST_REFUSED,
                    )
            if in_call and now - last_captions >= _CAPTIONS_SECONDS:
                last_captions = now
                if not captions_on or language:
                    captions_on, language, language_attempts = await self._captions(
                        language, language_attempts
                    )
                elif not await self._captioning():
                    # Turned off in the call, or gone from the page: nothing is transcribed
                    # until they are back, and the quiet meanwhile is not the call's.
                    heard = None
                    if not captions_lost:
                        captions_lost = True
                        await self.sink.captions(on=False, language_applied=self._language_applied)
                    await self._turn_captions_on()
                elif captions_lost:
                    captions_lost = False
                    await self.sink.captions(on=True, language_applied=self._language_applied)
            if await self._read_captions(now) or (captions_on and heard is None):
                heard = now
            if heard is not None and now - heard >= SILENCE_SECONDS:
                return BotOutcome(MeetingLeaveReason.SILENT)
            if now - last_beat >= _BEAT_SECONDS:
                last_beat = now
                if await self.sink.beat(self._take_unsent()):
                    return BotOutcome(MeetingLeaveReason.REQUESTED)
            await self.sleep(_TICK_SECONDS)

    async def _post_notice(self) -> bool:
        """Write the transcription notice in the call's chat; true once Meet shows it there.

        Participants are told by text, since the bot never speaks, and a signed-in
        bot shows the member's name rather than its own. A host who turned chat
        off leaves the field disabled or missing, and the notice is then reported
        unsent rather than assumed. The chat panel is closed again, so the
        captions panel has the side of the page.
        """
        notice = notice_text(self.settings.guest_name)
        posted = _text(f"^\\s*{re.escape(notice)}\\s*$")
        if not await self._shown(_CHAT_BOX):
            await self._press(_CLOSE_NOTICE)
            if not await self._press(_CHAT_PANEL) or not await self._wait_for(_CHAT_BOX):
                return False
        box = await self._find(_CHAT_BOX, scroll=True)
        if box is None:
            return False
        # The same words may already be in the chat - this bot sent into the call
        # before, or another one with the same name - so only one more counts.
        earlier = await self._count(posted)
        await self.page.replace_text(*box, notice)
        sent = await self._press(_SEND) and await self._wait_for_more(posted, earlier)
        await self._press(_CHAT_OPEN)
        return sent

    async def _captions(self, language: str, attempts: int) -> tuple[bool, str, int]:
        """Turn captions on, then pick the caption language. Returns `(on, language left, attempts)`.

        The toggle is pressed only while captions are off, so a check never turns
        them off again. A language Meet would not take after a few tries is given
        up, and Meet's current one is kept.
        """
        if not await self._captioning():
            await self._turn_captions_on()
            return False, language, attempts
        if not language:
            await self.sink.captions(on=True, language_applied=False)
            return True, "", attempts
        attempts += 1
        applied = await self._pick_language(language)
        if applied or attempts >= _LANGUAGE_ATTEMPTS:
            await self.page.evaluate(_OBSERVER_JS)
            self._language_applied = applied
            await self.sink.captions(on=True, language_applied=applied)
            return True, "", attempts
        return True, language, attempts

    async def _captioning(self) -> bool:
        for target in _CAPTIONS_SHOWING:
            if await self._shown(target):
                return True
        return False

    async def _turn_captions_on(self) -> None:
        """Press the captions toggle, opening Meet's captions panel first when it is closed.

        Meet keeps the toggle in its "Captions and translation" panel, where an
        older toolbar had it on the bar. A toggle that has not appeared yet is
        left to the next check, which finds the panel open and presses it then:
        pressing the panel's button again would close it. A notice still open -
        "Microphone not found" can come back after the bot muted - would take
        the click, so it is closed first.
        """
        await self._press(_CLOSE_NOTICE)
        if await self._press(_TURN_CAPTIONS_ON):
            return
        if await self._press(_CAPTIONS_PANEL) and await self._wait_for(_TURN_CAPTIONS_ON):
            await self._press(_TURN_CAPTIONS_ON)

    async def _pick_language(self, language: str) -> bool:
        """Choose `language` in Meet's caption language box; true once the box shows it."""
        chosen = _language_chosen(language)
        if await self._shown(chosen):
            return True
        option = _language_option(language)
        if not await self._shown(option):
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
        return await self._press(option) and await self._wait_for(chosen)

    async def _wait_for(self, target: _Target, seconds: float = 2.0) -> bool:
        until = self.clock() + seconds
        while True:
            if await self._shown(target):
                return True
            if self.clock() >= until:
                return False
            await self.sleep(0.25)

    async def _wait_for_more(self, target: _Target, than: int) -> bool:
        until = self.clock() + _NOTICE_SECONDS
        while True:
            if await self._count(target) > than:
                return True
            if self.clock() >= until:
                return False
            await self.sleep(0.25)

    async def _company(self) -> bool | None:
        """Whether anyone else is in the call; `None` when Meet does not say.

        False when Meet says the bot is the only one here or its People button counts
        one, true when it counts more. A count Meet has not drawn yet is no evidence
        that anybody came, so it never starts the countdown to leaving alone.
        """
        if await self._shown(_ALONE):
            return False
        count = await self.page.evaluate(_PEOPLE_JS)
        if isinstance(count, bool) or not isinstance(count, int):
            return None
        if count == 1:
            return False
        return True if count > 1 else None

    async def _out_of_call(self) -> MeetingLeaveReason | None:
        if await self.page.evaluate(_IN_CALL_JS) is True:
            return None
        if await self._shown(_REMOVED):
            return MeetingLeaveReason.REMOVED
        if await self._shown(_CALL_ENDED) or await self._shown(_RETURN_HOME):
            return MeetingLeaveReason.CALL_ENDED
        return None

    async def _read_captions(self, now: float) -> bool:
        """Take what the observer reported into the buffer; true when it reported any caption."""
        heard = False
        queued = await self.page.evaluate(_DRAIN_JS)
        for entry in queued if isinstance(queued, list) else ():
            if isinstance(entry, dict):
                row, speaker, text = entry.get("row"), entry.get("speaker"), entry.get("text")
                if isinstance(row, str) and isinstance(speaker, str) and isinstance(text, str):
                    heard = True
                    self._unsent.extend(self.buffer.add(row, speaker, text, now))
        self._unsent.extend(self.buffer.due(now))
        return heard

    def _take_unsent(self) -> list[CaptionLine]:
        lines, self._unsent = self._unsent, []
        return lines
