"""A Microsoft Teams guest that never speaks: join on the web, wait in the lobby, read live captions, leave.

Teams lets anyone with a meeting link join in a browser as a named guest, unless
the organizer's tenant turned anonymous join off. The bot never signs in to
Teams: Microsoft has no equivalent of a Google sign-in the member can lend it,
and a guest needs no admin consent from anyone's tenant. The meeting's spoken
language is set for everyone by whoever turned captions on, so the bot never
changes it.

The caption, toolbar and leave selectors are ported from Live-Captions-Saver
(https://github.com/Zerg00s/Live-Captions-Saver), under this notice:

    MIT License

    Copyright (c) 2025 Denis Molodtsov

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

import json
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from app.services.meetings._bot import Chat, MeetingBot, Target, button, enabled_button

_TEAMS_HOSTS = ("teams.microsoft.com", "teams.live.com")
_MEETUP_JOIN = re.compile(
    r"/l/meetup-join/19(?:%3a|:)meeting_([A-Za-z0-9_+=-]{8,256})(?:%40|@)thread\.v2/(\d{1,20})/?",
    re.I,
)
"""A work or school meeting: the meeting's thread, then a message id, and nothing else in the path."""
_MEET_ID = re.compile(r"/meet/(\d{6,20})/?")
"""A meeting ID link, whose passcode is its `p` query parameter."""


def teams_url(url: str) -> str | None:
    """The meeting link in one canonical form, or `None` when `url` is not one.

    The path is matched whole after parsing, so a dot segment, any escape but
    the two a meeting thread is written with, or a backslash is refused rather
    than read past. The query - the tenant and organizer context, or a
    passcode - is kept and the fragment dropped.
    """
    raw = url.strip()
    if "\\" in raw:
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    host = parts.netloc.lower()
    if parts.scheme != "https" or host not in _TEAMS_HOSTS:
        return None
    thread = _MEETUP_JOIN.fullmatch(parts.path)
    if thread is not None:
        meeting, message = thread.groups()
        path = f"/l/meetup-join/19%3ameeting_{meeting}%40thread.v2/{message}"
    else:
        code = _MEET_ID.fullmatch(parts.path)
        if code is None:
            return None
        path = f"/meet/{code.group(1)}"
    return urlunsplit(("https", host, path, parts.query, ""))


TEAMS_REFUSED = (
    "Teams refused the join: the host denied it, the organizer's organization does not let "
    "guests join its meetings, or Teams asked the guest to prove it is a person."
)

_RENDERERS = (
    "[data-tid='closed-caption-renderer-wrapper']",
    "[data-tid='closed-caption-v2-window-wrapper']",
    "[data-tid='closed-captions-renderer']",
)
"""Where Teams draws captions, newest layout first."""

_SAID = ", ".join((*_RENDERERS, "[data-tid*='closed-caption']"))

_LEAVE = ", ".join(
    (
        "button[data-tid='hangup-main-btn']",
        "button[data-tid='hangup-leave-button']",
        "button[data-tid='hangup-button']",
        "button[data-tid='anon-hangup-button']",
        "#hangup-button",
    )
)
"""Leave for the bot alone. `hangup-end-meeting-button` would end the meeting for everyone."""

_OBSERVER_JS = r"""
((renderers) => {
  if (window.__agenticosMeetInstalled) return;
  window.__agenticosMeetInstalled = true;
  window.__agenticosMeetQueue = [];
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
  // Tried one at a time: a comma-joined list would return whichever comes first in the
  // page, which in the 2026 layout is the toolbar's Captions control, not the captions.
  function container() {
    for (const selector of renderers) {
      const el = document.querySelector(selector);
      if (el) return el;
    }
    const text = document.querySelector('[data-tid="closed-caption-text"]');
    let found = null;
    for (let el = text && text.parentElement; el; el = el.parentElement) {
      if (el.matches("[data-tid*='closed-caption']")) found = el;
    }
    return found;
  }
  function scan(root) {
    if (!root) return;
    root.querySelectorAll('.fui-ChatMessageCompact').forEach((row) => {
      const who = row.querySelector('[data-tid="author"]');
      const said = row.querySelector('[data-tid="closed-caption-text"]');
      if (who && said) push(row, who.innerText, said.innerText);
    });
  }
  let region;
  const observer = new MutationObserver(() => scan(region));
  function attach() {
    const el = container();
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
})(__RENDERERS__)
""".replace("__RENDERERS__", json.dumps(_RENDERERS))

_IN_CALL_JS = f"!!document.querySelector({json.dumps(_LEAVE)})"

_ADMITTED_JS = (
    f"!!document.querySelector({json.dumps(_LEAVE)}) && "
    "!document.querySelector('[data-tid=\"prejoin-join-button\"]')"
)
"""In the call: its toolbar's Leave is there, and the pre-join screen's Join is not."""

_DENIED_JS = r"""
(() => {
  const text = document.body ? document.body.innerText || '' : '';
  if (/No one responded/i.test(text)) return "unanswered";
  return /denied (?:you )?(?:access to the meeting|your request)|request to join was declined|couldn[\u2019']t connect you|To join, sign in|need to be signed in|Sign in to Teams to join|Due to org policy|Verify you[\u2019']re a real person/i.test(text);
})()
"""

_PEOPLE_JS = r"""
(() => {
  const el = document.querySelector('button[data-tid="calling-toolbar-people-button"], button#roster-button');
  if (!el) return null;
  const count = (el.innerText || '').match(/\d+/);
  return count ? Number(count[0]) : null;
})()
"""
"""How many people Teams counts in the call, from its People button; `null` when it shows no count."""

_LEAVE_JS = (
    f"(() => {{ const b = document.querySelector({json.dumps(_LEAVE)}); if (b) b.click(); }})()"
)


