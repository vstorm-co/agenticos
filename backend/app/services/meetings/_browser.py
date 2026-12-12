"""The bot's browser: a private Chromium in the organization's sandboxd, one per meeting.

The session is named after the meeting (`meeting-<id>`), so the sweep can destroy
what a dead job left without having stored a credential for it. Nothing from the
page leaves this module but the values the bot's own scripts return.
"""

import logging
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID

import anyio
import httpx
from pydantic import JsonValue, ValidationError
from pydantic_ai.workspaces import Workspace, WorkspaceRef
from pydantic_ai_backends.browser import BrowserError, CDPTransport, SandboxdBrowser
from pydantic_ai_backends.remote import wire
from pydantic_ai_backends.workspaces import SandboxdWorkspace

from app.agents.browser_sign_ins import cookie_params
from app.services.meetings import _audio
from app.services.meetings._bot import MeetPage, PageGone

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 1280, 800
IDLE_SECONDS = 300
"""Five minutes with no input mean the job is gone and sandboxd may end the browser."""

KEEP_ALIVE_SECONDS = 60.0
"""sandboxd renews a browser's idle on input and navigation only, never on a read, so
a tab that has only read for this long moves the mouse before its next read."""

_POLICY_SECONDS = 30.0

MAX_LIFETIME_SECONDS = 86400
"""The longest a sandboxd browser may be asked to live."""

_CTRL = 2


def session_name(meeting_id: UUID) -> str:
    return f"meeting-{meeting_id.hex}"


def log_failure(event: str, meeting_id: UUID, error: Exception) -> None:
    """Log a failure of the bot or its sandbox, never a credential with it.

    A validation error's text repeats the input it refused, and the input here can
    be sandboxd's answer carrying a session token, so only its type is logged.
    Anything else keeps its traceback.
    """
    extra = {"meeting_id": str(meeting_id), "error_type": type(error).__name__}
    trace = None if isinstance(error, ValidationError) else error
    logger.error(event, extra=extra, exc_info=trace)


@dataclass(frozen=True)
class SandboxTarget:
    service_url: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class OpenedPage:
    page: MeetPage
    lifetime_seconds: int
    """How long sandboxd will keep this browser, which may be less than was asked for."""


@dataclass
class CdpMeetPage:
    """A tab driven over its own DevTools session; every failure of the browser is :class:`PageGone`."""

    transport: CDPTransport
    session_id: str
    clock: Callable[[], float] = time.monotonic
    _input_at: float = field(default=float("-inf"), init=False)

    async def _call(self, method: str, params: dict[str, object]) -> dict[str, object]:
        if method.startswith("Input.") or method == "Page.navigate":
            self._input_at = self.clock()
        try:
            return await self.transport.call(method, params, session_id=self.session_id)
        except (BrowserError, TimeoutError) as error:
            raise PageGone(type(error).__name__) from error

    async def _keep_alive(self) -> None:
        if self.clock() - self._input_at >= KEEP_ALIVE_SECONDS:
            await self.hover(1, 1)

    async def navigate(self, url: str) -> None:
        result = await self._call("Page.navigate", {"url": url})
        if result.get("errorText"):
            raise PageGone("navigation failed")

    async def evaluate(self, expression: str) -> object:
        await self._keep_alive()
        # A gesture, so the recorder's audio context may start without a click
        # of its own; awaited, so a probe may hand back what a promise settles on.
        result = await self._call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
                "userGesture": True,
            },
        )
        if result.get("exceptionDetails") is not None:
            # One of our own probes threw on a page it did not expect; the probe
            # reads as "not found" and the loop goes on.
            logger.warning("meeting_probe_failed")
            return None
        value = result.get("result")
        return value.get("value") if isinstance(value, dict) else None

    async def click(self, x: float, y: float) -> None:
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            await self._call(
                "Input.dispatchMouseEvent",
                {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1},
            )

    async def hover(self, x: float, y: float) -> None:
        await self._call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})

    async def replace_text(self, x: float, y: float, text: str) -> None:
        await self.click(x, y)
        select_all: dict[str, object] = {
            "key": "a",
            "code": "KeyA",
            "modifiers": _CTRL,
            "windowsVirtualKeyCode": 65,
            "nativeVirtualKeyCode": 65,
        }
        await self._call(
            "Input.dispatchKeyEvent",
            {**select_all, "type": "rawKeyDown", "commands": ["selectAll"]},
        )
        await self._call("Input.dispatchKeyEvent", {**select_all, "type": "keyUp"})
        await self._call("Input.insertText", {"text": text})


