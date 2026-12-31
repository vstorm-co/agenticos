"""The Teams steps: post as a Teams bot, hand on the message's id, edit it later.

The adapter is the real `TeamsAdapter`; only its HTTP layer is a stand-in, so
what is under test is the request Teams would receive - which conversation,
which thread, which activity - and how each of Teams' refusals reads.
"""

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, create_autospec

import httpx
import pytest

from app.core.permissions import OrgRoleName
from app.services.authz.types import Credential, Execution, Principal
from app.services.channels.teams import TeamsAdapter
from app.services.channels.teams_auth import TeamsCredentials
from app.services.workflow_execution import context
from app.workflows._registry import REGISTRY, load_builtins
from app.workflows.contracts.io import Binding, LiteralValue, NodeOutputRef, TemplateValue
from app.workflows.contracts.results import Completed, Failed
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.validate import validate_graph
from app.workflows.nodes import _channels, _teams
from app.workflows.nodes._channels import WORKFLOW_PLATFORMS, ChannelBotConfig, check_listening_bot
from app.workflows.nodes.teams_message_send._handler import TeamsMessageSendInput
from app.workflows.nodes.teams_message_send._handler import handle as send
from app.workflows.nodes.teams_message_update._handler import TeamsMessageUpdateInput
from app.workflows.nodes.teams_message_update._handler import handle as update

pytestmark = pytest.mark.anyio

BOT_ID = uuid.uuid4()
ORGANIZATION = uuid.uuid4()
CONVERSATION = uuid.uuid4()
TEAMS_ID = "19:finance@thread.tacv2"
SERVICE = "https://smba.trafficmanager.net/emea/"
CONFIG = ChannelBotConfig(bot_id=BOT_ID)


