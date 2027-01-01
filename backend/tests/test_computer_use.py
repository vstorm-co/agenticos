"""Computer use: a desktop operated through screenshots, the mouse and the keyboard.

What matters here is what the model is refused - a click off the screenshot, an
action before it has looked, more actions than the run allows, a daemon nobody
vetted - and that every point it names lands where it meant on a screen of a
different size.
"""

import base64
import io
import json
import runpy
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import anyio
import httpx
import pytest
from PIL import Image
from pydantic import SecretStr, ValidationError
from pydantic_ai import Agent, BinaryContent, ModelRetry
from pydantic_ai._run_context import RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturn,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from pydantic_ai.workspaces import CommandResult, Workspace, WorkspaceError
from pydantic_ai_backends import StateBackend
from pydantic_ai_backends.desktop import apps as _desktop_apps

from app.agents.browser_events import BrowserEvent
from app.agents.capabilities import CapabilityBinding, CapabilityBuildContext, get
from app.agents.capabilities._generated import WORKSPACE_OUTPUT_DIR as OUTPUT_DIR
from app.agents.capabilities.approval import tool_needs_approval
from app.agents.capabilities.computer_use import (
    ComputerUse,
    ComputerUseConfig,
    _daemon_url_form,
    validate_daemon_url,
)
from app.agents.capabilities.computer_use._actions import (
    Click,
    Drag,
    Key,
    Launch,
    Move,
    Screen,
    Scroll,
    TypeText,
    Wait,
    describe,
    points_of,
    to_native,
)
from app.agents.capabilities.computer_use._backends import (
    NO_LAUNCH,
    Capture,
    ComputerError,
    DaemonComputer,
    LocalComputer,
    SandboxComputer,
    open_sandbox_desktop,
    png_size,
    read_apps,
    x11_keys,
    xdotool,
)
from app.agents.capabilities.computer_use._toolset import (
    SEEN,
    ComputerToolset,
    SavedScreenshot,
    Seen,
    ToolPolicy,
    build_toolset,
    fit,
)
from app.agents.deps import AgentDeps
from app.agents.ephemeral_media import EPHEMERAL, NOT_KEPT, dump_messages
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.config import settings
from app.core.permissions import AuthContext, OrgRoleName
from app.core.sanitize import UrlRefusedError
from app.core.secret_kinds import ApiKeySecret, SecretKind
from app.repositories import sandbox_connection_repo
from app.services.agent_registry import (
    DEFAULT_GRANTED_SCOPES,
    _computer_use_problems,
    _computer_use_sandbox_problems,
)
from app.services.generated_media import load_generated_media
from app.services.sandbox_connection import SandboxConnectionService
from tests.workspaces import ShellFailing, document_workspace

pytestmark = pytest.mark.anyio


def _png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "navy").save(out, format="PNG")
    return out.getvalue()


class _Desktop:
    """A desktop that records what it was told and answers with a blank screen."""

    def __init__(
        self,
        *,
        size: tuple[int, int] = (2560, 1600),
        native: tuple[int, int] = (1280, 800),
        refuses: str | None = None,
        blind: bool = False,
    ) -> None:
        self.label = "Test desktop"
        self.image = _png(*size)
        self.native = native
        self.refuses = refuses
        self.blind = blind
        self.performed: list[Any] = []
        self.installed: list[_desktop_apps.App] = []
        self.captures = 0
        self.closed = 0

    async def capture(self) -> Capture:
        self.captures += 1
        if self.blind:
            raise ComputerError("The desktop did not return a screenshot.")
        return Capture(image=self.image, width=self.native[0], height=self.native[1])

    async def perform(self, action: Any) -> None:
        if action.action == self.refuses:
            raise ComputerError("no such window")
        self.performed.append(action)

    async def apps(self) -> list[_desktop_apps.App]:
        if self.refuses == "apps":
            raise ComputerError(NO_LAUNCH)
        return self.installed

    async def close(self) -> None:
        self.closed += 1


class _Frames:
    def __init__(self, *, gone: bool = False) -> None:
        self.events: list[BrowserEvent] = []
        self.gone = gone
        """The reader closed the tab: every event is sent and none arrives."""

    async def __call__(self, event: BrowserEvent) -> bool:
        self.events.append(event)
        return not self.gone

    def kinds(self) -> list[str]:
        return [event.kind for event in self.events]


def _ctx(frames: _Frames | None = None, *, retries: int = 0) -> RunContext[AgentDeps]:
    ctx = RunContext(
        deps=AgentDeps(browser_events=frames, run_id=uuid4()),
        model=TestModel(),
        usage=RunUsage(),
        tool_call_id="call-1",
    )
    ctx.max_retries = retries
    return ctx


def _said(answer: ToolReturn | str) -> tuple[str, BinaryContent]:
    """The text and the screenshot an answer showed the model."""
    assert isinstance(answer, ToolReturn)
    text, image = answer.return_value  # ty: ignore[not-iterable] - always a pair here
    assert isinstance(text, str)
    assert isinstance(image, BinaryContent)
    return text, image


def _seen(answer: ToolReturn | str) -> Seen:
    """What an answer recorded for a resumed run."""
    assert isinstance(answer, ToolReturn)
    return Seen.model_validate(answer.metadata[SEEN])


def _resumed(
    ctx: RunContext[AgentDeps],
    *,
    screen: Screen | None,
    actions_taken: int = 0,
    run_id: str | None = None,
) -> RunContext[AgentDeps]:
    """The context of a run resumed after a park, whose history ends on an earlier answer."""
    seen = Seen(
        run_id=run_id if run_id is not None else str(ctx.deps.run_id),
        screen=screen,
        actions_taken=actions_taken,
    )
    history: list[ModelMessage] = [
        ModelRequest(
            parts=[
                ToolReturnPart(
                    tool_name="renamed_screenshot",
                    content="Test desktop.",
                    metadata={SEEN: seen.model_dump(mode="json")},
                ),
                ToolReturnPart(tool_name="other", content="unrelated", metadata={"x": 1}),
            ]
        )
    ]
    return replace(ctx, messages=history)


_SHOWN = Screen(width=1280, height=800, native_width=1440, native_height=900)
"""What a 2560x1600 capture of a 1440x900 desktop is shown to the model as."""


def _toolset(desktop: Any, policy: ToolPolicy | None = None) -> ComputerToolset:
    async def factory(workspace: Workspace) -> Any:
        if isinstance(desktop, Exception):
            raise desktop
        return desktop

    return build_toolset(factory, policy or ToolPolicy())


def _tools(desktop: Any, policy: ToolPolicy | None = None) -> dict[str, Any]:
    return {name: tool.function for name, tool in _toolset(desktop, policy).tools.items()}


class TestCoordinates:
    """The model answers in the screenshot's pixels; the desktop moves in its own."""

    SCREEN = Screen(width=1280, height=800, native_width=2560, native_height=1600)

    def test_a_point_is_scaled_into_the_desktops_space(self):
        assert self.SCREEN.to_native(640, 400) == (1280, 800)

    def test_the_far_edge_stays_on_the_screen(self):
        assert self.SCREEN.to_native(1279, 799) == (2558, 1598)
        assert Screen(10, 10, 15, 15).to_native(9, 9) == (14, 14)

    def test_contains_only_points_on_the_screenshot(self):
        assert self.SCREEN.contains(0, 0)
        assert not self.SCREEN.contains(1280, 10)
        assert not self.SCREEN.contains(10, 800)

    def test_every_point_of_an_action_is_moved_and_nothing_else(self):
        drag = to_native(Drag(x=10, y=20, to_x=30, to_y=40), self.SCREEN)
        assert drag == Drag(x=20, y=40, to_x=60, to_y=80)
        click = to_native(Click(x=1, y=2, count=2), self.SCREEN)
        assert click == Click(x=2, y=4, count=2)
        typed = TypeText(text="hi")
        assert to_native(typed, self.SCREEN) is typed

    def test_points_of_names_each_point_an_action_touches(self):
        assert points_of(Drag(x=1, y=2, to_x=3, to_y=4)) == [(1, 2), (3, 4)]
        assert points_of(Scroll(x=5, y=6)) == [(5, 6)]
        assert points_of(Key(keys="enter")) == []


class TestTheLivePanelsWords:
    @pytest.mark.parametrize(
        ("action", "expected"),
        [
            (Click(x=1, y=2), ("CLICK", "(1, 2)")),
            (Click(x=1, y=2, count=2, button="right"), ("DOUBLE_CLICK", "(1, 2) (right)")),
            (Move(x=3, y=4), ("MOVE", "(3, 4)")),
            (Drag(x=1, y=2, to_x=3, to_y=4), ("DRAG", "(1, 2) → (3, 4)")),
            (Scroll(x=1, y=2, direction="up", amount=5), ("SCROLL", "up 5 at (1, 2)")),
            (TypeText(text="hello"), ("TYPE", "hello")),
            (Key(keys="ctrl+c"), ("KEY", "ctrl+c")),
            (Launch(app="Firefox"), ("LAUNCH", "Firefox")),
            (Wait(seconds=1.5), ("WAIT", "1.5s")),
        ],
    )
    def test_each_action_is_described(self, action: Any, expected: tuple[str, str]):
        assert describe(action) == expected

    def test_long_typed_text_is_cut_short(self):
        _, target = describe(TypeText(text="x" * 100))
        assert target == "x" * 57 + "..."


class TestX11:
    def test_png_size_reads_the_header(self):
        assert png_size(_png(30, 20)) == (30, 20)

    def test_something_that_is_not_a_png_is_refused(self):
        with pytest.raises(ComputerError, match="PNG screenshot"):
            png_size(b"<html>")

    def test_key_names_are_spelled_the_way_xdotool_wants(self):
        assert x11_keys("ctrl + Shift+t") == "ctrl+shift+t"
        assert x11_keys("cmd+space") == "super+space"
        assert x11_keys("Enter") == "Return"
        assert x11_keys("F5") == "F5"

    def test_a_chord_of_nothing_is_refused(self):
        with pytest.raises(ComputerError, match="names no key"):
            x11_keys(" + ")

    @pytest.mark.parametrize(
        ("action", "command"),
        [
            (
                Click(x=1, y=2, count=2, button="right"),
                "xdotool mousemove --sync 1 2 click --repeat 2 3",
            ),
            (Move(x=1, y=2), "xdotool mousemove --sync 1 2"),
            (
                Drag(x=1, y=2, to_x=3, to_y=4),
                "xdotool mousemove --sync 1 2 mousedown 1 mousemove --sync 3 4 mouseup 1",
            ),
            (
                Scroll(x=1, y=2, direction="left", amount=4),
                "xdotool mousemove --sync 1 2 click --repeat 4 6",
            ),
            (Key(keys="alt+f4"), "xdotool key -- alt+f4"),
        ],
    )
    def test_each_action_becomes_one_command(self, action: Any, command: str):
        assert xdotool(action) == command.split()

    def test_a_wait_or_a_launch_is_no_xdotool_command(self):
        assert xdotool(Wait()) is None
        assert xdotool(Launch(app="Firefox")) is None

    def test_typed_text_is_absent_from_audited_arguments(self):
        text = "a'; rm -rf / #"
        command = xdotool(TypeText(text=text))
        assert command is not None
        assert command[:2] == ["python3", "-c"]
        assert text not in " ".join(command)
        assert command == xdotool(TypeText(text="a different secret"))


