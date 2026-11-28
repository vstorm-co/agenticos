"""Where the desktop is: the agent's own sandbox, or a `computerd` daemon the operator runs.

Each answers the same questions - what is on the screen, do this, and which
applications a `launch` may open - and none is told how the model's screenshot
was scaled; `_actions.to_native` has
already moved every point into the backend's own input space by the time an
action arrives here.

**The sandbox** is the run's workspace - the container or cloud sandbox the
`sandbox` capability opened on one of the organization's connections. A click is
an `xdotool` command run there and a screenshot is a `scrot` file read back, so
the desktop needs nothing of its own: no address, no token, no provider. It is
the same machine the agent's shell and file tools work on, shared by whoever
shares the workspace, and it is put away with it.

**A daemon** is the operator's machine: their own Linux desktop or Mac, or a
desktop container they keep running. It is reached over HTTP with the token
the binding names in the organization's vault, and its host has to be on
`COMPUTER_DAEMON_ALLOWED_HOSTS` - the same reasoning as `BROWSER_CDP_ALLOWED_HOSTS`,
since the URL is in a spec an agent's editor writes. The allowlist says where
this deployment may send a request; the token says who may drive the desktop,
so it belongs to the organization that runs it rather than to the deployment.
One daemon is one desktop: every run holding its token shares it.

**An E2B desktop** is a sandbox of the run's own on the organization's E2B
account, opened from E2B's `desktop` template - which runs the same programs the
sandbox desktop drives - and killed when the run lets go of it. It needs no
Sandbox capability: it is a screen and nothing else, for an agent whose files
live elsewhere.

**The person's own computer** is the one a chat set to "Work on: This computer"
already works on (#2305): the desktop app takes the screenshot and moves the
pointer, after the person allowed it there, with an outline on the screen while
it does and a shortcut that stops it. It is reached through the device hub, the
way that chat's file and shell tools are, so it needs no address and no token.
"""

import base64
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

import anyio
from pydantic_ai.workspaces import CommandResult, SupportsCommands, Workspace, WorkspaceError
from pydantic_ai_backends.desktop import (
    TEXT_INPUT_ENV,
    Capture,
    DaemonDesktop,
    SandboxDesktop,
    desktop_start,
    png_size,
)
from pydantic_ai_backends.desktop import (
    DesktopError as ComputerError,
)
from pydantic_ai_backends.desktop import (
    open_sandbox_desktop as start_desktop,
)
from pydantic_ai_backends.desktop import (
    read_apps as read_apps,
)
from pydantic_ai_backends.desktop import (
    x11_keys as x11_keys,
)
from pydantic_ai_backends.desktop import (
    xdotool as desktop_command,
)
from pydantic_ai_backends.protocol import SandboxUnavailableError

from app.agents.capabilities.computer_use._actions import (
    AnyAction,
    Launch,
    Wait,
)
from app.agents.capabilities.computer_use._desktop_apps import App
from app.agents.capabilities.sandbox._e2b import E2BWorkspace
from app.core.config import settings
from app.core.sanitize import UrlRefusedError
from app.services.device_hub import (
    DeviceCallFailed,
    DeviceCallTimedOut,
    DeviceUnavailable,
    DeviceWorkspace,
    call,
)

logger = logging.getLogger(__name__)

DaemonComputer = DaemonDesktop
_desktop_start = desktop_start
_PRIVATE_TEXT_ENV = TEXT_INPUT_ENV

NativeAction = AnyAction
"""An action whose points `_actions.to_native` has moved into the backend's own space."""

DISPLAY = ":0"
"""The X display a sandbox's desktop runs on."""

NO_DESKTOP = 3
"""The start script's exit code for a sandbox without the desktop's programs."""


class Computer(Protocol):
    """One desktop."""

    label: str

    async def capture(self) -> Capture:
        """Take a screenshot of the whole screen."""
        ...

    async def perform(self, action: NativeAction) -> None:
        """Carry out one action, in native coordinates.

        Raises:
            ComputerError: The desktop refused it or could not be reached.
        """
        ...

    async def apps(self) -> list[App]:
        """The applications a `launch` may name.

        Raises:
            ComputerError: This desktop cannot open applications by name, or could not be reached.
        """
        ...

    async def close(self) -> None:
        """Release what the desktop holds open, once the run is done with it."""
        ...


ComputerFactory = Callable[[Workspace], Awaitable[Computer]]