def _dispatch(organization_id: uuid.UUID) -> context.DispatchContext:
    return context.DispatchContext(
        organization_id=organization_id,
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=Principal(
            user_id=uuid.uuid4(),
            organization_id=organization_id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        resumed_agent_run_id=None,
    )


class Teams:
    """The Bot Connector stand-in: records each request, answers with `status`."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 200
        self.answer: dict[str, Any] = {"id": "1700000000001"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.answer)


@pytest.fixture
def teams(monkeypatch: pytest.MonkeyPatch) -> Teams:
    """A usable Teams bot, in the channel `CONVERSATION`, behind a stand-in Connector."""
    connector = Teams()
    adapter = TeamsAdapter()
    adapter._client = httpx.AsyncClient(transport=httpx.MockTransport(connector))
    monkeypatch.setattr(adapter.auth, "access_token", AsyncMock(return_value="access"))

    @asynccontextmanager
    async def session() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    bot = MagicMock(platform="teams", api_base_url=None)
    row = MagicMock(
        organization_id=ORGANIZATION,
        bot_id=BOT_ID,
        conversation_id=TEAMS_ID,
        service_url=SERVICE,
        conversation_type="channel",
        tenant_id="tenant",
    )
    row.name = "Finance"
    # Autospecced, so a change to the repository's signature fails here and not in production.
    connector.get_by_id = create_autospec(
        _teams.teams_conversation_repo.get_by_id, return_value=row
    )
    monkeypatch.setattr(_channels, "get_worker_db_context", session)
    monkeypatch.setattr(_channels, "_usable_bot", AsyncMock(return_value=bot))
    monkeypatch.setattr(_channels, "teams_adapter", lambda: adapter)
    monkeypatch.setattr(
        _channels,
        "unseal_bot_token",
        lambda _bot: TeamsCredentials("app", "tenant", "secret").encode(),
    )
    monkeypatch.setattr(_teams.teams_conversation_repo, "get_by_id", connector.get_by_id)
    connector.row = row
    return connector


async def _run(handle, node_input) -> Any:
    with context.dispatching_as(_dispatch(ORGANIZATION)):
        return await handle(CONFIG, node_input)


class TestSend:
    @pytest.mark.parametrize("attempt_no", [1, 2])
    async def test_only_a_link_continues_immediately(self, teams, attempt_no):
        from dataclasses import replace

        with context.dispatching_as(replace(_dispatch(ORGANIZATION), attempt_no=attempt_no)):
            result = await send(
                CONFIG,
                TeamsMessageSendInput.model_validate(
                    {
                        "conversation_id": CONVERSATION,
                        "text": "Check",
                        "buttons": [
                            {"label": "Open", "url": "https://example.org"},
                        ],
                    }
                ),
            )
        assert isinstance(result, Completed)
        assert result.output.message_id == "1700000000001"
        assert "choice" not in result.output.model_dump()

    async def test_link_and_reply_share_a_card_and_wait_keeps_the_activity_id(self, teams):
        from app.services.workflow_execution.channel_buttons import ButtonWait

        result = await _run(
            send,
            TeamsMessageSendInput.model_validate(
                {
                    "conversation_id": CONVERSATION,
                    "text": "Check",
                    "buttons": [
                        {"label": "Open", "url": "https://example.org"},
                        {"label": "Yes", "value": "ok"},
                    ],
                }
            ),
        )
        assert isinstance(result, ButtonWait)
        assert result.message_id == "1700000000001"
        assert result.button_values == ["", "ok"]
        card = json.loads(teams.requests[0].content)["attachments"][0]["content"]
        link, reply = card["actions"]
        assert link == {"type": "Action.OpenUrl", "title": "Open", "url": "https://example.org"}
        assert reply["type"] == "Action.Execute"
        assert next(iter(reply["data"].values())).startswith("aoswf:")

    async def test_the_message_is_posted_to_the_channel_and_its_id_handed_on(self, teams):
        result = await _run(
            send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="**Needs review**")
        )

        assert isinstance(result, Completed)
        assert result.output.model_dump() == {
            "conversation_id": CONVERSATION,
            "message_id": "1700000000001",
            "thread_id": None,
        }
        (request,) = teams.requests
        assert request.method == "POST"
        assert request.url.raw_path.decode() == f"/emea/v3/conversations/{TEAMS_ID}/activities"
        assert request.headers["Authorization"] == "Bearer access"
        assert json.loads(request.content) == {
            "type": "message",
            "text": "**Needs review**",
            "textFormat": "markdown",
        }

    async def test_a_reply_goes_into_the_thread_of_its_first_message(self, teams):
        result = await _run(
            send,
            TeamsMessageSendInput(
                conversation_id=CONVERSATION, text="Booked", reply_to="1700000000000"
            ),
        )

        assert isinstance(result, Completed)
        assert result.output.thread_id == "1700000000000"
        (request,) = teams.requests
        assert request.url.raw_path.decode() == (
            f"/emea/v3/conversations/{TEAMS_ID};messageid=1700000000000/activities"
        )

    async def test_a_channel_of_another_organization_is_refused_before_teams(self, teams):
        teams.row.organization_id = uuid.uuid4()
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        _db, conversation = teams.get_by_id.await_args.args
        assert conversation == CONVERSATION
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_IN_CONVERSATION"
        assert teams.requests == []

    @pytest.mark.parametrize("conversation_type", ["groupChat", "personal"])
    async def test_a_chat_that_is_not_a_team_channel_is_refused_before_teams(
        self, teams, conversation_type
    ):
        teams.row.conversation_type = conversation_type
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_IN_CONVERSATION"
        assert teams.requests == []

    async def test_a_channel_unknown_to_the_organization_is_refused_before_teams(self, teams):
        teams.get_by_id.return_value = None
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_IN_CONVERSATION"
        assert teams.requests == []

    async def test_a_channel_another_bot_is_in_is_refused_before_teams(self, teams):
        teams.row.bot_id = uuid.uuid4()
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_IN_CONVERSATION"
        assert teams.requests == []

    @pytest.mark.parametrize("reply_to", ["1/../2", "a?b", "x;messageid=1", "a:b"])
    async def test_a_reply_to_that_is_not_a_message_id_sends_nothing(self, teams, reply_to):
        result = await _run(
            send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x", reply_to=reply_to)
        )
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_TARGET_INVALID"
        assert teams.requests == []

    async def test_a_bot_teams_says_left_the_channel_is_not_in_it(self, teams):
        teams.status = 403
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_IN_CONVERSATION"

    async def test_a_thread_teams_does_not_know_is_message_not_found(self, teams):
        teams.status = 404
        result = await _run(
            send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x", reply_to="1")
        )
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_MESSAGE_NOT_FOUND"

    async def test_any_other_teams_error_is_a_retryable_call_failure(self, teams):
        teams.status = 502
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_CALL_FAILED"
        assert result.error.retryable

    async def test_a_post_teams_returns_no_id_for_fails_and_says_it_was_posted(self, teams):
        teams.answer = {}
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_SENT_WITHOUT_ID"
        assert not result.error.retryable
        assert "posts it twice" in result.error.message

    @pytest.mark.parametrize(
        "error",
        [
            httpx.ReadTimeout("slow"),
            httpx.ReadError("cut"),
            httpx.WriteError("cut"),
            httpx.RemoteProtocolError("closed"),
        ],
    )
    async def test_no_answer_after_sending_names_the_uncertainty(self, teams, error):
        """#3959 review: a post Teams may have taken read as a failure to retry."""

        def silent(request: httpx.Request) -> httpx.Response:
            teams.requests.append(request)
            raise error

        adapter = _channels.teams_adapter()
        adapter._client = httpx.AsyncClient(transport=httpx.MockTransport(silent))

        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))

        assert isinstance(result, Failed) and result.error.code == "CHANNEL_SEND_UNCERTAIN"
        assert not result.error.retryable
        assert "Check the channel" in result.error.message

    async def test_a_connection_never_made_is_still_a_retryable_failure(self, teams):
        adapter = _channels.teams_adapter()

        def refused(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        adapter._client = httpx.AsyncClient(transport=httpx.MockTransport(refused))
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_CALL_FAILED"
        assert result.error.retryable

    async def test_a_bot_that_is_not_usable_stops_the_step(self, teams, monkeypatch):
        monkeypatch.setattr(_channels, "_usable_bot", AsyncMock(return_value=None))
        result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_USABLE"
        assert "Teams bot" in result.error.message

    async def test_a_step_without_its_config_says_so(self):
        result = await send(None, None)
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_CONFIGURED"


class TestUpdate:
    async def test_the_message_send_returned_is_replaced_in_the_same_conversation(self, teams):
        sent = await _run(
            send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="Needs review")
        )
        result = await _run(
            update,
            TeamsMessageUpdateInput(
                **sent.output.model_dump(), text="✅ Booked by Ann on 2026-12-10"
            ),
        )

        assert isinstance(result, Completed)
        assert result.output.model_dump() == sent.output.model_dump()
        posted, edited = teams.requests
        assert edited.method == "PUT"
        assert edited.url.raw_path.decode() == (f"{posted.url.raw_path.decode()}/1700000000001")
        assert json.loads(edited.content) == {
            "type": "message",
            "text": "✅ Booked by Ann on 2026-12-10",
            "textFormat": "markdown",
            "id": "1700000000001",
        }

    async def test_a_reply_is_edited_inside_its_thread(self, teams):
        await _run(
            update,
            TeamsMessageUpdateInput(
                conversation_id=CONVERSATION, message_id="2", thread_id="1", text="x"
            ),
        )
        (request,) = teams.requests
        assert request.url.raw_path.decode() == (
            f"/emea/v3/conversations/{TEAMS_ID};messageid=1/activities/2"
        )

    async def test_a_message_teams_does_not_know_is_message_not_found(self, teams):
        teams.status = 404
        result = await _run(
            update, TeamsMessageUpdateInput(conversation_id=CONVERSATION, message_id="9", text="x")
        )
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_MESSAGE_NOT_FOUND"

    @pytest.mark.parametrize(
        "ids", [{"message_id": "../x"}, {"message_id": "1", "thread_id": "a b"}]
    )
    async def test_an_id_that_is_not_a_message_id_changes_nothing(self, teams, ids):
        result = await _run(
            update, TeamsMessageUpdateInput(conversation_id=CONVERSATION, text="x", **ids)
        )
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_TARGET_INVALID"
        assert teams.requests == []

    async def test_a_channel_of_another_bot_is_refused(self, teams):
        teams.row.bot_id = uuid.uuid4()
        result = await _run(
            update, TeamsMessageUpdateInput(conversation_id=CONVERSATION, message_id="1", text="x")
        )
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_IN_CONVERSATION"

    async def test_a_step_without_its_config_says_so(self):
        result = await update(None, None)
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_NOT_CONFIGURED"