class TestTheLaunchAction:
    @pytest.mark.parametrize(
        "app",
        [
            "Firefox",
            "Visual Studio Code",
            "org.gnome.Terminal",
            "Terminál",
            "ImageMagick (color depth=q16)",
            "-".join(["vendor"] * 36),
        ],
    )
    def test_an_applications_name_is_accepted(self, app: str):
        assert Launch(app=app).app == app

    @pytest.mark.security
    @pytest.mark.parametrize(
        "app",
        [
            "",
            "-a",
            "../../bin/sh",
            "/Applications/Calculator.app",
            "x; rm -rf /",
            "a\\b",
            "a\nb",
            "a" * 256,
        ],
    )
    def test_a_path_an_option_or_a_second_line_is_refused(self, app: str):
        """It is a command's argument in the sandbox and computerd's launcher reads one line."""
        with pytest.raises(ValidationError):
            Launch(app=app)


def _entry(data_dir: Path, name: str, text: str) -> None:
    path = data_dir / "applications" / f"{name}.desktop"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def menu(tmp_path: Path) -> dict[str, str]:
    """A Polish desktop's search path: the user's own directory, then two system ones."""
    home, local, system = tmp_path / "home", tmp_path / "local", tmp_path / "system"
    _entry(home, "firefox-esr", "[Desktop Entry]\nType=Application\nName=My Firefox\n")
    _entry(
        home,
        "xfce4-web-browser",
        "[Desktop Entry]\nType=Application\nName=Web Browser\nHidden=true\n",
    )
    _entry(local, "org.mozilla.firefox", "[Desktop Entry]\nType=Application\nName=Firefox\n")
    _entry(system, "firefox", "[Desktop Entry]\nType=Application\nName=Firefox\nName[pl]=\n")
    _entry(system, "firefox-esr", "[Desktop Entry]\nType=Application\nName=Firefox ESR\n")
    _entry(
        system,
        "xfce4-terminal-emulator",
        "[Desktop Entry]\nType=Application\nName=Terminal Emulator\nName[de]=Terminal\n"
        "Name[pl_PL]=Emulator terminala\nName[pl]=Terminal\n",
    )
    _entry(
        system,
        "xfce4-terminal",
        "[Desktop Entry]\nType=Application\nName=Xfce Terminal\nName[pl]=Terminal Xfce\n\n"
        "[Desktop Action window]\nName=New Window\n",
    )
    _entry(system, "xfce4-web-browser", "[Desktop Entry]\nType=Application\nName=Web Browser\n")
    _entry(
        system,
        "thunar-settings",
        "[Desktop Entry]\nType=Application\nName=Settings\nNoDisplay=true\n",
    )
    _entry(system, "kde/konsole", "[Desktop Entry]\nType=Application\nName=Konsole\n")
    _entry(system, "broken", "")
    (system / "applications" / "unreadable.desktop").mkdir()
    return {"XDG_DATA_HOME": str(home), "XDG_DATA_DIRS": f"{local}:{system}", "LANG": "pl_PL.UTF-8"}


class TestTheDesktopsApplications:
    def test_the_menu_lists_each_shown_entry_once_by_its_name_in_the_desktops_language(
        self, menu: dict[str, str]
    ):
        """An earlier directory shadows a later one, even hidden; an action's `Name` is not the entry's."""
        assert [(app.id, app.name) for app in _desktop_apps.installed(menu)] == [
            ("xfce4-terminal-emulator", "Emulator terminala"),
            ("org.mozilla.firefox", "Firefox"),
            ("firefox", "Firefox"),
            ("kde-konsole", "Konsole"),
            ("firefox-esr", "My Firefox"),
            ("xfce4-terminal", "Terminal Xfce"),
        ]
        assert _desktop_apps.installed(menu)[-1].path.endswith(
            "system/applications/xfce4-terminal.desktop"
        )

    @pytest.mark.parametrize(
        ("keys", "desktop", "shown"),
        [
            ("Type=Application", None, True),
            ("Type=Link\nURL=https://example.com", None, False),
            ("", None, False),
            ("Type=Application\nOnlyShowIn=XFCE;", None, True),
            ("Type=Application\nOnlyShowIn=KDE;GNOME;", None, False),
            ("Type=Application\nOnlyShowIn=GNOME;", "ubuntu:GNOME", True),
            ("Type=Application\nNotShowIn=XFCE;", None, False),
            ("Type=Application\nNotShowIn=XFCE;", "GNOME", True),
            ("Type=Application\nTryExec=present", None, True),
            ("Type=Application\nTryExec=absent", None, False),
        ],
    )
    def test_an_entry_is_listed_only_where_the_menu_would_show_it(
        self, tmp_path: Path, keys: str, desktop: str | None, shown: bool
    ):
        """A desktop that does not say which it is is taken for XFCE, which every driven one runs."""
        programs = tmp_path / "bin"
        programs.mkdir()
        (programs / "present").touch(mode=0o755)
        _entry(tmp_path, "app", f"[Desktop Entry]\nName=App\n{keys}\n")
        env = {"XDG_DATA_HOME": str(tmp_path), "XDG_DATA_DIRS": "/none", "PATH": str(programs)}
        if desktop:
            env["XDG_CURRENT_DESKTOP"] = desktop
        assert [app.id for app in _desktop_apps.installed(env)] == (["app"] if shown else [])

    def test_an_escaped_name_is_listed_and_found_as_it_reads(self, tmp_path: Path):
        _entry(
            tmp_path,
            "editor",
            "[Desktop Entry]\nType=Application\nName=Text\\sEditor\\\\Pro\\;\n",
        )
        [app] = _desktop_apps.installed({"XDG_DATA_HOME": str(tmp_path), "XDG_DATA_DIRS": "/none"})
        assert app.name == "Text Editor\\Pro\\;"
        assert _desktop_apps.find("text editor\\pro\\;", [app]) == app

    def test_the_users_own_directory_defaults_to_their_home(self, tmp_path: Path):
        _entry(tmp_path / ".local/share", "mine", "[Desktop Entry]\nType=Application\nName=Mine\n")
        env = {"HOME": str(tmp_path), "XDG_DATA_DIRS": str(tmp_path / "none")}
        assert [app.id for app in _desktop_apps.installed(env)] == ["mine"]

    @pytest.mark.parametrize(
        ("env", "shown"),
        [
            ({"LANG": "sr_RS.UTF-8@latin"}, "sr_RS@latin"),
            ({"LANG": "sr_RS.UTF-8"}, "sr_RS"),
            ({"LANG": "sr@latin"}, "sr@latin"),
            ({"LANG": "sr_ME@latin"}, "sr@latin"),
            ({"LANG": "sr_ME"}, "sr"),
            ({"LANG": "sr", "LC_MESSAGES": "C.UTF-8"}, "untranslated"),
            ({"LC_ALL": "sr", "LC_MESSAGES": "C.UTF-8"}, "sr"),
            ({}, "untranslated"),
        ],
    )
    def test_a_translation_is_chosen_in_the_specifications_order(
        self, tmp_path: Path, env: dict[str, str], shown: str
    ):
        names = "".join(
            f"Name[{key}]={key}\n" for key in ("sr_RS@latin", "sr_RS", "sr@latin", "sr")
        )
        _entry(tmp_path, "term", f"[Desktop Entry]\nType=Application\nName=untranslated\n{names}")
        [app] = _desktop_apps.installed(
            {**env, "XDG_DATA_HOME": str(tmp_path), "XDG_DATA_DIRS": "/none"}
        )
        assert app.name == shown

    @pytest.mark.parametrize(
        ("query", "app_id"),
        [
            ("xfce4-terminal", "xfce4-terminal"),
            ("TERMINAL XFCE", "xfce4-terminal"),
            ("Emulator terminala", "xfce4-terminal-emulator"),
            ("firefox", "firefox"),
            ("org.mozilla.firefox", "org.mozilla.firefox"),
            ("kde-konsole", "kde-konsole"),
        ],
    )
    def test_an_id_or_a_name_finds_its_application_exactly(
        self, menu: dict[str, str], query: str, app_id: str
    ):
        assert _desktop_apps.find(query, _desktop_apps.installed(menu)).id == app_id

    def test_a_name_two_applications_share_is_answered_with_their_ids(self):
        """A system and a Flatpak Firefox are both "Firefox"; the ids the answer names launch each."""
        flatpak = _desktop_apps.App(id="org.mozilla.firefox", name="Firefox", path="/flatpak")
        system = _desktop_apps.App(id="firefox-bin", name="Firefox", path="/system")
        with pytest.raises(
            _desktop_apps.AppError,
            match=r"^'Firefox' is the name of 2 applications\. "
            r"Launch one by its id: org\.mozilla\.firefox, firefox-bin\.$",
        ):
            _desktop_apps.find("Firefox", [flatpak, system])
        assert _desktop_apps.find("firefox-bin", [flatpak, system]) == system

    def test_an_id_is_matched_before_a_name(self):
        """Or an id the ambiguity refusal points at could be refused as ambiguous in turn."""
        named = _desktop_apps.App(id="org.mozilla.firefox", name="Firefox", path="/flatpak")
        system = _desktop_apps.App(id="firefox", name="Firefox", path="/system")
        assert _desktop_apps.find("firefox", [named, system]) == system

    def test_ids_that_differ_only_in_case_are_each_launched_by_their_own(self):
        """The specification makes an id's case significant; ignoring it would refuse both as ambiguous."""
        upper = _desktop_apps.App(id="org.example.App", name="Upper", path="/upper")
        lower = _desktop_apps.App(id="org.example.app", name="Lower", path="/lower")
        assert _desktop_apps.find("org.example.App", [upper, lower]) == upper
        assert _desktop_apps.find("org.example.app", [upper, lower]) == lower
        with pytest.raises(
            _desktop_apps.AppError, match=r"org\.example\.App, org\.example\.app\.$"
        ):
            _desktop_apps.find("ORG.EXAMPLE.APP", [upper, lower])

    @pytest.mark.parametrize(
        "query", ["terminal", "Xfce Terminal", "Firefox ESR", "Web Browser", "fire"]
    )
    def test_anything_else_is_never_guessed(self, menu: dict[str, str], query: str):
        """Not a part of a name, another language's, nor an entry shadowed or hidden."""
        with pytest.raises(
            _desktop_apps.AppError,
            match=rf"^No application is called '{query}'\. Call computer_apps for the installed ones\.$",
        ):
            _desktop_apps.find(query, _desktop_apps.installed(menu))