@dataclass(frozen=True)
class ComputerFactoryDecorator:
    """An app-owned lifetime/driver adapter around the capability backend."""

    wrap: Callable[[ComputerFactory], ComputerFactory]


"""Opens the run's desktop; handed the run's workspace, which only the sandbox uses."""


def xdotool(action: NativeAction) -> list[str] | None:
    """Convert native input through the shared desktop backend."""
    if isinstance(action, Launch | Wait):
        return None
    return desktop_command(action)


NO_LAUNCH = (
    "This desktop cannot open applications by name. Use its own launcher: cmd+space "
    "and the name on a Mac, the Start menu elsewhere."
)


def check_daemon_url(url: str) -> None:
    """Refuse a daemon URL this deployment's operator has not vetted.

    Checked at publish and again each time a run opens the daemon, so a host the
    operator has since taken off `COMPUTER_DAEMON_ALLOWED_HOSTS` is not sent the
    token by an agent published while it was on. Exact, case-folded host matching;
    an empty list refuses every daemon. The URL is a base the daemon's paths are
    appended to, so a query or a fragment, which would swallow them, is refused;
    so are credentials, which would be stored and exported in the spec.

    Raises:
        UrlRefusedError: The URL is missing, malformed, or names a host that is
            not allowed.
    """
    if not url:
        raise UrlRefusedError(
            "Computer use needs a daemon_url: the computerd endpoint of the desktop to drive"
        )
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise UrlRefusedError("A daemon_url must be an http or https URL with a host")
    if parsed.username or parsed.password:
        raise UrlRefusedError(
            "Keep the credentials out of the daemon_url; the daemon's token comes from the vault"
        )
    if "?" in url or "#" in url:
        raise UrlRefusedError(
            "A daemon_url is the daemon's address alone, with no query or fragment"
        )
    try:
        _ = parsed.port
    except ValueError as exc:
        # Not `exc`'s text: it quotes the port as given, which may be a secret
        # pasted after a colon.
        raise UrlRefusedError("The daemon_url's port must be a number from 0 to 65535") from exc
    allowed = {host.strip().lower() for host in settings.COMPUTER_DAEMON_ALLOWED_HOSTS}
    if parsed.hostname.lower() not in allowed:
        raise UrlRefusedError(
            f"This deployment does not allow computer use against '{parsed.hostname}'. "
            f"Add it to COMPUTER_DAEMON_ALLOWED_HOSTS"
        )


E2B_DESKTOP_TEMPLATE = "desktop"
"""E2B's own desktop template: Xvfb, XFCE, xdotool and scrot, what `SandboxComputer` drives."""

E2B_CLEANUP_SECONDS = 10.0


async def _release_e2b(provider: E2BWorkspace, workspace: Workspace) -> None:
    ref = workspace.ref
    if ref is None:
        return
    # Cleanup must survive cancellation without masking why opening or using
    # the desktop failed, or holding the run open on an unavailable provider.
    with anyio.move_on_after(E2B_CLEANUP_SECONDS, shield=True) as cleanup:
        try:
            await provider.destroy(ref)
        except Exception:
            logger.warning("e2b desktop not killed", exc_info=True)
    if cleanup.cancel_called:
        logger.warning("e2b desktop cleanup timed out")


class E2BComputer:
    """An E2B desktop of the run's own, driven as the sandbox desktop is, and killed after."""

    label = "Linux (E2B)"

    def __init__(
        self, provider: E2BWorkspace, workspace: Workspace, desktop: SandboxComputer
    ) -> None:
        self._provider = provider
        self._workspace = workspace
        self._desktop = desktop

    async def capture(self) -> Capture:
        return await self._desktop.capture()

    async def perform(self, action: NativeAction) -> None:
        await self._desktop.perform(action)

    async def apps(self) -> list[App]:
        return await self._desktop.apps()

    async def close(self) -> None:
        """Kill the sandbox: nothing else ends it before its lifetime runs out, on their bill."""
        await _release_e2b(self._provider, self._workspace)


async def open_e2b_desktop(api_key: str, *, width: int, height: int) -> E2BComputer:
    """A fresh E2B desktop on the organization's key.

    Raises:
        ComputerError: E2B refused the key or did not start the desktop.
    """
    if not api_key:
        raise ComputerError(
            "Computer use on E2B needs the organization's E2B key. Name it from the "
            "vault on the capability."
        )
    provider = E2BWorkspace(api_key=api_key, template=E2B_DESKTOP_TEMPLATE)
    workspace = Workspace(provider.backend(None))
    try:
        desktop = await open_sandbox_desktop(workspace, width=width, height=height)
    except BaseException:
        await _release_e2b(provider, workspace)
        raise
    return E2BComputer(provider, workspace, desktop)


