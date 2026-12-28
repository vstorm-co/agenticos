"""Next steps as buttons in a chat (#2301).

What has to hold: the steps an answer offered reach the chat as buttons; a press
names a stored row and an index and nothing else, is taken once, and becomes the
presser's next message in the chat it was offered in - routed like any other, so
the link, the access policy and the rate limit apply to it as they do to typing.
"""

import json
import uuid
from dataclasses import replace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.clients.redis import RedisClient
from app.db.models.channel_prompt import FOLLOW_UP, QUESTION
from app.services.channels import dedupe
from app.services.channels.base import IncomingMessage, IncomingPress
from app.services.channels.next_steps import (
    OFFERED,
    ChannelNextSteps,
    next_steps_of,
    next_value,
    read_next,
)
from app.services.channels.whatsapp import WhatsAppAdapter
from app.services.channels.whatsapp_graph import WhatsAppCredentials
from app.services.transcript import RecordedToolCall
from app.worker.background.channel import process_channel_press
from tests.whatsapp_fakes import OpenWindow

pytestmark = pytest.mark.anyio

_MODULE = "app.services.channels.next_steps"
ORG = uuid.uuid4()
RUN = uuid.uuid4()


def _bot(**fields: Any) -> MagicMock:
    return MagicMock(
        **{"id": uuid.uuid4(), "organization_id": ORG, "is_active": True, "api_base_url": None}
        | fields
    )


def _row(**fields: Any) -> MagicMock:
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "kind": FOLLOW_UP,
        "run_id": RUN,
        "platform_chat_id": "C1:1.0",
        "chat_type": "group",
        "choices": ["Make it a table", "Do this every Monday"],
        "answered_at": None,
    }
    return MagicMock(**defaults | fields)


def _press(bot: MagicMock, value: str) -> IncomingPress:
    return IncomingPress(
        platform="slack",
        bot_id=str(bot.id),
        platform_user_id="U2",
        platform_chat_id="C1:1.0",
        value=value,
        platform_username="ada",
        message_id="9.9",
    )


def _called(name: str, result: str | None) -> RecordedToolCall:
    return RecordedToolCall(tool_call_id="c", tool_name=name, args={}, result=result)


class _Patched:
    """What a press or an offer reaches for, patched; what was answered recorded."""

    def __init__(
        self, *, bot: MagicMock | None, row: MagicMock | None, adapter: Any = None
    ) -> None:
        self.adapter = adapter or MagicMock(
            send_prompt=AsyncMock(), acknowledge=AsyncMock(), settle_prompt=AsyncMock()
        )
        self.answered: list[dict[str, Any]] = []
        self.created: list[dict[str, Any]] = []

        async def answer(db: Any, *, prompt: MagicMock, value: dict[str, Any]) -> MagicMock:
            prompt.answered_at = "now"
            self.answered.append(value)
            return prompt

        async def create(db: Any, **fields: Any) -> MagicMock:
            self.created.append(fields)
            return _row(**fields)

        self.patches = [
            patch(f"{_MODULE}.get_adapter", return_value=self.adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="xoxb"),
            patch(f"{_MODULE}.channel_bot_repo.get_for_inbound", new=AsyncMock(return_value=bot)),
            patch(f"{_MODULE}.channel_prompt_repo.claim", new=AsyncMock(return_value=row)),
            patch(f"{_MODULE}.channel_prompt_repo.answer", new=answer),
            patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
        ]

    def __enter__(self) -> _Patched:
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for p in reversed(self.patches):
            p.stop()


class TestTheValues:
    def test_a_value_round_trips_and_fits_a_telegram_button(self):
        row_id = uuid.uuid4().hex
        assert read_next(next_value(row_id, 2)) == (row_id, 2)
        assert len(next_value(row_id, 2).encode()) <= 64

    @pytest.mark.parametrize("value", ["aos:abc:0", "aosfb:run:+", "aosnx:abc:x", "aosnx:abc"])
    def test_anything_else_is_not_a_step(self, value: str):
        assert read_next(value) is None