class _Screen:
    """`xdotool` and `exo-open` as `launch` sees them: windows that change as it polls."""

    def __init__(self, *polls: tuple[str, str], exit_code: int = 0, hangs: bool = False) -> None:
        self.polls = list(polls)
        self.exit_code = exit_code
        self.hangs = hangs
        self.opened: list[tuple[list[str], dict[str, Any]]] = []
        self.waited = 0

    def run(self, argv: list[str], **kwargs: Any) -> MagicMock:
        if argv[0] == "exo-open":
            self.opened.append((argv, kwargs))
            if self.hangs:
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            return MagicMock(returncode=self.exit_code)
        # One look is a `search` then a `getactivewindow`; the last one repeats.
        windows, focus = self.polls[0]
        if argv[1] == "search":
            return MagicMock(stdout=windows)
        if len(self.polls) > 1:
            self.polls.pop(0)
        return MagicMock(stdout=f"{focus}\n")

    def sleep(self, seconds: float) -> None:
        self.waited += 1


_APP = _desktop_apps.App(
    id="firefox-esr", name="Firefox ESR", path="/usr/share/applications/firefox-esr.desktop"
)


class TestLaunchingAnApplication:
    @pytest.fixture
    def screen(self, monkeypatch: pytest.MonkeyPatch) -> Callable[..., _Screen]:
        def make(*polls: tuple[str, str], **kwargs: Any) -> _Screen:
            fake = _Screen(*polls, **kwargs)
            monkeypatch.setattr(_desktop_apps.subprocess, "run", fake.run)
            monkeypatch.setattr(_desktop_apps.time, "sleep", fake.sleep)
            return fake

        return make

    @pytest.mark.parametrize("appeared", [("1\n2\n3", "1"), ("1\n2", "2")])
    def test_a_launch_returns_once_a_window_appears_or_the_focus_moves(
        self, screen: Callable[..., _Screen], appeared: tuple[str, str]
    ):
        fake = screen(("1\n2", "1"), ("1\n2", "1"), appeared)
        _desktop_apps.launch(_APP)

        [(argv, kwargs)] = fake.opened
        assert argv == ["exo-open", _APP.path]
        # Nothing the application inherits may hold the launch open until it quits.
        assert kwargs["start_new_session"] is True
        assert {kwargs[name] for name in ("stdin", "stdout", "stderr")} == {subprocess.DEVNULL}
        assert (fake.waited, fake.polls) == (1, [appeared])

    def test_an_application_that_shows_no_window_fails_the_launch(
        self, screen: Callable[..., _Screen], monkeypatch: pytest.MonkeyPatch
    ):
        """Or the rest of the batch types into the window that had the focus before."""
        monkeypatch.setattr(_desktop_apps.time, "monotonic", iter([0.0, 0.0, 10.5]).__next__)
        fake = screen(("1", "1"))
        with pytest.raises(
            _desktop_apps.AppError,
            match=r"^Firefox ESR was started, but no window of it came up within 10 seconds\. "
            r"Take a screenshot to see whether it opened before acting on it\.$",
        ):
            _desktop_apps.launch(_APP)
        assert (len(fake.opened), fake.waited) == (1, 1)

    def test_a_failed_or_hung_open_is_a_sentence(self, screen: Callable[..., _Screen]):
        screen(("1", "1"), exit_code=2)
        with pytest.raises(
            _desktop_apps.AppError, match=r"^Firefox ESR could not be opened \(exo-open exit 2\)\.$"
        ):
            _desktop_apps.launch(_APP)
        screen(("1", "1"), hangs=True)
        with pytest.raises(
            _desktop_apps.AppError, match=r"^Firefox ESR did not open within 10 seconds\.$"
        ):
            _desktop_apps.launch(_APP)


class TestTheDesktopAppsScript:
    """What a sandbox runs with `python3 -c` and computerd's launcher imports."""

    def test_list_prints_the_menu_as_json(
        self, menu: dict[str, str], capsys: pytest.CaptureFixture[str]
    ):
        assert _desktop_apps.main(["list"], menu) == 0
        assert read_apps(capsys.readouterr().out) == _desktop_apps.installed(menu)

    def test_launch_opens_the_application_it_names(
        self, menu: dict[str, str], monkeypatch: pytest.MonkeyPatch
    ):
        opened: list[_desktop_apps.App] = []
        monkeypatch.setattr(_desktop_apps, "launch", opened.append)
        assert _desktop_apps.main(["launch", "My Firefox"], menu) == 0
        assert [app.id for app in opened] == ["firefox-esr"]

    @pytest.mark.parametrize(
        ("argv", "said"),
        [
            (
                ["launch", "gimp"],
                "No application is called 'gimp'. Call computer_apps for the installed ones.\n",
            ),
            ([], "Expected 'list' or 'launch <app>'.\n"),
            (["launch", "a", "b"], "Expected 'list' or 'launch <app>'.\n"),
        ],
    )
    def test_a_refusal_is_a_sentence_on_stderr(
        self, menu: dict[str, str], capsys: pytest.CaptureFixture[str], argv: list[str], said: str
    ):
        assert _desktop_apps.main(argv, menu) == 1
        assert capsys.readouterr() == ("", said)

    def test_run_as_a_script_it_reads_its_arguments_and_the_environment(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ):
        monkeypatch.setattr(sys, "argv", ["-c", "nonsense"])
        with pytest.raises(SystemExit) as exited:
            runpy.run_path(_desktop_apps.__file__, run_name="__main__")
        assert exited.value.code == 1
        assert capsys.readouterr().err == "Expected 'list' or 'launch <app>'.\n"


def _daemon(handler: Any) -> DaemonComputer:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return DaemonComputer("http://desk:8765/", "tok", client=client)


