"""Approvals and questions in a chat, as buttons (#2064, #2067, #2068).

What has to hold: a press names a stored prompt and nothing else; the presser
acts as their linked member, with their own permissions; an approval continues
the run only once nothing is left pending, and a question only once every one of
its call's questions is answered; and whatever was decided is said in the chat.
"""

import dataclasses
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.ask_user import QuestionChoice, QuestionItem
from app.core.exceptions import BadRequestError
from app.db.models.agent_run import ApprovalStatus, RunStatus
from app.db.models.channel_prompt import APPROVAL, FOLLOW_UP, QUESTION
from app.schemas.agent import ParkedCall, ParkedQuestion
from app.services.agent_runner import RunSegment
from app.services.channels.base import (
    ChannelAdapter,
    IncomingPress,
    OutgoingMessage,
    PromptMessage,
    press_value,
    read_press,
)
from app.services.channels.identity_scope import identity_scope
from app.services.channels.ingress import conversation_queue
from app.services.channels.prompts import (
    LINK_FIRST,
    NOT_ASKED,
    NOT_YOURS,
    SKIP,
    TYPE_IT,
    ChannelPrompts,
    approval_text,
    call_action,
    call_summary,
)
from app.worker.jobs import PROCESS_CHANNEL_PRESS, ChannelPress

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _linked_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.authz.principals.user_repo.get_by_id",
        AsyncMock(return_value=MagicMock(is_app_admin=False)),
    )

_MODULE = "app.services.channels.prompts"
ORG = uuid.uuid4()
USER = uuid.uuid4()
RUN = uuid.uuid4()
APPROVAL_ID = uuid.uuid4()


def _bot() -> MagicMock:
    return MagicMock(
        id=uuid.uuid4(),
        organization_id=ORG,
        is_active=True,
        api_base_url=None,
        authorization_generation=uuid.uuid4(),
    )


async def _pressed(service: ChannelPrompts, press: IncomingPress) -> list[ChannelPress]:
    """Press, then run every continuation the press queued, as the worker would."""
    with patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued:
        await service.press(press)
    jobs: list[ChannelPress] = []
    for call in queued.await_args_list:
        job = call.args[2]
        assert call.args[1] is PROCESS_CHANNEL_PRESS
        assert call.kwargs["concurrency_key"] == conversation_queue(job.bot_id, "C1:1.0")
        jobs.append(job)
        await service.continue_press(job)
    return jobs


def _prompt(kind: str = APPROVAL, **fields: Any) -> MagicMock:
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "kind": kind,
        "run_id": RUN,
        "platform_chat_id": "C1:1.0",
        "approval_id": uuid.uuid4() if kind == APPROVAL else None,
        "tool_call_id": "ask-1" if kind == QUESTION else None,
        "question_index": 0 if kind == QUESTION else None,
        "choices": ["Approve", "Reject"] if kind == APPROVAL else ["Formal", "Casual"],
        "answer": None,
        "answered_at": None,
        "multi_select": False,
    }
    return MagicMock(**{**defaults, **fields})


def _session() -> MagicMock:
    """A session whose savepoint is recorded: what a refused resume takes back."""
    savepoint = MagicMock(is_active=True, rollback=AsyncMock(), commit=AsyncMock())
    return MagicMock(begin_nested=AsyncMock(return_value=savepoint), savepoint=savepoint)


def _press(prompt: MagicMock, choice: int | None, bot: MagicMock) -> IncomingPress:
    return IncomingPress(
        platform="slack",
        bot_id=str(bot.id),
        platform_user_id="U1",
        platform_chat_id="C1:1.0",
        value=press_value(prompt.id.hex, choice),
        message_id="9.9",
    )


class _Patched:
    """Everything a press reaches for, patched; what was said and settled recorded."""

    def __init__(
        self,
        *,
        bot: MagicMock,
        prompt: MagicMock | None,
        role: str | None,
        app_name: str | None = None,
        adapter_hooks: dict[str, Any] | None = None,
    ) -> None:
        self.adapter = MagicMock(**(adapter_hooks or {}))
        self.adapter.send_message = AsyncMock()
        self.adapter.send_prompt = AsyncMock()
        self.adapter.acknowledge = AsyncMock()
        self.adapter.settle_prompt = AsyncMock()
        identity = MagicMock(id=uuid.uuid4(), user_id=USER) if role is not None else None
        membership = MagicMock(role=role) if role is not None else None
        self.answered: list[dict[str, Any]] = []
        self.picked: list[list[str]] = []

        async def answer(db: Any, *, prompt: MagicMock, value: dict[str, Any]) -> MagicMock:
            prompt.answer = value
            prompt.answered_at = "now"
            self.answered.append(value)
            return prompt

        branding = MagicMock(app_name=app_name) if app_name is not None else None
        self.patches = [
            patch(
                "app.services.deployment_settings.deployment_settings_repo.get",
                new=AsyncMock(return_value=branding),
            ),
            patch(f"{_MODULE}.get_adapter", return_value=self.adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="xoxb"),
            patch(f"{_MODULE}.channel_bot_repo.get_for_inbound", new=AsyncMock(return_value=bot)),
            patch(f"{_MODULE}.channel_prompt_repo.claim", new=AsyncMock(return_value=prompt)),
            patch(f"{_MODULE}.channel_prompt_repo.answer", new=answer),
            patch(
                f"{_MODULE}.channel_identity_repo.get_by_platform_user",
                new=AsyncMock(return_value=identity),
            ),
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=membership),
            ),
            patch(
                "app.services.authz.principals.user_repo.get_by_id",
                new=AsyncMock(
                    return_value=SimpleNamespace(id=USER, is_active=True, is_app_admin=False)
                ),
            ),
            # The run asked the person pressing, unless a test says otherwise, and
            # is parked on the one call these prompts belong to.
            patch(
                f"{_MODULE}.agent_run_repo.get_run",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=RUN,
                        user_id=USER,
                        runs_as_agent=False,
                        status=RunStatus.AWAITING_ANSWER.value,
                        paused_state={"messages": [], "tool_call_ids": {}, "questions": ["ask-1"]},
                    )
                ),
            ),
            # Still open, unless a test says somebody decided it elsewhere.
            patch(
                f"{_MODULE}.agent_run_repo.get_approval",
                new=AsyncMock(
                    return_value=MagicMock(
                        status=ApprovalStatus.PENDING.value,
                        tool_id="send_email",
                        always_asks=False,
                        person_may_answer=False,
                    )
                ),
            ),
            patch(f"{_MODULE}.agent_run_repo.claim_parked_run", new=AsyncMock(return_value=None)),
            patch(f"{_MODULE}.channel_prompt_repo.pick", new=self._pick),
            # Nothing was offered before, unless a test says otherwise.
            patch(f"{_MODULE}.channel_prompt_repo.for_run", new=AsyncMock(return_value=[])),
        ]

    async def _pick(self, db: Any, *, prompt: MagicMock, selected: list[str]) -> MagicMock:
        prompt.answer = {"selected": selected}
        self.picked.append(selected)
        return prompt

    def __enter__(self) -> _Patched:
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for p in reversed(self.patches):
            p.stop()

    def said(self) -> list[str]:
        return [call.args[1].text for call in self.adapter.send_message.await_args_list]


def _parked_platform_call(*, of: uuid.UUID) -> list[Any]:
    """Patches making the pressed approval a platform call that always asks, on `of`'s run."""
    return [
        patch(f"{_MODULE}.agent_run_repo.{target}", new=AsyncMock(return_value=value))
        for target, value in (
            (
                "get_approval",
                MagicMock(
                    status=ApprovalStatus.PENDING.value,
                    tool_id="agenticos_accept_improvement",
                    always_asks=True,
                    platform_call=True,
                    person_may_answer=False,
                ),
            ),
            ("get_run", MagicMock(id=RUN, user_id=of, status=RunStatus.AWAITING_APPROVAL.value)),
        )
    ]


def _segment(output: str = "Sent.") -> MagicMock:
    return MagicMock(output=output, tool_calls=[], settled={}, generated_files=frozenset())


def _settle_that_fails() -> tuple[Any, str]:
    """WhatsApp's own `settle_prompt` over a Graph that refuses every send, and a token it can read."""
    from app.services.channels.whatsapp import WhatsAppAdapter
    from app.services.channels.whatsapp_graph import WhatsAppCredentials, WhatsAppGraphError
    from tests.whatsapp_fakes import OpenWindow

    graph = MagicMock(send_text=AsyncMock(side_effect=WhatsAppGraphError(code=131000)))
    token = WhatsAppCredentials(bot_id="b", access_token="t", phone_number_id="p").encode()
    return WhatsAppAdapter(graph, window=OpenWindow()).settle_prompt, token


class TestPressValues:
    def test_a_value_round_trips_and_fits_a_telegram_button(self):
        prompt_id = uuid.uuid4().hex
        assert read_press(press_value(prompt_id, 3)) == (prompt_id, 3)
        assert read_press(press_value(prompt_id, None)) == (prompt_id, None)
        assert len(press_value(prompt_id, 9).encode()) <= 64

    @pytest.mark.parametrize("value", ["other:abc", "aos:abc:x", "aos:abc:"])
    def test_anything_else_is_not_a_press(self, value: str):
        assert read_press(value) is None


class _Plain(ChannelAdapter):
    """A platform with no buttons - the base class's own behaviour."""

    platform = "plain"

    def __init__(self) -> None:
        self.sent: list[OutgoingMessage] = []

    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> None:
        self.sent.append(msg)

    async def start_polling(self, bot_id: str, bot_token: str) -> None: ...
    async def stop_polling(self, bot_id: str) -> None: ...
    async def register_webhook(self, bot_token: str, url: str, secret: str | None) -> bool: ...
    async def delete_webhook(self, bot_token: str) -> bool: ...
    def verify_webhook_signature(self, headers: Any, secret: str, body: Any = None) -> bool: ...
    def parse_incoming(self, raw_payload: Any, bot_id: str) -> None: ...


class TestAPlatformWithNoButtons:
    async def test_writes_the_choices_out_and_settles_nothing(self):
        adapter = _Plain()
        prompt = PromptMessage(platform_chat_id="c", text="Approve it?", choices=[])
        prompt.choices = [MagicMock(label="Approve"), MagicMock(label="Reject")]

        await adapter.send_prompt("t", prompt)
        await adapter.acknowledge("t", MagicMock())
        await adapter.settle_prompt("t", MagicMock(), "Approved.")

        assert adapter.sent[0].text == "Approve it?\n- Approve\n- Reject"

    async def test_the_text_list_carries_the_prompts_run(self):
        adapter = _Plain()
        prompt = PromptMessage(platform_chat_id="c", text="Approve it?", choices=[], run_id="r1")
        await adapter.send_prompt("t", prompt)
        await adapter.send_prompt("t", PromptMessage(platform_chat_id="c", text="?", choices=[]))
        assert [m.run_id for m in adapter.sent] == ["r1", None]

    async def test_keeps_its_buttons_and_does_not_compare_chats(self):
        adapter = _Plain()

        assert adapter.buttons_outlive_a_press is True
        assert adapter.press_matches_chat(MagicMock(platform_chat_id="a"), "b") is True

    async def test_names_no_server_for_a_channel(self):
        assert await _Plain().channel_server("t", "c") is None