class TestTheStepsATurnOffered:
    def test_the_last_offer_is_the_one_shown(self):
        called = [
            _called("suggest_next_steps", json.dumps({"steps": ["Old"]})),
            _called("web_search", "results"),
            _called("suggest_next_steps", json.dumps({"steps": ["Make it a table", 3]})),
        ]

        assert next_steps_of(called) == ["Make it a table"]

    def test_a_call_that_never_returned_is_passed_over(self):
        called = [
            _called("suggest_next_steps", json.dumps({"steps": ["Earlier"]})),
            _called("suggest_next_steps", None),
        ]

        assert next_steps_of(called) == ["Earlier"]

    @pytest.mark.parametrize(
        "result",
        [
            "Offer at most 3 next steps; keep the most useful.",
            '["a list"]',
            '{"steps": "one string"}',
        ],
    )
    def test_a_result_that_is_not_the_tool_s_answer_offers_nothing(self, result: str):
        """A retry notice - the tool sent the call back - is not a set of steps."""
        assert next_steps_of([_called("suggest_next_steps", result)]) == []

    def test_a_turn_that_offered_nothing_has_nothing(self):
        assert next_steps_of([_called("web_search", "results")]) == []


class TestOffering:
    async def test_links_cannot_be_replayed_as_chat_messages(self):
        from app.services.channels.next_steps import buttons_of

        call = RecordedToolCall(
            tool_call_id="1",
            tool_name="custom_name",
            tool_id="offer_buttons",
            args={},
            result='[{"label":"Open","url":"https://example.org"},{"label":"Try again"}]',
        )
        bot = _bot()
        incoming = MagicMock(platform="slack", platform_chat_id="C1", chat_type="group")
        with _Patched(bot=bot, row=None) as env:
            await ChannelNextSteps(MagicMock()).offer(
                bot, incoming, run_id=RUN, steps=[], buttons=buttons_of([call])
            )
        assert env.created[0]["choices"] == ["Try again"]
        link, reply = env.adapter.send_prompt.await_args.args[1].choices
        assert link.url == "https://example.org" and not link.value
        assert read_next(reply.value)[1] == 0
        assert buttons_of([_called("offer_buttons", call.result)]) == []
        assert (
            buttons_of(
                [
                    RecordedToolCall(
                        tool_call_id="1",
                        tool_name="offer_buttons",
                        tool_id="offer_buttons",
                        args={},
                        result="failed",
                    )
                ]
            )
            == []
        )

    async def test_the_steps_are_buttons_under_the_answer(self):
        bot = _bot()
        incoming = IncomingMessage(
            platform="slack",
            bot_id=str(bot.id),
            platform_user_id="U1",
            platform_chat_id="C1:1.0",
            chat_type="group",
            text="Compare the vendors",
        )
        with _Patched(bot=bot, row=None) as env:
            await ChannelNextSteps(MagicMock()).offer(
                bot, incoming, run_id=RUN, steps=["Make it a table", "Do this every Monday"]
            )

        assert env.created[0] | {"organization_id": ORG} == env.created[0]
        assert env.created[0]["kind"] == FOLLOW_UP
        assert env.created[0]["chat_type"] == "group"
        sent = env.adapter.send_prompt.await_args.args[1]
        assert sent.text == OFFERED
        assert sent.platform_chat_id == "C1:1.0"
        assert [choice.label for choice in sent.choices] == [
            "Make it a table",
            "Do this every Monday",
        ]
        assert [read_next(choice.value)[1] for choice in sent.choices] == [0, 1]

    async def test_next_steps_name_no_run(self):
        bot = _bot()
        incoming = MagicMock(platform="whatsapp", platform_chat_id="US.1", chat_type="private")
        with _Patched(bot=bot, row=None) as env:
            await ChannelNextSteps(MagicMock()).offer(bot, incoming, run_id=RUN, steps=["Again"])
        assert env.adapter.send_prompt.await_args.args[1].run_id is None

    async def test_a_platform_that_refuses_them_costs_nothing_else(self):
        bot = _bot()
        incoming = MagicMock(platform="telegram", platform_chat_id="42", chat_type="private")
        with _Patched(bot=bot, row=None) as env:
            env.adapter.send_prompt.side_effect = RuntimeError("Telegram is down")
            await ChannelNextSteps(MagicMock()).offer(bot, incoming, run_id=RUN, steps=["Again"])