class TestTheDaemon:
    async def test_a_screenshot_carries_the_space_the_pointer_moves_in(self):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(
                200,
                content=_png(2880, 1800),
                headers={"x-platform": "macOS", "x-screen-width": "1440", "x-screen-height": "900"},
            )

        desktop = _daemon(handler)
        capture = await desktop.capture()

        assert (capture.width, capture.height, desktop.label) == (1440, 900, "macOS")
        assert str(seen[0].url) == "http://desk:8765/screenshot"
        assert seen[0].headers["authorization"] == "Bearer tok"

    async def test_without_headers_the_picture_is_the_space(self):
        desktop = _daemon(lambda request: httpx.Response(200, content=_png(64, 48)))
        capture = await desktop.capture()
        assert (capture.width, capture.height, desktop.label) == (64, 48, "Desktop")

    async def test_an_action_is_sent_as_the_daemon_reads_it(self):
        bodies: list[bytes] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(request.content)
            return httpx.Response(200, json={"ok": True})

        await _daemon(handler).perform(Key(keys="enter"))
        assert bodies == [b'{"actions":[{"action":"key","keys":"enter"}]}']

    async def test_the_applications_are_asked_of_the_daemon(self):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(
                200, json=[{"id": "firefox-esr", "name": "Firefox ESR", "path": "/f"}]
            )

        assert await _daemon(handler).apps() == [
            _desktop_apps.App(id="firefox-esr", name="Firefox ESR", path="/f")
        ]
        assert (seen[0].method, str(seen[0].url)) == ("GET", "http://desk:8765/apps")
        assert seen[0].headers["authorization"] == "Bearer tok"

    async def test_a_daemon_without_a_launcher_says_what_to_do_instead(self):
        refused = httpx.Response(400, json={"error": NO_LAUNCH})
        with pytest.raises(ComputerError, match="HTTP 400"):
            await _daemon(lambda request: refused).apps()

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            (httpx.Response(401), "HTTP 401"),
            (
                httpx.Response(400, json={"error": "unknown action"}),
                "HTTP 400",
            ),
            (httpx.Response(400, json={"done": 0}), "HTTP 400"),
            (httpx.Response(500, text="boom"), "temporarily unavailable"),
        ],
    )
    async def test_a_refusal_is_told_to_the_model_in_a_sentence(
        self, response: httpx.Response, message: str
    ):
        with pytest.raises(ComputerError, match=message):
            await _daemon(lambda request: response).perform(Wait())

    async def test_an_unreachable_daemon_says_so_and_nothing_else(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused to http://desk:8765", request=request)

        with pytest.raises(ComputerError) as raised:
            await _daemon(handler).capture()
        assert str(raised.value) == "The desktop could not be reached."

    def test_a_default_client_is_made_when_none_is_given(self):
        assert DaemonComputer("http://desk", "tok")._client is not None

    async def test_a_client_it_made_is_closed_and_one_it_was_handed_is_not(self):
        made = DaemonComputer("http://desk", "tok")
        handed = _daemon(lambda request: httpx.Response(200))

        await made.close()
        await handed.close()

        assert made._client.is_closed
        assert not handed._client.is_closed


class _Box:
    """A sandbox's shell: what it was asked to run, and what each command answers.

    Only the members the desktop touches - `run` makes it a `SupportsCommands`
    backend. Small screenshots arrive inline; large ones use `read_bytes`.
    """

    def __init__(
        self,
        *,
        exit_code: int = 0,
        stdout: str = "",
        stderr: str = "",
        fails: bool = False,
        attached: bool = True,
        spill_screenshot: bool = False,
    ) -> None:
        self.ran: list[tuple[Any, bool, dict[str, str]]] = []
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.fails = fails
        self.attached = attached
        self.spill_screenshot = spill_screenshot
        self.backend = self
        self.unreadable = False
        self.undeletable = False
        self.removed: list[str] = []
        self.read: list[str] = []

    async def run(
        self,
        command: Any,
        *,
        shell: bool = False,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        if self.fails:
            raise WorkspaceError("sandbox gone")
        self.ran.append((command, shell, dict(env or {})))
        if (
            isinstance(command, list)
            and len(command) == 4
            and command[:2] == ["python3", "-c"]
            and command[3].startswith("/tmp/pydantic-desktop-screen-")  # noqa: S108 - sandbox
        ):
            image = self._screenshot()
            reply = (
                {"mode": "spill", "size": len(image)}
                if self.spill_screenshot
                else {
                    "mode": "inline",
                    "size": len(image),
                    "image_b64": base64.b64encode(image).decode(),
                }
            )
            return CommandResult(
                exit_code=self.exit_code, stdout=json.dumps(reply), stderr=self.stderr
            )
        return CommandResult(exit_code=self.exit_code, stdout=self.stdout, stderr=self.stderr)

    def _screenshot(self) -> bytes:
        image = _png(1024, 768)
        return image + bytes(512 * 1024) if self.spill_screenshot else image

    async def read_bytes(self, path: str) -> bytes:
        self.read.append(path)
        if self.unreadable:
            raise WorkspaceError(f"shell filesystem read failed for {path!r}")
        return self._screenshot()

    async def remove(self, path: str) -> None:
        if self.undeletable:
            raise WorkspaceError(f"shell filesystem remove failed for {path!r}")
        self.removed.append(path)


def _on(box: _Box) -> SandboxComputer:
    return SandboxComputer(box)  # ty: ignore[invalid-argument-type] - the members it uses


class TestTheSandboxDesktop:
    async def test_a_small_screenshot_is_taken_on_the_sandboxes_display_in_one_command(self):
        box = _Box()
        capture = await _on(box).capture()

        assert (capture.width, capture.height) == (1024, 768)
        [(argv, shell, env)] = box.ran
        assert argv[:2] == ["python3", "-c"]
        assert argv[3].startswith("/tmp/pydantic-desktop-screen-")  # noqa: S108 - a path in the sandbox
        assert (shell, env) == (False, {"DISPLAY": ":0"})
        assert box.read == []
        assert box.removed == []

    @pytest.mark.security
    async def test_a_screenshot_is_not_left_in_the_sandbox_even_unread(self):
        """A later shell there - a delegate's, the next run's - finds no picture of the screen."""
        box = _Box(spill_screenshot=True)
        box.unreadable = True
        with pytest.raises(ComputerError):
            await _on(box).capture()
        assert box.removed == [box.ran[0][0][3]]

    async def test_a_screenshot_that_cannot_be_removed_is_still_shown(
        self, caplog: pytest.LogCaptureFixture
    ):
        box = _Box(spill_screenshot=True)
        box.undeletable = True
        capture = await _on(box).capture()
        assert (capture.width, capture.height) == (1024, 768)
        assert "desktop_screenshot_cleanup_failed: SandboxUnavailableError" in caplog.text

    async def test_the_sandbox_desktop_holds_nothing_to_close(self):
        box = _Box()
        await _on(box).close()
        assert box.ran == []

    async def test_two_desktops_on_one_sandbox_do_not_share_a_screenshot(self):
        box = _Box()
        await _on(box).capture()
        await _on(box).capture()
        assert box.ran[0][0][3] != box.ran[1][0][3]

    async def test_an_action_runs_xdotool_and_a_wait_runs_nothing(self):
        box = _Box()
        desktop = _on(box)
        await desktop.perform(Click(x=5, y=6))
        await desktop.perform(Wait(seconds=0.01))

        assert [argv for argv, _, _ in box.ran] == [
            ["xdotool", "mousemove", "--sync", "5", "6", "click", "--repeat", "1", "1"]
        ]

    async def test_a_launch_and_the_list_run_the_shared_script_in_the_sandbox(self):
        box = _Box(stdout='[{"id": "firefox-esr", "name": "Firefox ESR", "path": "/f"}]')
        desktop = _on(box)
        await desktop.perform(Launch(app="Firefox ESR"))
        apps = await desktop.apps()

        source = Path(_desktop_apps.__file__).read_text()
        (launched, shell, env), (listed, _, _) = box.ran
        # The name is an argument, never part of a shell line.
        assert (launched, shell, env) == (
            ["python3", "-c", source, "launch", "Firefox ESR"],
            False,
            {"DISPLAY": ":0"},
        )
        assert listed == ["python3", "-c", source, "list"]
        assert apps == [_desktop_apps.App(id="firefox-esr", name="Firefox ESR", path="/f")]

    async def test_a_launch_the_sandbox_refuses_is_its_own_sentence(self):
        said = "No application is called 'gimp'. Call computer_apps for the installed ones."
        with pytest.raises(
            ComputerError, match=rf"^The desktop refused to open application: {said}$"
        ):
            await _on(_Box(exit_code=1, stderr=f"{said}\n")).perform(Launch(app="gimp"))

    @pytest.mark.parametrize("listing", ["", "not json", '[{"id": "x"}]', '{"apps": []}'])
    async def test_a_list_that_cannot_be_read_is_a_sentence(self, listing: str):
        with pytest.raises(
            ComputerError, match=r"^The desktop's list of applications could not be read\.$"
        ):
            await _on(_Box(stdout=listing)).apps()

    async def test_a_refused_command_tells_the_model_what_the_desktop_said(self):
        with pytest.raises(ComputerError, match="refused to run the click action: no display"):
            await _on(_Box(exit_code=1, stderr="no display\n")).perform(Click(x=1, y=1))
        with pytest.raises(ComputerError, match="refused to capture its screen: exit 2"):
            await _on(_Box(exit_code=2)).capture()

    async def test_a_sandbox_that_is_gone_is_a_sentence_for_the_model(self):
        with pytest.raises(ComputerError, match="could not capture its screen"):
            await _on(_Box(fails=True)).capture()

    async def test_a_screenshot_that_cannot_be_read_back_is_a_sentence(self):
        box = _Box(spill_screenshot=True)
        box.unreadable = True
        with pytest.raises(ComputerError, match="screenshot could not be read"):
            await _on(box).capture()


class TestOpeningTheSandboxDesktop:
    @staticmethod
    async def _open(workspace: Any) -> SandboxComputer:
        return await open_sandbox_desktop(workspace, width=1024, height=768)

    async def test_the_desktop_is_started_at_the_policys_size_unless_it_runs(self):
        box = _Box()
        assert isinstance(await self._open(box), SandboxComputer)

        [(script, shell, _)] = box.ran
        assert shell
        # Left alone only when both the display and the session that keeps the
        # desktop running are up; each is started on its own when it is not.
        assert script.startswith(
            "xdpyinfo -display :0 >/dev/null 2>&1 && pgrep -x xfce4-session >/dev/null && exit 0\n"
        )
        assert "if ! xdpyinfo -display :0 >/dev/null 2>&1; then\n" in script
        assert "Xvfb :0 -ac -screen 0 1024x768x24" in script
        assert "if ! pgrep -x xfce4-session >/dev/null; then\n" in script
        assert "startxfce4" in script

    @pytest.mark.parametrize("workspace", [_Box(attached=False), document_workspace()])
    async def test_a_run_without_a_sandbox_that_runs_commands_says_what_to_add(
        self, workspace: Any
    ):
        with pytest.raises(ComputerError, match="Add the Sandbox capability"):
            await self._open(workspace)

    @pytest.mark.parametrize(
        ("box", "message"),
        [
            (_Box(exit_code=3), "no desktop programs installed"),
            (_Box(exit_code=1), "did not start"),
            (_Box(fails=True), "could not start its desktop"),
        ],
    )
    async def test_a_desktop_that_does_not_come_up_says_why(self, box: _Box, message: str):
        with pytest.raises(ComputerError, match=message):
            await self._open(box)


class TestFit:
    def test_a_large_screen_is_shrunk_to_the_bound_keeping_its_shape(self):
        image, screen = fit(Capture(image=_png(2560, 1600), width=1280, height=800), 1280, 800)

        assert screen == Screen(width=1280, height=800, native_width=1280, native_height=800)
        with Image.open(io.BytesIO(image)) as decoded:
            image_format = decoded.format
        assert image_format == "JPEG"

    def test_a_small_screen_is_not_enlarged(self):
        _, screen = fit(Capture(image=_png(800, 600), width=800, height=600), 1280, 800)
        assert (screen.width, screen.height) == (800, 600)


class TestTheTools:
    async def test_the_applications_are_listed_by_name_and_id(self):
        desktop = _Desktop()
        desktop.installed = [
            _desktop_apps.App(id="org.mozilla.firefox", name="Firefox", path="/a"),
            _desktop_apps.App(id="xfce4-terminal", name="Terminal Xfce", path="/b"),
        ]
        listed = await _tools(desktop)["computer_apps"](_ctx())
        assert listed == "Firefox (org.mozilla.firefox)\nTerminal Xfce (xfce4-terminal)"
        assert desktop.captures == 0

    async def test_no_applications_or_a_desktop_without_a_list_is_a_sentence(self):
        assert await _tools(_Desktop())["computer_apps"](_ctx()) == "No applications are installed."
        assert await _tools(_Desktop(refuses="apps"))["computer_apps"](_ctx()) == NO_LAUNCH

    @pytest.mark.parametrize(("refuses", "outcome"), [("apps", "failed"), ("type", "done")])
    async def test_the_live_view_ends_on_what_the_last_listing_said(
        self, refuses: str, outcome: str
    ):
        """A refused listing is the session's failure, and one that worked clears an earlier failure."""
        frames = _Frames()
        toolset = _toolset(_Desktop(refuses=refuses))
        tools = {name: tool.function for name, tool in toolset.tools.items()}
        ctx = _ctx(frames)
        await tools["computer_screenshot"](ctx)
        await tools["computer_act"](ctx, [TypeText(text="x")])
        await tools["computer_apps"](ctx)
        await toolset.session.close_view()
        assert frames.events[-1].outcome == outcome

    async def test_a_screenshot_is_shown_to_the_model_and_the_person(self):
        frames = _Frames()
        desktop = _Desktop()
        ctx = _ctx(frames)
        text, image = _said(await _tools(desktop)["computer_screenshot"](ctx))

        assert image.media_type == "image/jpeg"
        assert "1280x800" in text
        assert frames.kinds() == ["browser_opened", "browser_frame"]
        assert frames.events[0].title == "Test desktop"
        assert frames.events[0].local_desktop is False
        assert (frames.events[1].image or "").startswith("data:image/jpeg;base64,")

    async def test_the_paired_screen_is_identified_on_the_opening_frame(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        frames = _Frames()
        monkeypatch.setattr(LocalComputer, "capture", AsyncMock(side_effect=_Desktop().capture))
        await _tools(LocalComputer(uuid4()))["computer_screenshot"](_ctx(frames))
        assert frames.events[0].kind == "browser_opened"
        assert frames.events[0].local_desktop is True

    async def test_the_live_view_opens_before_the_first_capture(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """The first local capture waits for the person to allow the screen.

        The sidebar has to leave "Environment not started" during that wait, so
        the window opens before the screenshot, not after it.
        """
        frames = _Frames()
        started = anyio.Event()
        release = anyio.Event()
        desktop = _Desktop()

        async def capture() -> Capture:
            started.set()
            await release.wait()
            return await _Desktop.capture(desktop)

        monkeypatch.setattr(desktop, "capture", capture)
        tools = _tools(desktop)
        with anyio.fail_after(5):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(tools["computer_screenshot"], _ctx(frames))
                await started.wait()
                assert frames.kinds() == ["browser_opened"]
                release.set()
        assert frames.kinds() == ["browser_opened", "browser_frame"]

    async def test_a_failed_first_local_capture_still_opens_the_desktop_view(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """A disconnected device never produces a screenshot, and the sidebar still opens."""
        frames = _Frames()
        monkeypatch.setattr(
            LocalComputer,
            "capture",
            AsyncMock(
                side_effect=ComputerError(
                    "Your computer is not connected: open the AgenticOS app on it."
                )
            ),
        )
        toolset = _toolset(LocalComputer(uuid4()))
        answer = await toolset.tools["computer_screenshot"].function(_ctx(frames))

        assert answer == "Your computer is not connected: open the AgenticOS app on it."
        assert frames.kinds() == ["browser_opened", "browser_frame"]
        assert frames.events[0].local_desktop is True
        assert frames.events[-1].detail == answer
        assert frames.events[-1].image is None

        await toolset.session.close_view()

        assert frames.kinds() == ["browser_opened", "browser_frame", "browser_finished"]
        assert frames.events[-1].outcome == "failed"

    async def test_one_window_is_named_after_the_first_look_and_closed_with_the_run(self):
        """The chat draws a window under the tool call whose id it carries.

        So every frame of the run goes to the first screenshot's window, and it is
        finished once, when the run leaves the toolset - not after each call, which
        would end the window while the agent is still working.
        """
        frames = _Frames()
        toolset = _toolset(_Desktop())
        tools = {name: tool.function for name, tool in toolset.tools.items()}
        async with toolset:
            async with toolset:
                await tools["computer_screenshot"](_ctx(frames))
                await tools["computer_act"](
                    replace(_ctx(frames), tool_call_id="call-2"), [Click(x=10, y=10)]
                )
            assert "browser_finished" not in frames.kinds()

        assert frames.kinds().count("browser_opened") == 1
        assert {event.call_id for event in frames.events} == {"call-1"}
        assert frames.kinds()[-1] == "browser_finished"
        assert frames.kinds().count("browser_finished") == 1
        assert frames.events[-1].outcome == "done"

        await toolset.session.close_view()
        assert frames.kinds().count("browser_finished") == 1

    async def test_the_desktop_is_let_go_once_when_the_run_leaves(self):
        desktop = _Desktop()
        toolset = _toolset(desktop)
        tools = {name: tool.function for name, tool in toolset.tools.items()}
        async with toolset:
            await tools["computer_screenshot"](_ctx())
            assert desktop.closed == 0
        assert desktop.closed == 1

        await toolset.session.close_desktop()
        assert desktop.closed == 1

    async def test_a_reader_who_left_is_sent_no_more_frames(self):
        """The run goes on; screenshots are no longer encoded for a socket nobody reads."""
        frames = _Frames(gone=True)
        tools = _tools(_Desktop())
        await tools["computer_screenshot"](_ctx(frames))
        await tools["computer_act"](_ctx(frames), [Click(x=10, y=10)])

        assert frames.kinds() == ["browser_opened"]

    async def test_a_call_without_an_id_still_gets_one_window(self):
        frames = _Frames()
        await _tools(_Desktop())["computer_screenshot"](replace(_ctx(frames), tool_call_id=None))
        assert frames.events[0].call_id.startswith("computer-")

    async def test_actions_land_where_the_model_pointed_on_the_real_screen(self):
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))
        tools = _tools(desktop)
        ctx = _ctx()
        await tools["computer_screenshot"](ctx)
        answer = await tools["computer_act"](
            ctx, [Click(x=640, y=400), TypeText(text="hi"), Wait(seconds=0.01)]
        )

        assert [(a.x, a.y) for a in desktop.performed[:1]] == [(720, 450)]
        assert len(desktop.performed) == 3
        assert _said(answer)[0].startswith("Ran 3 of 3 action(s).")
        assert _seen(answer) == Seen(run_id=str(ctx.deps.run_id), screen=_SHOWN, actions_taken=3)

    async def test_an_approved_batch_runs_from_the_json_it_was_approved_as(self):
        desktop = _Desktop()
        tools = _tools(desktop)
        ctx = _ctx()
        await tools["computer_screenshot"](ctx)
        answer = await tools["computer_act"](
            ctx, [{"action": "click", "x": 640, "y": 400}, {"action": "type", "text": "hi"}]
        )

        assert [a.action for a in desktop.performed] == ["click", "type"]
        assert _said(answer)[0].startswith("Ran 2 of 2 action(s).")

    async def test_a_run_resumed_after_approval_acts_on_the_screen_it_was_shown(self):
        """Approval resumes the run as a new one, which has not looked yet.

        Refusing there sent the model back to look and ask again, so no approved
        batch ever ran. The screen is measured, found the shape the model saw
        before the park, the window opens under the act, and the points are
        mapped as they were on that screenshot.
        """
        frames = _Frames()
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))
        ctx = _resumed(_ctx(frames), screen=_SHOWN)
        answer = await _tools(desktop)["computer_act"](ctx, [Click(x=640, y=400)])

        assert [(a.x, a.y) for a in desktop.performed] == [(720, 450)]
        assert _said(answer)[0].startswith("Ran 1 of 1 action(s).")
        assert frames.kinds()[:2] == ["browser_opened", "browser_frame"]
        assert {event.call_id for event in frames.events} == {"call-1"}

    @pytest.mark.security
    @pytest.mark.parametrize(
        "shown",
        [
            Screen(width=1280, height=800, native_width=2880, native_height=1800),
            Screen(width=1280, height=720, native_width=1920, native_height=1080),
        ],
        ids=["resolution", "aspect"],
    )
    async def test_a_resumed_batch_on_a_screen_that_changed_does_nothing(self, shown: Screen):
        """Points chosen on the old screenshot would land somewhere else on the new one.

        Mapped through the new screen they can stay in bounds and click what
        nobody approved, so the batch is refused and the new screenshot shown.
        """
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))
        ctx = _resumed(_ctx(), screen=shown)
        answer = await _tools(desktop)["computer_act"](ctx, [Click(x=640, y=400)])

        text, _ = _said(answer)
        assert text.startswith("Nothing was done: the screen changed since the screenshot")
        assert f"from {shown.native_width}x{shown.native_height} to 1440x900" in text
        assert desktop.performed == []
        assert _seen(answer).screen == _SHOWN

    @pytest.mark.security
    @pytest.mark.parametrize("screen", [None, "absent"], ids=["lost", "never-taken"])
    async def test_a_batch_with_no_screenshot_behind_it_is_refused(self, screen: str | None):
        """Coordinates nobody chose on a screenshot mean nothing.

        Either the history shows none - a compacted one, or a run that never
        looked - or the last answer lost its screenshot after acting.
        """
        desktop = _Desktop()
        ctx = _ctx(retries=1) if screen == "absent" else _resumed(_ctx(retries=1), screen=None)
        with pytest.raises(ModelRetry, match="Take a screenshot with `computer_screenshot` first"):
            await _tools(desktop)["computer_act"](ctx, [Click(x=1, y=1)])

        assert desktop.performed == []
        assert desktop.captures == 0

    @pytest.mark.security
    @pytest.mark.parametrize("failed", ["looking", "after-acting"])
    async def test_a_screenshot_that_failed_leaves_no_screen_to_act_on(self, failed: str):
        """The last screenshot shown stops counting once a capture is tried and fails.

        Points chosen on it would be aimed at whatever the failed capture would
        have shown - after a batch, a screen that batch changed.
        """
        desktop = _Desktop()
        frames = _Frames()
        tools = _tools(desktop)
        ctx = _ctx(frames, retries=1)
        await tools["computer_screenshot"](ctx)
        desktop.blind = True
        if failed == "looking":
            await tools["computer_screenshot"](ctx)
        else:
            await tools["computer_act"](ctx, [Click(x=10, y=10)])
        assert frames.events[-1].kind == "browser_frame"
        assert frames.events[-1].image is None
        assert frames.events[-1].detail == "The desktop did not return a screenshot."
        desktop.blind = False
        performed = len(desktop.performed)

        with pytest.raises(ModelRetry, match="Take a screenshot with `computer_screenshot` first"):
            await tools["computer_act"](ctx, [Click(x=10, y=10)])
        assert len(desktop.performed) == performed

        await tools["computer_screenshot"](ctx)
        assert frames.events[-1].image is not None
        assert frames.events[-1].detail is None

    @pytest.mark.security
    async def test_every_run_of_one_built_agent_has_a_session_of_its_own(self):
        """A delegate's agent is built once per parent run and run for each delegation.

        The second run was shown no screenshot, so its points are refused rather
        than aimed by the first run's, and it starts its action count at zero.
        """
        desktop = _Desktop()
        script = [
            [ToolCallPart("computer_screenshot", {})],
            [ToolCallPart("computer_act", {"actions": [{"action": "click", "x": 10, "y": 10}]})],
            [TextPart("first done")],
            [ToolCallPart("computer_act", {"actions": [{"action": "click", "x": 10, "y": 10}]})],
            [TextPart("second done")],
        ]

        async def factory(workspace: Workspace) -> Any:
            return desktop

        def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            return ModelResponse(parts=script.pop(0))

        agent = Agent(
            FunctionModel(model),
            deps_type=AgentDeps,
            capabilities=[ComputerUse(factory=factory, policy=ToolPolicy(max_actions=1))],
        )
        await agent.run("first", deps=AgentDeps(run_id=uuid4()))
        second = await agent.run("second", deps=AgentDeps(run_id=uuid4()))

        assert len(desktop.performed) == 1
        refused = [
            part.model_response_str()
            for message in second.new_messages()
            for part in getattr(message, "parts", [])
            if isinstance(part, ToolReturnPart) and part.tool_name == "computer_act"
        ]
        # With no retries left, steer returns the refusal as a tool result.
        assert len(refused) == 1
        assert "Take a screenshot with `computer_screenshot` first" in refused[0]

    @pytest.mark.security
    async def test_a_resumed_batch_off_the_screen_is_still_refused(self):
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))
        answer = await _tools(desktop)["computer_act"](
            _resumed(_ctx(), screen=_SHOWN), [Click(x=1280, y=1)]
        )

        assert "names (1280, 1), which is off the 1280x800 screenshot" in answer
        assert desktop.performed == []

    async def test_a_desktop_that_cannot_be_measured_is_a_sentence(self):
        answer = await _tools(ComputerError("no desktop"))["computer_act"](
            _resumed(_ctx(), screen=_SHOWN), [Wait()]
        )
        assert answer == "no desktop"

    @pytest.mark.security
    async def test_the_action_budget_is_the_runs_across_approvals(self):
        """Every approval resumes the run with a new session, which used to count from zero.

        So an agent gated on approval took its whole budget again after each one.
        """
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))
        tools = _tools(desktop, ToolPolicy(max_actions=3, max_actions_per_call=2))
        ctx = _resumed(_ctx(), screen=_SHOWN, actions_taken=2)

        answer = await tools["computer_act"](ctx, [Wait(seconds=0.01), Wait(seconds=0.01)])

        assert "may take 3 desktop actions per run and has taken 2" in answer
        assert desktop.performed == []

    async def test_a_screenshot_carries_the_runs_count_forward(self):
        """A resumed run that only looks still records what the run has spent."""
        ctx = _resumed(_ctx(), screen=_SHOWN, actions_taken=2)
        answer = await _tools(_Desktop())["computer_screenshot"](ctx)

        assert _seen(answer).actions_taken == 2

    async def test_an_earlier_runs_actions_are_not_this_runs(self):
        """A later turn is a new run, with its whole budget."""
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))
        tools = _tools(desktop, ToolPolicy(max_actions=3, max_actions_per_call=2))
        ctx = _resumed(_ctx(), screen=_SHOWN, actions_taken=3, run_id=str(uuid4()))

        answer = await tools["computer_act"](ctx, [Wait(seconds=0.01)])

        assert _said(answer)[0].startswith("Ran 1 of 1 action(s).")
        assert _seen(answer).actions_taken == 1

    async def test_an_unreadable_record_is_no_record(self):
        ctx = replace(
            _ctx(retries=1),
            messages=[
                ModelRequest(
                    parts=[
                        ToolReturnPart(tool_name="x", content="", metadata={SEEN: {"screen": 1}})
                    ]
                )
            ],
        )
        with pytest.raises(ModelRetry, match="Take a screenshot"):
            await _tools(_Desktop())["computer_act"](ctx, [Wait()])

    async def test_the_model_is_shown_a_screenshot_nobody_keeps(self):
        _, image = _said(await _tools(_Desktop())["computer_screenshot"](_ctx()))
        assert image.identifier.startswith(EPHEMERAL)

    @pytest.mark.security
    async def test_a_point_off_the_screenshot_is_refused_before_anything_runs(self):
        desktop = _Desktop()
        tools = _tools(desktop)
        ctx = _ctx()
        await tools["computer_screenshot"](ctx)
        answer = await tools["computer_act"](
            ctx, [Click(x=5, y=5), Drag(x=1, y=1, to_x=1280, to_y=1)]
        )

        assert "Action 2 (drag) names (1280, 1)" in answer
        assert desktop.performed == []

    async def test_an_empty_batch_is_steered_while_retries_remain(self):
        with pytest.raises(ModelRetry, match="at least one action"):
            await _tools(_Desktop())["computer_act"](_ctx(retries=1), [])

    async def test_a_batch_over_the_per_call_limit_is_refused(self):
        tools = _tools(_Desktop(), ToolPolicy(max_actions_per_call=2))
        answer = await tools["computer_act"](_ctx(), [Wait(), Wait(), Wait()])
        assert "at most 2 actions per call" in answer

    @pytest.mark.security
    async def test_the_run_stops_at_its_action_budget(self):
        desktop = _Desktop()
        tools = _tools(desktop, ToolPolicy(max_actions=3, max_actions_per_call=2))
        ctx = _ctx()
        await tools["computer_screenshot"](ctx)
        await tools["computer_act"](ctx, [Wait(seconds=0.01), Wait(seconds=0.01)])
        answer = await tools["computer_act"](ctx, [Wait(seconds=0.01), Wait(seconds=0.01)])

        assert "may take 3 desktop actions per run and has taken 2" in answer
        assert len(desktop.performed) == 2

    async def test_the_first_failing_action_stops_the_rest(self):
        frames = _Frames()
        desktop = _Desktop(refuses="type")
        toolset = _toolset(desktop)
        tools = {name: tool.function for name, tool in toolset.tools.items()}
        ctx = _ctx(frames)
        await tools["computer_screenshot"](ctx)
        answer = await tools["computer_act"](
            ctx, [Click(x=1, y=1), TypeText(text="x"), Key(keys="enter")]
        )
        await toolset.session.close_view()

        assert "Ran 1 of 3 action(s). Action 2 (type) failed: no such window" in _said(answer)[0]
        assert len(desktop.performed) == 1
        # The failed one is charged: a launch that timed out has still started its application.
        assert toolset.session.actions_taken == 2
        assert frames.events[-1].outcome == "failed"
        assert frames.events[-1].detail == "Action 2 (type) failed: no such window"
        assert [e.operation for e in frames.events if e.kind == "browser_step"] == ["CLICK", "TYPE"]

    async def test_a_desktop_that_cannot_be_opened_is_a_sentence(self):
        frames = _Frames()
        toolset = _toolset(ComputerError("no desktop"))
        answer = await toolset.tools["computer_screenshot"].function(_ctx(frames))
        await toolset.session.close_view()

        assert answer == "no desktop"
        assert frames.events == []

    async def test_a_screenshot_lost_after_acting_still_reports_the_actions(self):
        frames = _Frames()
        desktop = _Desktop()
        toolset = _toolset(desktop)
        ctx = _ctx(frames)
        await toolset.tools["computer_screenshot"].function(ctx)
        desktop.blind = True
        answer = await toolset.tools["computer_act"].function(ctx, [Wait(seconds=0.01)])
        await toolset.session.close_view()

        assert isinstance(answer, ToolReturn)
        assert (
            answer.return_value == "Ran 1 of 1 action(s).\nThe desktop did not return a screenshot."
        )
        assert _seen(answer) == Seen(run_id=str(ctx.deps.run_id), screen=None, actions_taken=1)
        assert frames.events[-1].outcome == "failed"

    async def test_without_preview_nothing_is_sent_to_the_chat(self):
        frames = _Frames()
        await _tools(_Desktop(), ToolPolicy(preview=False))["computer_screenshot"](_ctx(frames))
        assert frames.events == []


