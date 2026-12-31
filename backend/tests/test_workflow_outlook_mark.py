"""`outlook.message.mark`: giving a message in the organization's Outlook a status.

What is worth holding here:

* the **merge** - a category a person set is kept, and a retry adds nothing twice;
* the **order** - categories and read first, the move last, and the id it returns;
* the **mailbox** - a shared one is addressed as `/users/{address}`, the own as `/me`;
* the **grant** - one consented before writing was asked for refuses with its own
  code, never a generic 403, and reading through it is untouched;
* the **failures** - a 404 is the message gone, a 5xx a retry, and neither carries
  the token or Graph's text.
"""

import json
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import ValidationError

from app.core.permissions import CUSTOM_ROLE, Perm, Scope
from app.services import mcp_connection as mcp_connection_module
from app.services.authz.types import Credential, Execution, Principal
from app.services.mcp_connection import McpConnectionService
from app.services.portals import PortalWriteNotGranted
from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed
from app.workflows.nodes.outlook_message_mark import _handler as mark
from app.workflows.nodes.outlook_message_mark._handler import OutlookMessageMarkInput, handle

pytestmark = pytest.mark.anyio

TOKEN = "eyJ0eXAi.fixture-graph-token-7731"
MESSAGE = "AAkALgAAAAAAHYQDEapmEc2byACqAC-EWg0A-immutable="
MOVED = "AAkALgAAAAAAHYQDEapmEc2byACqAC-EWg0A-moved="
SHARED = "invoices@corp.test"
READ_SCOPES = [
    "https://graph.microsoft.com/Mail.Read",
    "https://graph.microsoft.com/Mail.Read.Shared",
    "offline_access",
]
WRITE_SCOPES = [
    "https://graph.microsoft.com/Mail.ReadWrite",
    "https://graph.microsoft.com/Mail.ReadWrite.Shared",
]