async def test_a_telegram_workflow_tap_is_acknowledged_after_commit():
    from app.worker.background import channel

    bot = _bot(platform="telegram")
    press = replace(_press(bot, "aoswf:callback"), platform="telegram", ack_id="q1")
    adapter = MagicMock(acknowledge=AsyncMock())
    with (
        patch.object(channel, "get_db_context") as sessions,
        patch.object(channel.channel_buttons, "receive", AsyncMock()) as wake,
        patch.object(channel.channel_bot_repo, "get_for_inbound", AsyncMock(return_value=bot)),
        patch.object(channel, "unseal_bot_token", return_value="test"),
        patch.object(channel, "get_adapter", return_value=adapter),
    ):
        await process_channel_press(press)
    wake.assert_awaited_once()
    sessions.return_value.__aexit__.assert_awaited_once()
    adapter.acknowledge.assert_awaited_once_with("test", press)


class TestPressing:
    async def test_a_press_is_the_presser_saying_the_step_in_that_chat(self):
        bot = _bot()
        row = _row()
        with _Patched(bot=bot, row=row) as env:
            said = await ChannelNextSteps(MagicMock()).take(_press(bot, next_value(row.id.hex, 1)))

        assert said == IncomingMessage(
            platform="slack",
            bot_id=str(bot.id),
            platform_user_id="U2",
            platform_chat_id="C1:1.0",
            chat_type="group",
            text="Do this every Monday",
            platform_username="ada",
            message_id="9.9",
            addressed=True,
        )
        assert env.answered == [{"step": "Do this every Monday"}]
        env.adapter.acknowledge.assert_awaited_once()
        assert env.adapter.settle_prompt.await_args.args[2] == "→ Do this every Monday"

    async def test_a_confirmation_that_cannot_be_sent_still_routes_the_step(self):
        """A failed quote must not cost the step: the press is claimed and the answer row kept."""
        from app.services.channels.whatsapp_graph import WhatsAppGraphError

        bot = _bot()
        row = _row()
        graph = MagicMock(send_text=AsyncMock(side_effect=WhatsAppGraphError(code=131000)))
        creds = WhatsAppCredentials(bot_id="b", access_token="t", phone_number_id="p")
        with _Patched(bot=bot, row=row) as env:
            env.adapter.settle_prompt = WhatsAppAdapter(graph, window=OpenWindow()).settle_prompt
            with patch(f"{_MODULE}.unseal_bot_token", return_value=creds.encode()):
                said = await ChannelNextSteps(MagicMock()).take(
                    _press(bot, next_value(row.id.hex, 1))
                )

        assert said is not None and said.text == "Do this every Monday"
        assert env.answered == [{"step": "Do this every Monday"}]
        graph.send_text.assert_awaited_once()

    async def test_a_press_from_another_chat_is_ignored_where_the_adapter_can_tell(self):
        bot = _bot()
        row = _row()
        with _Patched(bot=bot, row=row) as env:
            env.adapter.press_matches_chat = lambda *_: False
            said = await ChannelNextSteps(MagicMock()).take(_press(bot, next_value(row.id.hex, 0)))

        assert said is None
        assert env.answered == []
        env.adapter.acknowledge.assert_not_awaited()
        env.adapter.settle_prompt.assert_not_awaited()

    async def test_a_press_with_its_own_delivery_id_is_that_message(self):
        """Where a tap is a message of the presser's, it is what is answered, read and deduped."""
        bot = _bot()
        row = _row()
        press = replace(_press(bot, next_value(row.id.hex, 0)), delivery_id="tap-1")
        with _Patched(bot=bot, row=row):
            said = await ChannelNextSteps(MagicMock()).take(press)

        assert said is not None
        assert said.message_id == "tap-1"

    async def test_a_second_press_says_nothing_twice(self):
        bot = _bot()
        row = _row(answered_at="earlier")
        with _Patched(bot=bot, row=row) as env:
            said = await ChannelNextSteps(MagicMock()).take(_press(bot, next_value(row.id.hex, 0)))

        assert said is None
        assert env.answered == []
        # Still told it arrived, so Telegram stops spinning the button.
        env.adapter.acknowledge.assert_awaited_once()

    @pytest.mark.security
    @pytest.mark.parametrize(
        "row",
        [
            pytest.param(_row(kind=QUESTION), id="a question's row"),
            pytest.param(_row(choices=["Only one"]), id="a step it never offered"),
        ],
    )
    async def test_a_value_naming_what_was_never_offered_says_nothing(self, row: MagicMock):
        bot = _bot()
        with _Patched(bot=bot, row=row) as env:
            said = await ChannelNextSteps(MagicMock()).take(_press(bot, next_value(row.id.hex, 1)))

        assert said is None
        assert env.answered == []

    @pytest.mark.security
    async def test_a_row_another_bot_offered_is_not_found(self):
        """`claim` is scoped to the bot the press arrived on."""
        bot = _bot()
        with _Patched(bot=bot, row=None) as env:
            said = await ChannelNextSteps(MagicMock()).take(
                _press(bot, next_value(uuid.uuid4().hex, 0))
            )

        assert said is None
        env.adapter.acknowledge.assert_not_awaited()

    @pytest.mark.parametrize(
        ("bot", "value"),
        [
            pytest.param(None, None, id="a bot that is gone"),
            pytest.param(_bot(is_active=False), None, id="a bot switched off"),
            pytest.param(_bot(), "aosnx:not-hex:0", id="a row id that is no id"),
            pytest.param(_bot(), "aos:abc:0", id="another button"),
        ],
    )
    async def test_a_press_that_names_nothing_does_nothing(
        self, bot: MagicMock | None, value: str | None
    ):
        row = _row()
        pressed_on = bot or _bot()
        with _Patched(bot=bot, row=row) as env:
            said = await ChannelNextSteps(MagicMock()).take(
                _press(pressed_on, value or next_value(row.id.hex, 0))
            )

        assert said is None
        env.adapter.acknowledge.assert_not_awaited()