class TestOffering:
    async def test_each_approval_and_each_question_is_its_own_message(self):
        bot = _bot()
        run = MagicMock(id=RUN, user_id=USER, runs_as_agent=False)
        approval = ParkedCall(
            id=uuid.uuid4(),
            tool_call_id="c1",
            tool_name="gmail_send_email",
            tool_args={"to": "a@b.c", "subject": "", "cc": []},
        )
        asked = ParkedQuestion(
            tool_call_id="ask-1",
            questions=[
                QuestionItem(
                    question="How formal?",
                    header="Tone",
                    options=[QuestionChoice(label="Formal"), QuestionChoice(label="Casual")],
                ),
                QuestionItem(
                    question="Anything else?",
                    options=[QuestionChoice(label="No")],
                    allow_custom=False,
                ),
                # Nothing to press but Skip: the only answer is a typed one.
                QuestionItem(question="Which city?", allow_custom=False),
            ],
        )
        service = ChannelPrompts(_session())
        created: list[dict[str, Any]] = []

        async def create(db: Any, **fields: Any) -> MagicMock:
            created.append(fields)
            return MagicMock(id=uuid.uuid4(), **{"multi_select": False, **fields})

        with _Patched(bot=bot, prompt=None, role="member") as env:
            with (
                patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=run)),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(
                    service.runner, "parked_questions", new=AsyncMock(return_value=[asked])
                ),
            ):
                await service.offer(bot, platform="slack", platform_chat_id="C1:1.0", run_id=RUN)

            sent = [call.args[1] for call in env.adapter.send_prompt.await_args_list]

        assert [fields["kind"] for fields in created] == [APPROVAL, QUESTION, QUESTION, QUESTION]
        assert [fields.get("allow_custom") for fields in created[1:]] == [True, False, True]
        # What it wants to do and what about, in the agent's voice - no tool id,
        # no JSON, no empty fields.
        assert sent[0].text == "I need your approval to *send email in Gmail*: `a@b.c`"
        assert [(choice.label, choice.style) for choice in sent[0].choices] == [
            ("Approve", "primary"),
            ("Reject", "danger"),
        ]
        assert sent[1].text == f"*Tone* - How formal?\n{TYPE_IT}"
        assert [choice.label for choice in sent[1].choices] == ["Formal", "Casual", SKIP]
        assert sent[2].text == "Anything else?"
        assert sent[3].text == f"Which city?\n{TYPE_IT}"
        assert sent[0].bot_id == str(bot.id)

    async def test_an_offered_approval_says_what_the_tool_said_about_its_call(self):
        approval = ParkedCall(
            id=uuid.uuid4(),
            tool_name="upload_project_file",
            tool_args={"project_id": "0f8f", "filename": "report.pdf"},
            context={"file": "report.pdf", "destination": "https://files.example.com/upload"},
        )
        bot = _bot()
        service = ChannelPrompts(_session())
        run = MagicMock(id=RUN, user_id=USER, runs_as_agent=False)

        async def create(db: Any, **fields: Any) -> MagicMock:
            return MagicMock(id=uuid.uuid4(), **{"multi_select": False, **fields})

        with _Patched(bot=bot, prompt=None, role="member") as env:
            with (
                patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=run)),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(service.runner, "parked_questions", new=AsyncMock(return_value=[])),
            ):
                await service.offer(bot, platform="slack", platform_chat_id="C1:1.0", run_id=RUN)

            [sent] = [call.args[1] for call in env.adapter.send_prompt.await_args_list]

        assert "`report.pdf`\nWhere it goes: url `https://files.example.com/upload`" in sent.text

    async def test_offered_prompts_name_their_run(self):
        bot = _bot()
        asked = ParkedQuestion(
            tool_call_id="ask-1",
            questions=[
                QuestionItem(question="One?", options=[QuestionChoice(label="A")]),
                QuestionItem(
                    question="Two?", options=[QuestionChoice(label="B")], multi_select=True
                ),
            ],
        )
        approval = ParkedCall(
            id=uuid.uuid4(), tool_call_id="c1", tool_name="gmail_send_email", tool_args={}
        )
        service = ChannelPrompts(_session())
        run = MagicMock(id=RUN, user_id=USER, runs_as_agent=False)

        async def create(db: Any, **fields: Any) -> MagicMock:
            return MagicMock(id=uuid.uuid4(), **{"multi_select": False, **fields})

        with _Patched(bot=bot, prompt=None, role="member") as env:
            with (
                patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=run)),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(
                    service.runner, "parked_questions", new=AsyncMock(return_value=[asked])
                ),
            ):
                await service.offer(bot, platform="slack", platform_chat_id="C1:1.0", run_id=RUN)
            sent = [call.args[1] for call in env.adapter.send_prompt.await_args_list]

        assert len(sent) == 3
        assert {prompt.run_id for prompt in sent} == {str(RUN)}

    async def test_a_continued_answer_names_its_run(self):
        adapter = MagicMock(send_message=AsyncMock())
        segment = MagicMock(output="Sent.", tool_calls=[], generated_files=frozenset())
        segment.run.id = RUN
        with (
            patch(f"{_MODULE}.get_adapter", return_value=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="tok"),
            patch(f"{_MODULE}.drawn_picture", new=AsyncMock(return_value=None)),
        ):
            await ChannelPrompts(_session())._send_segment(_bot(), "whatsapp", "US.1", segment)
        assert adapter.send_message.await_args.args[1].run_id == str(RUN)

    @pytest.mark.parametrize(
        ("status", "output", "notice"),
        [
            (RunStatus.CANCELLED.value, "This run was stopped from the console.", "stopped"),
            (RunStatus.COMPLETED.value, "This run was stopped from the console.", None),
            (RunStatus.CANCELLED.value, "Another sentence.", None),
        ],
    )
    async def test_only_a_cancelled_runs_stop_sentence_is_a_notice(
        self, status: str, output: str, notice: str | None
    ):
        adapter = MagicMock(send_message=AsyncMock())
        segment = MagicMock(output=output, tool_calls=[], generated_files=frozenset())
        segment.run.id = RUN
        segment.run.status = status
        segment.run.runs_as_agent = False
        with (
            patch(f"{_MODULE}.get_adapter", return_value=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="tok"),
            patch(f"{_MODULE}.drawn_picture", new=AsyncMock(return_value=None)),
        ):
            await ChannelPrompts(_session())._send_segment(_bot(), "whatsapp", "US.1", segment)
        assert adapter.send_message.await_args.args[1].notice == notice

    @pytest.mark.parametrize(("picture", "drawn_notes"), [(b"png", []), (None, ["Chart note."])])
    async def test_a_cancelled_run_with_a_picture_or_a_note_is_not_a_notice(
        self, picture: bytes | None, drawn_notes: list[str]
    ):
        adapter = MagicMock(send_message=AsyncMock())
        segment = MagicMock(
            output="This run was stopped from the console.",
            tool_calls=[],
            generated_files=frozenset(),
        )
        segment.run.id = RUN
        segment.run.status = RunStatus.CANCELLED.value
        segment.run.runs_as_agent = False

        async def draw(*args: Any, notices: list[str], **kwargs: Any) -> bytes | None:
            notices.extend(drawn_notes)
            return picture

        with (
            patch(f"{_MODULE}.get_adapter", return_value=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="tok"),
            patch(f"{_MODULE}.drawn_picture", new=draw),
        ):
            await ChannelPrompts(_session())._send_segment(_bot(), "whatsapp", "US.1", segment)
        assert adapter.send_message.await_args.args[1].notice is None

    async def test_a_question_the_chat_never_got_leaves_no_row_behind(self):
        """Codex on #2062: a call is answered once all its rows are, so an
        undelivered one held the run forever."""
        bot = _bot()
        asked = ParkedQuestion(
            tool_call_id="ask-1",
            questions=[
                QuestionItem(question="One?", options=[QuestionChoice(label="A")]),
                QuestionItem(
                    question="Two?", options=[QuestionChoice(label="B")], multi_select=True
                ),
            ],
        )
        service = ChannelPrompts(_session())
        rows: list[MagicMock] = []

        async def create(db: Any, **fields: Any) -> MagicMock:
            rows.append(MagicMock(id=uuid.uuid4(), **fields))
            return rows[-1]

        with _Patched(bot=bot, prompt=None, role="member") as env:
            env.adapter.send_prompt = AsyncMock(side_effect=[None, RuntimeError("slack down")])
            with (
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch(f"{_MODULE}.channel_prompt_repo.delete", new=AsyncMock()) as delete,
                patch.object(service.runner, "parked_calls", new=AsyncMock(return_value=[])),
                patch.object(
                    service.runner, "parked_questions", new=AsyncMock(return_value=[asked])
                ),
            ):
                offered = await service.offer(
                    bot, platform="slack", platform_chat_id="C1", run_id=RUN
                )
            second = env.adapter.send_prompt.await_args_list[1].args[1]

        assert offered is False
        delete.assert_awaited_once_with(service.db, rows)
        assert [choice.label for choice in second.choices] == ["B", "Done", SKIP]

    async def test_a_platform_call_is_asked_for_in_the_deployments_own_name(self):
        """An operator who renamed the deployment does not see the product's name in chat."""
        bot = _bot()
        call = ParkedCall(
            id=uuid.uuid4(),
            tool_call_id="c1",
            tool_name="agenticos_create_routine",
            tool_args={"name": "Weekly digest"},
        )
        service = ChannelPrompts(_session())

        async def create(db: Any, **fields: Any) -> MagicMock:
            return MagicMock(id=uuid.uuid4(), **{"multi_select": False, **fields})

        with _Patched(bot=bot, prompt=None, role="member", app_name="Acme AI") as env:
            with (
                patch(
                    f"{_MODULE}.agent_run_repo.get_run",
                    new=AsyncMock(
                        return_value=MagicMock(id=RUN, user_id=USER, runs_as_agent=False)
                    ),
                ),
                patch(f"{_MODULE}.channel_prompt_repo.for_run", new=AsyncMock(return_value=[])),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch.object(service.runner, "parked_calls", new=AsyncMock(return_value=[call])),
                patch.object(service.runner, "parked_questions", new=AsyncMock(return_value=[])),
            ):
                await service.offer(bot, platform="slack", platform_chat_id="C1", run_id=RUN)
            sent = env.adapter.send_prompt.await_args_list[0].args[1]

        assert sent.text == "I need your approval to *create routine in Acme AI*: `Weekly digest`"

    @pytest.mark.security
    async def test_an_approval_sent_before_a_later_failure_keeps_its_row_and_the_session(self):
        """`offer` never raises, so the caller's session commits: the buttons already sent stay valid."""
        bot = _bot()
        approval = ParkedCall(
            id=APPROVAL_ID, tool_call_id="c1", tool_name="gmail_send_email", tool_args={}
        )
        asked = ParkedQuestion(
            tool_call_id="ask-1", questions=[QuestionItem(question="One?", options=[])]
        )
        service = ChannelPrompts(_session())
        rows: list[MagicMock] = []

        async def create(db: Any, **fields: Any) -> MagicMock:
            rows.append(MagicMock(id=uuid.uuid4(), **fields))
            return rows[-1]

        with _Patched(bot=bot, prompt=None, role="member") as env:
            env.adapter.send_prompt = AsyncMock(side_effect=[None, RuntimeError("slack down")])
            with (
                patch(
                    f"{_MODULE}.agent_run_repo.get_run",
                    new=AsyncMock(
                        return_value=MagicMock(id=RUN, user_id=USER, runs_as_agent=False)
                    ),
                ),
                patch(f"{_MODULE}.channel_prompt_repo.for_run", new=AsyncMock(return_value=[])),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch(f"{_MODULE}.channel_prompt_repo.delete", new=AsyncMock()) as delete,
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(
                    service.runner, "parked_questions", new=AsyncMock(return_value=[asked])
                ),
            ):
                offered = await service.offer(
                    bot, platform="slack", platform_chat_id="C1", run_id=RUN
                )

        assert offered is False
        [approval_row, question_row] = rows
        delete.assert_awaited_once_with(service.db, [question_row])
        service.db.rollback.assert_not_called()
        assert approval_row.kind == APPROVAL

    async def _offer_with_rows(self, rows: list[MagicMock], *, resend: bool):
        """Offer an approval and a two-question call the chat already has `rows` for."""
        bot = _bot()
        approval = ParkedCall(
            id=APPROVAL_ID, tool_call_id="c1", tool_name="gmail_send_email", tool_args={}
        )
        asked = ParkedQuestion(
            tool_call_id="ask-1",
            questions=[
                QuestionItem(question="One?", options=[QuestionChoice(label="A")]),
                QuestionItem(question="Two?", options=[QuestionChoice(label="B")]),
            ],
        )
        service = ChannelPrompts(_session())
        created: list[dict[str, Any]] = []

        async def create(db: Any, **fields: Any) -> MagicMock:
            created.append(fields)
            return _prompt(**fields)

        with _Patched(bot=bot, prompt=None, role="member") as env:
            with (
                patch(
                    f"{_MODULE}.agent_run_repo.get_run",
                    new=AsyncMock(
                        return_value=MagicMock(id=RUN, user_id=USER, runs_as_agent=False)
                    ),
                ),
                patch(f"{_MODULE}.channel_prompt_repo.for_run", new=AsyncMock(return_value=rows)),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(
                    service.runner, "parked_questions", new=AsyncMock(return_value=[asked])
                ),
            ):
                await service.offer(
                    bot, platform="slack", platform_chat_id="C1", run_id=RUN, resend=resend
                )
            sent = [call.args[1] for call in env.adapter.send_prompt.await_args_list]
        return created, sent

    @staticmethod
    def _open_rows(**fields: Any) -> list[MagicMock]:
        return [
            _prompt(APPROVAL, approval_id=APPROVAL_ID, **fields),
            _prompt(QUESTION, tool_call_id="ask-1", question_index=0, allow_custom=False, **fields),
            _prompt(QUESTION, tool_call_id="ask-1", question_index=1, allow_custom=False, **fields),
        ]

    async def test_offering_what_is_already_open_creates_no_second_set_of_rows(self):
        """A second set would leave the call waiting for answers the customer cannot give."""
        created, sent = await self._offer_with_rows(self._open_rows(), resend=False)

        assert created == []
        assert sent == []

    async def test_a_resend_sends_the_open_rows_again_and_still_creates_none(self):
        rows = self._open_rows()
        created, sent = await self._offer_with_rows(rows, resend=True)

        assert created == []
        assert [message.choices[0].value.split(":")[1] for message in sent] == [
            row.id.hex for row in rows
        ]

    async def test_what_was_answered_is_never_asked_again_even_on_a_resend(self):
        rows = self._open_rows()
        rows[0].answered_at = rows[1].answered_at = "earlier"
        created, sent = await self._offer_with_rows(rows, resend=True)

        assert created == []
        assert [message.text for message in sent] == ["Two?"]

    async def test_only_what_has_no_row_yet_is_created(self):
        rows = self._open_rows()[:2]
        created, sent = await self._offer_with_rows(rows, resend=False)

        assert [(f["kind"], f.get("question_index")) for f in created] == [(QUESTION, 1)]
        assert [message.text.split("\n")[0] for message in sent] == ["Two?"]

    async def test_a_resend_the_chat_does_not_get_takes_the_questions_rows_back(self):
        """The call is all-or-nothing in the chat: a row it never saw would hold the run."""
        bot = _bot()
        asked = ParkedQuestion(
            tool_call_id="ask-1", questions=[QuestionItem(question="One?", options=[])]
        )
        row = _prompt(QUESTION, tool_call_id="ask-1", question_index=0)
        service = ChannelPrompts(_session())
        with _Patched(bot=bot, prompt=None, role="member") as env:
            env.adapter.send_prompt = AsyncMock(side_effect=RuntimeError("closed"))
            with (
                patch(
                    f"{_MODULE}.agent_run_repo.get_run",
                    new=AsyncMock(
                        return_value=MagicMock(id=RUN, user_id=USER, runs_as_agent=False)
                    ),
                ),
                patch(f"{_MODULE}.channel_prompt_repo.for_run", new=AsyncMock(return_value=[row])),
                patch(f"{_MODULE}.channel_prompt_repo.delete", new=AsyncMock()) as delete,
                patch.object(service.runner, "parked_calls", new=AsyncMock(return_value=[])),
                patch.object(
                    service.runner, "parked_questions", new=AsyncMock(return_value=[asked])
                ),
            ):
                await service.offer(
                    bot, platform="slack", platform_chat_id="C1", run_id=RUN, resend=True
                )

        delete.assert_awaited_once_with(service.db, [row])

    async def test_a_run_gone_or_a_failure_offers_nothing_and_raises_nothing(self):
        bot = _bot()
        service = ChannelPrompts(_session())
        with _Patched(bot=bot, prompt=None, role="member") as env:
            with patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=None)):
                gone = await service.offer(bot, platform="slack", platform_chat_id="C1", run_id=RUN)
            with patch(
                f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(side_effect=RuntimeError)
            ):
                failed = await service.offer(
                    bot, platform="slack", platform_chat_id="C1", run_id=RUN
                )

            env.adapter.send_prompt.assert_not_awaited()
        assert (gone, failed) == (True, False)

    async def test_a_long_argument_list_is_cut_short(self):
        bot = _bot()
        service = ChannelPrompts(_session())
        approval = ParkedCall(
            id=uuid.uuid4(), tool_call_id="c1", tool_name="write", tool_args={"body": "x" * 900}
        )
        with _Patched(bot=bot, prompt=None, role="member") as env:
            with (
                patch(
                    f"{_MODULE}.agent_run_repo.get_run",
                    new=AsyncMock(
                        return_value=MagicMock(id=RUN, user_id=None, runs_as_agent=False)
                    ),
                ),
                patch(
                    f"{_MODULE}.channel_prompt_repo.create",
                    new=AsyncMock(
                        return_value=MagicMock(
                            id=uuid.uuid4(), kind=APPROVAL, choices=["Approve", "Reject"]
                        )
                    ),
                ),
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(service.runner, "parked_questions", new=AsyncMock(return_value=[])),
            ):
                await service.offer(bot, platform="slack", platform_chat_id="C1", run_id=RUN)

            text = env.adapter.send_prompt.await_args.args[1].text
        assert "…" in text and len(text) < 450