class TestTheCatalog:
    def test_teams_has_a_send_and_an_update_step_and_nothing_to_listen_with(self):
        load_builtins()
        assert {key for key in REGISTRY if key.startswith("teams.")} == {
            "teams.message.send",
            "teams.message.update",
        }
        assert "teams" not in WORKFLOW_PLATFORMS
        send_step = REGISTRY["teams.message.send"][1]
        assert (send_step.retry_guarantee, send_step.category) == ("none", "teams")
        assert REGISTRY["teams.message.update"][1].retry_guarantee == "idempotent"
        field = send_step.config_schema.model_json_schema()["properties"]["bot_id"]
        assert (field["x-platform"], field["title"]) == ("teams", "Teams bot")

    async def test_a_workflow_still_cannot_listen_to_a_teams_bot(self, monkeypatch):
        monkeypatch.setattr(
            _channels, "_usable_bot", AsyncMock(return_value=MagicMock(platform="teams"))
        )
        problems = await check_listening_bot(MagicMock(), MagicMock(), CONFIG)
        assert problems and "cannot listen to a Teams bot" in problems[0][1]


def _node(definition_id: str, config: dict[str, Any]) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config,
        layout=NodePosition(x=0, y=0),
    )


def _send_then_update() -> WorkflowGraph:
    """Send a message, then edit it with the id the Send step returned."""
    config = {"bot_id": str(BOT_ID)}
    first, second = _node("teams.message.send", config), _node("teams.message.update", config)
    edge = Edge(
        id=uuid.uuid4(),
        source_node_id=first.id,
        source_port="out",
        target_node_id=second.id,
        target_port="in",
    )

    def literal(node: NodeInstance, field: str, value: Any) -> Binding:
        return Binding(target_node_id=node.id, target_field=field, source=LiteralValue(value=value))

    def from_send(field: str) -> Binding:
        return Binding(
            target_node_id=second.id,
            target_field=field,
            source=NodeOutputRef(node_id=first.id, port="out", field_path=(field,)),
        )

    return WorkflowGraph(
        entry_node_id=first.id,
        nodes=(first, second),
        edges=(edge,),
        bindings=(
            literal(first, "conversation_id", str(CONVERSATION)),
            literal(first, "text", "Invoice needs review"),
            from_send("conversation_id"),
            from_send("message_id"),
            literal(second, "text", "✅ Booked"),
        ),
    )