LOCAL_SCREEN_SECONDS = 60.0
"""How long one screen operation on the person's computer may take - the first
one waits for them to answer the app's "let your agent use this screen?"."""


class LocalComputer:
    """The person's own screen, through the desktop app on that computer."""

    label = "Your computer"

    def __init__(self, session_id: UUID) -> None:
        self._session_id = session_id

    async def _call(self, op: str, args: dict[str, object]) -> dict[str, object]:
        try:
            return await call(self._session_id, op, dict(args), timeout=LOCAL_SCREEN_SECONDS)
        except DeviceUnavailable as exc:
            raise ComputerError(
                "Your computer is not connected: open the AgenticOS app on it."
            ) from exc
        except DeviceCallTimedOut as exc:
            raise ComputerError("Your computer did not answer in time.") from exc
        except DeviceCallFailed as exc:
            raise ComputerError(exc.message) from exc

    async def capture(self) -> Capture:
        """Take a screenshot; the app names the space its pointer moves in."""
        value = await self._call("screen.capture", {})
        platform = value.get("platform")
        if isinstance(platform, str) and platform:
            self.label = platform
        image = base64.b64decode(str(value.get("data", "")))
        width, height = png_size(image)
        native_width, native_height = value.get("width"), value.get("height")
        return Capture(
            image=image,
            width=native_width if isinstance(native_width, int) else width,
            height=native_height if isinstance(native_height, int) else height,
        )

    async def perform(self, action: NativeAction) -> None:
        """Send one action; the app answers once it has been carried out."""
        if isinstance(action, Launch):
            raise ComputerError(NO_LAUNCH)
        if isinstance(action, Wait):
            await anyio.sleep(action.seconds)
            return
        await self._call("screen.act", {"action": action.model_dump()})

    async def apps(self) -> list[App]:
        """Refused: the desktop app cannot open applications by name yet."""
        raise ComputerError(NO_LAUNCH)

    async def close(self) -> None:
        """Tell the app the run is done with the screen, so its outline goes."""
        try:
            await self._call("screen.release", {})
        except ComputerError:
            logger.info("local screen release not delivered")


def open_local_desktop(workspace: Workspace) -> LocalComputer:
    """The person's own computer, when the run works on it.

    Raises:
        ComputerError: The chat is not working on the person's computer.
    """
    backend = workspace.backend if workspace.attached else None
    if not isinstance(backend, DeviceWorkspace):
        raise ComputerError(
            "Computer use on your own computer works in a chat set to work on this "
            "computer, from the desktop app."
        )
    return LocalComputer(backend.session_id)


class _DesktopWorkspace:
    """Translate Pydantic AI workspace failures at the shared desktop boundary."""

    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace

    async def run(
        self,
        command: Sequence[str] | str,
        *,
        shell: bool = False,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        try:
            return await self.workspace.run(command, shell=shell, env=env, timeout=timeout)
        except WorkspaceError as exc:
            raise SandboxUnavailableError("The desktop workspace is unavailable.") from exc

    async def read_bytes(self, path: str) -> bytes:
        try:
            return await self.workspace.read_bytes(path)
        except WorkspaceError as exc:
            raise SandboxUnavailableError("The screenshot workspace is unavailable.") from exc

    async def remove(self, path: str) -> None:
        try:
            await self.workspace.remove(path)
        except WorkspaceError as exc:
            raise SandboxUnavailableError("The screenshot workspace is unavailable.") from exc


class SandboxComputer(SandboxDesktop):
    """Adapt the app's Pydantic AI workspace to the shared desktop backend."""

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(_DesktopWorkspace(workspace))


async def open_sandbox_desktop(
    workspace: Workspace, *, width: int, height: int, reset_session: bool = False
) -> SandboxComputer:
    """Start/reuse the selected workspace's desktop without changing its owner."""
    if not workspace.attached or not isinstance(workspace.backend, SupportsCommands):
        raise ComputerError(
            "Computer use works on the agent's sandbox, and this run has none that runs "
            "commands. Add the Sandbox capability on a sandbox connection."
        )
    await start_desktop(
        _DesktopWorkspace(workspace), width=width, height=height, reset_session=reset_session
    )
    return SandboxComputer(workspace)