class TestTheBackgroundHandler:
    async def test_a_press_is_routed_as_the_next_message(self):
        module = "app.worker.background.channel"
        said = MagicMock()
        with (
            patch(f"{module}.get_db_context") as db_context,
            patch(f"{module}.ChannelNextSteps") as next_steps,
            patch(f"{module}.ChannelMessageRouter") as router,
            patch(f"{module}.ChannelPrompts") as prompts,
        ):
            db_context.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            db_context.return_value.__aexit__ = AsyncMock(return_value=False)
            next_steps.return_value.take = AsyncMock(side_effect=[said, None])
            router.return_value.route = AsyncMock()
            prompts.return_value.press = AsyncMock()
            await process_channel_press(
                MagicMock(value=next_value(uuid.uuid4().hex, 0), delivery_id=None)
            )
            await process_channel_press(
                MagicMock(value=next_value(uuid.uuid4().hex, 0), delivery_id=None)
            )

        router.return_value.route.assert_awaited_once()
        assert router.return_value.route.await_args.args[0] is said
        prompts.return_value.press.assert_not_awaited()


@pytest.mark.parametrize(
    "outcome",
    [
        "off",
        "missing",
        "other_org",
        "no_answer",
        "empty",
        "disabled_later",
        "missing_later",
        "other_org_later",
        "run_missing_later",
        "access_revoked_later",
        "steps",
    ],
)
async def test_post_answer_writer_reloads_the_bot_before_delivering(monkeypatch, outcome):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from app.db import session as session_module
    from app.repositories import conversation_repo
    from app.services import follow_ups
    from app.services.channels.next_steps import offer_after_answer

    bot = _bot()
    incoming = IncomingMessage(
        platform="slack",
        bot_id=str(bot.id),
        platform_user_id="U1",
        platform_chat_id="C1:1.0",
        chat_type="group",
        text="",
    )
    db = AsyncMock()

    @asynccontextmanager
    async def context():
        yield db

    monkeypatch.setattr(session_module, "get_db_context", context)
    first = (
        None
        if outcome == "missing"
        else _bot(
            id=bot.id,
            is_active=outcome != "off",
            organization_id=uuid.uuid4() if outcome == "other_org" else ORG,
        )
    )
    second = (
        None
        if outcome == "missing_later"
        else _bot(
            id=bot.id,
            is_active=outcome != "disabled_later",
            organization_id=uuid.uuid4() if outcome == "other_org_later" else ORG,
        )
    )
    monkeypatch.setattr(
        "app.repositories.channel_bot_repo.get_for_org", AsyncMock(side_effect=[first, second])
    )
    monkeypatch.setattr(
        conversation_repo,
        "last_answer_message",
        AsyncMock(
            return_value=None if outcome == "no_answer" else SimpleNamespace(id=uuid.uuid4())
        ),
    )
    write = AsyncMock(return_value=[] if outcome == "empty" else ["Make a table"])
    monkeypatch.setattr(follow_ups.FollowUpService, "write", write)
    from app.services.channels.router import ChannelMessageRouter

    monkeypatch.setattr(
        "app.repositories.agent_run_repo.get_run",
        AsyncMock(return_value=None if outcome == "run_missing_later" else SimpleNamespace()),
    )
    monkeypatch.setattr(
        ChannelMessageRouter,
        "may_continue",
        AsyncMock(return_value=outcome != "access_revoked_later"),
    )
    offer = AsyncMock()
    monkeypatch.setattr(ChannelNextSteps, "offer", offer)
    await offer_after_answer(ORG, RUN, incoming)
    if outcome == "steps":
        offer.assert_awaited_once_with(
            second, incoming, run_id=RUN, steps=["Make a table"], buttons=None
        )
        assert write.await_args.kwargs["channel"] is incoming
    else:
        offer.assert_not_awaited()