class TestTheGraph:
    def _ctx(self) -> Principal:
        return Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def test_send_then_update_by_its_id_is_a_valid_graph(self, monkeypatch):
        monkeypatch.setattr(
            _channels, "_usable_bot", AsyncMock(return_value=MagicMock(platform="teams"))
        )
        graph = await validate_graph(MagicMock(), self._ctx(), _send_then_update())
        assert {node.definition_id for node in graph.nodes} == {
            "teams.message.send",
            "teams.message.update",
        }

    async def test_card_fields_accept_typed_text_and_templates_at_publish(self, monkeypatch):
        monkeypatch.setattr(
            _channels, "_usable_bot", AsyncMock(return_value=MagicMock(platform="teams"))
        )
        graph = _send_then_update()
        first, second = graph.nodes
        ref = NodeOutputRef(node_id=first.id, port="out", field_path=("message_id",))
        fields = {
            "card_title": TemplateValue(parts=("Receipt ", ref)),
            "card_label_1": LiteralValue(value="Reference"),
            "card_value_1": ref,
            "card_status": ref,
            "card_details": ref,
            "card_link_label": LiteralValue(value="Open record"),
            "card_link_url": TemplateValue(parts=("https://example.org/items/", ref)),
        }
        added = tuple(
            Binding(target_node_id=second.id, target_field=key, source=value)
            for key, value in fields.items()
        )
        await validate_graph(
            MagicMock(), self._ctx(), graph.model_copy(update={"bindings": graph.bindings + added})
        )

    async def test_a_bot_that_is_not_an_active_teams_bot_is_refused_at_publish(self, monkeypatch):
        monkeypatch.setattr(_channels, "_usable_bot", AsyncMock(return_value=None))
        with pytest.raises(GraphValidationError) as excinfo:
            await validate_graph(MagicMock(), self._ctx(), _send_then_update())
        assert any(
            "not an active Teams bot" in problem["message"]
            for problem in excinfo.value.details["fields"]
        )