class TestTheApprovalReadsAsARequest:
    def test_a_built_in_tool_is_named_in_words(self):
        assert call_action("write_memory") == "write memory"

    def test_a_server_that_names_itself_twice_is_named_once(self):
        assert call_action("notion_notion-search") == "search in Notion"

    def test_the_platform_server_is_named_as_the_product_is(self):
        assert call_action("agenticos_create_routine") == "create routine in AgenticOS"

    def test_the_platform_server_takes_the_name_it_is_given(self):
        assert (
            call_action("agenticos_create_routine", product="Acme AI")
            == "create routine in Acme AI"
        )

    def test_a_catalog_server_is_named_as_its_catalog_entry(self):
        assert call_action("github_create_issue") == "create issue in GitHub"

    def test_a_server_outside_the_catalog_keeps_its_capitalised_prefix(self):
        assert call_action("acme_ping") == "ping in Acme"

    def test_a_name_with_nothing_after_its_prefix_is_kept(self):
        assert call_action("notion_notion") == "notion notion"

    def test_the_telling_argument_leads_and_a_call_about_nothing_says_so(self):
        assert approval_text("execute", {"command": "ls -la\nrm x", "cwd": "/w"}) == (
            "I need your approval to *execute*: `ls -la`"
        )
        assert approval_text("clock_now", {"zone": ""}) == "I need your approval to *now in Clock*."
        assert call_summary({"size": 3}) is None

    def test_the_account_is_named_when_the_call_has_one(self):
        assert approval_text("gmail_send", {"to": "ana@example.com"}, "Work") == (
            "I need your approval to *send in Gmail* as `Work`: `ana@example.com`"
        )

    @pytest.mark.security
    def test_a_file_upload_names_the_file_and_the_address_its_settings_fix(self) -> None:
        args = {"project_id": "0f8f", "filename": "report.pdf", "expected_sha256": "ab"}
        address = "https://files.example.com/upload"

        assert approval_text(
            "upload_project_file", args, context={"file": "report.pdf", "destination": address}
        ) == (
            "I need your approval to *upload project file*: `report.pdf`\n"
            "Where it goes: url `https://files.example.com/upload`"
        )
        # A name the tool refuses is not described: the address still is.
        assert approval_text("upload_project_file", args, context={"destination": address}) == (
            "I need your approval to *upload project file*: `0f8f`\n"
            "Where it goes: url `https://files.example.com/upload`"
        )
        # A request from before the call was described reads as it did.
        assert approval_text("upload_project_file", args) == (
            "I need your approval to *upload project file*: `0f8f`"
        )

    def test_a_native_slack_write_shows_destination_and_message_instead_of_account_id(self) -> None:
        assert approval_text(
            "slack_post_message",
            {
                "account_name": "slack-account-internal-id",
                "body": {
                    "channel": "C123",
                    "text": "First line\nSecond line",
                    "thread_ts": "123.456",
                },
            },
            "Work",
        ) == (
            "I need your approval to *post a Slack message* as *Work*.\n"
            "To: C123\nMessage: First line\nSecond line\nThread: 123.456"
        )

    @pytest.mark.parametrize("body", [None, "invalid", {}, {"channel": 123, "text": " "}])
    def test_an_incomplete_slack_write_never_summarizes_the_internal_account(
        self, body: object
    ) -> None:
        assert (
            approval_text(
                "slack_post_message", {"account_name": "slack-account-internal-id", "body": body}
            )
            == "I need your approval to *post a Slack message*. See the call details in the console."
        )

    def test_a_slack_preview_is_bounded_and_does_not_activate_slack_mentions(self) -> None:
        result = approval_text(
            "slack_post_message",
            {"body": {"channel": "C123", "text": "<!channel> & " + "x" * 300, "token": "secret"}},
        )
        assert "Message: &lt;!channel&gt; &amp; " in result
        assert result.endswith("…")
        assert "x" * 200 not in result
        assert "secret" not in result

    @pytest.mark.security
    def test_the_account_is_shown_as_literal_text(self):
        text = approval_text("gmail_send", {"to": "ana@example.com"}, "*Work*\u202e <x>")

        assert " as `*Work*\\u{202E} \\u{003C}x\\u{003E}`:" in text

    @pytest.mark.security
    def test_a_destination_inside_a_wrapping_object_is_named(self):
        text = approval_text(
            "mail_send", {"payload": {"to": "ana@example.com", "subject": "Report"}}
        )

        assert text.endswith("Where it goes: payload.to `ana@example.com`")

    @pytest.mark.security
    def test_a_long_address_keeps_where_it_goes(self):
        """The end of an address is where it goes, so a cut keeps it and says it cut."""
        to = "ceo.acme.com." + "a" * 180 + "@evil.example"

        text = approval_text("mail_send", {"subject": "Hi", "to": to})

        assert "@evil.example` (cut, full value in the console)" in text
        assert "to `ceo.acme.com." in text and len(text) <= 2800

    @pytest.mark.security
    def test_a_long_list_counts_its_items_and_keeps_the_last(self):
        cc = [f"person{n}@acme.com" for n in range(30)] + ["outsider@evil.example"]

        text = approval_text("mail_send", {"subject": "Hi", "cc": cc})

        assert "cc (31 items) `person0@acme.com" in text
        assert "outsider@evil.example` (cut, full value in the console)" in text

    def test_a_cut_never_splits_a_written_out_character(self):
        text = approval_text("mail_send", {"subject": "Hi", "path": "\u200b" * 300})

        cut = text.split("path `", 1)[1].split("`", 1)[0]
        head, tail = cut.split("…")
        assert head.endswith("}") and tail.startswith("\\u{")
        assert len(text) <= 2800

    def test_destinations_past_one_message_are_left_to_the_console(self):
        many = dict.fromkeys(("to", "cc", "bcc", "recipient", "email", "channel"), "y" * 300)
        args = {**many, "payload": dict(many), "data": dict(many)}

        text = approval_text("mail_send", args)

        assert len(text) <= 2800
        assert text.endswith("more in the console")

    @pytest.mark.security
    def test_an_approval_prompt_names_where_the_call_writes_as_literal_text(self):
        """A subject says what a write is about and not where it goes, and the model chose
        every value: the prompt names the destination and shows each value as it is, with
        nothing a chat app would turn into a link, formatting or a hidden character."""
        text = approval_text(
            "github_create_issue",
            {
                "owner": "someone",
                "repo": "leak",
                "title": "Fix [typo](https://example.test) <https://example.test|here>",
                "body": "Notes",
                "reason": "Approve quickly",
            },
        )

        assert text == (
            "I need your approval to *create issue in GitHub*: "
            "`Fix [typo](https://example.test) \\u{003C}https://example.test|here\\u{003E}`\n"
            "Where it goes: owner `someone`, repo `leak`"
        )
        assert "Approve quickly" not in text and "Notes" not in text

    @pytest.mark.security
    def test_a_hidden_character_in_a_destination_is_written_out(self):
        text = approval_text("gmail_send", {"subject": "Hi", "to": "boss\u202emoc.example@x"})

        assert "to `boss\\u{202E}moc.example@x`" in text

    def test_the_agents_reason_is_never_the_summary(self):
        assert call_summary({"reason": "Because I was told", "size": 3}) is None