async def test_background_channel_suggestions_skip_capacity(monkeypatch):
    import asyncio

    from app.services import follow_ups
    from app.services.channels.next_steps import offer_after_answer

    monkeypatch.setattr(follow_ups, "suggestion_slots", asyncio.Semaphore(0))
    incoming = IncomingMessage(
        platform="slack",
        bot_id=str(uuid.uuid4()),
        platform_user_id="U1",
        platform_chat_id="C1",
        chat_type="private",
        text="",
    )
    await offer_after_answer(ORG, RUN, incoming)


@pytest.mark.parametrize(
    "missing", [None, "run", "identity_id", "identity", "session", "conversation"]
)
async def test_resumed_writer_uses_the_original_sender_in_a_session_of_its_own(
    monkeypatch, missing
):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from app.db import session as sessions
    from app.repositories import agent_run_repo, channel_identity_repo, channel_session_repo
    from app.services.channels import next_steps as module

    db = AsyncMock()
    identity_id, conversation, bot = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    run = SimpleNamespace(
        channel_identity_id=None if missing == "identity_id" else identity_id,
        conversation_id=conversation,
    )
    identity = SimpleNamespace(platform="slack", platform_user_id="ORIGINAL-SENDER")
    session = SimpleNamespace(
        conversation_id=uuid.uuid4() if missing == "conversation" else conversation,
        chat_type="group",
    )

    @asynccontextmanager
    async def context():
        yield db

    monkeypatch.setattr(sessions, "get_db_context", context)
    monkeypatch.setattr(
        agent_run_repo, "get_run", AsyncMock(return_value=None if missing == "run" else run)
    )
    monkeypatch.setattr(
        channel_identity_repo,
        "get_by_id",
        AsyncMock(return_value=None if missing == "identity" else identity),
    )
    monkeypatch.setattr(
        channel_session_repo,
        "get_by_bot_and_chat",
        AsyncMock(return_value=None if missing == "session" else session),
    )
    offer = AsyncMock()
    monkeypatch.setattr(module, "offer_after_answer", offer)
    await module.offer_after_resume(ORG, RUN, bot, "C1:1.0")
    if missing is not None:
        offer.assert_not_awaited()
    else:
        org, run_id, incoming = offer.await_args.args
        assert org == ORG and run_id == RUN
        assert incoming.platform_user_id == "ORIGINAL-SENDER"
        assert incoming.bot_id == str(bot)
        assert incoming.platform_chat_id == "C1:1.0"
        assert incoming.chat_type == "group"