async def test_a_platform_adapter_that_is_not_teams_is_a_call_failure(teams, monkeypatch):
    monkeypatch.setattr(_channels, "teams_adapter", lambda: MagicMock())
    result = await _run(send, TeamsMessageSendInput(conversation_id=CONVERSATION, text="x"))
    assert isinstance(result, Failed) and result.error.code == "CHANNEL_CALL_FAILED"
    assert teams.requests == []


@pytest.mark.parametrize("selection", [None, ("accept", "1700000000001")])
async def test_a_woken_card_returns_the_original_id_without_another_post(teams, selection):
    from dataclasses import replace

    wake = context.ButtonWake(*(selection or (None, None)))
    with context.dispatching_as(replace(_dispatch(ORGANIZATION), attempt_no=2, button_wake=wake)):
        result = await send(
            CONFIG,
            TeamsMessageSendInput.model_validate(
                {
                    "conversation_id": CONVERSATION,
                    "text": "Choose",
                    "buttons": [{"label": "Yes", "value": "accept"}],
                }
            ),
        )
    if selection:
        assert isinstance(result, Completed)
        assert (result.output.choice, result.output.message_id) == selection
    else:
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_CHOICE_TIMEOUT"
    assert not teams.requests


def _card_payload(request: httpx.Request) -> dict[str, Any]:
    activity = json.loads(request.content)
    assert activity["type"] == "message" and "text" not in activity
    (attachment,) = activity["attachments"]
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    return attachment["content"]


async def test_card_keeps_signed_choices_and_replaces_the_activity_in_its_thread(teams):
    from dataclasses import replace

    from app.services.workflow_execution.channel_buttons import ButtonWait

    link = {"card_link_label": "Open record", "card_link_url": "https://example.org/records/42"}
    offer = TeamsMessageSendInput.model_validate(
        {
            "conversation_id": CONVERSATION,
            "reply_to": "1700000000000",
            "text": "Check the difference.",
            "card_title": "Estimate 42",
            "card_status": "Review",
            "card_subtitle": "Operations",
            "card_logo_url": "https://example.org/logo.png",
            "card_label_1": "Planned",
            "card_value_1": "12 units",
            "card_label_2": "Counted",
            "card_value_2": "15 units",
            "card_label_3": "Change",
            "card_value_3": "+3",
            "card_details": "Counted twice.",
            "card_details_label": "Why?",
            "buttons": [
                {"label": "Reference", "url": "https://example.org/guide"},
                {"label": "Accept", "value": "ok"},
                {"label": "Return"},
            ],
            **link,
        }
    )
    wait = await _run(send, offer)
    assert isinstance(wait, ButtonWait)
    assert wait.button_values == ["", "ok", "Return"]
    (posted,) = teams.requests
    card = _card_payload(posted)
    header, facts, body, details = card["body"]
    logo, titles = header["columns"]
    assert logo["items"][0]["url"] == offer.card_logo_url
    assert [row["inlines"][0]["text"] for row in titles["items"]] == [
        "Review",
        "Estimate 42",
        "Operations",
    ]
    assert [col["items"][1]["inlines"][0]["text"] for col in facts["columns"]] == [
        "12 units",
        "15 units",
        "+3",
    ]
    assert body["text"] == card["fallbackText"] == offer.text
    assert details["isVisible"] is False
    reference, accept, decline, open_record, toggle = card["actions"]
    assert reference["type"] == "Action.OpenUrl"
    for index, button in enumerate((accept, decline), 1):
        assert button["type"] == "Action.Execute"
        assert button["data"]["aos"].startswith("aoswf:")
        assert f":{index}:" in button["data"]["aos"]
    assert open_record == {
        "type": "Action.OpenUrl",
        "title": "Open record",
        "url": link["card_link_url"],
    }
    assert toggle["type"] == "Action.ToggleVisibility" and toggle["targetElements"] == [
        details["id"]
    ]
    assert toggle["title"] == "Why?" and "data" not in toggle
    wake = context.ButtonWake("ok", wait.message_id)
    with context.dispatching_as(replace(_dispatch(ORGANIZATION), attempt_no=2, button_wake=wake)):
        sent = await send(CONFIG, offer)
    assert isinstance(sent, Completed) and sent.output.choice == "ok"
    result = await _run(
        update,
        TeamsMessageUpdateInput.model_validate(
            {
                "conversation_id": sent.output.conversation_id,
                "message_id": sent.output.message_id,
                "thread_id": sent.output.thread_id,
                "card_completed": True,
                "card_title": "Processed",
                "text": "Recorded.",
                "card_status": "Done",
                **link,
            }
        ),
    )
    assert isinstance(result, Completed)
    assert [request.method for request in teams.requests] == ["POST", "PUT"]
    edited = teams.requests[1]
    assert str(edited.url) == f"{posted.url}/{wait.message_id}"
    assert ";messageid=1700000000000" in str(edited.url)
    assert json.loads(edited.content)["id"] == wait.message_id
    receipt = _card_payload(edited)
    assert receipt["actions"] == [open_record]
    status, title, summary = receipt["body"]
    assert status["inlines"][0]["color"] == "Good"
    assert title["inlines"][0]["text"] == "✅ Processed"
    assert summary["text"] == "Recorded."


