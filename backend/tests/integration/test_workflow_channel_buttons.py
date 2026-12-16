"""A native button resumes one persisted send after the worker has gone away."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.channels.base import IncomingPress, PromptMessage
from app.services.workflow_execution import channel_buttons
from app.workflows.contracts.io import Binding, LiteralValue, NodeOutputRef
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.validate import validate_graph
from app.workflows.nodes import _channels
from tests.integration.workflow_run_support import drive, seed_run

pytestmark = pytest.mark.anyio


@pytest.mark.security
@pytest.mark.parametrize("early", [True, False])
async def test_only_the_first_reply_in_the_destination_wakes_the_send(
    engine: AsyncEngine, early: bool
):
    bot_id = uuid4()

    def node(kind: str) -> NodeInstance:
        return NodeInstance(
            id=uuid4(), definition_id=kind, definition_version=1, layout=NodePosition(x=0, y=0)
        )

    entry, send, out = node("core.input"), node("slack.message.send"), node("core.output")
    send = send.model_copy(update={"config": {"bot_id": str(bot_id)}})
    fields = {
        "channel_id": "C1",
        "text": "Choose",
        "buttons": [
            {"label": "Open", "url": "https://example.org"},
            {"label": "Yes", "value": "accept"},
            {"label": "No", "value": "decline"},
        ],
    }
    graph = WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, send, out),
        edges=tuple(
            Edge(
                id=uuid4(),
                source_node_id=a.id,
                source_port="out",
                target_node_id=b.id,
                target_port="in",
            )
            for a, b in [(entry, send), (send, out)]
        ),
        bindings=(
            *(
                Binding(target_node_id=send.id, target_field=k, source=LiteralValue(value=v))
                for k, v in fields.items()
            ),
            Binding(
                target_node_id=out.id,
                target_field="text",
                source=NodeOutputRef(node_id=send.id, port="out", field_path=("choice",)),
            ),
        ),
    )
    seeded = await seed_run(engine, graph)
    bot = SimpleNamespace(
        id=bot_id,
        platform="slack",
        access_policy={},
        organization_id=seeded.org.id,
        is_active=True,
        api_base_url=None,
    )
    adapter = SimpleNamespace(send_prompt=AsyncMock())
    with (
        patch.object(_channels, "get_worker_db_context", seeded.factory),
        patch.object(_channels.channel_bot_repo, "get_for_org", AsyncMock(return_value=bot)),
        patch.object(_channels.channel_bot_repo, "get_for_inbound", AsyncMock(return_value=bot)),
        patch.object(_channels, "unseal_bot_token", return_value="test"),
        patch.object(_channels, "get_adapter", return_value=adapter),
    ):
        async with seeded.factory() as db:
            await validate_graph(db, seeded.ctx, graph)

        async def click(_token: str, prompt: PromptMessage, **_kwargs: object) -> None:
            assert prompt.choices[0].url == "https://example.org"
            press = IncomingPress(
                platform="slack",
                bot_id=str(bot_id),
                platform_chat_id="C1",
                platform_user_id="U1",
                value=prompt.choices[1].value,
            )
            assert len(press.value.encode()) <= 64
            async with seeded.factory.begin() as db:
                with (
                    patch.object(bot, "organization_id", uuid4()),
                    patch.object(channel_buttons.runs, "get_run_for_update") as lock,
                ):
                    assert await channel_buttons.receive(db, press) is None
                    lock.assert_not_awaited()

                assert (
                    await channel_buttons.receive(db, replace(press, platform_chat_id="C2")) is None
                )
                assert (
                    await channel_buttons.receive(
                        db, replace(press, value=press.value.replace(":1:", ":2:"))
                    )
                    is None
                )
                assert await channel_buttons.receive(db, press) == (None if early else "accept")
            async with seeded.factory.begin() as db:
                assert (
                    await channel_buttons.receive(db, replace(press, value=prompt.choices[2].value))
                    is None
                )

        if early:
            adapter.send_prompt.side_effect = click
        else:
            assert (await drive(seeded)).status == "running"
            await click(*adapter.send_prompt.await_args.args)
        ended = await drive(seeded)
        assert ended.status == "succeeded"
        assert ended.output is not None
        assert ended.output["text"] == "accept"
        adapter.send_prompt.assert_awaited_once()
        prompt = adapter.send_prompt.await_args.args[1]
        stale = IncomingPress(
            platform="slack",
            bot_id=str(bot_id),
            platform_chat_id="C1",
            platform_user_id="U1",
            value=prompt.choices[1].value,
        )
        with patch.object(channel_buttons.runs, "get_run_for_update") as lock:
            async with seeded.factory.begin() as db:
                assert await channel_buttons.receive(db, stale) is None
            lock.assert_not_awaited()