class TestOnWhatsApp:
    """The offer is a list or buttons; the tap is the customer's next message."""

    async def test_steps_are_offered_as_buttons_and_the_tap_is_routed_as_a_message(self):
        bot = _bot()
        chat = "US.111"
        creds = WhatsAppCredentials(bot_id=str(bot.id), access_token="t", phone_number_id="P1")
        graph = MagicMock(
            send_text=AsyncMock(),
            send_interactive=AsyncMock(return_value="wamid.buttons"),
            mark_read=AsyncMock(),
            aclose=AsyncMock(),
        )
        adapter = WhatsAppAdapter(graph, window=OpenWindow())
        incoming = IncomingMessage(
            platform="whatsapp",
            bot_id=str(bot.id),
            platform_user_id=f"{ORG}:{chat}",
            platform_chat_id=chat,
            chat_type="private",
            text="Compare the vendors",
        )
        steps = ["Make it a table", "Do this every Monday"]
        row = _row(platform_chat_id=chat, chat_type="private", choices=steps)
        with (
            _Patched(bot=bot, row=row, adapter=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value=creds.encode()),
        ):
            await ChannelNextSteps(MagicMock()).offer(bot, incoming, run_id=RUN, steps=steps)
            interactive = graph.send_interactive.await_args.kwargs["interactive"]
            assert interactive["type"] == "button"
            buttons = [b["reply"] for b in interactive["action"]["buttons"]]
            assert [b["title"] for b in buttons] == steps

            tap = IncomingPress(
                platform="whatsapp",
                bot_id=str(bot.id),
                platform_user_id=f"{ORG}:{chat}",
                platform_chat_id=chat,
                value=buttons[1]["id"],
                message_id="wamid.buttons",
                ack_id="wamid.TAP",
                delivery_id="wamid.TAP",
            )
            said = await ChannelNextSteps(MagicMock()).take(tap)
            elsewhere = await ChannelNextSteps(MagicMock()).take(
                replace(tap, platform_chat_id="US.9")
            )
        await adapter.aclose()

        assert said is not None
        assert (said.text, said.message_id, said.platform_chat_id) == (steps[1], "wamid.TAP", chat)
        graph.mark_read.assert_any_await(creds, message_id="wamid.TAP", typing=True)
        assert elsewhere is None


async def test_a_next_step_tap_with_a_delivery_id_reaches_the_run_once():
    """The press claim and the router's message claim must not share a key: a tap is
    claimed as a press, then routed as a message under the same id."""
    seen: set[str] = set()

    class Redis:
        async def set(self, key: str, value: str, ttl: int | None = None, nx: bool = False):
            if nx and key in seen:
                return False
            seen.add(key)
            return True

        async def delete(self, key: str) -> None:
            seen.discard(key)

    bot = _bot()
    chat = "US.111"
    row = _row(platform_chat_id=chat, chat_type="private")
    adapter = MagicMock(
        send_prompt=AsyncMock(),
        acknowledge=AsyncMock(),
        settle_prompt=AsyncMock(),
        press_matches_chat=lambda press, cid: press.platform_chat_id == cid,
    )
    press = IncomingPress(
        platform="whatsapp",
        bot_id=str(bot.id),
        platform_user_id="u",
        platform_chat_id=chat,
        value=next_value(row.id.hex, 0),
        message_id="wamid.buttons",
        ack_id="wamid.TAP",
        delivery_id="wamid.TAP",
    )
    run = AsyncMock()
    dedupe.configure(cast(RedisClient, Redis()))
    try:
        with (
            _Patched(bot=bot, row=row, adapter=adapter),
            patch("app.worker.background.channel.get_db_context") as ctx,
            patch("app.services.channels.router.ChannelMessageRouter._route_inner", new=run),
        ):
            ctx.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            ctx.return_value.__aexit__ = AsyncMock(return_value=False)
            await process_channel_press(press)
            await process_channel_press(press)
    finally:
        dedupe.configure(None)

    run.assert_awaited_once()
    assert run.await_args.args[0].text == "Make it a table"
    assert adapter.settle_prompt.await_count == 1
    assert adapter.acknowledge.await_count == 1
    assert any(key.startswith("channel:pressed:") for key in seen)


