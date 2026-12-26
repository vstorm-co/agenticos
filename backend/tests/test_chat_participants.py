"""Several agents in one console chat: who takes part, passing the turn, and replay."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents.deps import AgentDeps
from app.agents.pass_turn import PASS_TURN, Participant, PassTurn
from app.agents.steering import STEER_PREFIX
from app.agents.tool_names import PLATFORM_TOOL_NAMES
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    SystemAgentRestrictedError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.conversation import Message
from app.schemas.mention import MentionRef
from app.services.chat_participants import ChatParticipantService
from app.services.conversation import ConversationService, _as_history
from app.services.message_history import build_message_history

pytestmark = pytest.mark.anyio

FINANCE = Participant(
    agent_id=uuid4(), name="Finance Analyst", slug="finance", description="Explains spend."
)
LEGAL = Participant(agent_id=uuid4(), name="Legal Reviewer", slug="legal")


def _passing() -> PassTurn:
    return PassTurn(participants=[FINANCE, LEGAL], speaker_id=uuid4(), speaker_name="AgenticOS")


class TestPassTurn:
    def test_the_tool_names_who_it_may_pass_to(self) -> None:
        tool = _passing().toolset().tools[PASS_TURN]

        assert "- Finance Analyst (@finance): Explains spend." in (tool.description or "")
        assert "- Legal Reviewer (@legal)\n" in (tool.description or "")
        assert PASS_TURN in PLATFORM_TOOL_NAMES

    @pytest.mark.parametrize("to", ["Legal Reviewer", "legal reviewer", "@legal", " LEGAL "])
    async def test_a_pass_names_an_agent_by_name_or_handle(self, to: str) -> None:
        passing = _passing()

        said = await passing._pass(to, "  Check clause 4.  ")

        assert said.startswith("Legal Reviewer answers next.")
        assert passing.passed is not None
        assert passing.passed.to == LEGAL
        assert passing.passed.note == "Check clause 4."
        assert passing.passed.from_name == "AgenticOS"
        assert passing.passed.from_agent_id == passing.speaker_id

    async def test_only_one_pass_counts(self) -> None:
        passing = _passing()
        await passing._pass("legal", "First.")

        said = await passing._pass("finance", "Second.")

        assert said == "You already passed the turn to Legal Reviewer. End your turn now."
        assert passing.passed is not None
        assert passing.passed.to == LEGAL

    async def test_an_agent_outside_the_chat_is_retried_with_who_is_in_it(self) -> None:
        passing = _passing()

        with pytest.raises(ModelRetry, match="Pass to: Finance Analyst, Legal Reviewer"):
            await passing._pass("Sales", "Hi.")
        assert passing.passed is None

    async def test_a_model_passes_through_the_tool(self) -> None:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            assert PASS_TURN in {tool.name for tool in info.function_tools}
            if any(
                isinstance(part, ToolReturnPart) for message in messages for part in message.parts
            ):
                return ModelResponse(parts=[TextPart("Legal takes it from here.")])
            return ModelResponse(
                parts=[ToolCallPart(PASS_TURN, {"to": "legal", "note": "Clause 4."})]
            )

        passing = _passing()
        agent = Agent(FunctionModel(respond), deps_type=AgentDeps, toolsets=[passing.toolset()])

        result = await agent.run("Is this contract fine?", deps=AgentDeps())

        assert result.output == "Legal takes it from here."
        assert passing.passed is not None
        assert passing.passed.to == LEGAL


def _agent(agent_id: UUID, *, system: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        id=agent_id,
        name=f"Agent {str(agent_id)[:4]}",
        slug=f"agent-{str(agent_id)[:4]}",
        description=None,
        kind="judge" if system else "agent",
    )


class TestChatParticipantService:
    def _service(
        self,
        *,
        taking_part: list[UUID],
        limit: int = 6,
        admitted: list[UUID] | None = None,
        deleted: set[UUID] = frozenset(),
        conversation_exists: bool = True,
        member: bool = True,
        refused: set[UUID] = frozenset(),
        system: set[UUID] = frozenset(),
    ) -> tuple[ChatParticipantService, MagicMock]:
        registry = MagicMock()

        async def get(_ctx: object, agent_id: UUID, *, perm: Perm) -> SimpleNamespace:
            assert perm is Perm.AGENTS_RUN
            if agent_id in refused:
                raise NotFoundError(message="Agent not found")
            return _agent(agent_id, system=agent_id in system)

        registry.get = AsyncMock(side_effect=get)
        self._patches = [
            patch("app.services.chat_participants.AgentRegistryService", return_value=registry),
            patch(
                "app.services.chat_participants.conversation_repo.lock_for_agent_admission",
                AsyncMock(
                    return_value=(
                        SimpleNamespace(admitted_agent_ids=list(admitted or []), kind="chat")
                        if conversation_exists
                        else None
                    )
                ),
            ),
            patch(
                "app.services.chat_participants.agent_repo.existing_ids_locked",
                AsyncMock(side_effect=lambda db, ids, *, organization_id: set(ids) - deleted),
            ),
            patch(
                "app.services.chat_participants.conversation_repo.answering_agents",
                AsyncMock(return_value=taking_part),
            ),
            patch(
                "app.services.chat_participants.organization_repo.get_by_id",
                AsyncMock(return_value=SimpleNamespace(max_agents_per_chat=limit)),
            ),
            patch(
                "app.services.chat_participants.PrincipalService.for_member",
                AsyncMock(
                    return_value=(
                        AuthContext(
                            user_id=uuid4(),
                            organization_id=uuid4(),
                            role="member",
                        )
                        if member
                        else None
                    )
                ),
            ),
        ]
        for one in self._patches:
            one.start()
        return ChatParticipantService(AsyncMock()), registry

    def teardown_method(self) -> None:
        for one in getattr(self, "_patches", []):
            one.stop()

    async def test_authorizes_each_selected_agent_once_in_message_order(self) -> None:
        service, registry = self._service(taking_part=[])
        first, second = uuid4(), uuid4()

        agents = await service.admit(
            user_id=uuid4(), organization_id=uuid4(), agent_ids=[first, second, first]
        )

        assert [agent.id for agent in agents] == [first, second]
        assert registry.get.await_count == 2

    async def test_agents_already_in_the_chat_are_admitted_past_the_limit(self) -> None:
        here = [uuid4(), uuid4()]
        service, _ = self._service(taking_part=[here[0]], admitted=[here[1]], limit=1)

        await service.reserve(conversation_id=uuid4(), organization_id=uuid4(), agent_ids=here)

        service.db.flush.assert_not_awaited()

    async def test_a_new_agent_is_reserved_before_it_answers(self) -> None:
        here, joining = uuid4(), uuid4()
        service, _ = self._service(taking_part=[here], limit=2)
        conversation = SimpleNamespace(admitted_agent_ids=[], kind="chat")
        with patch(
            "app.services.chat_participants.conversation_repo.lock_for_agent_admission",
            AsyncMock(return_value=conversation),
        ):
            await service.reserve(
                conversation_id=uuid4(), organization_id=uuid4(), agent_ids=[joining, joining]
            )

        assert set(conversation.admitted_agent_ids) == {here, joining}
        service.db.flush.assert_awaited_once()

    async def test_a_reserved_seat_counts_before_an_answer_exists(self) -> None:
        service, _ = self._service(taking_part=[uuid4()], admitted=[uuid4()], limit=2)

        with pytest.raises(BadRequestError, match="2 agents at most") as refused:
            await service.reserve(
                organization_id=uuid4(), conversation_id=uuid4(), agent_ids=[uuid4()]
            )
        assert refused.value.details == {"max_agents_per_chat": 2, "taking_part": 2}
        service.db.flush.assert_not_awaited()

    async def test_a_full_room_points_to_the_agents_already_in_it(self) -> None:
        service, _ = self._service(taking_part=[uuid4()], limit=1)
        room = SimpleNamespace(admitted_agent_ids=[], kind="room")
        with (
            patch(
                "app.services.chat_participants.conversation_repo.lock_for_agent_admission",
                AsyncMock(return_value=room),
            ),
            pytest.raises(BadRequestError) as refused,
        ):
            await service.reserve(
                conversation_id=uuid4(), organization_id=uuid4(), agent_ids=[uuid4()]
            )

        assert refused.value.message == (
            "This room can have 1 agents at most. Ask one of the agents already here."
        )
        assert room.admitted_agent_ids == []

    async def test_a_deleted_agent_frees_its_seat(self) -> None:
        deleted, joining = uuid4(), uuid4()
        service, _ = self._service(taking_part=[], admitted=[deleted], deleted={deleted}, limit=1)

        await service.reserve(conversation_id=uuid4(), organization_id=uuid4(), agent_ids=[joining])

        service.db.flush.assert_awaited_once()

    async def test_cannot_reserve_on_a_missing_or_foreign_conversation(self) -> None:
        service, _ = self._service(taking_part=[], conversation_exists=False)

        with pytest.raises(NotFoundError):
            await service.reserve(
                organization_id=uuid4(), conversation_id=uuid4(), agent_ids=[uuid4()]
            )

    async def test_a_new_chat_counts_only_who_the_message_names(self) -> None:
        service, _ = self._service(taking_part=[], limit=1)

        with pytest.raises(BadRequestError):
            await service.reserve(
                organization_id=uuid4(), conversation_id=uuid4(), agent_ids=[uuid4(), uuid4()]
            )

    async def test_an_agent_the_person_may_not_run_is_refused(self) -> None:
        hidden = uuid4()
        service, _ = self._service(taking_part=[], refused={hidden})

        with pytest.raises(NotFoundError):
            await service.admit(user_id=uuid4(), organization_id=uuid4(), agent_ids=[hidden])

    async def test_a_system_agent_is_never_brought_in(self) -> None:
        judge = uuid4()
        service, _ = self._service(taking_part=[], system={judge})

        with pytest.raises(SystemAgentRestrictedError):
            await service.admit(user_id=uuid4(), organization_id=uuid4(), agent_ids=[judge])

    async def test_a_former_member_brings_nobody_in(self) -> None:
        service, registry = self._service(taking_part=[], member=False)

        with pytest.raises(AuthorizationError):
            await service.admit(user_id=uuid4(), organization_id=uuid4(), agent_ids=[uuid4()])
        registry.get.assert_not_awaited()

    async def test_the_others_are_those_taking_part_that_the_person_may_still_run(self) -> None:
        answering, other, gone = uuid4(), uuid4(), uuid4()
        service, _ = self._service(taking_part=[answering, other, gone], refused={gone})

        others = await service.others(
            user_id=uuid4(), organization_id=uuid4(), conversation_id=uuid4(), answering=answering
        )

        assert [one.agent_id for one in others] == [other]

    async def test_an_agent_alone_in_its_chat_has_nobody_to_pass_to(self) -> None:
        answering = uuid4()
        service, registry = self._service(taking_part=[answering])

        others = await service.others(
            user_id=uuid4(), organization_id=uuid4(), conversation_id=uuid4(), answering=answering
        )

        assert others == []
        registry.get.assert_not_awaited()


def _row(role: str, content: str, *, agent_id: UUID | None = None, **extra: object) -> Message:
    return Message(id=uuid4(), role=role, content=content, agent_id=agent_id, **extra)


class TestReplayingOtherAgents:
    def test_another_agents_answer_reads_as_theirs(self) -> None:
        theirs = _row("assistant", "Spend is 6% over.", agent_id=FINANCE.agent_id)
        voices = {theirs.id: "[Finance Analyst, another agent in this chat, said:]\nOver."}

        history = _as_history([_row("user", "How is Q4?"), theirs], None, None, voices)

        assert history == [
            {"role": "user", "content": "How is Q4?", "context_used_tokens": None},
            {"role": "user", "content": voices[theirs.id]},
        ]

    def test_what_the_person_told_another_agent_stays_in_the_thread(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        theirs = _row(
            "assistant",
            "Drafted, not sent.",
            agent_id=FINANCE.agent_id,
            parts=[
                {"type": "text", "text": "Drafting the email."},
                {"type": "steer", "text": "Do not email the client."},
                {"type": "ask_user", "question": "Which quarter?", "answer": "Q4"},
                {"type": "ask_user", "question": "Anything else?", "answer": " "},
                {"type": "tool", "tool_call_id": "asked"},
            ],
        )
        refused = _row("assistant", "", agent_id=FINANCE.agent_id, guardrail_refused=True)
        monkeypatch.setattr(
            "app.services.conversation._answered_questions",
            lambda row: (
                {"asked": ["Region? EU"], "unplaced": ["Currency? EUR"]} if row is theirs else {}
            ),
        )
        voice = "[Finance Analyst, another agent in this chat, said:]\nDrafted, not sent."

        history = _as_history([theirs, refused], None, None, {theirs.id: voice, refused.id: ""})

        # The agent's own words and calls stay out; the person's steer and answers
        # reach whoever answers next, before what the agent said.
        assert history == [
            {"role": "user", "content": f"{STEER_PREFIX}\n\nDo not email the client."},
            {"role": "user", "content": "Question: Which quarter?\nAnswer: Q4"},
            {"role": "user", "content": "Region? EU"},
            {"role": "user", "content": "Currency? EUR"},
            {"role": "user", "content": voice},
            {"role": "user", "content": ""},
        ]

    async def test_voices_name_every_agent_but_the_one_answering(self) -> None:
        answering = uuid4()
        mine = _row("assistant", "I'll ask Finance.", agent_id=answering)
        theirs = _row("assistant", "Spend is 6% over.", agent_id=FINANCE.agent_id)
        silent = _row("assistant", "", agent_id=LEGAL.agent_id)
        unknown = _row("assistant", "Hello.", agent_id=uuid4())
        legacy = _row("assistant", "Before agents were stored.")
        conversation = SimpleNamespace(organization_id=uuid4())
        get_many = AsyncMock(
            return_value={FINANCE.agent_id: SimpleNamespace(name="Finance Analyst")}
        )

        with patch("app.services.conversation.agent_repo.get_many", get_many):
            voices = await ConversationService(MagicMock())._voices(
                [_row("user", "Q4?"), mine, theirs, silent, unknown, legacy],
                conversation,
                answering,
            )

        assert voices == {
            theirs.id: "[Finance Analyst, another agent in this chat, said:]\nSpend is 6% over.",
            silent.id: "",
            unknown.id: "[Another agent, another agent in this chat, said:]\nHello.",
        }
        assert get_many.await_args.kwargs["organization_id"] == conversation.organization_id

    @pytest.mark.parametrize("answering", [None, uuid4()])
    async def test_no_voices_without_an_agent_answering_or_another_one(
        self, answering: UUID | None
    ) -> None:
        rows = [_row("assistant", "Only me.", agent_id=answering)]

        voices = await ConversationService(MagicMock())._voices(
            rows,
            SimpleNamespace(organization_id=uuid4()),
            answering,
        )

        assert voices == {}

    def test_a_blank_voice_still_keeps_the_other_agents_turn_out(self) -> None:
        theirs = _row("assistant", "", agent_id=FINANCE.agent_id)

        history = build_message_history(_as_history([theirs], None, None, {theirs.id: ""}))

        assert history == []

    def test_a_voice_is_a_turn_in_the_room_not_this_agents_own(self) -> None:
        theirs = _row("assistant", "Over.", agent_id=FINANCE.agent_id)

        (message,) = build_message_history(
            _as_history([theirs], None, None, {theirs.id: "[Finance Analyst...] Over."})
        )

        assert isinstance(message, ModelRequest)
        assert isinstance(message.parts[0], UserPromptPart)


def test_a_participant_mention_is_an_agent_id() -> None:
    ref = MentionRef(kind="participant", id=str(uuid4()))

    assert ref.kind == "participant"


def test_the_reply_about_a_missing_model_is_not_history() -> None:
    """The platform wrote it, and the question it answered is the one asked again."""
    asked = Message(id=uuid4(), role="user", content="Write a job ad")
    waiting = Message(
        id=uuid4(),
        role="assistant",
        content="I have your request",
        parts=[{"type": "text", "text": "I have your request"}, {"type": "model_setup"}],
    )
    assert _as_history([asked, waiting], asked.id) == []