def _text(pattern: str) -> Target:
    return Target(pattern=pattern, text=True, exclude=_SAID)


_IN_BROWSER = button("Continue on this browser|Join on the web instead")
_NO_DEVICES = button("Continue without audio or video")
_NAME_FIELD = Target(css='input[data-tid="prejoin-display-name-input"]')
_JOIN = Target(
    css='button[data-tid="prejoin-join-button"]:not([disabled]):not([aria-disabled="true"])'
)
"""Join now - enabled once the guest is named, and disabled again once pressed."""
_CAMERA_ON = button("^Turn camera off")
_CAMERA_OFF = button("^Turn camera on")
_MICROPHONE_ON = button("^Mute (?:mic|microphone)\\b")
_LOBBY = _text(
    "let you in soon|will let you in shortly|let people in the meeting know you[\u2019']re waiting"
)
_ALONE = _text("Waiting for others to join|You[\u2019']re the only one here")
_REMOVED = _text("removed (?:you )?from (?:this|the) meeting")
_CALL_ENDED = _text(
    "(?:The|This) meeting has ended|meeting ended for everyone|You left the meeting|You have left"
)
_REJOIN = button("^Rejoin$")
_CAPTIONS_TOGGLE = "[id='closed-captions-button']"
_CAPTIONS_SHOWING = (
    Target(
        css=", ".join(
            f"{_CAPTIONS_TOGGLE}{state}"
            for state in (
                "[data-tid='closed-captions-button-on']",
                "[aria-checked='true']",
                "[aria-pressed='true']",
            )
        )
    ),
    *(Target(css=renderer) for renderer in _RENDERERS),
    button("Turn off live captions"),
)
"""Captions are on: the Captions toggle reads on, or Teams draws the captions."""
_CAPTIONS_OFF = Target(
    css=(
        f"{_CAPTIONS_TOGGLE}:not([data-tid='closed-captions-button-on'])"
        ":not([aria-checked='true']):not([aria-pressed='true'])"
    )
)
"""The Captions toggle while it reads off, so pressing it can only turn captions on."""
_MORE = Target(css="button[data-tid='more-button'], button#callingButtons-showMoreBtn")
_MORE_OPEN = Target(
    css=(
        "button[data-tid='more-button'][aria-expanded='true'], "
        "button#callingButtons-showMoreBtn[aria-expanded='true']"
    )
)
_LANGUAGE_AND_SPEECH = Target(css="#LanguageSpeechMenuControl-id")
_CHAT = Chat(
    panel=Target(css='button#chat-button, button[data-tid="chat-button"]'),
    opened=Target(
        css='button#chat-button[aria-pressed="true"], button[data-tid="chat-button"][aria-pressed="true"]'
    ),
    box=Target(
        css='[data-tid="ckeditor"][contenteditable="true"], [role="textbox"][contenteditable="true"]'
    ),
    send=enabled_button("^Send\\b"),
    message='[data-tid="chat-pane-message"]',
    group='[data-tid="chat-pane-item"]',
    sender='[data-tid="message-author-name"]',
    limit=2000,
)


@dataclass
class TeamsBot(MeetingBot):
    """One Teams attendance, as a named guest."""

    platform_name = "Teams"
    observer_js = _OBSERVER_JS
    leave_js = _LEAVE_JS
    admitted_js = _ADMITTED_JS
    denied_js = _DENIED_JS
    in_call_js = _IN_CALL_JS
    people_js = _PEOPLE_JS
    said = _SAID
    lobby = _LOBBY
    alone = _ALONE
    removed = _REMOVED
    ended = (_CALL_ENDED, _REJOIN)
    captions_showing = _CAPTIONS_SHOWING
    chat = _CHAT

    def _refused(self) -> str:
        return TEAMS_REFUSED

    async def _join(self, deadline: float) -> bool:
        """Name the guest and press Join now; never true, since Teams asks to wait with the same button.

        Teams may first offer its desktop app, which the bot declines for the web,
        and ask for a camera and microphone the sandbox does not have, which it
        declines too. The pre-join screen renders late, so this polls until
        `deadline`. Whether the bot then waits in the lobby, :class:`MeetingBot`
        reads from the page.
        """
        while True:
            # A leave asked for while the screen renders is read before Join is pressed,
            # so the host is never asked to let in a bot already called off.
            await self._leave_if_requested()
            await self._press(_IN_BROWSER)
            await self._press(_NO_DEVICES)
            if await self._give_name(_NAME_FIELD) and await self._pressed(_JOIN):
                return False
            if self.clock() >= deadline:
                return False
            await self.sleep(0.5)

    async def _mute(self) -> None:
        """Turn the microphone off, and the camera off - or on, when it shows the agent's avatar."""
        for device in (_MICROPHONE_ON,) if self.settings.avatar else (_CAMERA_ON, _MICROPHONE_ON):
            await self._press(device)
        if self.settings.avatar:
            await self._press(_CAMERA_OFF)

    async def _turn_captions_on(self) -> None:
        """Press the Captions toggle while it reads off: on the toolbar, in More, or in Language and speech.

        A Captions toggle pinned to the toolbar is pressed straight away. Otherwise
        it sits in the More menu, or, in the older layout, under its Language and
        speech item. The More menu is closed again afterwards, so it does not cover
        the captions.
        """
        if await self._press(_CAPTIONS_OFF):
            return
        if not await self._shown(_MORE_OPEN) and not await self._press(_MORE):
            return
        if await self._wait_for(_CAPTIONS_OFF) or (
            await self._press(_LANGUAGE_AND_SPEECH) and await self._wait_for(_CAPTIONS_OFF)
        ):
            await self._press(_CAPTIONS_OFF)
        await self._press(_MORE_OPEN)