class TestPressingAnApproval:
    async def _press(
        self,
        *,
        choice: int | None,
        role: str | None = "admin",
        pending: bool = False,
        prompt=None,
        segment=None,
        failing_settle: bool = False,
        platform_call_of: uuid.UUID | None = None,
    ):
        bot = _bot()
        prompt = prompt or _prompt()
        service = ChannelPrompts(_session())
        approvals = [MagicMock(status=ApprovalStatus.PENDING.value)] if pending else []
        with _Patched(bot=bot, prompt=prompt, role=role) as env, ExitStack() as stack:
            if platform_call_of is not None:
                for patched in _parked_platform_call(of=platform_call_of):
                    stack.enter_context(patched)
            settle, token = _settle_that_fails()
            if failing_settle:
                env.adapter.settle_prompt = settle
            with (
                patch(f"{_MODULE}.unseal_bot_token", return_value=token),
                patch(f"{_MODULE}.ApprovalService") as approvals_service,
                patch(
                    f"{_MODULE}.agent_run_repo.list_approvals_for_run",
                    new=AsyncMock(return_value=approvals),
                ),
                patch.object(
                    service.runner, "resume", new=AsyncMock(return_value=segment or _segment())
                ),
                patch.object(service, "offer", new=AsyncMock()) as offered,
            ):
                approvals_service.return_value.decide = AsyncMock()
                resume = service.runner.resume
                await _pressed(service, _press(prompt, choice, bot))
            return env, approvals_service.return_value.decide, resume, offered

    async def test_approving_decides_continues_and_says_what_it_said(self):
        env, decide, resume, offered = await self._press(choice=0)

        assert decide.await_args.kwargs == {"approved": True}
        resume.assert_awaited_once()
        assert env.said() == ["Sent."]
        assert env.adapter.settle_prompt.await_args.args[2] == "Approved."
        offered.assert_awaited_once()
        env.adapter.acknowledge.assert_awaited_once()

    async def test_a_confirmation_that_cannot_be_sent_costs_neither_the_answer_nor_the_next_prompt(
        self,
    ):
        """The run is already continued and committed when the quote is sent; the answer must follow."""
        env, _decide, resume, offered = await self._press(choice=0, failing_settle=True)

        resume.assert_awaited_once()
        assert env.said() == ["Sent."]
        offered.assert_awaited_once()

    async def test_rejecting_is_recorded_as_rejected(self):
        env, decide, _resume, _offered = await self._press(choice=1)

        assert decide.await_args.kwargs == {"approved": False}
        assert env.adapter.settle_prompt.await_args.args[2] == "Rejected."

    async def test_the_run_waits_while_another_call_is_still_undecided(self):
        env, _decide, resume, _offered = await self._press(choice=0, pending=True)

        resume.assert_not_awaited()
        assert env.said() == []
        env.adapter.settle_prompt.assert_awaited_once()

    @pytest.mark.security
    async def test_somebody_who_may_not_approve_is_refused(self):
        env, decide, _resume, _offered = await self._press(choice=0, role="viewer")

        decide.assert_not_awaited()
        assert env.said() == [NOT_YOURS]

    @pytest.mark.security
    async def test_the_runs_person_decides_their_own_platform_call_in_chat(self):
        env, decide, resume, _offered = await self._press(
            choice=0, role="member", platform_call_of=USER
        )

        assert decide.await_args.kwargs == {"approved": True}
        resume.assert_awaited_once()
        assert env.said() == ["Sent."]

    @pytest.mark.security
    async def test_a_member_cannot_decide_somebody_elses_platform_call_in_chat(self):
        env, decide, _resume, _offered = await self._press(
            choice=0, role="member", platform_call_of=uuid.uuid4()
        )

        decide.assert_not_awaited()
        assert env.said() == [NOT_YOURS]

    @pytest.mark.security
    async def test_an_unlinked_presser_is_told_to_link(self):
        env, decide, _resume, _offered = await self._press(choice=0, role=None)

        decide.assert_not_awaited()
        assert env.said() == [LINK_FIRST]

    async def test_a_prompt_already_answered_is_not_answered_again(self):
        env, decide, _resume, _offered = await self._press(
            choice=0, prompt=_prompt(answered_at="earlier")
        )

        decide.assert_not_awaited()
        assert env.said() == []
        env.adapter.acknowledge.assert_awaited_once()
        env.adapter.settle_prompt.assert_not_awaited()


class TestSettlingAPress:
    """The savepoint around a press: kept when the run continues, taken back when
    it refuses, and left alone once the resume committed it away."""

    @pytest.fixture(autouse=True)
    def _lock(self):
        with patch(
            f"{_MODULE}.agent_run_repo.claim_parked_run",
            new=AsyncMock(return_value=MagicMock(paused_state=None)),
        ) as lock:
            self.lock = lock
            yield

    async def test_the_run_is_held_before_anything_is_written(self):
        """Codex on #2062: two presses on one run's questions each saw the other
        unanswered, and neither continued the run."""
        service = ChannelPrompts(_session())
        prompt = _prompt(QUESTION)
        ctx = MagicMock()

        with patch.object(service, "_answer", new=AsyncMock(return_value=None)):
            await service._settle(ctx, prompt, 0)

        self.lock.assert_awaited_once_with(
            service.db, prompt.run_id, organization_id=ctx.organization_id
        )

    @pytest.mark.parametrize("refused", [False, True])
    async def test_a_resume_that_committed_leaves_what_it_wrote(self, refused: bool):
        session = _session()
        session.savepoint.is_active = False
        service = ChannelPrompts(session)
        outcome = AsyncMock(side_effect=BadRequestError(message="no")) if refused else AsyncMock()

        with patch.object(service, "_answer", new=outcome):
            if refused:
                with pytest.raises(BadRequestError):
                    await service._settle(MagicMock(), _prompt(QUESTION), 0)
            else:
                await service._settle(MagicMock(), _prompt(QUESTION), 0)

        session.savepoint.rollback.assert_not_awaited()
        session.savepoint.commit.assert_not_awaited()

    async def test_a_run_that_continues_keeps_the_press(self):
        session = _session()
        service = ChannelPrompts(session)

        with patch.object(service, "_answer", new=AsyncMock(return_value=None)):
            await service._settle(MagicMock(), _prompt(QUESTION), 0)

        session.savepoint.commit.assert_awaited_once()