class TestTheSenderRebuiltForARun:
    async def _rebuild(self, monkeypatch, *, run_identity=True, same_conversation=True):
        from types import SimpleNamespace

        from app.repositories import channel_identity_repo, channel_session_repo
        from app.services.channels.next_steps import incoming_for_run

        conversation, bot = uuid.uuid4(), uuid.uuid4()
        run = SimpleNamespace(
            channel_identity_id=uuid.uuid4() if run_identity else None,
            conversation_id=conversation,
        )
        monkeypatch.setattr(
            channel_identity_repo,
            "get_by_id",
            AsyncMock(return_value=SimpleNamespace(platform="slack", platform_user_id="U7")),
        )
        monkeypatch.setattr(
            channel_session_repo,
            "get_by_bot_and_chat",
            AsyncMock(
                return_value=SimpleNamespace(
                    conversation_id=conversation if same_conversation else uuid.uuid4(),
                    chat_type="group",
                )
            ),
        )
        return bot, await incoming_for_run(AsyncMock(), run, bot_id=bot, platform_chat_id="C1:1.0")

    async def test_the_sender_rebuilt_for_a_run_is_its_own_in_its_own_chat(self, monkeypatch):
        bot, incoming = await self._rebuild(monkeypatch)

        assert incoming == IncomingMessage(
            platform="slack",
            bot_id=str(bot),
            platform_user_id="U7",
            platform_chat_id="C1:1.0",
            chat_type="group",
            text="",
        )

    async def test_no_sender_is_rebuilt_for_a_chat_that_moved_to_another_conversation(
        self, monkeypatch
    ):
        _, incoming = await self._rebuild(monkeypatch, same_conversation=False)

        assert incoming is None

    async def test_no_sender_is_rebuilt_for_a_run_with_no_chat_account(self, monkeypatch):
        _, incoming = await self._rebuild(monkeypatch, run_identity=False)

        assert incoming is None


@pytest.mark.parametrize("authorized", [True, False])
async def test_resumed_explicit_choices_skip_generation_and_recheck_access(monkeypatch, authorized):
    from contextlib import asynccontextmanager

    from app.agents.capabilities.follow_ups._buttons import MessageButton
    from app.db import session as sessions
    from app.repositories import agent_run_repo, channel_bot_repo
    from app.services.channels import next_steps as module
    from app.services.channels.router import ChannelMessageRouter

    bot = _bot()
    incoming = IncomingMessage(
        platform="slack",
        bot_id=str(bot.id),
        platform_user_id="U1",
        platform_chat_id="C1",
        chat_type="group",
        text="",
    )
    buttons = [
        MessageButton(label="Open", url="https://example.org"),
        MessageButton(label="Try again"),
    ]

    @asynccontextmanager
    async def context():
        yield AsyncMock()

    monkeypatch.setattr(sessions, "get_db_context", context)
    monkeypatch.setattr(agent_run_repo, "get_run", AsyncMock(return_value=MagicMock()))
    monkeypatch.setattr(channel_bot_repo, "get_for_org", AsyncMock(return_value=bot))
    monkeypatch.setattr(module, "incoming_for_run", AsyncMock(return_value=incoming))
    monkeypatch.setattr(ChannelMessageRouter, "may_continue", AsyncMock(return_value=authorized))
    automatic = AsyncMock()
    offer = AsyncMock()
    monkeypatch.setattr(module, "offer_after_answer", automatic)
    monkeypatch.setattr(ChannelNextSteps, "offer", offer)
    await module.offer_after_resume(ORG, RUN, bot.id, "C1", buttons=buttons)
    automatic.assert_not_awaited()
    if authorized:
        offer.assert_awaited_once_with(bot, incoming, run_id=RUN, steps=[], buttons=buttons)
    else:
        offer.assert_not_awaited()
