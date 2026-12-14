"""What every meeting bot shares: the page it drives, how it reports, its caption buffer and its stay.

A platform's bot - :class:`~app.services.meetings.google_meet.GoogleMeetBot`,
:class:`~app.services.meetings.teams.TeamsBot` - says how to join its call and
read its page; :class:`MeetingBot` decides when it is in, when to turn captions
back on and when to leave, the same way on every platform. Nothing here touches
the database; :class:`MeetingSink` is how a run reports, and how it learns that
someone asked it to leave.

The stay and the reasons to leave are ported from the Hermes Agent `google-meet`
plugin (MIT, Nous Research); see :mod:`app.services.meetings.google_meet` for
the notice. The caption buffer is this project's own: Hermes drops only exact repeats.
"""

import contextlib
import json
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import ClassVar, Protocol
from uuid import UUID

import anyio

from app.db.models.meeting import MeetingLeaveReason
from app.services.meetings import _audio
from app.services.meetings._audio import AudioClip
from app.services.meetings._camera import BotStatus, status_js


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


class _LeaveRequested(Exception):
    """A leave was asked for before the bot pressed a join button."""


@dataclass(frozen=True)
class CaptionLine:
    speaker: str
    text: str
    spoken_at: datetime


@dataclass(frozen=True)
class ChatMessage:
    """Something written in the call's chat; `sender` when the page names who wrote it."""

    sender: str | None
    text: str


@dataclass(frozen=True)
class Reply:
    """What the bot writes in the chat in answer to the question `id`."""

    id: UUID
    text: str


@dataclass(frozen=True)
class ChatTurn:
    """What the sink hands back for the chat: the replies due, and whether a question is still open."""

    replies: list[Reply]
    waiting: bool


class MeetingSink(Protocol):
    """Where a run reports. Each call is its own short transaction."""

    async def waiting(self) -> None:
        """The bot asked to join and waits for the host."""
        ...

    async def admitted(self, *, as_account: bool) -> None:
        """Let in; `as_account` when the call showed the organization account."""
        ...

    async def captions(self, *, on: bool, language_applied: bool) -> None: ...

    async def noticed(self, *, sent: bool) -> None:
        """Whether the call's chat shows the bot's transcription notice."""
        ...

    async def beat(self, lines: list[CaptionLine]) -> bool:
        """Store `lines`, stamp the heartbeat, and say whether the bot was asked to leave."""
        ...

    async def recorded(self, clips: list[AudioClip], *, captioned: bool) -> None:
        """Keep recorded segments; `captioned` when the call showed captions while they were recorded."""
        ...

    async def chat(self, messages: list[ChatMessage]) -> ChatTurn:
        """Keep what was written in the chat, and hand back the replies due in it."""
        ...

    async def replied(self, reply: Reply, *, said: str | None) -> None:
        """The bot wrote `reply` in the chat as `said` - one line, cut to the chat's limit -
        or, with `None`, could not."""
        ...


@dataclass(frozen=True)
class BotSettings:
    url: str
    guest_name: str
    max_seconds: int
    lobby_timeout_seconds: int
    caption_language: str | None
    signed_in: bool = False
    """A bot sent as the organization must stop if Meet offers a guest login."""
    audio_days: int | None = None
    """How many days the call's audio is kept, when the bot records it; `None` when it does not."""
    answers_chat: bool = False
    """Questions asked of the bot in the chat are answered there, so the chat stays open."""
    avatar: bool = False
    """The tab's camera is the agent's animated avatar: the bot keeps it on and tells it what it does."""


NO_CHAT_NOTICE_ERROR = (
    "The bot's transcription notice did not appear in the call's chat - the host may have turned "
    "chat off - so it left without transcribing. If chat is on, "
    "send it again; otherwise ask the host to allow chat messages first."
)


@dataclass(frozen=True)
class BotOutcome:
    reason: MeetingLeaveReason
    error: str | None = None