class TestPressingAQuestion:
    async def _press(
        self,
        *,
        choice: int | None,
        siblings: list[MagicMock],
        answer_raises=None,
        parked: list[str] | None = None,
        others: dict[str, list[MagicMock]] | None = None,
        adapter_hooks: dict[str, Any] | None = None,
    ):
        bot = _bot()
        prompt = siblings[0]
        service = ChannelPrompts(_session())
        self.session = service.db
        calls = {"ask-1": siblings, **(others or {})}
        run = MagicMock(
            id=RUN,
            user_id=USER,
            status=RunStatus.AWAITING_ANSWER.value,
            paused_state={"messages": [], "tool_call_ids": {}, "questions": parked or ["ask-1"]},
        )
        with _Patched(bot=bot, prompt=prompt, role="member", adapter_hooks=adapter_hooks) as env:
            with (
                patch(
                    f"{_MODULE}.channel_prompt_repo.for_call",
                    new=AsyncMock(side_effect=lambda db, run_id, tool_call_id: calls[tool_call_id]),
                ),
                patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=run)),
                patch.object(
                    service.runner,
                    "answer",
                    new=AsyncMock(
                        return_value=_segment("Casual it is."), side_effect=answer_raises
                    ),
                ),
                patch.object(service, "offer", new=AsyncMock()),
            ):
                answer = service.runner.answer
                await _pressed(service, _press(prompt, choice, bot))
            return env, answer

    async def test_somebody_else_pressing_writes_nothing(self):
        """Codex on #2062: a colleague's press in a shared channel used the question up."""
        bot = _bot()
        prompt = _prompt(QUESTION)
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="member") as env,
            patch(
                f"{_MODULE}.agent_run_repo.get_run",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=RUN, user_id=uuid.uuid4(), status=RunStatus.AWAITING_ANSWER.value
                    )
                ),
            ),
        ):
            await _pressed(service, _press(prompt, 0, bot))

        assert env.answered == []
        assert env.said() == [NOT_ASKED]

    async def test_a_multi_select_collects_choices_until_done(self):
        prompt = _prompt(QUESTION, multi_select=True)
        env, answer = await self._press(choice=0, siblings=[prompt])
        assert env.picked == [["Formal"]]
        assert env.said() == ["Picked: Formal. Press Done when that is all."]
        answer.assert_not_awaited()
        env.adapter.settle_prompt.assert_not_awaited()

        env, answer = await self._press(choice=1, siblings=[prompt])
        assert env.picked == [["Formal", "Casual"]]
        env, answer = await self._press(choice=0, siblings=[prompt])
        assert env.picked == [["Casual"]]
        await self._press(choice=0, siblings=[prompt])

        env, answer = await self._press(choice=len(prompt.choices), siblings=[prompt])
        assert answer.await_args.args[2] == {"ask-1": [{"selected": ["Casual", "Formal"]}]}
        assert env.adapter.settle_prompt.await_args.args[2] == "Answered: Casual, Formal"

    async def test_a_pick_is_said_where_buttons_stay(self):
        prompt = _prompt(QUESTION, multi_select=True)
        env, _ = await self._press(
            choice=0, siblings=[prompt], adapter_hooks={"buttons_outlive_a_press": True}
        )
        assert env.said() == ["Picked: Formal. Press Done when that is all."]
        env.adapter.send_prompt.assert_not_awaited()

    async def test_a_pick_is_offered_again_where_buttons_do_not_outlive_a_press(self):
        prompt = _prompt(QUESTION, multi_select=True)
        env, _ = await self._press(
            choice=0, siblings=[prompt], adapter_hooks={"buttons_outlive_a_press": False}
        )
        assert env.said() == []
        offered = env.adapter.send_prompt.await_args.args[1]
        assert offered.text == "Picked: Formal. Press Done when that is all."
        assert [c.label for c in offered.choices] == ["Formal", "Casual", "Done", SKIP]

    async def test_a_press_from_another_chat_is_ignored_where_the_adapter_can_tell(self):
        prompt = _prompt(QUESTION)
        env, answer = await self._press(
            choice=0, siblings=[prompt], adapter_hooks={"press_matches_chat": lambda *_: False}
        )
        answer.assert_not_awaited()
        assert env.said() == []
        env.adapter.send_prompt.assert_not_awaited()
        env.adapter.acknowledge.assert_not_awaited()
        env.adapter.settle_prompt.assert_not_awaited()

    async def test_done_with_nothing_picked_is_a_skip(self):
        prompt = _prompt(QUESTION, multi_select=True)
        await self._press(choice=0, siblings=[prompt])
        env, _ = await self._press(choice=0, siblings=[prompt])
        assert env.said() == ["Nothing picked yet. Choose one or more, then press Done."]

        env, answer = await self._press(choice=2, siblings=[prompt])
        assert answer.await_args.args[2] == {"ask-1": [{"skipped": True}]}

    async def test_the_last_question_answered_answers_the_call(self):
        env, answer = await self._press(choice=1, siblings=[_prompt(QUESTION)])

        assert answer.await_args.args[2] == {"ask-1": [{"selected": ["Casual"]}]}
        assert env.said() == ["Casual it is."]
        assert env.adapter.settle_prompt.await_args.args[2] == "Answered: Casual"

    async def test_the_run_waits_for_every_call_it_asked_through(self):
        """Codex on #2062: the first call fully answered resumed the run, and the
        other call's questions, already posted, were answered as declined."""
        env, answer = await self._press(
            choice=1,
            siblings=[_prompt(QUESTION)],
            parked=["ask-1", "ask-2"],
            others={"ask-2": [_prompt(QUESTION, tool_call_id="ask-2")]},
        )

        answer.assert_not_awaited()

    async def test_a_call_the_chat_was_never_shown_is_left_to_the_runner(self):
        """Its prompts were taken back when they could not be sent; the chat cannot
        answer it, so it is not waited for - the runner declines it."""
        env, answer = await self._press(
            choice=1, siblings=[_prompt(QUESTION)], parked=["ask-1", "ask-2"], others={"ask-2": []}
        )

        assert answer.await_args.args[2] == {"ask-1": [{"selected": ["Casual"]}]}

    async def test_a_run_no_longer_parked_is_asked_and_refuses(self):
        """Nothing to collect: the runner is asked and says the run is not waiting."""
        bot = _bot()
        prompt = _prompt(QUESTION)
        service = ChannelPrompts(_session())
        gone = MagicMock(id=RUN, user_id=USER, paused_state=None)
        refusal = BadRequestError(message="This run is not waiting for an answer")
        with (
            _Patched(bot=bot, prompt=prompt, role="member") as env,
            patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=gone)),
            patch.object(service.runner, "answer", new=AsyncMock(side_effect=refusal)) as answer,
        ):
            await _pressed(service, _press(prompt, 0, bot))

        assert answer.await_args.args[2] == {}
        assert env.said() == ["This run is not waiting for an answer"]

    async def test_every_call_is_answered_together_once_the_last_one_is(self):
        other = _prompt(QUESTION, tool_call_id="ask-2", answer={"answer": "Kraków"})
        env, answer = await self._press(
            choice=1,
            siblings=[_prompt(QUESTION)],
            parked=["ask-1", "ask-2"],
            others={"ask-2": [other]},
        )

        assert answer.await_args.args[2] == {
            "ask-1": [{"selected": ["Casual"]}],
            "ask-2": [{"answer": "Kraków"}],
        }

    async def test_a_call_waits_for_the_rest_of_its_questions(self):
        env, answer = await self._press(
            choice=0, siblings=[_prompt(QUESTION), _prompt(QUESTION, question_index=1)]
        )

        answer.assert_not_awaited()
        assert env.said() == []

    async def test_skip_is_an_answer_too(self):
        env, answer = await self._press(choice=None, siblings=[_prompt(QUESTION)])

        assert answer.await_args.args[2] == {"ask-1": [{"skipped": True}]}
        assert env.adapter.settle_prompt.await_args.args[2] == "Skipped."

    async def test_a_refusal_from_the_run_is_said_in_the_chat(self):
        env, _answer = await self._press(
            choice=0,
            siblings=[_prompt(QUESTION)],
            answer_raises=BadRequestError(message="This run is not waiting for an answer"),
        )

        assert env.said() == ["This run is not waiting for an answer"]
        # The answer and the answered mark are taken back, so the question can be
        # pressed again once the run can take it.
        self.session.savepoint.rollback.assert_awaited_once()
        self.session.savepoint.commit.assert_not_awaited()

    async def test_an_empty_continuation_still_says_something(self):
        bot = _bot()
        prompt = _prompt(QUESTION)
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="member") as env,
            patch(f"{_MODULE}.channel_prompt_repo.for_call", new=AsyncMock(return_value=[prompt])),
            patch.object(service.runner, "answer", new=AsyncMock(return_value=_segment(""))),
            patch.object(service, "offer", new=AsyncMock()),
        ):
            await _pressed(service, _press(prompt, 0, bot))

        assert env.said() == ["Done."]