class _Graph:
    """A Microsoft Graph holding one message, answering the requests the step makes.

    `fail` answers every request with that status, and a body that echoes the
    bearer token - what a careless log line would leak.
    """

    def __init__(self, *, categories: list[str] | None = None, is_read: bool = False) -> None:
        self.categories = list(categories or [])
        self.is_read = is_read
        self.folder = "INBOX"
        self.folders = {"archive": "ARCHIVE", "inbox": "INBOX"}
        self.children = {("INBOX", "done"): "DONE"}
        self.fail: int | None = None
        self.move_fail: int | None = None
        self.gone = False
        self.version = 1
        # Categories another writer adds between this step's read and its patch,
        # once for each entry - what two runs marking one message at once do.
        self.races: list[list[str]] = []
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert 'IdType="ImmutableId"' in request.headers["Prefer"]
        if self.fail is not None:
            return httpx.Response(
                self.fail,
                json={"error": {"code": "ErrorStatus", "message": f"Bearer {TOKEN} echoed"}},
            )
        path = request.url.path.removeprefix("/v1.0").removeprefix("/me")
        if path.startswith("/users/"):
            path = "/" + path.removeprefix("/users/").partition("/")[2]
        if path.startswith("/messages/"):
            return self._message(request, path)
        if path.startswith("/mailFolders/") and path.endswith("/childFolders"):
            parent = path.split("/")[2]
            name = request.url.params["$filter"].split("'")[1]
            child = self.children.get((parent, name))
            return httpx.Response(200, json={"value": [{"id": child}] if child else []})
        if path == "/mailFolders":
            return httpx.Response(200, json={"value": []})
        found = self.folders.get(path.split("/")[2])
        if found is None:
            return httpx.Response(404, json={"error": {"code": "ErrorFolderNotFound"}})
        return httpx.Response(200, json={"id": found})

    def _message(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.gone:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
        if request.method == "PATCH":
            if self.races:
                self.categories = [*self.categories, *self.races.pop(0)]
                self.version += 1
            if request.headers.get("If-Match") not in (None, self._etag()):
                return httpx.Response(412, json={"error": {"code": "ErrorIrresolvableConflict"}})
            body = json.loads(request.content)
            self.categories = body.get("categories", self.categories)
            self.is_read = body.get("isRead", self.is_read)
            self.version += 1
        elif request.method == "POST" and path.endswith("/move"):
            if self.move_fail is not None:
                return httpx.Response(self.move_fail, json={"error": {"code": "ErrorAccessDenied"}})
            self.folder = json.loads(request.content)["destinationId"]
            return httpx.Response(201, json={"id": MOVED})
        return httpx.Response(
            200,
            json={
                "id": MESSAGE,
                "@odata.etag": self._etag(),
                "categories": self.categories,
                "isRead": self.is_read,
            },
        )

    def _etag(self) -> str:
        return f'W/"v{self.version}"'

    def sent(self, method: str) -> list[httpx.Request]:
        return [request for request in self.requests if request.method == method]


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> _Graph:
    found = _Graph()
    original = httpx.AsyncClient.__init__

    def patched(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        kwargs["transport"] = httpx.MockTransport(found.handler)
        original(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched)
    return found


def _grant(*, scopes: list[str], enabled: bool = True) -> MagicMock:
    return MagicMock(is_enabled=enabled, granted_scopes=scopes)


@pytest.fixture
def grant(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """The organization's Outlook grant, read through the real write-token check."""
    held = MagicMock(
        get_portal_grant=AsyncMock(return_value=_grant(scopes=READ_SCOPES + WRITE_SCOPES))
    )

    @asynccontextmanager
    async def session():
        yield AsyncMock()

    monkeypatch.setattr(mcp_connection_module, "mcp_connection_repo", held)
    monkeypatch.setattr(mcp_connection_module, "_oauth_access_token", AsyncMock(return_value=TOKEN))
    monkeypatch.setattr(mark, "get_worker_db_context", session)
    return held


def _dispatch(*, role: str = "owner") -> context.DispatchContext:
    org = uuid.uuid4()
    return context.DispatchContext(
        organization_id=org,
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=Principal(
            user_id=uuid.uuid4(),
            organization_id=org,
            active_member_role=role,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        resumed_agent_run_id=None,
        run_input={},
        triggered_by="outlook",
    )


async def _mark(*, role: str = "owner", **fields: Any) -> Completed[Any] | Failed:
    node_input = OutlookMessageMarkInput(message_id=MESSAGE, **fields)
    with context.dispatching_as(_dispatch(role=role)):
        result = await handle(None, node_input)
    assert isinstance(result, Completed | Failed)
    return result


def _code(result: object) -> str:
    assert isinstance(result, Failed), result
    return result.error.code


@pytest.mark.usefixtures("grant")
class TestTheMerge:
    async def test_categories_a_person_set_stay_and_none_is_added_twice(self, graph: _Graph):
        graph.categories = ["Finance", "processed by agent"]

        result = await _mark(categories=["Processed by agent", "To check", "to check"])

        assert isinstance(result, Completed)
        expected = ["Finance", "processed by agent", "To check"]
        assert result.output.categories == expected
        [patch] = graph.sent("PATCH")
        assert json.loads(patch.content) == {"categories": expected}

    async def test_a_retry_that_finds_everything_done_changes_nothing(self, graph: _Graph):
        graph.categories = ["To check"]
        graph.is_read = True

        result = await _mark(categories=["To check"], mark_read=True)

        assert isinstance(result, Completed)
        assert graph.sent("PATCH") == []
        assert result.output.message_id == MESSAGE

    async def test_a_category_another_writer_added_meanwhile_is_kept(self, graph: _Graph):
        """#3959 review: two runs read [A], one wrote [A, B], the other [A, C]."""
        graph.categories = ["A"]
        graph.races = [["C"]]

        result = await _mark(categories=["B"])

        assert isinstance(result, Completed)
        assert graph.categories == ["A", "C", "B"]
        assert result.output.categories == ["A", "C", "B"]
        first, second = graph.sent("PATCH")
        assert first.headers["If-Match"] == 'W/"v1"'
        assert second.headers["If-Match"] == 'W/"v2"'

    async def test_a_message_that_keeps_changing_stops_after_a_few_reads(self, graph: _Graph):
        graph.races = [["X"], ["Y"], ["Z"]]

        result = await _mark(categories=["B"])

        assert _code(result) == "OUTLOOK_CALL_FAILED"
        assert len(graph.sent("PATCH")) == 3

    async def test_mark_unread_before_move_preserves_categories(self, graph: _Graph):
        graph.is_read = True
        graph.categories = ["Finance"]
        result = await _mark(mark_unread=True, mailbox=SHARED, move_to_folder="Inbox/Done")
        assert isinstance(result, Completed)
        assert result.output.message_id == MOVED
        assert result.output.categories == ["Finance"]
        assert graph.is_read is False
        writes = [r for r in graph.requests if r.method in {"PATCH", "POST"}]
        assert [r.method for r in writes] == ["PATCH", "POST"]
        assert json.loads(writes[0].content) == {"isRead": False}

    async def test_unread_retry_leaves_unread_mail_untouched(self, graph: _Graph):
        assert isinstance(await _mark(mark_unread=True), Completed)
        assert graph.is_read is False
        assert not graph.sent("PATCH")

    @pytest.mark.parametrize("options", [{}, {"mark_read": False}])
    async def test_existing_workflows_keep_read_mail_read(
        self, graph: _Graph, options: dict[str, bool]
    ):
        graph.is_read = True
        assert isinstance(await _mark(move_to_folder="Inbox/Done", **options), Completed)
        assert graph.is_read is True
        assert not graph.sent("PATCH")

    async def test_conflicting_read_states_fail_before_graph(self, graph: _Graph):
        with pytest.raises(ValidationError, match="Choose either"):
            await _mark(mark_unread=True, mark_read=True)
        assert not graph.requests

    async def test_refused_move_reports_unread(self, graph: _Graph):
        graph.is_read = True
        graph.move_fail = 403
        result = await _mark(mark_unread=True, move_to_folder="archive")
        assert isinstance(result, Failed)
        assert result.error.details["applied"] == ["unread"]

    async def test_mark_read_patches_the_read_state(self, graph: _Graph):
        result = await _mark(mark_read=True)

        assert isinstance(result, Completed)
        [patch] = graph.sent("PATCH")
        assert json.loads(patch.content) == {"isRead": True}
        assert graph.is_read is True


@pytest.mark.usefixtures("grant")
class TestTheMove:
    async def test_the_move_comes_last_and_hands_on_the_id_graph_returned(self, graph: _Graph):
        result = await _mark(categories=["Processed by agent"], move_to_folder="Inbox/Done")

        assert isinstance(result, Completed)
        assert result.output.message_id == MOVED
        assert graph.folder == "DONE"
        methods = [request.method for request in graph.requests]
        assert methods.index("PATCH") < methods.index("POST")
        [move] = graph.sent("POST")
        assert move.url.path.endswith(f"/messages/{MESSAGE}/move")
        assert json.loads(move.content) == {"destinationId": "DONE"}

    async def test_a_well_known_folder_is_named_whatever_its_case(self, graph: _Graph):
        result = await _mark(move_to_folder="/Archive/")

        assert isinstance(result, Completed)
        assert graph.folder == "ARCHIVE"

    async def test_a_folder_the_mailbox_does_not_have_is_its_own_failure(self, graph: _Graph):
        result = await _mark(categories=["Not an invoice"], move_to_folder="Nowhere")

        assert _code(result) == "OUTLOOK_FOLDER_NOT_FOUND"
        assert graph.sent("POST") == []
        # #3959 review: the folder is found before anything is written.
        assert graph.sent("PATCH") == []
        assert graph.categories == []

    async def test_a_refused_move_says_what_was_already_changed(self, graph: _Graph):
        graph.move_fail = 403

        result = await _mark(categories=["Processed by agent"], move_to_folder="archive")

        assert _code(result) == "OUTLOOK_ACCESS_DENIED"
        assert isinstance(result, Failed)
        assert result.error.details["applied"] == ["categories"]
        assert graph.categories == ["Processed by agent"]


@pytest.mark.usefixtures("grant")
class TestTheMailbox:
    async def test_the_accounts_own_mailbox_is_me(self, graph: _Graph):
        await _mark(categories=["Processed by agent"], move_to_folder="archive")

        assert {request.url.path.split("/")[2] for request in graph.requests} == {"me"}

    async def test_a_shared_mailbox_is_addressed_by_its_address(self, graph: _Graph):
        result = await _mark(
            mailbox=SHARED, categories=["Processed by agent"], move_to_folder="archive"
        )

        assert isinstance(result, Completed)
        assert result.output.mailbox == SHARED
        assert {request.url.path.split("/")[3] for request in graph.requests} == {SHARED}
        assert all(request.url.path.startswith("/v1.0/users/") for request in graph.requests)

    async def test_only_graphs_own_origin_is_called(self, graph: _Graph):
        await _mark(mailbox=SHARED, categories=["x"], mark_read=True, move_to_folder="archive")

        assert {(r.url.scheme, r.url.host) for r in graph.requests} == {
            ("https", "graph.microsoft.com")
        }

    def test_the_triggers_empty_mailbox_binds_and_a_path_does_not(self):
        assert OutlookMessageMarkInput(message_id=MESSAGE, mailbox="").mailbox == ""
        with pytest.raises(ValueError, match="mailbox"):
            OutlookMessageMarkInput(message_id=MESSAGE, mailbox="../me@corp.test/x")


class TestTheGrant:
    @pytest.mark.security
    async def test_own_scope_cannot_write_through_the_organization_grant(
        self, graph: _Graph, grant: MagicMock
    ) -> None:
        run = _dispatch(role=CUSTOM_ROLE)
        restricted = replace(run.auth, role_perms=((Perm.MCP_MANAGE, Scope.OWN),))
        with context.dispatching_as(replace(run, auth=restricted)):
            result = await handle(None, OutlookMessageMarkInput(message_id=MESSAGE))
        assert _code(result) == "OUTLOOK_MARK_NOT_ALLOWED"
        grant.get_portal_grant.assert_not_awaited()
        assert graph.requests == []

    async def test_a_read_only_grant_names_the_reconnect(self, graph: _Graph, grant: MagicMock):
        """Not a 403 from Graph: the step refuses before calling it, and says what fixes it."""
        grant.get_portal_grant.return_value = _grant(scopes=READ_SCOPES)

        result = await _mark(categories=["Processed by agent"])

        assert _code(result) == "OUTLOOK_WRITE_NOT_GRANTED"
        assert isinstance(result, Failed)
        assert "Reconnect" in result.error.message
        assert result.error.retryable is False
        assert graph.requests == []

    async def test_the_read_token_of_a_read_only_grant_is_untouched(self, grant: MagicMock):
        """What the trigger's attachments read with does not ask for the write scopes."""
        grant.get_portal_grant.return_value = _grant(scopes=READ_SCOPES)
        service = McpConnectionService(AsyncMock())

        assert (
            await service.portal_read_token(organization_id=uuid.uuid4(), portal_key="microsoft")
            == TOKEN
        )
        with pytest.raises(PortalWriteNotGranted):
            await service.portal_write_token(organization_id=uuid.uuid4(), portal_key="microsoft")

    async def test_bare_scope_names_count_as_granted(self, grant: MagicMock):
        grant.get_portal_grant.return_value = _grant(
            scopes=["Mail.ReadWrite", "Mail.ReadWrite.Shared"]
        )

        token = await McpConnectionService(AsyncMock()).portal_write_token(
            organization_id=uuid.uuid4(), portal_key="microsoft"
        )

        assert token == TOKEN

    @pytest.mark.parametrize(
        "held", [None, _grant(scopes=READ_SCOPES + WRITE_SCOPES, enabled=False)]
    )
    async def test_no_usable_grant_is_not_connected(self, graph: _Graph, grant: MagicMock, held):
        grant.get_portal_grant.return_value = held

        assert _code(await _mark(categories=["x"])) == "OUTLOOK_NOT_CONNECTED"
        assert graph.requests == []

    async def test_a_principal_without_mcp_manage_changes_nothing(
        self, graph: _Graph, grant: MagicMock
    ):
        assert _code(await _mark(role="member", categories=["x"])) == "OUTLOOK_MARK_NOT_ALLOWED"
        grant.get_portal_grant.assert_not_awaited()
        assert graph.requests == []


@pytest.mark.usefixtures("grant")
class TestTheFailures:
    async def test_a_message_that_is_gone_says_so_and_is_not_retried(self, graph: _Graph):
        graph.gone = True

        result = await _mark(categories=["x"])

        assert _code(result) == "OUTLOOK_MESSAGE_NOT_FOUND"
        assert isinstance(result, Failed) and result.error.retryable is False

    @pytest.mark.parametrize("status", [429, 500, 503])
    async def test_a_busy_or_failing_graph_is_retried(self, graph: _Graph, status: int):
        graph.fail = status

        result = await _mark(categories=["x"])

        assert _code(result) == "OUTLOOK_UNREACHABLE"
        assert isinstance(result, Failed) and result.error.retryable is True

    async def test_an_unreachable_graph_is_retried(self, monkeypatch, graph: _Graph):
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route", request=request)

        monkeypatch.setattr(graph, "handler", refuse)

        result = await _mark(categories=["x"])

        assert _code(result) == "OUTLOOK_UNREACHABLE"
        assert isinstance(result, Failed) and result.error.retryable is True

    @pytest.mark.parametrize(
        ("status", "code"), [(403, "OUTLOOK_ACCESS_DENIED"), (400, "OUTLOOK_CALL_FAILED")]
    )
    async def test_a_refusal_is_not_retried(self, graph: _Graph, status: int, code: str):
        graph.fail = status

        result = await _mark(categories=["x"])

        assert _code(result) == code
        assert isinstance(result, Failed) and result.error.retryable is False

    @pytest.mark.security
    async def test_nothing_secret_reaches_the_failure_or_the_log(
        self, graph: _Graph, caplog: pytest.LogCaptureFixture
    ):
        graph.fail = 403
        caplog.set_level(logging.DEBUG)

        result = await _mark(categories=["x"])

        assert isinstance(result, Failed)
        written = result.model_dump_json() + caplog.text
        assert TOKEN not in written
        assert "echoed" not in written
        # Graph's machine-readable code is kept, as every Graph read keeps it.
        assert result.error.details == {"status": 403, "codes": ["errorstatus"]}


async def test_a_step_with_no_message_is_refused():
    assert _code(await handle(None, None)) == "OUTLOOK_MARK_NOT_CONFIGURED"