def test_signed_reply_and_disclosure_must_have_distinct_labels():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="different label"):
        TeamsMessageSendInput.model_validate(
            {
                "conversation_id": CONVERSATION,
                "text": "Choose",
                "card_title": "Summary",
                "card_details": "More",
                "buttons": [{"label": "details"}],
            }
        )


async def test_display_card_does_not_wait_and_details_toggle_locally(teams):
    result = await _run(
        send,
        TeamsMessageSendInput(
            conversation_id=CONVERSATION,
            text="Ready",
            card_title="Summary",
            card_details="Extra information",
            card_logo_url=None,
        ),
    )
    assert isinstance(result, Completed)
    (request,) = teams.requests
    (toggle,) = _card_payload(request)["actions"]
    assert toggle["type"] == "Action.ToggleVisibility" and toggle["title"] == "Details"


@pytest.mark.security
@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://user:pass@example.org",
        "https://@example.org",
        "https://localhost",
        "https://a.internal",
        "https://127.0.0.1",
        "https://[::1]",
        "https://2130706433",
        "https:///example.org",
        "https://example.org/a b",
        "https://example.org/\\x",
        "https://example.org/\n",
        "data:text/html,test",
        "javascript:void(0)",
    ],
)
def test_card_rejects_unsafe_urls(url):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TeamsMessageSendInput(
            conversation_id=CONVERSATION, text="Review", card_title="Record", card_logo_url=url
        )
    with pytest.raises(ValidationError):
        TeamsMessageUpdateInput(
            conversation_id=CONVERSATION,
            message_id="1",
            text="Done",
            card_title="Record",
            card_link_label="Open",
            card_link_url=url,
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"card_title": " "},
        {"card_label_1": "Only"},
        {"card_value_2": "No label"},
        {"card_link_label": "Missing"},
        {"card_link_url": "https://example.org"},
        {"card_details_label": "Why?"},
        {"card_details": "x" * 1501},
        {"card_title": None, "card_completed": True},
        {"actions": [{"type": "Action.Execute"}]},
        {"buttons": [{"label": "Reopen"}]},
    ],
)
def test_incomplete_or_interactive_update_is_invalid(changes):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TeamsMessageUpdateInput.model_validate(
            {
                "conversation_id": CONVERSATION,
                "message_id": "1",
                "text": "Done",
                "card_title": "Receipt",
                **changes,
            }
        )


async def test_oversize_card_is_never_split_or_retried_as_text(teams):
    for handler, node_input in (
        (
            send,
            TeamsMessageSendInput(
                conversation_id=CONVERSATION, text="🌐" * 6000, card_title="Large"
            ),
        ),
        (
            update,
            TeamsMessageUpdateInput(
                conversation_id=CONVERSATION, text="🌐" * 6000, card_title="Large", message_id="1"
            ),
        ),
    ):
        result = await _run(handler, node_input)
        assert isinstance(result, Failed) and result.error.code == "CHANNEL_CARD_TOO_LARGE"
    assert not teams.requests