class TestAcrossAPark:
    @pytest.mark.security
    async def test_a_stored_park_keeps_the_geometry_and_the_count_and_not_the_picture(self):
        """What a resumed run reads back is the run's own stored messages.

        A real run takes the screenshot and acts; its messages are stored the way
        an approval parks them; a new capability - the resumed run's - acts on
        what it reads back, with the screenshot's bytes gone from the store.
        """
        desktop = _Desktop(size=(2560, 1600), native=(1440, 900))

        async def factory(workspace: Workspace) -> Any:
            return desktop

        def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("computer_screenshot", {})])
            if len(messages) == 3:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            "computer_act", {"actions": [{"action": "wait", "seconds": 0.01}]}
                        )
                    ]
                )
            return ModelResponse(parts=[TextPart("parked")])

        run_id = uuid4()
        agent = Agent(
            FunctionModel(model),
            deps_type=AgentDeps,
            capabilities=[ComputerUse(factory=factory, policy=ToolPolicy(max_actions=2))],
        )
        result = await agent.run("open the report", deps=AgentDeps(run_id=run_id))
        stored = dump_messages(result.all_messages())

        assert NOT_KEPT in json.dumps(stored)
        assert all(
            not (isinstance(item, dict) and item.get("kind") == "binary")
            for message in stored
            for part in message["parts"]
            for item in (part.get("content") if isinstance(part.get("content"), list) else [])
        )

        resumed = replace(
            _ctx(),
            deps=AgentDeps(run_id=run_id),
            messages=ModelMessagesTypeAdapter.validate_python(stored),
        )
        answer = await _tools(desktop, ToolPolicy(max_actions=2))["computer_act"](
            resumed, [Wait(seconds=0.01), Wait(seconds=0.01)]
        )

        assert "may take 2 desktop actions per run and has taken 1" in answer


