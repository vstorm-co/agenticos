"""The meeting's sandbox browser: the tab the bot drives, and the session around it (#2093)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel, ValidationError
from pydantic_ai_backends.browser import BrowserError
from pydantic_ai_backends.workspaces import SandboxdWorkspace

from app.services.meetings import _browser
from app.services.meetings._browser import CdpMeetPage, SandboxTarget, meet_page, session_name
from app.services.meetings.google_meet import PageGone

pytestmark = pytest.mark.anyio

ORG = UUID("00000000-0000-4000-8000-000000000001")
MEETING = UUID("00000000-0000-4000-8000-0000000000aa")


@dataclass
class FakeTransport:
    replies: dict[str, object] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, object], str | None]] = field(default_factory=list)

    async def call(
        self, method: str, params: Mapping[str, object], *, session_id: str | None = None
    ) -> dict[str, object]:
        self.calls.append((method, dict(params), session_id))
        reply = self.replies.get(method, {})
        if isinstance(reply, BaseException):
            raise reply
        assert isinstance(reply, dict)
        return reply


def page(transport: FakeTransport) -> CdpMeetPage:
    return CdpMeetPage(transport, "tab-session")  # type: ignore[arg-type]  # a structural fake of CDPTransport


class TestTab:
    async def test_a_value_comes_back_by_value_on_the_tabs_own_session(self):
        transport = FakeTransport({"Runtime.evaluate": {"result": {"value": [1]}}})

        assert await page(transport).evaluate("1") == [1]
        assert transport.calls == [
            ("Runtime.evaluate", {"expression": "1", "returnByValue": True}, "tab-session")
        ]

    @pytest.mark.parametrize(
        "reply", [{"exceptionDetails": {"text": "boom"}}, {"result": "odd"}, {}]
    )
    async def test_a_probe_that_throws_or_returns_nothing_reads_as_not_found(self, reply):
        transport = FakeTransport({"Runtime.evaluate": reply})

        assert await page(transport).evaluate("probe()") is None

    @pytest.mark.parametrize("error", [BrowserError("closed"), TimeoutError()])
    async def test_a_browser_failure_is_page_gone(self, error):
        transport = FakeTransport({"Runtime.evaluate": error})

        with pytest.raises(PageGone):
            await page(transport).evaluate("1")

    async def test_a_navigation_that_fails_is_page_gone(self):
        transport = FakeTransport({"Page.navigate": {"errorText": "net::ERR_BLOCKED"}})

        with pytest.raises(PageGone):
            await page(transport).navigate("https://meet.google.com/abc-defg-hij")

        await page(FakeTransport()).navigate("https://meet.google.com/abc-defg-hij")

    async def test_a_click_is_a_trusted_press_and_release_and_typing_replaces_the_field(self):
        transport = FakeTransport()
        tab = page(transport)

        await tab.hover(1, 2)
        await tab.replace_text(5, 6, "Notes")

        kinds = [params.get("type") for method, params, _ in transport.calls]
        assert kinds == [
            "mouseMoved",
            "mouseMoved",
            "mousePressed",
            "mouseReleased",
            "rawKeyDown",
            "keyUp",
            None,
        ]
        assert transport.calls[4][1]["commands"] == ["selectAll"]
        assert transport.calls[-1][:2] == ("Input.insertText", {"text": "Notes"})


@dataclass
class FakeProvider:
    provider: str = "sandboxd"
    access: object = field(
        default_factory=lambda: SimpleNamespace(session_id="sess", token="sess-token")
    )
    destroyed: list[object] = field(default_factory=list)
    destroy_error: Exception | None = None
    entered: bool = False

    async def __aenter__(self) -> FakeProvider:
        self.entered = True
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.entered = False

    def backend(self) -> FakeProvider:
        return self

    def session_access(self) -> object:
        return self.access

    async def destroy(self, ref: object) -> None:
        self.destroyed.append(ref)
        if self.destroy_error is not None:
            raise self.destroy_error


class FakeWorkspace:
    def __init__(self, backend: FakeProvider) -> None:
        self.backend = backend

    async def working_dir(self) -> str:
        return "/workspace"


@pytest.fixture
def sandbox(monkeypatch):
    provider = FakeProvider()
    transport = FakeTransport({"Target.attachToTarget": {"sessionId": "tab-session"}})
    started: dict[str, object] = {}

    class FakeConnection:
        def __init__(self) -> None:
            self.transport = transport
            self.browser = SimpleNamespace(context_id="ctx", new_tab=self._new_tab)

        async def _new_tab(self) -> object:
            return SimpleNamespace(id="target-1")

        async def __aenter__(self) -> FakeConnection:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

    class FakeBrowser:
        def __init__(self, service_url: str, session_id: str, token: str) -> None:
            started["opened"] = (service_url, session_id, token)

        async def start(self, **options: object) -> SimpleNamespace:
            started.update(options)
            # sandboxd's monotonic clock, and its own cap on an interactive browser.
            lifetime = options["lifetime_seconds"]
            assert isinstance(lifetime, int)
            return SimpleNamespace(created_at=500.5, expires_at=500.5 + min(lifetime, 3600))

        async def connect(self) -> FakeConnection:
            return FakeConnection()

    workspaces: list[tuple[SandboxTarget, UUID, UUID]] = []

    def workspace(
        target: SandboxTarget, *, organization_id: UUID, meeting_id: UUID
    ) -> FakeProvider:
        workspaces.append((target, organization_id, meeting_id))
        return provider

    monkeypatch.setattr(_browser, "workspace", workspace)
    monkeypatch.setattr(_browser, "Workspace", FakeWorkspace)
    monkeypatch.setattr(_browser, "SandboxdBrowser", FakeBrowser)
    return SimpleNamespace(
        provider=provider, transport=transport, started=started, workspaces=workspaces
    )


TARGET = SandboxTarget("http://sandboxd:8080", "org-token")


class TestSession:
    async def test_the_tab_is_opened_with_devices_denied_and_the_session_destroyed_after(
        self, sandbox
    ):
        async with meet_page(
            TARGET, organization_id=ORG, meeting_id=MEETING, lifetime_seconds=200_000
        ) as opened:
            tab = opened.page
            assert isinstance(tab, CdpMeetPage)
            assert tab.session_id == "tab-session"
            assert opened.lifetime_seconds == 3600
            assert sandbox.provider.destroyed == []

        assert sandbox.started["opened"] == ("http://sandboxd:8080", "sess", "sess-token")
        assert sandbox.started["lifetime_seconds"] == 86400
        assert sandbox.started["idle_seconds"] == _browser.IDLE_SECONDS
        denied = [
            params["permission"]
            for method, params, _ in sandbox.transport.calls
            if method == "Browser.setPermission"
        ]
        assert denied == [{"name": "camera"}, {"name": "microphone"}]
        assert sandbox.transport.calls[-1][:2] == (
            "Target.attachToTarget",
            {"targetId": "target-1", "flatten": True},
        )
        [ref] = sandbox.provider.destroyed
        assert ref.id == session_name(MEETING) == f"meeting-{MEETING.hex}"

    async def test_a_browser_that_refuses_the_permission_still_opens_the_tab(self, sandbox):
        sandbox.transport.replies["Browser.setPermission"] = BrowserError("unsupported")

        async with meet_page(
            TARGET, organization_id=ORG, meeting_id=MEETING, lifetime_seconds=60
        ) as opened:
            assert isinstance(opened.page, CdpMeetPage)
            assert opened.page.session_id == "tab-session"
            assert opened.lifetime_seconds == 60

    async def test_a_tab_that_will_not_attach_fails_and_still_destroys_the_session(self, sandbox):
        sandbox.transport.replies["Target.attachToTarget"] = {}

        with pytest.raises(BrowserError):
            async with meet_page(
                TARGET, organization_id=ORG, meeting_id=MEETING, lifetime_seconds=60
            ):
                pass

        assert len(sandbox.provider.destroyed) == 1

    async def test_a_session_that_cannot_be_destroyed_is_logged_not_raised(self, sandbox, caplog):
        sandbox.provider.destroy_error = RuntimeError("sandboxd down")

        async with meet_page(TARGET, organization_id=ORG, meeting_id=MEETING, lifetime_seconds=60):
            pass

        assert "meeting_sandbox_destroy_failed" in caplog.text


def test_the_workspace_is_a_browser_session_named_after_the_meeting_in_the_tenant():
    workspace = _browser.workspace(TARGET, organization_id=ORG, meeting_id=MEETING)

    assert isinstance(workspace, SandboxdWorkspace)
    assert "org-token" not in repr(TARGET)


async def test_destroy_names_the_session_on_its_provider():
    provider = FakeProvider()
    meeting = uuid4()

    await _browser.destroy(provider, session_name(meeting))  # type: ignore[arg-type]  # structural fake

    [ref] = provider.destroyed
    assert (ref.provider, ref.id) == ("sandboxd", f"meeting-{meeting.hex}")


def test_a_refused_answer_is_logged_by_its_type_and_never_its_content(caplog):
    class Answer(BaseModel):
        count: int

    try:
        Answer.model_validate({"count": "session-token-123"})
    except ValidationError as error:
        _browser.log_failure("meeting_bot_failed", MEETING, error)
    unreachable = RuntimeError("sandboxd unreachable")
    _browser.log_failure("meeting_reap_failed", MEETING, unreachable)

    refused, failed = caplog.records
    assert refused.exc_info is None and "session-token-123" not in caplog.text
    assert refused.error_type == "ValidationError"
    assert failed.exc_info is not None and failed.exc_info[1] is unreachable
