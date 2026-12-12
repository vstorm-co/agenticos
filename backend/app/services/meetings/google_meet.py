"""A Google Meet guest that never speaks: join, wait to be admitted, read live captions, leave.

Ported from the Hermes Agent `google-meet` plugin (MIT, Nous Research): the same
guest join flow, admission and denial probes, caption observer and leave
conditions, driven over a sandboxed Chromium's DevTools protocol instead of
Playwright. What it does not port is Hermes' realtime speech: this bot never
unmutes and never speaks. The stay - when it is in, and when it leaves - is the
shared :class:`~app.services.meetings._bot.MeetingBot`'s.

Every probe reads Meet's English UI (`hl=en` is forced on the URL), so a Meet
rewrite that renames a button breaks a step here before it breaks anything else.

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

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.services.meetings._bot import Chat, MeetingBot, Target, button, enabled_button

_MEET_HOST = "meet.google.com"
_MEET_PATH = re.compile(
    r"/([a-z0-9]{3,}-[a-z0-9]{3,}-[a-z0-9]{3,})/?|/lookup/([a-z0-9_-]{1,128})/?", re.I
)
"""A meeting code like `abc-defg-hij`, or a `lookup/` alias, and nothing else in the path.
`new` is refused, because it would start a call nobody else is in."""


_MAX_URL = 2048
"""The longest link a meeting row stores."""


def meet_url(url: str) -> str | None:
    """The meeting link in one canonical form, or `None` when `url` is not one.

    The path is matched whole after parsing, so a dot segment, an escape or a
    backslash - which a browser would resolve to another page of the host - is
    refused rather than read past. The code is lower-cased, the query kept but for
    `hl`, which the bot sets itself, and the fragment dropped, so the same call sent
    twice is recognized as one.
    """
    raw = url.strip()
    if "\\" in raw or "%" in raw.split("?", 1)[0]:
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc.lower() != _MEET_HOST:
        return None
    match = _MEET_PATH.fullmatch(parts.path)
    if match is None:
        return None
    code, alias = match.groups()
    path = f"/{code.lower()}" if code else f"/lookup/{alias}"
    query = urlencode([(key, value) for key, value in parse_qsl(parts.query) if key != "hl"])
    canonical = urlunsplit(("https", _MEET_HOST, path, query, ""))
    # Re-encoding can grow a query past what the meetings.url column holds.
    return canonical if len(canonical) <= _MAX_URL else None


def force_english_ui(url: str) -> str:
    """The URL with `hl=en`, because every probe below reads Meet's English labels."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "hl"]
    query.append(("hl", "en"))
    return urlunsplit(parts._replace(query=urlencode(query)))


GUEST_REFUSED = (
    "Meet refused the join: the host denied it, or Google turned the guest away. Google refuses "
    "most automated guests; sign in to Google in the agent's web browser in a private chat, keep "
    "the sign-in, and send the bot from that chat to join as that account."
)
SIGNED_IN_REFUSED = "Meet refused the join: the host denied it, or Google refused the account."
EXPIRED_SIGN_IN_REFUSED = (
    "Meet refused the join: Google no longer accepts the kept sign-in, so the bot asked as a guest, and "
    "the host denied it or Google turned the guest away. Sign in to Google again in the agent's web "
    "browser in a private chat, keep the sign-in, and send the bot from that chat."
)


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
  // classes, so a row it no longer names is still found by that shape. The first
  // class of each list (nMcdL, NWpY1d, ygicle) was read from a live call's page in
  // 2026; the rest are Hermes'.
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


_SAID = '[role="region"][aria-label*="aption" i], div[jsname="YSxPC"], div[jsname="tgaKEf"]'
"""What people said - the caption region - which a probe for Meet's own words never reads:
someone saying "you left the meeting" must not end the bot's visit."""


def _text(pattern: str) -> Target:
    return Target(pattern=pattern, text=True, exclude=_SAID)