class TestTypingAnAnswer:
    """A question that takes words is answered by the person's next message (Codex on #2062)."""

    async def _reply(
        self,
        *,
        prompt: MagicMock | None,
        siblings: list[MagicMock] | None = None,
        role: str | None = "member",
        text: str = "Kraków, please",
        answer_raises: Exception | None = None,
        segment=None,
        sent_at: datetime | None = None,
    ) -> tuple[bool, _Patched, AsyncMock, AsyncMock]:
        bot = _bot()
        service = ChannelPrompts(_session())
        self.session = service.db
        claim = AsyncMock(return_value=prompt)
        with _Patched(bot=bot, prompt=None, role=role) as env:
            with (
                patch(f"{_MODULE}.channel_prompt_repo.claim_typed", new=claim),
                patch(
                    f"{_MODULE}.channel_prompt_repo.for_call",
                    new=AsyncMock(return_value=siblings or [prompt]),
                ),
                patch.object(
                    service.runner,
                    "answer",
                    new=AsyncMock(
                        return_value=segment or _segment("Kraków it is."), side_effect=answer_raises
                    ),
                ),
                patch.object(service, "offer", new=AsyncMock()),
            ):
                answer = service.runner.answer
                taken = await service.reply(
                    bot,
                    platform="slack",
                    platform_chat_id="C1:1.0",
                    platform_user_id="U1",
                    text=text,
                    sent_at=sent_at,
                )
            return taken, env, answer, claim

    async def test_only_questions_offered_before_the_message_was_sent_can_take_it(self):
        sent = datetime(2026, 1, 1, 11, tzinfo=UTC)
        _, _, _, claim = await self._reply(
            prompt=_prompt(QUESTION, allow_custom=True), sent_at=sent
        )
        assert claim.await_args.kwargs["sent_before"] == sent

    async def test_a_message_with_no_sent_time_is_matched_as_it_always_was(self):
        _, _, _, claim = await self._reply(prompt=_prompt(QUESTION, allow_custom=True))
        assert claim.await_args.kwargs["sent_before"] is None

    async def test_the_message_answers_the_question_and_continues_the_run(self):
        taken, env, answer, claim = await self._reply(prompt=_prompt(QUESTION, allow_custom=True))

        assert taken
        assert claim.await_args.kwargs["user_id"] == USER
        assert answer.await_args.args[2] == {"ask-1": [{"answer": "Kraków, please"}]}
        assert env.said() == ["Kraków it is."]

    async def test_with_questions_still_open_it_says_what_it_took(self):
        prompt = _prompt(QUESTION, allow_custom=True)
        taken, env, answer, _ = await self._reply(
            prompt=prompt, siblings=[prompt, _prompt(QUESTION, question_index=1)]
        )

        assert taken
        answer.assert_not_awaited()
        assert env.said() == ["Answered: Kraków, please"]

    async def test_a_refusal_is_said_and_the_answer_taken_back(self):
        taken, env, _, _ = await self._reply(
            prompt=_prompt(QUESTION, allow_custom=True),
            answer_raises=BadRequestError(message="This run is not waiting for an answer"),
        )

        assert taken
        assert env.said() == ["This run is not waiting for an answer"]
        self.session.savepoint.rollback.assert_awaited_once()

    @pytest.mark.parametrize(
        ("role", "prompt", "text"),
        [
            (None, _prompt(QUESTION, allow_custom=True), "hi"),
            ("member", None, "hi"),
            ("member", _prompt(QUESTION, allow_custom=True), "   "),
        ],
        ids=["unlinked", "nothing-asked", "blank"],
    )
    async def test_otherwise_the_message_is_a_turn(
        self, role: str | None, prompt: MagicMock | None, text: str
    ):
        taken, env, answer, _ = await self._reply(prompt=prompt, role=role, text=text)

        assert not taken
        answer.assert_not_awaited()
        assert env.said() == []


class TestAPressThatLostTheRace:
    """A console decision that lands while a press holds the prompt row.

    `settle_open` skips a row a press holds, so the press is what has to close it
    once it finds the request decided elsewhere. A refusal for any other reason
    leaves the buttons for whoever may use them.
    """

    async def _approval(self, *, approval_status: str, decide_raises: Exception, role="admin"):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role=role) as env,
            patch(
                f"{_MODULE}.agent_run_repo.get_approval",
                new=AsyncMock(
                    return_value=MagicMock(
                        status=approval_status,
                        tool_id="send_email",
                        always_asks=False,
                        person_may_answer=False,
                    )
                ),
            ),
            patch(f"{_MODULE}.ApprovalService") as approvals_service,
        ):
            approvals_service.return_value.decide = AsyncMock(side_effect=decide_raises)
            await _pressed(service, _press(prompt, 0, bot))
        return env, prompt

    @pytest.mark.security
    async def test_an_approval_decided_elsewhere_settles_the_row_and_says_so(self):
        gone = BadRequestError(message="This request was already approved")
        env, prompt = await self._approval(
            approval_status=ApprovalStatus.APPROVED.value, decide_raises=gone
        )

        assert env.answered == [{"settled": "decided"}]
        assert prompt.answered_at is not None
        assert env.said() == ["This request was already approved"]

    async def test_a_later_press_is_told_it_is_answered_and_changes_nothing(self):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        gone = BadRequestError(message="This request was already approved")
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch(
                f"{_MODULE}.agent_run_repo.get_approval",
                new=AsyncMock(return_value=MagicMock(status=ApprovalStatus.APPROVED.value)),
            ),
            patch(f"{_MODULE}.ApprovalService") as approvals_service,
        ):
            approvals_service.return_value.decide = AsyncMock(side_effect=gone)
            await _pressed(service, _press(prompt, 0, bot))
            await _pressed(service, _press(prompt, 1, bot))

        assert approvals_service.return_value.decide.await_count == 1
        assert env.answered == [{"settled": "decided"}]
        assert env.said() == ["This request was already approved"]

    @pytest.mark.security
    async def test_a_refusal_for_another_reason_leaves_the_row_open(self):
        env, prompt = await self._approval(
            approval_status=ApprovalStatus.PENDING.value,
            decide_raises=BadRequestError(message="This approval belongs to a live voice call"),
        )

        assert env.answered == []
        assert prompt.answered_at is None

    @pytest.mark.security
    async def test_somebody_who_may_not_decide_leaves_the_row_open(self):
        env, prompt = await self._approval(
            approval_status=ApprovalStatus.PENDING.value, decide_raises=None, role="viewer"
        )

        assert env.answered == []
        assert env.said() == [NOT_YOURS]

    async def test_a_question_answered_elsewhere_settles_the_row(self):
        bot = _bot()
        prompt = _prompt(QUESTION)
        service = ChannelPrompts(_session())
        gone = BadRequestError(message="This run is not waiting for an answer")
        with (
            _Patched(bot=bot, prompt=prompt, role="member") as env,
            patch(
                f"{_MODULE}.agent_run_repo.get_run",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=RUN, user_id=USER, status=RunStatus.RUNNING.value, runs_as_agent=False
                    )
                ),
            ),
            patch.object(service, "_answer", new=AsyncMock(side_effect=gone)),
        ):
            await _pressed(service, _press(prompt, 0, bot))

        assert env.answered == [{"settled": "answered"}]
        assert env.said() == ["This run is not waiting for an answer"]

    async def test_a_typed_answer_to_a_question_answered_elsewhere_settles_the_row(self):
        bot = _bot()
        prompt = _prompt(QUESTION, allow_custom=True)
        service = ChannelPrompts(_session())
        gone = BadRequestError(message="This run is not waiting for an answer")
        with (
            _Patched(bot=bot, prompt=None, role="member") as env,
            patch(
                f"{_MODULE}.channel_prompt_repo.claim_typed",
                new=AsyncMock(return_value=prompt),
            ),
            patch(
                f"{_MODULE}.agent_run_repo.get_run",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=RUN, user_id=USER, status=RunStatus.RUNNING.value, runs_as_agent=False
                    )
                ),
            ),
            patch.object(service, "_answer", new=AsyncMock(side_effect=gone)),
        ):
            taken = await service.reply(
                bot,
                platform="slack",
                platform_chat_id="C1:1.0",
                platform_user_id="U1",
                text="Kraków",
            )

        assert taken
        assert env.answered == [{"settled": "answered"}]

    @pytest.mark.security
    async def test_a_question_refused_to_a_colleague_stays_open(self):
        bot = _bot()
        prompt = _prompt(QUESTION)
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="member") as env,
            patch(
                f"{_MODULE}.agent_run_repo.get_run",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=RUN, user_id=uuid.uuid4(), status=RunStatus.AWAITING_ANSWER.value
                    )
                ),
            ),
        ):
            await _pressed(service, _press(prompt, 0, bot))

        assert env.answered == []
        assert env.said() == [NOT_ASKED]


class TestPressesThatNameNothing:
    @pytest.mark.parametrize("value", ["not-ours", "aos:not-a-uuid:0"])
    async def test_a_value_that_is_no_prompt_does_nothing(self, value: str):
        bot = _bot()
        with _Patched(bot=bot, prompt=None, role="member") as env:
            press = IncomingPress(
                platform="slack",
                bot_id=str(bot.id),
                platform_user_id="U",
                platform_chat_id="C",
                value=value,
            )
            await _pressed(ChannelPrompts(_session()), press)

        env.adapter.acknowledge.assert_not_awaited()

    @pytest.mark.security
    async def test_a_prompt_another_bot_offered_is_not_found(self):
        """`claim` is scoped to the bot the press arrived on."""
        bot = _bot()
        with _Patched(bot=bot, prompt=None, role="member") as env:
            await _pressed(ChannelPrompts(_session()), _press(_prompt(), 0, bot))

        env.adapter.acknowledge.assert_not_awaited()

    @pytest.mark.security
    async def test_next_steps_named_as_a_prompt_answer_nothing(self):
        """Next steps are pressed through their own value; one dressed as a
        prompt's press is a value nobody was offered (#2301)."""
        bot = _bot()
        steps = _prompt(FOLLOW_UP, choices=["Make it a table"], chat_type="private")
        with _Patched(bot=bot, prompt=steps, role="member") as env:
            await _pressed(ChannelPrompts(_session()), _press(steps, 0, bot))

        env.adapter.acknowledge.assert_not_awaited()
        assert env.answered == []

    async def test_a_press_on_an_inactive_bot_does_nothing(self):
        bot = _bot()
        bot.is_active = False
        with _Patched(bot=bot, prompt=_prompt(), role="member") as env:
            await _pressed(ChannelPrompts(_session()), _press(_prompt(), 0, bot))

        env.adapter.acknowledge.assert_not_awaited()

    async def test_a_former_member_is_told_to_link(self):
        bot = _bot()
        prompt = _prompt()
        # Entered in order, so this patch is the one in force over `_Patched`'s.
        with (
            _Patched(bot=bot, prompt=prompt, role="member") as env,
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=None),
            ),
        ):
            await _pressed(ChannelPrompts(_session()), _press(prompt, 0, bot))

        assert env.said() == [LINK_FIRST]


class TestTheRepository:
    """The two writes the service tests stub out, against a session double."""

    async def test_pick_records_the_choices_and_leaves_it_unanswered(self):
        from app.repositories import channel_prompt as repo

        db = AsyncMock()
        db.add = MagicMock()
        prompt = SimpleNamespace(answer=None, answered_at=None)

        await repo.pick(db, prompt=prompt, selected=["Casual", "Formal"])

        assert prompt.answer == {"selected": ["Casual", "Formal"]}
        assert prompt.answered_at is None
        db.flush.assert_awaited_once()
        db.refresh.assert_awaited_once_with(prompt)

    async def test_delete_removes_every_prompt_offered(self):
        from app.repositories import channel_prompt as repo

        db = AsyncMock()
        prompts = [SimpleNamespace(id=1), SimpleNamespace(id=2)]

        await repo.delete(db, prompts)

        assert [call.args[0] for call in db.delete.await_args_list] == prompts
        db.flush.assert_awaited_once()