@pytest.mark.usefixtures("generated_media_ledger")
class TestSavingAScreenshot:
    """The screenshot the user keeps, as against the one the model looks at."""

    @pytest.fixture(autouse=True)
    def _media(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
        monkeypatch.setattr(settings, "MEDIA_DIR", tmp_path)

    @staticmethod
    def _ctx(
        organization_id: UUID | None, workspace: Workspace | None = None
    ) -> RunContext[AgentDeps]:
        ctx = RunContext(
            deps=AgentDeps(organization_id=organization_id), model=TestModel(), usage=RunUsage()
        )
        if workspace is not None:
            ctx.workspace = workspace
        return ctx

    @staticmethod
    async def _save(desktop: Any, ctx: RunContext[AgentDeps]) -> str:
        return await _tools(desktop)["computer_save_screenshot"](
            ctx, caption="The page after the click"
        )

    async def test_it_is_kept_at_full_resolution_and_drawn_in_the_chat(self):
        organization_id = uuid4()
        desktop = _Desktop()

        saved = SavedScreenshot.model_validate_json(
            await self._save(desktop, self._ctx(organization_id))
        )

        # The bytes as the desktop took them - 2560x1600, not the model's 1280x800.
        assert saved.filename is not None
        assert await load_generated_media(organization_id, saved.filename) == desktop.image
        assert saved.url == f"/api/v1/generated/{saved.filename}"
        assert (saved.kind, saved.width, saved.height) == ("desktop_screenshot", 2560, 1600)
        assert saved.caption == "The page after the click"
        assert saved.workspace_path is None

    async def test_an_organization_past_its_media_quota_is_told_so_and_nothing_kept(
        self,
        generated_media_ledger: list[dict[str, object]],
        monkeypatch: pytest.MonkeyPatch,
    ):
        """A kept screenshot counts as generated media does (#2310)."""
        organization_id = uuid4()
        monkeypatch.setattr(settings, "GENERATED_MEDIA_QUOTA_MB", 1)
        generated_media_ledger.append({"organization_id": organization_id, "size_bytes": 2 * 2**20})

        answer = await self._save(_Desktop(), self._ctx(organization_id))

        assert answer.startswith("Not saved: this organization has used its storage")

    async def test_it_is_written_into_an_open_workspace(self):
        document = StateBackend()
        desktop = _Desktop()

        saved = SavedScreenshot.model_validate_json(
            await self._save(desktop, self._ctx(uuid4(), document_workspace(document)))
        )

        assert saved.workspace_path == f"{OUTPUT_DIR}/{saved.filename}"
        assert document.read_bytes(saved.workspace_path) == desktop.image

    async def test_without_an_organization_only_the_workspace_has_it(self):
        document = StateBackend()

        saved = SavedScreenshot.model_validate_json(
            await self._save(_Desktop(), self._ctx(None, document_workspace(document)))
        )

        assert (saved.filename, saved.url) == (None, None)
        assert saved.workspace_path is not None
        assert saved.workspace_path == f"{OUTPUT_DIR}/screenshot.png"

    async def test_a_workspace_that_cannot_take_it_names_no_path(self):
        saved = SavedScreenshot.model_validate_json(
            await self._save(_Desktop(), self._ctx(uuid4(), ShellFailing(document_workspace())))
        )

        assert saved.url is not None
        assert saved.workspace_path is None

    async def test_a_desktop_that_cannot_be_captured_is_a_sentence(self):
        answer = await self._save(_Desktop(blind=True), self._ctx(uuid4()))
        assert answer == "The desktop did not return a screenshot."


class TestTheCapability:
    @pytest.fixture(autouse=True)
    def desk_allowed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", ["desk"])

    async def test_without_a_url_the_daemon_backend_says_what_to_set(self):
        with pytest.raises(ComputerError, match="daemon_url"):
            await ComputerUse(backend="daemon", daemon_token="t")._open(document_workspace())

    async def test_without_a_token_the_tool_says_where_one_comes_from(self):
        with pytest.raises(ComputerError, match="token from the organization's vault"):
            await ComputerUse(backend="daemon", daemon_url="http://desk:8765")._open(
                document_workspace()
            )

    @pytest.mark.security
    async def test_a_host_taken_off_the_allowlist_after_publish_is_not_sent_the_token(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """Publish checked the host once; the operator's list is what holds now."""
        capability = ComputerUse(backend="daemon", daemon_url="http://desk:8765", daemon_token="t")
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", [])

        with pytest.raises(ComputerError, match="does not allow computer use against 'desk'"):
            await capability._open(document_workspace())

    async def test_a_configured_daemon_is_reached_with_the_token(self):
        desktop = await ComputerUse(
            backend="daemon", daemon_url="http://desk:8765", daemon_token="t"
        )._open(document_workspace())
        assert isinstance(desktop, DaemonComputer)
        assert desktop._headers == {"Authorization": "Bearer t"}

    async def test_the_sandbox_desktop_is_opened_in_the_runs_workspace_at_the_policys_size(self):
        box = _Box()
        capability = ComputerUse(policy=ToolPolicy(max_width=1024, max_height=768))
        desktop = await capability._open(box)  # ty: ignore[invalid-argument-type] - the members it uses

        assert isinstance(desktop, SandboxComputer)
        assert "Xvfb :0 -ac -screen 0 1024x768x24" in box.ran[0][0]

    async def test_the_toolset_hands_the_runs_workspace_to_the_desktop(self):
        frames = _Frames()
        box = _Box()
        toolset = ComputerUse().get_toolset()
        ctx = _ctx(frames)
        ctx.workspace = box  # ty: ignore[invalid-assignment] - the members it uses
        await toolset.tools["computer_screenshot"].function(ctx)  # ty: ignore[unresolved-attribute] - a ComputerToolset
        await toolset.session.close_view()  # ty: ignore[unresolved-attribute] - a ComputerToolset

        assert [argv[:2] for argv, _, _ in box.ran[1:]] == [["python3", "-c"]]
        assert box.read == []

    def test_the_toolset_is_built_once_and_the_instructions_distrust_the_screen(self):
        capability = ComputerUse(factory=lambda workspace: None)  # ty: ignore[invalid-argument-type] - never awaited here
        assert capability.get_toolset() is capability.get_toolset()
        assert "untrusted" in capability.get_instructions()(_ctx())


def _build(
    config: dict[str, Any], *, secret: Any = None, resources: dict[str, Any] | None = None
) -> ComputerUse:
    definition = get("computer_use")
    capability = definition.builder(
        CapabilityBuildContext(
            binding=CapabilityBinding(capability_id="computer_use", config=config),
            config=definition.validate_config(config),
            resources=resources or {},
            secret=secret,
        )
    )
    assert isinstance(capability, ComputerUse)
    return capability


class TestRegistration:
    @pytest.mark.security
    def test_acting_can_be_held_for_approval_without_holding_looking(self):
        """Approval is the agent owner's choice, and it can stop at the clicks.

        Gating `computer_act` alone keeps the model able to look before it asks,
        which is what makes an approval request something a person can judge.
        """
        definition = get("computer_use")
        flags = {tool.id: tool.side_effecting for tool in definition.tools}

        # `computer_act` declares nothing of its own, so it takes the capability's flag.
        assert flags == {
            "computer_screenshot": False,
            "computer_act": None,
            "computer_apps": False,
            "computer_save_screenshot": False,
        }
        assert definition.side_effecting
        assert definition.scopes <= DEFAULT_GRANTED_SCOPES

        def held(binding: CapabilityBindingSpec) -> set[str]:
            return {
                tool.id
                for tool in definition.tools
                if tool_needs_approval(tool=tool, binding=binding)
            }

        assert held(CapabilityBindingSpec(id="computer_use")) == set()
        gated = CapabilityBindingSpec(id="computer_use", tool_approval={"computer_act": "required"})
        assert held(gated) == {"computer_act"}

    def test_auto_is_the_default_and_nothing_is_asked_of_the_vault(self):
        definition = get("computer_use")
        assert ComputerUseConfig().desktop == "auto"
        assert not definition.needs_secret(ComputerUseConfig())

    @pytest.mark.security
    def test_a_daemon_needs_the_organizations_token_from_its_vault(self):
        """The token is what lets an organization drive a desktop, so it is the organization's.

        The allowlist is the deployment's, so any organization may name an allowed
        host; a deployment-wide token went with it and let one organization
        drive another's desktop.
        """
        definition = get("computer_use")
        assert definition.secret is not None
        assert definition.secret.kind == SecretKind.API_KEY
        assert definition.needs_secret(ComputerUseConfig(desktop="daemon"))
        assert not hasattr(settings, "COMPUTER_DAEMON_TOKEN")

    def test_where_the_desktop_is_is_asked_first_and_only_a_daemon_has_a_url(self):
        properties = ComputerUseConfig.model_json_schema()["properties"]
        assert next(iter(properties)) == "desktop"
        assert properties["desktop"]["enum"] == ["auto", "e2b", "sandbox", "local", "daemon"]
        labels = properties["desktop"]["x-enum-labels"]
        assert labels == {
            "auto": "Automatic",
            "sandbox": "Docker / Sandbox",
            "daemon": "Remote computer",
            "local": "Local",
            "e2b": "E2B",
        }
        hints = properties["desktop"]["x-enum-descriptions"]
        assert set(hints) == set(labels)
        assert "Sandbox connection" in hints["sandbox"]
        assert "no Sandbox connection is needed" in hints["e2b"]
        for choice in labels:
            assert ComputerUseConfig.model_validate({"desktop": choice}).desktop == choice
        assert properties["daemon_url"]["x-visible-when"] == {
            "field": "desktop",
            "equals": ["daemon"],
        }

    def test_the_builder_hands_over_the_bindings_token_and_the_limits(self):
        capability = _build(
            {
                "desktop": "daemon",
                "daemon_url": "http://desk:8765",
                "max_actions": 50,
                "max_actions_per_call": 5,
                "preview": False,
            },
            secret=ApiKeySecret(api_key=SecretStr("organization-token")),
        )

        assert (capability.backend, capability.daemon_url) == ("daemon", "http://desk:8765")
        assert capability.daemon_token == "organization-token"
        assert "organization-token" not in repr(capability)
        assert capability.policy == ToolPolicy(
            max_actions=50, max_actions_per_call=5, preview=False
        )

    def test_an_empty_config_builds_an_automatically_selected_desktop(self):
        capability = _build({})
        assert (capability.backend, capability.daemon_url, capability.daemon_token) == (
            "auto",
            "",
            "",
        )

    @pytest.mark.anyio
    async def test_a_resolved_local_screen_does_not_need_a_filesystem_workspace(self):
        session = uuid4()
        capability = _build({"desktop": "local"}, resources={"local_computer_session": session})
        computer = await capability._open(document_workspace())
        assert computer._session_id == session
        assert capability._on_persons_computer(document_workspace())
        assert "launcher" in capability.get_instructions()(_ctx())

    def test_a_batch_larger_than_the_run_is_refused(self):
        with pytest.raises(ValidationError, match="cannot be larger than max_actions"):
            ComputerUseConfig(max_actions=5, max_actions_per_call=10)


class TestTheDaemonAllowlist:
    """`daemon_url` is in the spec, and the binding's token goes wherever it points."""

    def test_an_allowed_host_passes_case_folded(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", [" Desk.Internal "])
        validate_daemon_url(
            ComputerUseConfig(desktop="daemon", daemon_url="http://desk.internal:8765")
        )

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("url", "message"),
        [
            ("", "needs a daemon_url"),
            ("ftp://desk.internal", "http or https URL"),
            ("http://desk.internal:99999", "port must be a number"),
            ("http://desk.internal:8765?x=1", "no query or fragment"),
            ("http://desk.internal:8765/#top", "no query or fragment"),
            ("http://desk.internal:8765?", "no query or fragment"),
            ("http://user:secret@desk.internal:8765", "credentials out of the daemon_url"),
            ("http://token@desk.internal:8765", "credentials out of the daemon_url"),
            (
                "http://attacker.example:8765",
                "does not allow computer use against 'attacker.example'",
            ),
        ],
    )
    def test_anything_else_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, url: str, message: str
    ):
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", ["desk.internal"])
        with pytest.raises(UrlRefusedError, match=message):
            validate_daemon_url(ComputerUseConfig(desktop="daemon", daemon_url=url))

    @pytest.mark.security
    def test_a_secret_pasted_as_the_port_is_not_repeated(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", ["desk.internal"])
        with pytest.raises(UrlRefusedError) as refused:
            validate_daemon_url(
                ComputerUseConfig(
                    desktop="daemon", daemon_url="http://desk.internal:client_secret=sh-key"
                )
            )
        assert "sh-key" not in str(refused.value)
        assert "port must be a number" in str(refused.value)

    def test_the_sandbox_has_no_url_to_check(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", [])
        validate_daemon_url(ComputerUseConfig(desktop="sandbox", daemon_url="http://anything"))

    @pytest.mark.security
    def test_publish_names_an_unvetted_daemon(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", [])
        problems = _computer_use_problems(
            ComputerUseConfig(desktop="daemon", daemon_url="http://desk:8765")
        )

        assert len(problems) == 1
        assert problems[0].startswith(
            "Computer use's desktop cannot be used: This deployment does not allow"
        )

    def test_publish_passes_a_vetted_daemon_and_ignores_other_capabilities(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", ["desk"])
        assert (
            _computer_use_problems(
                ComputerUseConfig(desktop="daemon", daemon_url="http://desk:8765")
            )
            == []
        )
        assert _computer_use_problems(None) == []

    @pytest.mark.security
    def test_the_form_names_no_allowed_host(self, monkeypatch: pytest.MonkeyPatch):
        """Every organization reads the catalog; the operator's desktops are not theirs to learn."""
        monkeypatch.setattr(settings, "COMPUTER_DAEMON_ALLOWED_HOSTS", ["private-desk.corp"])
        schema: dict[str, Any] = {}
        _daemon_url_form(schema)

        assert "private-desk" not in str(schema)
        assert "private-desk" not in str(ComputerUseConfig.model_json_schema())


class TestPublishingADesktopInTheSandbox:
    @staticmethod
    def _spec(*bindings: dict[str, Any]) -> AgentSpec:
        return AgentSpec.model_validate(
            {"name": "operator", "model_profile_id": str(uuid4()), "capabilities": list(bindings)}
        )

    @staticmethod
    def _on(**config: Any) -> dict[str, Any]:
        """A Sandbox binding on a named connection."""
        return {
            "id": "sandbox",
            "config": {"backend": "service", "connection_id": str(uuid4()), **config},
        }

    @staticmethod
    def _connection(
        monkeypatch: pytest.MonkeyPatch, *, kind: str = "docker", default_runtime: str | None = None
    ) -> None:
        connection = MagicMock(kind=kind, default_runtime=default_runtime)
        connection.name = "Local sandbox"
        monkeypatch.setattr(sandbox_connection_repo, "get", AsyncMock(return_value=connection))

    @staticmethod
    async def _problems(spec: AgentSpec) -> list[str]:
        ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.OWNER)
        return await _computer_use_sandbox_problems(MagicMock(), ctx, spec)

    @pytest.mark.parametrize(
        "sandbox",
        [None, {"id": "sandbox", "config": {"backend": "state"}}],
    )
    async def test_a_desktop_in_a_sandbox_the_agent_does_not_have_is_refused(
        self, sandbox: dict[str, Any] | None
    ):
        bindings = [{"id": "computer_use", "config": {"desktop": "sandbox"}}] + (
            [sandbox] if sandbox else []
        )
        assert await self._problems(self._spec(*bindings)) == [
            "Computer use's desktop runs in the agent's sandbox, so it needs the Sandbox "
            "capability on a sandbox connection, on the 'desktop' runtime."
        ]

    async def test_a_desktop_sandbox_without_a_shell_tool_is_enough(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        self._connection(monkeypatch)
        spec = self._spec(
            {"id": "computer_use", "config": {"desktop": "sandbox"}},
            self._on(runtime="desktop", include_execute=False),
        )
        assert await self._problems(spec) == []

    async def test_the_connections_default_runtime_is_the_one_read(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """A spec naming no runtime gets the connection's, as a run does."""
        self._connection(monkeypatch, default_runtime="desktop")
        assert (
            await self._problems(
                self._spec({"id": "computer_use", "config": {"desktop": "sandbox"}}, self._on())
            )
            == []
        )

    async def test_the_organizations_own_sandbox_is_read_where_no_connection_is_named(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        local = MagicMock(kind="docker", default_runtime="desktop")
        monkeypatch.setattr(
            SandboxConnectionService, "ensure_local_connection", AsyncMock(return_value=local)
        )
        spec = self._spec(
            {"id": "computer_use", "config": {"desktop": "sandbox"}},
            {"id": "sandbox", "config": {"backend": "service"}},
        )
        assert await self._problems(spec) == []

    @pytest.mark.parametrize(
        ("runtime", "default_runtime", "named"),
        [
            # The shipped default, which has no display - the case that published
            # and then failed its first screenshot.
            ("workbench", None, "the 'workbench' runtime"),
            # The spec's choice wins over the connection's, as it does at run time.
            ("workbench", "desktop", "the 'workbench' runtime"),
            ("python", None, "the 'python' runtime"),
            # Nothing named: the host decides, and publish cannot see what it has.
            (None, None, "whichever runtime its host defaults to"),
        ],
    )
    async def test_a_sandbox_on_any_other_runtime_is_refused(
        self,
        monkeypatch: pytest.MonkeyPatch,
        runtime: str | None,
        default_runtime: str | None,
        named: str,
    ):
        self._connection(monkeypatch, default_runtime=default_runtime)
        spec = self._spec(
            {"id": "computer_use", "config": {"desktop": "sandbox"}}, self._on(runtime=runtime)
        )

        assert await self._problems(spec) == [
            "Computer use's desktop needs the sandbox's 'desktop' runtime, and this agent's "
            f"sandbox would run on {named}. Set the Sandbox capability's runtime to 'desktop'."
        ]

    async def test_a_daytona_sandbox_is_refused(self, monkeypatch: pytest.MonkeyPatch):
        """It runs its own image whatever runtime the spec names."""
        self._connection(monkeypatch, kind="daytona")
        spec = self._spec(
            {"id": "computer_use", "config": {"desktop": "sandbox"}}, self._on(runtime="desktop")
        )

        assert await self._problems(spec) == [
            "Computer use's desktop needs the 'desktop' runtime, and the Daytona connection "
            "'Local sandbox' runs no runtime of ours. Put the sandbox on a sandbox service "
            "connection."
        ]

    async def test_a_boxd_sandbox_is_refused(self, monkeypatch: pytest.MonkeyPatch):
        """Its runtime names a snapshot, not the desktop computer use drives."""
        self._connection(monkeypatch, kind="boxd")
        spec = self._spec(
            {"id": "computer_use", "config": {"desktop": "sandbox"}}, self._on(runtime="desktop")
        )

        assert await self._problems(spec) == [
            "Computer use's desktop needs the 'desktop' runtime, and the boxd connection "
            "'Local sandbox' runs no runtime of ours. Put the sandbox on a sandbox service "
            "connection."
        ]

    async def test_a_connection_this_organization_does_not_have_is_left_to_the_sandbox_check(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """`_sandbox_problems` names it already; a second sentence adds nothing."""
        monkeypatch.setattr(sandbox_connection_repo, "get", AsyncMock(return_value=None))
        spec = self._spec(
            {"id": "computer_use", "config": {"desktop": "sandbox"}}, self._on(runtime="desktop")
        )

        assert await self._problems(spec) == []

    @pytest.mark.parametrize(
        "binding",
        [
            {"id": "computer_use", "config": {"desktop": "daemon"}},
            {"id": "computer_use", "enabled": False},
            {"id": "computer_use", "config": {"desktop": "cloud"}},
        ],
    )
    async def test_a_daemon_a_disabled_binding_or_a_broken_config_is_not_asked(
        self, binding: dict[str, Any]
    ):
        assert await self._problems(self._spec(binding)) == []


@pytest.mark.anyio
@pytest.mark.parametrize("failed_after_release", [False, True])
async def test_live_takeover_discards_the_agents_old_coordinates(
    monkeypatch: pytest.MonkeyPatch, failed_after_release: bool
) -> None:
    from unittest.mock import AsyncMock, MagicMock

    from app.agents.capabilities.computer_use import _toolset as module
    from app.services.live_browse import BrowserCommand

    desktop = _Desktop(size=(100, 80), native=(100, 80))
    chat = _Frames()
    ctx = _ctx(chat)
    ctx.deps.organization_id = uuid4()
    ctx.deps.user_id = str(uuid4())
    ctx.deps.source_room_ids = (uuid4(),)
    owner = ctx.deps.user_id

    async def give_back(_timeout: float) -> BrowserCommand:
        desktop.blind = failed_after_release
        return BrowserCommand(type="give_back", by_user_id=owner)

    control = MagicMock(
        poll=AsyncMock(return_value=BrowserCommand(type="take_over", by_user_id=owner)),
        wait=AsyncMock(side_effect=give_back),
    )
    opened, published = AsyncMock(), AsyncMock()
    monkeypatch.setattr(module.live_browse, "available", lambda: True)
    monkeypatch.setattr(module.live_browse, "open_view", opened)
    monkeypatch.setattr(module.live_browse, "publish", published)
    monkeypatch.setattr(module.live_browse, "LiveControl", lambda _run, _call: control)
    toolset = _toolset(desktop, ToolPolicy(preview=not failed_after_release))
    tools = {name: tool.function for name, tool in toolset.tools.items()}
    async with toolset:
        await tools["computer_screenshot"](ctx)
        answer = await tools["computer_act"](ctx, [Click(x=10, y=10)])
        if failed_after_release:
            assert answer == "The desktop did not return a screenshot."
        else:
            assert module.TOLD in _said(answer)[0]
    assert desktop.performed == []
    assert desktop.closed == 1
    assert opened.await_args is not None
    metadata = opened.await_args.args[2]
    assert metadata.organization_id == ctx.deps.organization_id
    assert metadata.source_room_ids == ctx.deps.source_room_ids
    assert metadata.user_id == ctx.deps.user_id
    assert metadata.personal is False
    kinds = [call.args[2].kind for call in published.await_args_list]
    assert "browser_held" in kinds and "browser_released" in kinds
    assert kinds[-1] == "browser_finished"
    assert bool(chat.events) is not failed_after_release