async def _set_devices(
    transport: CDPTransport, context_id: str, origin: str, *, allowed: bool
) -> None:
    """Tell the meeting's site up front whether it may have a camera and microphone.

    The sandbox's Chromium has neither. Without the avatar camera a denied
    permission makes Meet and Teams offer to continue without them instead of
    waiting on a prompt nobody answers; with it, the granted devices are the
    avatar's canvas and a silent microphone, and no real device is reached. A
    browser that refuses the command still works: the bot dismisses the dialog.
    """
    for name in ("camera", "microphone"):
        try:
            await transport.call(
                "Browser.setPermission",
                {
                    "permission": {"name": name},
                    "setting": "granted" if allowed else "denied",
                    "origin": origin,
                    "browserContextId": context_id,
                },
            )
        except BrowserError:
            logger.warning("meeting_permission_refused", extra={"permission": name})


@asynccontextmanager
async def meet_page(
    target: SandboxTarget,
    *,
    organization_id: UUID,
    meeting_id: UUID,
    lifetime_seconds: int,
    origin: str,
    cookies: list[dict[str, JsonValue]] | None = None,
    record_audio: bool = False,
    camera: str | None = None,
) -> AsyncGenerator[OpenedPage]:
    """Open the meeting's own browser, yield a blank tab in it, and end it all on exit.

    sandboxd caps a browser's lifetime at its own limit, which it publishes in its
    policy, so what it will grant is yielded with the tab for the bot to leave
    before then. `origin` is the meeting's site, which is told the browser has no
    camera or microphone. `cookies` - a member's saved Google sign-in - are set in
    the browser before the tab opens, so Meet sees a signed-in account and not a guest.
    With `record_audio` the tab is given :data:`_audio.CAPTURE_JS` before its first
    document, so the bot can record the call once it starts to. `camera` is a
    :func:`_camera.camera_js` script, given to the tab the same way, which shows
    the agent's animated avatar as the bot's camera.
    """
    name = session_name(meeting_id)
    granted = min(lifetime_seconds, MAX_LIFETIME_SECONDS, await max_lifetime(target))
    provider = workspace(target, organization_id=organization_id, meeting_id=meeting_id)
    async with provider:
        backend = provider.backend()
        try:
            await Workspace(backend).working_dir()
            access = backend.session_access()
            browser = SandboxdBrowser(target.service_url, access.session_id, access.token)
            await browser.start(
                idle_seconds=IDLE_SECONDS,
                lifetime_seconds=granted,
                width=WIDTH,
                height=HEIGHT,
            )
            async with await browser.connect() as connection:
                session = connection.browser
                await _set_devices(
                    connection.transport, session.context_id, origin, allowed=camera is not None
                )
                if cookies:
                    await connection.transport.call(
                        "Storage.setCookies",
                        {
                            "cookies": cookie_params(cookies),
                            "browserContextId": session.context_id,
                        },
                    )
                tab = await session.new_tab()
                attached = await connection.transport.call(
                    "Target.attachToTarget", {"targetId": tab.id, "flatten": True}
                )
                session_id = attached.get("sessionId")
                if not isinstance(session_id, str):
                    raise BrowserError("The browser did not attach to the meeting tab")
                for source in (_audio.CAPTURE_JS if record_audio else None, camera):
                    if source is not None:
                        await connection.transport.call(
                            "Page.addScriptToEvaluateOnNewDocument",
                            {"source": source},
                            session_id=session_id,
                        )
                yield OpenedPage(CdpMeetPage(connection.transport, session_id), granted)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await destroy(provider, name)
                except Exception as error:
                    # The meeting is over either way. A session left behind ends on
                    # its idle limit, and the outcome the job records is the meeting's.
                    log_failure("meeting_sandbox_destroy_failed", meeting_id, error)


async def max_lifetime(target: SandboxTarget) -> int:
    """The longest sandboxd keeps an interactive browser, from the policy it publishes.

    The browser's own `expires_at` cannot say: it is the nearer of the idle and the
    absolute deadlines, and idle is the nearer one at the start.
    """
    async with httpx.AsyncClient(timeout=_POLICY_SECONDS) as client:
        response = await client.get(
            f"{target.service_url.rstrip('/')}/policy", headers={wire.TOKEN_HEADER: target.token}
        )
    response.raise_for_status()
    return wire.ServicePolicy.model_validate_json(response.content).interactive_max_lifetime


def workspace(
    target: SandboxTarget, *, organization_id: UUID, meeting_id: UUID
) -> SandboxdWorkspace:
    return SandboxdWorkspace(
        service_url=target.service_url,
        token=target.token,
        runtime="browser",
        tenant=str(organization_id),
        session_name=session_name(meeting_id),
        opening_timeout=120,
    )


async def destroy(provider: SandboxdWorkspace, name: str) -> None:
    """Close the meeting's sandbox session and delete its files; already gone is fine."""
    await provider.destroy(WorkspaceRef(provider=provider.provider, id=name))