_CONTINUE_AS_GUEST = button("Continue as guest")
_NAME_FIELD = Target(css="input", pattern="name")
_JOIN_NOW = button("Join now")
_ASK_TO_JOIN = button("Ask to join")
_JOIN_HERE_TOO = (
    button("Join here too"),
    Target(css='[role="menuitem"]', pattern="Join here too"),
)
_SWITCH_HERE = button("Switch here")
_OTHER_WAYS = button("Other ways to join")
_NO_DEVICES = button("Continue without (?:microphone|camera)")
_CAMERA_ON = button("Turn off camera")
_CAMERA_OFF = button("Turn on camera")
_MICROPHONE_ON = button("Turn off microphone")
_CLOSE_NOTICE = button("^Close$")
"""The close button of a notice Meet lays over the page, such as "Microphone not found"."""
_TURN_CAPTIONS_ON = button("Turn on (?:live )?captions")
_CAPTIONS_PANEL = button("^Captions and translation")
"""The toolbar button that opens the panel Meet keeps the captions toggle in."""
_CAPTIONS_SHOWING = (
    Target(css='button[aria-pressed="true"]', pattern="^Captions"),
    button("Turn off (?:live )?captions"),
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
_RETURN_HOME = button("Return to home screen")
_ALONE = _text("You[\u2019']re the only one here")
_CAPTION_REGION = Target(css='[role="region"]', pattern="aption")
_CHAT_PANEL = button("^Chat with everyone")
_CHAT_OPEN = Target(css='button[aria-pressed="true"]', pattern="^Chat with everyone")
_CHAT_BOX = Target(css="textarea")
"""The chat's message field: Meet shows it disabled, or not at all, when the host turned chat off."""
_SEND = enabled_button("^Send (?:a )?message")
_CAPTION_SETTINGS = button("Open caption settings")
_LANGUAGE_BOX = Target(css='[role="combobox"]', pattern="Meeting language")


def _language_option(language: str) -> Target:
    """The caption language option for `language`, with or without the region Meet names it by.

    Meet lists "Polish (Poland)" and "German", and tags some "BETA", so "Polish"
    finds "Polish (Poland)". Its bare "English" or "French" comes before the
    regional ones, so those find the bare option.
    """
    return Target(css='[role="option"]', pattern=_language_name(language))


def _language_chosen(language: str) -> Target:
    """The language box once it shows `language` as the one Meet captions in."""
    return Target(
        css='[role="combobox"][aria-label="Meeting language"] [aria-label]',
        pattern=_language_name(language),
    )


def _language_name(language: str) -> str:
    return f"^\\s*{re.escape(language.strip())}(?:\\s*\\([^)]*\\))?(?:\\s+BETA)?\\s*$"


_LANGUAGE_ATTEMPTS = 4


@dataclass
class GoogleMeetBot(MeetingBot):
    """One Google Meet attendance, as a guest or as the member's signed-in account."""

    platform_name = "Meet"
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
    ended = (_CALL_ENDED, _RETURN_HOME)
    captions_showing = _CAPTIONS_SHOWING
    chat = Chat(
        panel=_CHAT_PANEL,
        opened=_CHAT_OPEN,
        box=_CHAT_BOX,
        send=_SEND,
        # Meet names each message for good; its sender heads the group of messages it ends.
        message="div[data-message-id]",
        group='div[jsname="Ypafjf"], div.Ss4fHf',
        sender="div.poVWob",
        key="data-message-id",
        limit=500,
    )

    def start_url(self) -> str:
        return force_english_ui(self.settings.url)

    def observes_from_start(self) -> bool:
        """A caption language is picked first: the observer installs once captions are in it."""
        return not self.settings.caption_language

    def _refused(self) -> str:
        if not self.settings.signed_in:
            return GUEST_REFUSED
        return EXPIRED_SIGN_IN_REFUSED if self._named else SIGNED_IN_REFUSED

    async def _dismiss(self) -> None:
        await self._press(_CLOSE_NOTICE)

    async def _deny_devices_dialog(self) -> None:
        """Meet asks for a camera and microphone the sandbox does not have; decline."""
        await self._press(_NO_DEVICES)

    async def _mute(self) -> None:
        """Turn the microphone off, and the camera off - or on, when it shows the agent's avatar.

        With no such device in the sandbox, the press opens a "not found" notice
        whose next outside click only closes it, so the notice is closed here and
        the click after this one reaches its button.
        """
        for device in (_MICROPHONE_ON,) if self.settings.avatar else (_CAMERA_ON, _MICROPHONE_ON):
            if await self._press(device):
                await self._press(_CLOSE_NOTICE)
        if self.settings.avatar:
            await self._press(_CAMERA_OFF)

    async def _join(self, deadline: float) -> bool:
        """Name the guest and press Join, Ask to join or Join here too. True when it must wait.

        Meet renders the pre-join buttons late, so this polls until `deadline`
        rather than looking once. Meet may first offer to sign in or *Continue as
        guest*; the bot continues as a guest. `Switch here` is never pressed: it
        moves the call away from another session of the same account.
        """
        while True:
            await self._leave_if_requested()
            await self._deny_devices_dialog()
            if not await self._give_name(_NAME_FIELD) and await self._press(_CONTINUE_AS_GUEST):
                await self._give_name(_NAME_FIELD)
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
        """Press `Join here too`, from the page or from the menu that holds it.

        Meet animates that menu in, so a click can miss the item: :meth:`_pressed`
        reports a press that left it on the page as missed.
        """
        for target in _JOIN_HERE_TOO:
            if await self._shown(target):
                await self._mute()
                return await self._pressed(target)
        return False

    async def _captions(self, language: str, attempts: int) -> tuple[bool, str, int]:
        """Turn captions on, then pick the caption language.

        A language Meet would not take after a few tries is given up, and Meet's
        current one is kept.
        """
        if not language:
            return await super()._captions(language, attempts)
        if not await self._captioning():
            await self._turn_captions_on()
            return False, language, attempts
        attempts += 1
        applied = await self._pick_language(language)
        if applied or attempts >= _LANGUAGE_ATTEMPTS:
            await self._observe()
            self._language_applied = applied
            await self.sink.captions(on=True, language_applied=applied)
            return True, "", attempts
        return True, language, attempts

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