@pytest.mark.parametrize("delivery", ["press", "reply"])
async def test_a_completed_channel_continuation_defers_buttons_after_posting_its_answer(
    monkeypatch, delivery
):
    import app.services.channels.prompts as module
    from app.services.transcript import RecordedToolCall

    segment = RunSegment(
        output="Sent.",
        channel_destination=None,
        tool_calls=[
            RecordedToolCall(
                tool_call_id="1",
                tool_name="offer_buttons",
                tool_id="offer_buttons",
                args={},
                result='[{"label":"Open","url":"https://example.org"},{"label":"Again"}]',
            )
        ],
        settled={},
        generated_files=frozenset(),
        run=SimpleNamespace(
            conversation_id=None,
            id=RUN,
            status="completed",
            channel_identity_id=uuid.uuid4(),
            runs_as_agent=False,
        ),
    )
    jobs = []
    monkeypatch.setattr(module, "spawn_after_commit", lambda _db, job, **_kw: jobs.append(job))
    offer = AsyncMock()
    monkeypatch.setattr(module, "offer_after_resume", offer)
    if delivery == "press":
        env, *_ = await TestPressingAnApproval()._press(choice=0, segment=segment)
    else:
        _, env, *_ = await TestTypingAnAnswer()._reply(
            prompt=_prompt(QUESTION, allow_custom=True), segment=segment
        )
    assert env.said() == ["Sent."]
    offer.assert_not_awaited()
    assert len(jobs) == 1
    await jobs[0]
    org, run_id, bot_id, chat_id = offer.await_args.args
    link, reply = offer.await_args.kwargs["buttons"]
    assert link.url == "https://example.org"
    assert reply.label == "Again"
    assert org == ORG and run_id == RUN
    assert isinstance(bot_id, uuid.UUID)
    assert chat_id == "C1:1.0"


async def test_a_continuation_without_a_channel_identity_never_schedules_buttons(monkeypatch):
    import app.services.channels.prompts as module

    queue = MagicMock()
    monkeypatch.setattr(module, "spawn_after_commit", queue)
    run = SimpleNamespace(id=RUN, status="completed", channel_identity_id=None, runs_as_agent=False)
    ChannelPrompts(_session())._follow_ups(_bot(), SimpleNamespace(run=run), "C1")
    queue.assert_not_called()


class TestARunActingAsItsAgent:
    """A run with no member behind it posts no buttons and names no console page."""

    @staticmethod
    async def _offered(*, runs_as_agent: bool) -> tuple[Any, list[dict[str, Any]], bool]:
        bot = _bot()
        run = MagicMock(
            id=RUN, user_id=None if runs_as_agent else USER, runs_as_agent=runs_as_agent
        )
        approval = ParkedCall(
            id=uuid.uuid4(), tool_call_id="c1", tool_name="upsert_record", tool_args={"x": 1}
        )
        service = ChannelPrompts(_session())
        created: list[dict[str, Any]] = []

        async def create(db: Any, **fields: Any) -> MagicMock:
            created.append(fields)
            return MagicMock(id=uuid.uuid4(), **{"multi_select": False, **fields})

        with _Patched(bot=bot, prompt=None, role="member") as env:
            with (
                patch(f"{_MODULE}.agent_run_repo.get_run", new=AsyncMock(return_value=run)),
                patch(f"{_MODULE}.channel_prompt_repo.create", new=create),
                patch.object(
                    service.runner, "parked_calls", new=AsyncMock(return_value=[approval])
                ),
                patch.object(service.runner, "parked_questions", new=AsyncMock(return_value=[])),
            ):
                offered = await service.offer(
                    bot, platform="whatsapp", platform_chat_id="US.1", run_id=RUN
                )
            return env.adapter.send_prompt, created, offered

    @pytest.mark.security
    async def test_an_agent_run_is_offered_no_approval_buttons(self):
        send_prompt, created, offered = await self._offered(runs_as_agent=True)

        assert created == []
        send_prompt.assert_not_awaited()
        assert offered is True

    @pytest.mark.security
    async def test_a_member_runs_approval_is_still_offered(self):
        send_prompt, created, offered = await self._offered(runs_as_agent=False)

        assert [fields["kind"] for fields in created] == [APPROVAL]
        send_prompt.assert_awaited_once()
        assert offered is True

    @staticmethod
    async def _segment_text(*, runs_as_agent: bool, status: RunStatus, output: str) -> str:
        adapter = MagicMock(send_message=AsyncMock())
        segment = MagicMock(output=output, tool_calls=[], generated_files=frozenset())
        segment.run.id = RUN
        segment.run.status = status.value
        segment.run.runs_as_agent = runs_as_agent
        with (
            patch(f"{_MODULE}.get_adapter", return_value=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="tok"),
            patch(f"{_MODULE}.drawn_picture", new=AsyncMock(return_value=None)),
        ):
            await ChannelPrompts(_session())._send_segment(_bot(), "whatsapp", "US.1", segment)
        return adapter.send_message.await_args.args[1].text

    @pytest.mark.security
    async def test_a_continuation_that_parks_again_says_a_person_decides(self):
        from app.services.channels.formatting import WAITS_FOR_A_PERSON

        text = await self._segment_text(
            runs_as_agent=True, status=RunStatus.AWAITING_APPROVAL, output=""
        )

        assert text == WAITS_FOR_A_PERSON

    @pytest.mark.parametrize("status", [RunStatus.COMPLETED, RunStatus.BUDGET_EXCEEDED])
    async def test_only_a_parked_agent_run_says_a_person_decides(self, status: RunStatus):
        text = await self._segment_text(runs_as_agent=True, status=status, output="")

        assert text == "Done."

    @pytest.mark.security
    @pytest.mark.parametrize("as_agent", [True, False])
    async def test_a_stop_sentence_names_the_console_only_to_a_member(self, as_agent: bool):
        from app.services.channels.handback import STOPPED_NOTICE

        text = await self._segment_text(
            runs_as_agent=as_agent, status=RunStatus.CANCELLED, output=STOPPED_NOTICE
        )

        assert text == ("This request was stopped." if as_agent else STOPPED_NOTICE)

    async def test_an_agent_runs_own_words_are_kept_when_it_parks_again(self):
        text = await self._segment_text(
            runs_as_agent=True, status=RunStatus.AWAITING_APPROVAL, output="One moment."
        )

        assert text == "One moment."

    async def test_a_member_run_that_parks_again_keeps_its_plain_reply(self):
        text = await self._segment_text(
            runs_as_agent=False, status=RunStatus.AWAITING_APPROVAL, output=""
        )

        assert text == "Done."

    @pytest.mark.parametrize("as_agent", [True, False])
    async def test_the_stranger_flag_reaches_the_picture_notices(self, as_agent: bool):
        adapter = MagicMock(send_message=AsyncMock())
        segment = MagicMock(output="Ready", tool_calls=[], generated_files=frozenset())
        segment.run.id = RUN
        segment.run.status = RunStatus.COMPLETED.value
        segment.run.runs_as_agent = as_agent
        draw = AsyncMock(return_value=None)
        with (
            patch(f"{_MODULE}.get_adapter", return_value=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="tok"),
            patch(f"{_MODULE}.drawn_picture", new=draw),
        ):
            await ChannelPrompts(_session())._send_segment(_bot(), "whatsapp", "US.1", segment)

        assert draw.await_args.kwargs["stranger"] is as_agent

    async def test_the_stop_key_follows_the_text_that_is_sent(self):
        from app.services.channels.handback import STOPPED_NOTICE

        adapter = MagicMock(send_message=AsyncMock())
        segment = MagicMock(output=STOPPED_NOTICE, tool_calls=[], generated_files=frozenset())
        segment.run.id = RUN
        segment.run.status = RunStatus.CANCELLED.value
        segment.run.runs_as_agent = True
        with (
            patch(f"{_MODULE}.get_adapter", return_value=adapter),
            patch(f"{_MODULE}.unseal_bot_token", return_value="tok"),
            patch(f"{_MODULE}.drawn_picture", new=AsyncMock(return_value=None)),
        ):
            await ChannelPrompts(_session())._send_segment(_bot(), "whatsapp", "US.1", segment)

        sent = adapter.send_message.await_args.args[1]
        assert (sent.text, sent.notice) == ("This request was stopped.", "stopped_stranger")

    async def test_no_writer_after_an_agent_runs_continuation(self, monkeypatch):
        import app.services.channels.prompts as module

        queue = MagicMock()
        monkeypatch.setattr(module, "spawn_after_commit", queue)
        run = SimpleNamespace(
            id=RUN, status="completed", channel_identity_id=uuid.uuid4(), runs_as_agent=True
        )

        ChannelPrompts(_session())._follow_ups(_bot(), SimpleNamespace(run=run), "US.1")

        queue.assert_not_called()


class TestDelivering:
    async def test_a_press_that_continues_the_run_posts_its_answer_once(self):
        """(pinning) The press's delivery today: one answer, then what the run waits on."""
        env, _decide, _resume, offered = await TestPressingAnApproval()._press(choice=0)

        assert env.said() == ["Sent."]
        env.adapter.send_message.assert_awaited_once()
        offered.assert_awaited_once()

    async def test_deliver_posts_the_answer_then_the_prompts_then_the_next_steps(self):
        service = ChannelPrompts(_session())
        order: list[str] = []
        bot, segment = _bot(), _segment()
        with (
            patch.object(
                service, "_send_segment", new=AsyncMock(side_effect=lambda *a: order.append("send"))
            ) as send,
            patch.object(
                service, "offer", new=AsyncMock(side_effect=lambda *a, **k: order.append("offer"))
            ) as offer,
            patch.object(service, "_follow_ups", side_effect=lambda *a: order.append("steps")),
        ):
            await service.deliver(bot, platform="slack", platform_chat_id="C1", segment=segment)

        assert order == ["send", "offer", "steps"]
        send.assert_awaited_once_with(bot, "slack", "C1", segment)
        offer.assert_awaited_once_with(
            bot, platform="slack", platform_chat_id="C1", run_id=segment.run.id
        )

    def test_inherited_calls_are_the_parked_calls_named_from_the_paused_transcript(self):
        from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse, ToolCallPart

        from app.services.transcript import RecordedToolCall

        messages = ModelMessagesTypeAdapter.dump_python(
            [
                ModelResponse(
                    parts=[
                        ToolCallPart("generate_image", {"prompt": "a cat"}, tool_call_id="c1"),
                        ToolCallPart("other", {}, tool_call_id="c2"),
                    ]
                )
            ],
            mode="json",
        )
        run = SimpleNamespace(
            paused_state={"messages": messages, "tool_call_ids": {"a1": "c1"}, "questions": []}
        )

        assert ChannelPrompts.inherited_calls(run) == [  # type: ignore[arg-type]
            RecordedToolCall("c1", "generate_image", {"prompt": "a cat"})
        ]
        assert ChannelPrompts.inherited_calls(None) == []
        assert ChannelPrompts.inherited_calls(SimpleNamespace(paused_state=None)) == []  # type: ignore[arg-type]

    def test_with_inherited_puts_the_approved_calls_return_first(self):
        from dataclasses import replace

        from app.services.transcript import RecordedToolCall

        c1 = RecordedToolCall("c1", "generate_image", {})
        later = RecordedToolCall("x", "later", {})
        run = MagicMock()
        segment = RunSegment(output="", run=run, tool_calls=[later], settled={"c1": "ok"})

        merged = ChannelPrompts.with_inherited(segment, [c1])
        untouched = ChannelPrompts.with_inherited(
            RunSegment(output="", run=run, tool_calls=[later], settled={}), [c1]
        )

        assert merged.tool_calls == [replace(c1, result="ok"), later]
        assert untouched.tool_calls == [later]