DRAIN_JS = "window.__agenticosMeetDrain ? window.__agenticosMeetDrain() : null"
"""What every platform's caption observer queued since the last read; null in a document without one."""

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
      if (parent && spec.exclude && parent.closest(spec.exclude)) continue;
      if (re.test(node.nodeValue || '') && parent && shown(parent)) {
        found = found || parent;
        count += 1;
        if (!spec.count) break;
      }
    }
  } else {
    for (const el of document.querySelectorAll(spec.css)) {
      const name = (el.getAttribute('aria-label') || el.innerText || el.textContent || '').trim();
      if (shown(el) && re.test(name) && (!spec.filled || (el.value || '').trim() !== '')) {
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

BUTTON = 'button, [role="button"]'

_CHAT_JS = r"""
((spec) => {
  // A message drawn again is a new element: its id says it was read. Without one, who
  // wrote what and how many times it is shown so far does, so the same question asked
  // again later is a message of its own. The id goes to the bot too, which remembers it
  // past a reload of the page, when what this script remembered is gone.
  const shownNow = () => {
    const times = new Map();
    const messages = [];
    for (const el of document.querySelectorAll(spec.message)) {
      if (spec.box && el.closest(spec.box)) continue;
      const group = spec.group ? el.closest(spec.group) : null;
      const named = group && spec.sender ? group.querySelector(spec.sender) : null;
      const sender = named ? named.innerText || named.textContent || '' : '';
      const text = el.innerText || el.textContent || '';
      const id = spec.key ? el.getAttribute(spec.key) : null;
      let key = id;
      if (!key) {
        const said = sender + '\u0000' + text;
        const n = (times.get(said) || 0) + 1;
        times.set(said, n);
        key = said + '\u0000' + n;
      }
      messages.push({key, id, sender, text});
    }
    return messages;
  };
  if (!window.__agenticosChat) {
    // What the chat held before the bot first read it was not asked of the bot.
    const seen = new Set(shownNow().map((message) => message.key));
    const queue = [];
    window.__agenticosChat = () => {
      for (const message of shownNow()) {
        if (seen.has(message.key)) continue;
        seen.add(message.key);
        queue.push({id: message.id, sender: message.sender, text: message.text});
      }
      return queue.splice(0);
    };
  }
  return window.__agenticosChat();
})(%s)
"""

CHAT_TEXT_CHARS = 2000
"""The most of one chat message that is kept."""


@dataclass(frozen=True)
class Target:
    """Something on the page: elements matching `css` whose name matches `pattern`, or, with
    `text`, visible text matching `pattern` outside `exclude` - where the call shows what
    people said, so that someone saying "you left the meeting" never ends the bot's visit."""

    css: str = ""
    pattern: str = ".*"
    text: bool = False
    exclude: str = ""

    def script(self, *, scroll: bool = False, count: bool = False, filled: bool = False) -> str:
        """The finder for this target; with `filled`, only a field that holds some text."""
        spec = {
            "css": self.css,
            "pattern": self.pattern,
            "text": self.text,
            "exclude": self.exclude,
            "scroll": scroll,
            "count": count,
            "filled": filled,
        }
        return _FIND_JS % json.dumps(spec)


def button(label: str) -> Target:
    return Target(css=BUTTON, pattern=label)


def enabled_button(label: str) -> Target:
    """A button named `label` that a press would reach: not disabled, as a chat's Send is while its field is empty."""
    return Target(
        css='button:not([disabled]):not([aria-disabled="true"]), [role="button"]:not([aria-disabled="true"])',
        pattern=label,
    )


ALONE_GRACE_SECONDS = 120.0
"""Everyone else gone this long ends the meeting for the bot; a brief drop-out does not."""

SILENCE_SECONDS = 900.0
"""No caption for this long, once captions are on, ends the meeting for the bot.

A call's people count includes other notetakers, which never speak: a call left
to them never counts one, but it goes quiet."""

GONE_SECONDS = 60.0
"""The call's page showing neither the call nor a way it ended for this long means the bot is out.

A blank or error page in the bot's tab says nothing a probe recognizes, and without
this the bot would heartbeat in no call until its stay ran out."""

TICK_SECONDS = 1.0
PROBE_SECONDS = 3.0
CAPTIONS_SECONDS = 5.0
BEAT_SECONDS = 5.0
JOIN_SECONDS = 30.0
PRESSED_SECONDS = 1.0
NOTICE_SECONDS = 5.0


_UNSPACED = (
    "CJK ",
    "HIRAGANA",
    "KATAKANA",
    "HALFWIDTH KATAKANA",
    "THAI",
    "LAO",
    "KHMER",
    "MYANMAR",
)
"""Scripts written without spaces between words, by the start of their characters' names."""


def _alone(char: str) -> bool:
    """A character of a script with no spaces between its words, which counts as a word of its own.

    Without this, "你好" growing into "你好世界" would be one word becoming another,
    and every update of a growing Chinese or Japanese row a new sentence.
    """
    return unicodedata.name(char, "").startswith(_UNSPACED)


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(
        f" {ch} " if _alone(ch) else ch if ch.isalnum() else " " for ch in folded
    ).split()


def _after_words(text: str, count: int) -> str:
    """`text` from its `count`+1-th word on, as the call wrote it; empty when it has no more."""
    seen, in_word = 0, False
    for at, char in enumerate(text):
        for part in unicodedata.normalize("NFKC", char):
            alone = _alone(part)
            starts = alone or (part.isalnum() and not in_word)
            if starts:
                if seen == count:
                    return text[at:]
                seen += 1
            in_word = part.isalnum() and not alone
    return ""


_OVERLAP_WORDS = 3
"""The fewest words a scrolled row must still share with what it said before."""

_REWRITE_LEAD = 2
"""The most words a rewrite may add before, and beyond, what the row said."""


def cut(before: list[str], after: list[str]) -> int:
    """How many of `after`'s words were already in `before`; 0 when `after` is something new.

    `after` grown from `before` keeps all of them. One corrected near its end - a
    call rewrites its last words as it hears more - keeps most of its opening and
    counts as all of `before`. One with words rewritten anywhere - "I walk away"
    heard again as "I'll walk away" - still holds most of `before` in order up to
    its end, and is cut where that end now is. One that lost its opening, as a
    long row scrolls, is placed by the end of `before` it now starts with.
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
        # Scrolled, and its last released word corrected as the call heard more.
        if overlap > _OVERLAP_WORDS and before[-overlap:-1] == after[: overlap - 1]:
            return overlap
    return 0


def _rewritten(before: list[str], after: list[str]) -> int:
    """Where `before` ends in `after` once the call rewrote some of its words; 0 when it does not."""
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
    named: bool = False
    """The call has named who speaks in this row, rather than the bot's `Unknown`."""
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

    The observer names each caption row it reports, and the call rewrites a row
    as it hears more: `hello` becomes `hello how are you`, then `Hello, how are
    you?`, and a speaker who goes on grows the same row. A row's new words are
    held until it has not changed for `settle_seconds`, or has held them for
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
            held = self._rows[row] = _Row(speaker or "Unknown", named=bool(speaker))
        held.seen = now
        # The call reuses a row for whoever speaks next, so their words are new even
        # when they repeat what the row said before.
        handed_over = bool(speaker) and held.named and speaker != held.speaker
        if not handed_over and held.words[: len(words)] == words and len(words) < len(held.words):
            # An older, shorter snapshot of the row reported late.
            return []
        released: list[CaptionLine] = []
        if held.since is not None and (handed_over or cut(held.words, words) == 0):
            # The row now says something unrelated: what it held was a sentence of its own.
            released = self._release([held])
        if handed_over or released:
            held.released = []
        if speaker:
            held.speaker, held.named = speaker, True
        if text != held.text or handed_over:
            held.text, held.words, held.changed = text, words, now
        if held.since is None and cut(held.released, words) < len(words):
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
            at = cut(held.released, held.words)
            said = _after_words(held.text, at).strip() if at else held.text
            if said:
                spoken = datetime.fromtimestamp(held.since or held.changed, UTC)
                lines.append(CaptionLine(held.speaker, said, spoken))
            held.released, held.since = held.words, None
        return lines


@dataclass(frozen=True)
class Chat:
    """Where a platform keeps its in-call chat, for the transcription notice."""

    panel: Target
    """The toolbar button that opens the chat."""
    opened: Target
    """That button while the chat is open, which pressing closes."""
    box: Target
    """The message field: missing or disabled when the host turned chat off."""
    send: Target
    message: str = ""
    """The text of one message in the chat's list, which the bot reads only when it answers there."""
    group: str = ""
    """What holds a message with the name of whoever wrote it."""
    sender: str = ""
    """That name, inside :attr:`group`."""
    key: str = ""
    """An attribute naming a message for good, so one drawn again is not read twice."""
    limit: int = 500
    """The most characters one message may carry."""

    def reader(self) -> str:
        """Reads the messages written since the last read; the first read only marks what is there."""
        spec = {
            "message": self.message,
            "group": self.group,
            "sender": self.sender,
            "key": self.key,
            "box": self.box.css,
        }
        return _CHAT_JS % json.dumps(spec)


def chat_messages(raw: object, *, mine: set[str], heard: set[str]) -> list[ChatMessage]:
    """The messages a chat reader returned, without those the bot wrote itself.

    A message the platform names by an id is handed on once: `heard` holds the ids
    already handed on, and gains the new ones. After a reload the page's own memory is
    gone, so history drawn late would otherwise come back as new questions.
    """
    if not isinstance(raw, list):
        return []
    messages: list[ChatMessage] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text, sender, key = item.get("text"), item.get("sender"), item.get("id")
        said = " ".join(text.split())[:CHAT_TEXT_CHARS] if isinstance(text, str) else ""
        if not said or said in mine:
            continue
        if isinstance(key, str) and key:
            if key in heard:
                continue
            heard.add(key)
        name = " ".join(sender.split())[:200] if isinstance(sender, str) else ""
        messages.append(ChatMessage(name or None, said))
    return messages


def chat_text(text: str, limit: int) -> str:
    """`text` as one chat message: on one line, and cut to what the chat takes."""
    said = " ".join(text.split())
    return said if len(said) <= limit else said[: limit - 1].rstrip() + "…"


def notice_text(
    guest_name: str, platform: str, audio_days: int | None = None, *, answers: bool = False
) -> str:
    """What the bot writes in the call's chat once it is let in.

    Sent whole, never split: with the longest guest name and retention a member
    may set, it stays within the 500 characters a call's chat takes.
    """
    if audio_days is None:
        source = f"from {platform}'s live captions for the person who sent me. I don't record audio"
    else:
        source = (
            f"for the person who sent me, from {platform}'s live captions and an audio "
            f"recording kept {audio_days} days only to transcribe it. I never share it"
        )
    asking = f" To ask me, write @{guest_name} here; everyone reads my answer." if answers else ""
    return (
        f"{guest_name}: this call is being transcribed {source} and I won't speak. "
        f"If you object, ask them or the host to remove me.{asking}"
    )


@dataclass
class MeetingBot:
    """One attendance. :meth:`run` returns why it left; it never raises for the call's reasons.

    A platform supplies the steps marked as its own below; the stay - when it is
    in, when captions are turned back on, the notice, and every reason to leave -
    is decided here.
    """

    page: MeetPage
    settings: BotSettings
    sink: MeetingSink
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep
    buffer: CaptionBuffer = field(default_factory=CaptionBuffer)
    _unsent: list[CaptionLine] = field(default_factory=list)
    _named: bool = False
    """The call asked the bot for a guest name."""
    _asked: bool = False
    """A join button took a press: the bot asked to join, so a wait after it is the host's."""
    _language_applied: bool = False
    _gone_since: float | None = None
    """When the page stopped showing the call without saying how it ended."""
    _stop_read_at: float = float("-inf")
    _observing: bool = False
    """The caption observer was installed, so a document without it was reloaded under the bot."""
    _recording: bool = False
    """The page started recording the call's audio."""
    _announced: bool = False
    """The call was told in its chat that it is transcribed; nothing heard before is kept."""
    _captioned: bool = False
    """Captions were showing at the last check."""
    _caption_gap: bool = False
    """A check since the last drained audio found no captions, so that audio needs hearing."""
    _conversing: bool = False
    """The notice is up and the bot answers in the chat, so it reads the chat each beat."""
    _said: set[str] = field(default_factory=set)
    # The ids of the chat messages handed to the sink, kept across reloads of the page.
    _heard: set[str] = field(default_factory=set)
    """What the bot wrote in the chat, which it never reads back as a question."""
    _status: BotStatus = BotStatus.WAITING
    """What the avatar last showed; it starts out waiting to be let in."""

    platform_name: ClassVar[str]
    """How participants know the platform, in the chat notice."""
    observer_js: ClassVar[str]
    """Installs the caption observer that :data:`DRAIN_JS` reads."""
    leave_js: ClassVar[str]
    admitted_js: ClassVar[str]
    """True once the page is the call itself."""
    denied_js: ClassVar[str]
    """True for a refusal, "unanswered" when the platform closed the lobby without an answer."""
    in_call_js: ClassVar[str]
    """Whether the in-call toolbar is there, hidden or not: while it is, the bot is in the call."""
    people_js: ClassVar[str]
    """How many people the call counts, the bot included; `null` when it shows no count."""
    said: ClassVar[str]
    """Where the call shows what people said, which a probe for its own words never reads:
    someone saying "you left the meeting" must not end the bot's visit."""
    lobby: ClassVar[Target]
    """The call's words for waiting to be let in."""
    alone: ClassVar[Target]
    """The call's words for nobody else being in it."""
    removed: ClassVar[Target]
    ended: ClassVar[tuple[Target, ...]]
    """What the page shows once the call is over for the bot."""
    captions_showing: ClassVar[tuple[Target, ...]]
    """Any of these shown means captions are on."""
    chat: ClassVar[Chat]

    def start_url(self) -> str:
        return self.settings.url

    def observes_from_start(self) -> bool:
        """Whether captions are read from admission on, rather than once a language is picked."""
        return True

    async def _join(self, deadline: float) -> bool | BotOutcome:
        """The platform's pre-join steps until it asked to join. True when it must wait to be let in."""
        raise NotImplementedError

    def _refused(self) -> str:
        """Why the call refused the bot, for the member."""
        raise NotImplementedError

    async def _mute(self) -> None:
        """Turn the microphone off, and the camera off unless it shows the agent's avatar."""
        raise NotImplementedError

    async def _turn_captions_on(self) -> None:
        raise NotImplementedError

    async def _dismiss(self) -> None:
        """Close a notice the call laid over the page, so the next click reaches its target."""

    async def _captions(self, language: str, attempts: int) -> tuple[bool, str, int]:
        """Turn captions on. Returns `(on, language left to pick, attempts at picking it)`.

        The toggle is pressed only while captions are off, so a check never turns
        them off again. A platform that picks a caption language overrides this.
        """
        if not await self._captioning():
            await self._turn_captions_on()
            return False, language, attempts
        await self.sink.captions(on=True, language_applied=False)
        return True, "", attempts

    async def _captioning(self) -> bool:
        for target in self.captions_showing:
            if await self._shown(target):
                return True
        return False

    async def _company(self) -> bool | None:
        """Whether anyone else is in the call; `None` when the call does not say.

        False when the call says the bot is alone or counts one, true when it
        counts more. A count the call has not drawn yet is no evidence that
        anybody came, so it never starts the countdown to leaving alone.
        """
        # What people wrote in the chat is theirs, not the call saying who is left.
        if await self._shown(self._outside_chat(self.alone)):
            return False
        count = await self.page.evaluate(self.people_js)
        if isinstance(count, bool) or not isinstance(count, int):
            return None
        if count == 1:
            return False
        return True if count > 1 else None

    def _outside_chat(self, target: Target) -> Target:
        """`target`, not looked for in what people wrote in the chat."""
        if not target.text or not self.chat.message:
            return target
        exclude = ", ".join(css for css in (target.exclude, self.chat.message) if css)
        return replace(target, exclude=exclude)

    async def _out_of_call(self, now: float) -> MeetingLeaveReason | None:
        """Why the bot is no longer in the call; `None` while it is, or the page does not say yet."""
        if await self.page.evaluate(self.in_call_js) is True:
            self._gone_since = None
            return None
        if await self._shown(self.removed):
            return MeetingLeaveReason.REMOVED
        for target in self.ended:
            if await self._shown(target):
                return MeetingLeaveReason.CALL_ENDED
        if self._gone_since is None:
            self._gone_since = now
        if now - self._gone_since >= GONE_SECONDS:
            return MeetingLeaveReason.PAGE_CLOSED
        return None

    async def run(self) -> BotOutcome:
        started = self.clock()
        try:
            await self.page.navigate(self.start_url())
            # Asked to leave while the browser opened or while it looks for a join
            # button: the bot never asks to join.
            try:
                await self._leave_if_requested()
                asked_to_wait = await self._join(started + JOIN_SECONDS)
            except _LeaveRequested:
                return BotOutcome(MeetingLeaveReason.REQUESTED)
            if isinstance(asked_to_wait, BotOutcome):
                return asked_to_wait
            if asked_to_wait:
                await self.sink.waiting()
            if self.observes_from_start():
                await self._observe()
            outcome = await self._attend(started, waiting=asked_to_wait)
        except PageGone:
            outcome = BotOutcome(MeetingLeaveReason.PAGE_CLOSED)
        # Nobody in the call was told it is transcribed, so nothing heard is kept.
        unannounced = not self._announced
        audio: list[AudioClip] = []
        if outcome.reason is not MeetingLeaveReason.PAGE_CLOSED:
            with contextlib.suppress(PageGone):
                # What was said since the last read, then leave: a courtesy to the
                # others in the call, since the browser ends either way.
                if not unannounced:
                    await self._read_captions(self.clock())
                if self._recording:
                    audio = _audio.clips(await self.page.evaluate(_audio.STOP_JS))
                await self.page.evaluate(self.leave_js)
        if audio:
            await self.sink.recorded(audio, captioned=self._drained_captioned())
        held = self.buffer.flush()
        if unannounced:
            self._unsent.clear()
        else:
            self._unsent.extend(held)
        await self.sink.beat(self._take_unsent())
        return outcome

    async def _stop_requested(self) -> bool:
        """Whether a leave was asked for, read at most once a beat before the bot is in the call."""
        now = self.clock()
        if now - self._stop_read_at < BEAT_SECONDS:
            return False
        self._stop_read_at = now
        return await self.sink.beat([])

    async def _leave_if_requested(self) -> None:
        """Raise before a join press when a leave was asked for meanwhile."""
        if await self._stop_requested():
            raise _LeaveRequested

    async def _find(
        self, target: Target, *, scroll: bool = False, filled: bool = False
    ) -> tuple[float, float] | None:
        found = await self.page.evaluate(target.script(scroll=scroll, filled=filled))
        if not isinstance(found, dict):
            return None
        x, y = found.get("x"), found.get("y")
        if not isinstance(x, int | float) or not isinstance(y, int | float):
            return None
        return float(x), float(y)

    async def _shown(self, target: Target) -> bool:
        return await self._find(target) is not None

    async def _count(self, target: Target) -> int:
        count = await self.page.evaluate(target.script(count=True))
        return count if isinstance(count, int) and not isinstance(count, bool) else 0

    async def _press(self, target: Target) -> bool:
        point = await self._find(target, scroll=True)
        if point is None:
            return False
        await self.page.click(*point)
        return True

    async def _pressed(self, target: Target) -> bool:
        """Press a join button and say whether it went.

        A click while the page still animates the button in can miss it, and the
        bot would then wait for a call it never asked to join. A button still there
        after the press was missed.
        """
        if not await self._press(target):
            return False
        await self.sleep(PRESSED_SECONDS)
        if await self._shown(target):
            return False
        self._asked = True
        return True

    async def _give_name(self, name_field: Target) -> bool:
        """Type the guest name into `name_field`; true once the field holds a name.

        A pre-join page can draw its field before the field takes typing, as Meet
        does, so the bot reads what the field holds instead of trusting that it typed.
        """
        if await self._find(name_field, filled=True) is not None:
            return True
        field_at = await self._find(name_field, scroll=True)
        if field_at is None:
            return False
        self._named = True
        await self.page.replace_text(*field_at, self.settings.guest_name)
        return await self._find(name_field, filled=True) is not None

    async def _attend(self, started: float, *, waiting: bool) -> BotOutcome:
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
                if in_call:
                    return BotOutcome(MeetingLeaveReason.DURATION)
                return BotOutcome(
                    MeetingLeaveReason.LOBBY_TIMEOUT,
                    "The bot's whole stay ran out before anyone let it in.",
                )
            if in_call and now - last_probe >= PROBE_SECONDS:
                last_probe = now
                left = await self._out_of_call(now)
                if left is not None:
                    return BotOutcome(left)
                company = await self._company()
                if company:
                    others_seen, alone_since = True, None
                elif company is False and others_seen:
                    alone_since = alone_since or now
                    if now - alone_since >= ALONE_GRACE_SECONDS:
                        return BotOutcome(MeetingLeaveReason.ALONE)
            if not in_call and now - last_probe >= PROBE_SECONDS:
                last_probe = now
                lobby = await self._shown(self.lobby)
                if lobby and not waiting:
                    # Asked to join with the same button that joins outright, as on Teams.
                    waiting = True
                    await self.sink.waiting()
                if not lobby and await self.page.evaluate(self.admitted_js) is True:
                    # Asked to leave while it joined: out before it tells the call anything.
                    if await self.sink.beat(self._take_unsent()):
                        return BotOutcome(MeetingLeaveReason.REQUESTED)
                    await self._mute()
                    in_call = True
                    as_account = settings.signed_in and not self._named
                    await self.sink.admitted(as_account=as_account)
                    sent = await self._post_notice()
                    await self.sink.noticed(sent=sent)
                    # The notice is the one sure word that a bot listens: neither the
                    # account name nor a guest name the agent chose need say so.
                    if not sent:
                        return BotOutcome(MeetingLeaveReason.NO_CHAT_NOTICE, NO_CHAT_NOTICE_ERROR)
                    self._announced = True
                    self._conversing = settings.answers_chat
                    await self._show(BotStatus.LISTENING)
                    if settings.audio_days is not None:
                        # Only once everybody can read that it does.
                        self._recording = await self.page.evaluate(_audio.START_JS) is True
                elif now >= lobby_deadline:
                    return BotOutcome(
                        MeetingLeaveReason.LOBBY_TIMEOUT,
                        f"Nobody let the bot in within {settings.lobby_timeout_seconds} seconds."
                        if self._asked
                        else f"The bot found no join button it could press within {settings.lobby_timeout_seconds}"
                        f" seconds, so it never asked to join.",
                    )
                else:
                    refusal = await self.page.evaluate(self.denied_js)
                    if refusal == "unanswered":
                        return BotOutcome(
                            MeetingLeaveReason.LOBBY_TIMEOUT,
                            f"{self.platform_name} ended the wait because nobody answered the request to join.",
                        )
                    if refusal is True:
                        return BotOutcome(MeetingLeaveReason.DENIED, self._refused())
            if in_call and now - last_captions >= CAPTIONS_SECONDS:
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
                self._captioned = captions_on and not captions_lost
                self._caption_gap = self._caption_gap or not self._captioned
            if await self._read_captions(now) or (captions_on and heard is None):
                heard = now
            if heard is not None and now - heard >= SILENCE_SECONDS:
                return BotOutcome(MeetingLeaveReason.SILENT)
            if now - last_beat >= BEAT_SECONDS:
                last_beat = now
                if self._recording:
                    recorded = _audio.clips(await self.page.evaluate(_audio.drain_js()))
                    if recorded:
                        await self.sink.recorded(recorded, captioned=self._drained_captioned())
                if await self.sink.beat(self._take_unsent()):
                    return BotOutcome(MeetingLeaveReason.REQUESTED)
                if self._conversing:
                    await self._converse()
            await self.sleep(TICK_SECONDS)

    def _drained_captioned(self) -> bool:
        """Whether captions showed throughout the audio just drained, starting the next stretch."""
        captioned = self._captioned and not self._caption_gap
        self._caption_gap = not self._captioned
        return captioned

    async def _post_notice(self) -> bool:
        """Write the transcription notice in the call's chat; true once the chat shows it.

        Participants are told by text, since the bot never speaks, and a signed-in
        bot shows the account name. A host who turned chat
        off leaves the field disabled or missing, and the notice is then reported
        unsent rather than assumed. The chat is closed again, so the captions
        have the side of the page - unless the bot answers there, when it has to
        stay open for the bot to read it.
        """
        notice = notice_text(
            self.settings.guest_name,
            self.platform_name,
            self.settings.audio_days,
            answers=self.settings.answers_chat,
        )
        self._said.add(notice)
        answers = self.settings.answers_chat
        return await self._say(notice, keep_open=answers, start_reading=answers)

    async def _converse(self) -> None:
        """Hand the sink what was written in the chat since the last beat, and write the replies due."""
        written = chat_messages(
            await self.page.evaluate(self.chat.reader()), mine=self._said, heard=self._heard
        )
        turn = await self.sink.chat(written)
        for reply in turn.replies:
            await self._show(BotStatus.ANSWERING)
            said = chat_text(reply.text, self.chat.limit)
            self._said.add(said)
            await self.sink.replied(reply, said=said if await self._say(said) else None)
        await self._show(BotStatus.THINKING if turn.waiting else BotStatus.LISTENING)

    async def _show(self, status: BotStatus) -> None:
        """Have the avatar show what the bot is doing, when that changed.

        The camera keeps the status across a reload of the page, so it is told
        only once per change.
        """
        if self.settings.avatar and status is not self._status:
            self._status = status
            await self.page.evaluate(status_js(status))

    async def _say(self, text: str, *, keep_open: bool = True, start_reading: bool = False) -> bool:
        """Write `text` in the call's chat, opening it when it is closed; true once the chat shows it.

        With `start_reading`, what the open chat already holds is marked read first,
        so a question asked in answer to `text` comes after the mark and is answered.
        """
        # Not the words still in the message field, which a rich-text box holds as text.
        exclude = ", ".join(css for css in (self.said, self.chat.box.css) if css)
        posted = Target(pattern=f"^\\s*{re.escape(text)}\\s*$", text=True, exclude=exclude)
        chat = self.chat
        if not await self._shown(chat.box):
            await self._dismiss()
            if not await self._press(chat.panel) or not await self._wait_for(chat.box):
                return False
        box = await self._find(chat.box, scroll=True)
        if box is None:
            return False
        if start_reading:
            await self.page.evaluate(chat.reader())
        # The same words may already be in the chat - this bot sent into the call
        # before, or another one with the same name - so only one more counts.
        earlier = await self._count(posted)
        await self.page.replace_text(*box, text)
        sent = await self._send(posted, earlier)
        if not keep_open:
            await self._press(chat.opened)
        return sent

    async def _send(self, posted: Target, earlier: int) -> bool:
        """Press Send until the chat shows the notice, at most twice.

        The page enables Send, and grows the field to fit the words, only once it has
        handled them, so a first press can come before the button works or land where
        it was. Send is disabled again once the field is emptied by a send, so a chat
        slow to show the notice is never sent it twice.
        """
        for _ in range(2):
            if not await self._wait_for(self.chat.send) or not await self._press(self.chat.send):
                return False
            if await self._wait_for_more(posted, earlier):
                return True
        return False

    async def _wait_for(self, target: Target, seconds: float = 2.0) -> bool:
        until = self.clock() + seconds
        while True:
            if await self._shown(target):
                return True
            if self.clock() >= until:
                return False
            await self.sleep(0.25)

    async def _wait_for_more(self, target: Target, than: int) -> bool:
        until = self.clock() + NOTICE_SECONDS
        while True:
            if await self._count(target) > than:
                return True
            if self.clock() >= until:
                return False
            await self.sleep(0.25)

    async def _read_captions(self, now: float) -> bool:
        """Take what the observer reported into the buffer; true when it reported any caption."""
        heard = False
        queued = await self.page.evaluate(DRAIN_JS)
        if queued is None and self._observing:
            # The page was reloaded: its new document has no observer until it is put back,
            # and no recorder either, so a bot recording the call starts one again.
            await self._observe()
            if self._recording:
                self._recording = await self.page.evaluate(_audio.START_JS) is True
        for entry in queued if isinstance(queued, list) else ():
            if isinstance(entry, dict):
                row, speaker, text = entry.get("row"), entry.get("speaker"), entry.get("text")
                if isinstance(row, str) and isinstance(speaker, str) and isinstance(text, str):
                    heard = True
                    # Said before the call was told it is transcribed: read off, never kept.
                    if self._announced:
                        self._unsent.extend(self.buffer.add(row, speaker, text, now))
        self._unsent.extend(self.buffer.due(now))
        return heard

    async def _observe(self) -> None:
        await self.page.evaluate(self.observer_js)
        self._observing = True

    def _take_unsent(self) -> list[CaptionLine]:
        lines, self._unsent = self._unsent, []
        return lines