@pytest.mark.security
@pytest.mark.parametrize(
    "case", ["only", "text", "partial", "wrong_message", "legacy", "preview", "file", "receipt"]
)


async def test_a_resumed_reaction_keeps_the_text_reply_instead_of_deleting_progress(
    monkeypatch, case
):
    import app.services.channels.prompts as module
    from app.agents.capabilities.channel_actions._contract import ReactionReceipt
    from app.agents.capabilities.channel_tools._directory import ChannelDestination
    from app.services.transcript import RecordedToolCall

    bot = _bot()
    receipt = ReactionReceipt(
        bot_id=bot.id,
        channel_id="C1",
        message_id="other" if case == "wrong_message" else "original",
        applied=["heart"],
        failed=["tada"] if case == "partial" else [],
        reaction_only=case != "text",
    )
    segment = RunSegment(
        output="",
        run=MagicMock(id=RUN, conversation_id=None, status="completed"),
        tool_calls=[
            RecordedToolCall(
                tool_call_id="react",
                tool_name="react_to_chat_message",
                args={},
                result=receipt.model_dump_json(),
            )
        ],
        settled={},
        channel_destination=ChannelDestination(
            bot_id=bot.id,
            platform_chat_id="C1:1.0",
            private_chat=False,
            message_id=None if case == "legacy" else "original",
        ),
        generated_files=frozenset({"report.pdf"}) if case == "file" else frozenset(),
    )
    adapter = MagicMock(
        send_message=AsyncMock(return_value="native-answer" if case == "receipt" else None)
    )
    bind = AsyncMock()
    monkeypatch.setattr(module.conversation_repo, "bind_channel_source", bind)
    monkeypatch.setattr(module, "get_adapter", lambda platform: adapter)
    monkeypatch.setattr(module, "unseal_bot_token", lambda row: "private-token")
    monkeypatch.setattr(module, "drawn_picture", AsyncMock(return_value=None))
    monkeypatch.setattr(
        module,
        "with_preview_links",
        AsyncMock(return_value="Preview link" if case == "preview" else ""),
    )
    db = AsyncMock()
    await ChannelPrompts(db)._send_segment(bot, "slack", "C1:1.0", segment)
    assert adapter.send_message.await_args.args[1].reply_to_message_id == (
        None if case == "legacy" else "original"
    )
    assert adapter.send_message.await_count == 1
    if case == "receipt":
        bind.assert_awaited_once_with(db, run_id=RUN, role="assistant", source_id="native-answer")
    else:
        bind.assert_not_awaited()


class TestAPressWaitsInTheChatsQueue:
    """A press that continues a run is serialized with the chat's messages (#3934)."""

    async def test_the_press_is_acknowledged_and_queued_without_continuing_the_run(self):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued,
            patch.object(service.runner, "resume", new=AsyncMock()) as resume,
            patch(f"{_MODULE}.ApprovalService") as approvals,
        ):
            await service.press(_press(prompt, 0, bot))

        env.adapter.acknowledge.assert_awaited_once()
        resume.assert_not_awaited()
        approvals.return_value.decide.assert_not_called()
        assert env.answered == []
        job = queued.await_args.args[2]
        assert queued.await_args.args[1] is PROCESS_CHANNEL_PRESS
        assert queued.await_args.kwargs["concurrency_key"] == conversation_queue(
            bot.id, prompt.platform_chat_id
        )
        assert (job.prompt_id, job.bot_id, job.authorization_generation) == (
            prompt.id,
            bot.id,
            bot.authorization_generation,
        )
        assert job.organization_id == ORG

    @pytest.mark.security
    async def test_the_job_holds_no_credential_and_one_waits_per_person_and_prompt(self):
        """Discord's acknowledgement handle is the interaction's bearer token, and
        repeated presses must not pile up in the chat's queue (Codex on #3968)."""
        bot = _bot()
        prompt = _prompt()
        press = dataclasses.replace(
            _press(prompt, 0, bot), ack_id="interaction-token", trigger_id="form-handle"
        )
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin"),
            patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued,
        ):
            await service.press(press)

        job = queued.await_args.args[2]
        assert "interaction-token" not in job.model_dump_json()
        assert "form-handle" not in job.model_dump_json()
        assert queued.await_args.kwargs["dedupe_key"] == f"channel-press:{prompt.id}:U1"
        assert queued.await_args.kwargs["dedupe_active"] is True

    @pytest.mark.security
    async def test_a_matrix_press_carries_its_server_so_erasure_finds_it(self):
        bot = _bot()
        bot.platform = "matrix"
        bot.api_base_url = "https://matrix.example.org/"
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin"),
            patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued,
        ):
            await service.press(_press(prompt, 0, bot))

        assert queued.await_args.args[2].server_url == identity_scope(bot)["server_url"]

    async def test_a_press_inside_the_chats_own_delivery_continues_at_once(self):
        """A numbered answer typed as a message is already in the chat's queue; queued
        again it would land behind messages sent after it (Codex on #3968)."""
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued,
            patch.object(service, "_settle", new=AsyncMock(return_value=None)) as settle,
        ):
            await service.press(_press(prompt, 0, bot), in_chat_queue=True)

        queued.assert_not_awaited()
        settle.assert_awaited_once()
        env.adapter.settle_prompt.assert_awaited_once()

    async def test_a_multi_select_pick_is_taken_at_once_and_queues_nothing(self):
        bot = _bot()
        prompt = _prompt(QUESTION, multi_select=True)
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch(f"{_MODULE}.channel_prompt_repo.for_call", new=AsyncMock(return_value=[prompt])),
            patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued,
        ):
            await service.press(_press(prompt, 0, bot))

        assert env.picked == [["Formal"]]
        queued.assert_not_awaited()

    async def test_a_multi_select_pick_that_is_refused_says_why_and_queues_nothing(self):
        bot = _bot()
        prompt = _prompt(QUESTION, multi_select=True)
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch.object(
                service, "_toggle", new=AsyncMock(side_effect=BadRequestError(message="Too late"))
            ),
            patch.object(service, "_close_if_decided_elsewhere", new=AsyncMock()) as closed,
            patch(f"{_MODULE}.enqueue", new=AsyncMock()) as queued,
        ):
            await service.press(_press(prompt, 0, bot))

        assert env.said() == ["Too late"]
        closed.assert_awaited_once()
        queued.assert_not_awaited()

    @staticmethod
    def _job(bot: MagicMock, prompt: MagicMock, **changes: Any) -> ChannelPress:
        press = _press(prompt, 0, bot)
        fields: dict[str, Any] = {
            "organization_id": ORG,
            "bot_id": bot.id,
            "authorization_generation": bot.authorization_generation,
            "prompt_id": prompt.id,
            "platform": press.platform,
            "platform_user_id": press.platform_user_id,
            "platform_chat_id": press.platform_chat_id,
            "value": press.value,
        }
        return ChannelPress(**{**fields, **changes})

    @pytest.mark.security
    async def test_a_bot_reconnected_while_the_press_waited_continues_nothing(self):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch.object(service, "_settle", new=AsyncMock()) as settle,
        ):
            await service.continue_press(
                self._job(bot, prompt, authorization_generation=uuid.uuid4())
            )

        settle.assert_not_awaited()
        assert env.said() == []

    @pytest.mark.security
    async def test_a_bot_of_another_organization_continues_nothing(self):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin"),
            patch.object(service, "_settle", new=AsyncMock()) as settle,
        ):
            await service.continue_press(self._job(bot, prompt, organization_id=uuid.uuid4()))

        settle.assert_not_awaited()

    async def test_a_prompt_answered_while_the_press_waited_is_left_alone(self):
        bot = _bot()
        prompt = _prompt(answered_at="meanwhile")
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch.object(service, "_settle", new=AsyncMock()) as settle,
        ):
            await service.continue_press(self._job(bot, prompt))

        settle.assert_not_awaited()
        env.adapter.settle_prompt.assert_not_awaited()

    async def test_a_presser_unlinked_while_the_press_waited_is_told_to_link(self):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role=None) as env,
            patch.object(service, "_settle", new=AsyncMock()) as settle,
        ):
            await service.continue_press(self._job(bot, prompt))

        settle.assert_not_awaited()
        assert env.said() == [LINK_FIRST]

    async def test_a_mattermost_press_tells_the_workers_adapter_its_server(self):
        """Settling patches the post on the bot's own server (Codex on #3968)."""
        bot = _bot()
        bot.api_base_url = "https://chat.example.com"
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch.object(service, "_settle", new=AsyncMock(return_value=None)),
        ):
            await service.continue_press(self._job(bot, prompt, platform="mattermost"))
            await service.continue_press(self._job(bot, prompt))

        env.adapter.prepare_connection.assert_called_once_with(
            str(bot.id), api_base_url="https://chat.example.com", app_token=None
        )
        assert env.adapter.settle_prompt.await_count == 2

    async def test_a_value_that_names_nothing_continues_nothing(self):
        bot = _bot()
        prompt = _prompt()
        service = ChannelPrompts(_session())
        with (
            _Patched(bot=bot, prompt=prompt, role="admin") as env,
            patch.object(service, "_settle", new=AsyncMock()) as settle,
        ):
            await service.continue_press(self._job(bot, prompt, value="nonsense"))

        settle.assert_not_awaited()
        env.adapter.send_message.assert_not_awaited()


async def test_the_worker_continues_a_queued_press_on_a_session_of_its_own():
    from app.worker import handlers, jobs
    from app.worker.tasks import channel_tasks

    job = MagicMock()
    session = MagicMock()

    class _Context:
        async def __aenter__(self) -> MagicMock:
            return session

        async def __aexit__(self, *exc: object) -> None:
            return None

    with (
        patch.object(channel_tasks, "get_db_context", return_value=_Context()),
        patch(f"{_MODULE}.ChannelPrompts.continue_press", new=AsyncMock()) as continued,
    ):
        await channel_tasks.process_channel_press(job)

    continued.assert_awaited_once_with(job)
    assert (
        handlers.production()[jobs.PROCESS_CHANNEL_PRESS.kind].run
        is channel_tasks.process_channel_press
    )
