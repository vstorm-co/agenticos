# Thin session wrapper - the route is lifecycle plumbing only; orchestration lives here.
import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Collection, Mapping
from contextlib import AsyncExitStack
from typing import Any, NamedTuple
from uuid import UUID, uuid4

import anyio
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from pydantic import Field, ValidationError
from pydantic_ai.exceptions import ContentFilterError, ModelHTTPError, UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ToolCallPart
from pydantic_ai_harness.ask_user import AskUserRequest, AskUserResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.ask_user import (
    QuestionChoice,
    QuestionItem,
    answers_to_response,
    asking_delegate,
    park_the_question,
    question_request,
    render_answer,
    wire_questions,
)
from app.agents.browser_events import BrowserEvent
from app.agents.capabilities.approval import private_approval_fields
from app.agents.capabilities.budget import BudgetExceeded
from app.agents.capabilities.guardrails import GuardrailBlocked
from app.agents.compaction_events import CompactionEvent
from app.agents.computer_on_use import ComputerAccessRequest
from app.agents.connect_on_use import ConnectionRequest
from app.agents.failures import run_failure_summary
from app.agents.loop_guard import ToolLoopStopped
from app.agents.pass_turn import MAX_HANDOVERS, Handover, Participant, PassTurn
from app.agents.proxy_block import proxy_block
from app.agents.room_poll import RoomPollTool
from app.agents.runtime_questions import (
    RuntimeAnswer,
    RuntimeQuestionRequest,
    RuntimeQuestionResponse,
    normalize_runtime_answers,
)
from app.agents.steering import SteeringInbox, from_the_room
from app.agents.subagent_events import SubagentEvent
from app.agents.visual_reports import VisualReports
from app.core.config import PRODUCT_NAME, settings
from app.core.exceptions import (
    AlreadyExistsError,
    AppException,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    RunExecutionError,
)
from app.core.permissions import Perm
from app.core.redaction import scrubbed
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.chat_file import ChatFile
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.session import get_db_context
from app.repositories import agent_repo, agent_run_repo, conversation_repo, member_repo
from app.repositories import room as room_repo
from app.repositories import room_call as room_call_repo
from app.schemas.agent import QuestionAnswers
from app.schemas.base import BaseSchema
from app.schemas.conversation import (
    QUOTED_EXCERPT_MAX_CHARS,
    ChatPerson,
    ConversationMessageFileSource,
    LocalMessageFileSource,
    MessagePart,
    MessageReplyRef,
)
from app.schemas.mention import Mentionable, MentionRequest
from app.schemas.room import ROOM_MESSAGE_MAX, RoomMessagePost
from app.services import chat_room, live_turn, rate_limit, redis_view
from app.services.agent import (
    PersistedPrompt,
    persist_assistant_turn,
    persist_user_turn,
    send_event,
)
from app.services.agent_chat import (
    ChatAgentRunner,
    ChatTurn,
    OpenedRun,
    requested_agent_id,
    requested_approval_mode,
    requested_environment_id,
    requested_local,
    requested_mentions,
    requested_model_profile_id,
    requested_page_note,
    requested_project_execution_target,
    requested_testing,
    requested_time_zone,
)
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import (
    AgentRunnerService,
    LiveRunSurface,
    PersonalServiceGap,
    UnavailableSkillNotice,
)
from app.services.approvals import (
    ApprovalService,
    may_approve,
    may_decide,
    run_redacts_question_secrets,
    withhold,
)
from app.services.attachments import load_turn_attachments
from app.services.authz import Principal, PrincipalService
from app.services.chat_cost_visibility import ChatCostVisibilityService, cost_bearing_chat_frame
from app.services.chat_participants import ChatParticipantService
from app.services.chat_timeline import TurnTimeline
from app.services.conversation import ConversationService
from app.services.conversation_mentions import ConversationMentionService
from app.services.deployment_settings import DeploymentSettingsService
from app.services.notifications import NotificationService
from app.services.onboarding import OnboardingService
from app.services.parked_runs import run_result
from app.services.reaction_groups import reactions_by_message
from app.services.room import RoomService
from app.services.room_activity import RoomActivityService
from app.services.room_call import RoomCallService, ice_servers
from app.services.run_stream import RunFrames
from app.services.shipped_agents import ShippedAgentService
from app.services.tool_visibility import (
    DELEGATION_FRAMES,
    HIDDEN_CALL_FRAMES,
    result_stamp,
    view_delegation_frame,
    view_frame,
)
from app.services.usage_report import usage_frame
from app.services.ws_auth import authenticate_socket_session, authenticate_socket_token

logger = logging.getLogger(__name__)

RECHECK_SECONDS = 30.0
"""How often a turn being followed asks again whether its reader may still read it."""

ROOM_READS_FOR_SECONDS = 5.0
"""How long a room's reader, once asked, is taken to still read it.

Only presence and typing share this short interval. New messages, decisions,
turns and departures recheck the reader even inside this interval."""

ROOM_RETRY_SECONDS = 5.0
"""How long a socket whose room subscription failed waits before listening again."""

TYPING_EVERY_SECONDS = 2.0

CALL_SIGNAL_MAX_CHARS = 64_000
"""Longer than any offer an audio call makes."""

CALL_SIGNALS_PER_MINUTE = 600
"""Joining a full call takes about a hundred; past this a browser is flooding the others."""

# A brief burst of queued posts can drain on reconnect. A socket or room
# switch must not buy another window or occupy the whole database pool.
_ROOM_POSTS_PER_USER = rate_limit.Limit(attempts=10, window_seconds=10)
_ROOM_POSTS_PER_ORG = rate_limit.Limit(attempts=100, window_seconds=10)
_PARALLEL_POSTS_PER_USER = 2
_PARALLEL_POSTS_PER_ORG = 6
"""The least time between two "typing" announcements from one socket; the console sends one every three."""


def _pick_an_agent(ctx: Principal) -> str:
    """The refusal for a frame with no agent, naming what this person can do about it.

    Frames without an agent or an eligible, explicitly requested setup path
    cannot execute a turn. Ordinary drafts never become an execution fallback.
    """
    if PrincipalService.holds(ctx, Perm.AGENTS_PUBLISH):
        return "Pick an agent to chat with. If none is listed, publish one under Agents first."
    return (
        "Pick an agent to chat with. If none is listed, ask your administrator "
        "to share one with you."
    )


# The setup reply, in the person's language, by whether they can connect the
# model themselves (the card under it then offers the ways) or an administrator
# has to (the card then offers to contact one). Neither promises a key the
# person cannot add.
_SETUP_REPLY_CONNECT = {
    "en": "Hi, I'm {name}. I'm ready to help you plan, work with documents and get things done. Before I can answer, I need an AI model. Connect one in one of the ways below, then ask me again.",
    "pl": "Cześć, jestem {name}. Pomogę Ci planować, pracować z dokumentami i realizować zadania. Zanim odpowiem, potrzebuję modelu AI. Podłącz go w jeden ze sposobów poniżej, a potem zapytaj mnie ponownie.",
    "de": "Hallo, ich bin {name}. Ich helfe beim Planen, bei Dokumenten und Aufgaben. Bevor ich antworten kann, brauche ich ein KI-Modell. Verbinde eines auf einem der Wege unten und frag mich dann noch einmal.",  # codespell:ignore wege
    "fr": "Bonjour, je suis {name}. Je suis prêt à vous aider à planifier, travailler sur des documents et avancer sur vos tâches. Avant de pouvoir répondre, j'ai besoin d'un modèle d'IA. Connectez-en un de l'une des façons ci-dessous, puis reposez-moi votre question.",
    "nl": "Hallo, ik ben {name}. Ik help je graag met plannen, werken met documenten en taken afronden. Voordat ik kan antwoorden, heb ik een AI-model nodig. Koppel er een op een van de manieren hieronder en stel je vraag daarna opnieuw.",
    "pt": "Olá, sou {name}. Posso ajudar você a planejar, trabalhar com documentos e concluir tarefas. Antes de responder, preciso de um modelo de IA. Conecte um de uma das formas abaixo e depois pergunte de novo.",
    "uk": (
        "Вітаю! Я {name}. Допоможу вам із плануванням, роботою з документами та виконанням завдань. "
        "Щоб відповісти, мені потрібна ШІ-модель. Підключіть її одним зі способів нижче, "
        "а потім запитайте ще раз."  # noqa: RUF001 - Ukrainian Cyrillic
    ),
    "tr": "Merhaba, ben {name}. Planlama, belgeler ve görevlerde yardımcı olurum. Yanıt verebilmem için bir AI modeline ihtiyacım var. Aşağıdaki yollardan biriyle bir model bağla, sonra bana yeniden sor.",
    "vi": "Chào bạn, tôi là {name}. Tôi sẵn sàng giúp bạn lên kế hoạch, làm việc với tài liệu và hoàn thành công việc. Trước khi trả lời được, tôi cần một mô hình AI. Hãy kết nối một mô hình theo một trong các cách bên dưới, rồi hỏi lại tôi.",
    "zh-hans": "你好，我是 {name}。我可以帮你做计划、处理文档、完成任务。回答之前，我需要先连接一个 AI 模型。请按下面的任一方式连接一个，然后再问我一次。",  # noqa: RUF001 - Chinese full-width punctuation
    "zh-hant": "你好，我是 {name}。我可以幫你做計畫、處理文件、完成任務。回答之前，我需要先連線一個 AI 模型。請按下面的任一方式連線一個，然後再問我一次。",  # noqa: RUF001 - Chinese full-width punctuation
    "bg": (
        "Здравейте, аз съм {name}. Готов съм да ви помогна с планирането, работата с документи "  # noqa: RUF001 - Bulgarian Cyrillic
        "и задачите. Преди да мога да отговоря, ми трябва AI модел. Свържете модел по някой от "
        "начините по-долу и ме попитайте отново."
    ),
    "it": "Ciao, sono {name}. Posso aiutarti a pianificare, lavorare sui documenti e portare a termine le attività. Prima di rispondere mi serve un modello AI. Collegane uno in uno dei modi qui sotto, poi rifammi la domanda.",  # codespell:ignore termine
    "ro": "Salut, sunt {name}. Te pot ajuta să planifici, să lucrezi cu documente și să îți duci sarcinile la bun sfârșit. Înainte să pot răspunde, am nevoie de un model AI. Conectează unul prin una dintre metodele de mai jos, apoi întreabă-mă din nou.",  # codespell:ignore te
}
_SETUP_REPLY_ASK_ADMIN = {
    "en": "Hi, I'm {name}. I'm ready to help you plan, work with documents and get things done, but I'm not connected to an AI model yet. Your workspace administrator can connect one for the team, and you don't need a key of your own. Ask me again once that's done.",
    "pl": "Cześć, jestem {name}. Pomogę Ci planować, pracować z dokumentami i realizować zadania, ale nie mam jeszcze podłączonego modelu AI. Administrator workspace może podłączyć go dla całego zespołu i nie potrzebujesz własnego klucza. Zapytaj mnie ponownie, gdy to zrobi.",
    "de": "Hallo, ich bin {name}. Ich helfe beim Planen, bei Dokumenten und Aufgaben, bin aber noch mit keinem KI-Modell verbunden. Die Administration deines Workspace kann eines für das ganze Team verbinden, einen eigenen Schlüssel brauchst du nicht. Frag mich noch einmal, sobald das erledigt ist.",  # codespell:ignore deines,ist
    "fr": "Bonjour, je suis {name}. Je suis prêt à vous aider à planifier, travailler sur des documents et avancer sur vos tâches, mais je ne suis pas encore connecté à un modèle d'IA. L'administrateur de votre workspace peut en connecter un pour toute l'équipe, et vous n'avez pas besoin de votre propre clé. Reposez-moi votre question une fois que c'est fait.",
    "nl": "Hallo, ik ben {name}. Ik help je graag met plannen, werken met documenten en taken afronden, maar ik ben nog niet gekoppeld aan een AI-model. De beheerder van je workspace kan er een koppelen voor het hele team, en je hebt geen eigen sleutel nodig. Stel je vraag opnieuw zodra dat gebeurd is.",
    "pt": "Olá, sou {name}. Posso ajudar você a planejar, trabalhar com documentos e concluir tarefas, mas ainda não estou conectado a um modelo de IA. O administrador do seu workspace pode conectar um para a equipe, e você não precisa de uma chave própria. Pergunte de novo quando isso estiver feito.",
    "uk": (
        "Вітаю! Я {name}. Допоможу вам із плануванням, роботою з документами та виконанням завдань, "
        "але мене ще не підключено до ШІ-моделі. Адміністратор вашого робочого простору може "
        "підключити її для всієї команди, і власний ключ вам не потрібен. Запитайте ще раз, коли це буде зроблено."  # noqa: RUF001 - Ukrainian Cyrillic
    ),
    "tr": "Merhaba, ben {name}. Planlama, belgeler ve görevlerde yardımcı olurum ama henüz bir AI modeline bağlı değilim. Workspace yöneticin ekip için bir model bağlayabilir ve kendi anahtarına ihtiyacın yok. Bu yapıldığında bana yeniden sor.",  # codespell:ignore bu
    "vi": "Chào bạn, tôi là {name}. Tôi sẵn sàng giúp bạn lên kế hoạch, làm việc với tài liệu và hoàn thành công việc, nhưng tôi chưa được kết nối với mô hình AI nào. Quản trị viên workspace của bạn có thể kết nối một mô hình cho cả nhóm, và bạn không cần khoá riêng. Hãy hỏi lại tôi khi việc đó hoàn tất.",
    "zh-hans": "你好，我是 {name}。我可以帮你做计划、处理文档、完成任务，但目前还没有连接 AI 模型。你的 workspace 管理员可以为整个团队连接一个，你不需要自己的密钥。连接完成后，请再问我一次。",  # noqa: RUF001 - Chinese full-width punctuation
    "zh-hant": "你好，我是 {name}。我可以幫你做計畫、處理文件、完成任務，但目前還沒有連線 AI 模型。你的 workspace 管理員可以為整個團隊連線一個，你不需要自己的金鑰。連線完成後，請再問我一次。",  # noqa: RUF001 - Chinese full-width punctuation
    "bg": (
        "Здравейте, аз съм {name}. Готов съм да ви помогна с планирането, работата с документи "  # noqa: RUF001 - Bulgarian Cyrillic
        "и задачите, но още не съм свързан с AI модел. Администраторът на workspace-а "  # noqa: RUF001 - Bulgarian Cyrillic
        "може да свърже модел за целия екип и не ви трябва собствен ключ. Попитайте ме отново, "
        "когато това е направено."  # noqa: RUF001 - Bulgarian Cyrillic
    ),
    "it": "Ciao, sono {name}. Posso aiutarti a pianificare, lavorare sui documenti e portare a termine le attività, ma non ho ancora un modello AI collegato. Chi amministra il tuo workspace può collegarne uno per tutto il team e non ti serve una chiave personale. Quando è fatto, rifammi la domanda.",  # codespell:ignore termine
    "ro": "Salut, sunt {name}. Te pot ajuta să planifici, să lucrezi cu documente și să îți duci sarcinile la bun sfârșit, dar nu sunt încă conectat la un model AI. Administratorul workspace-ului tău poate conecta unul pentru întreaga echipă și nu ai nevoie de o cheie proprie. Întreabă-mă din nou după ce este configurat.",  # codespell:ignore te
}

# Closed with the same 4001 the handshake uses for a bad credential: the client
# treats it as a no-retry auth close rather than a dropped connection to
# reconnect (`use-websocket.ts` NO_RETRY_CLOSE_CODES), which is what a revoked
# session should get (#1437).
_REVOKED_CLOSE_CODE = 4001
_REVOKED_CLOSE_REASON = "Session revoked"

HISTORY_MESSAGES = 200
"""How many of a thread's turns the model is reminded of.

The channel router's number, not the widget's 40: both surfaces are signed-in
members working in a thread that never rolls over, where the widget's is a
public visitor whose session is a page view. See `channels.router.HISTORY_MESSAGES`
and `embed_session.HISTORY_MESSAGES`.

This is a count of messages, not of tokens, and nothing here compacts it: the
`compaction` capability rewrites the messages of one *run*, and a conversation
is replayed as text.
"""


def _detached_grace_s() -> float:
    """How long a turn may go on after the socket watching it has gone.

    A dropped socket is not a decision to abandon the answer. `send_event` already
    answers a closed socket with `False` rather than raising, which is the contract
    `run_stream.FrameSink` states - *a visitor who closed the tab must not take the
    run with them* - and `process_message`'s own `finally` writes down whatever the
    model produced either way. So a turn allowed to reach its end is a `COMPLETED`
    run with its answer in the transcript, which is what the reader finds when they
    come back. Cancelling on the disconnect instead wrote `CANCELLED` against a
    half-finished reply and labelled it *stopped*, for a browser that had done
    nothing but refresh its access token.

    Bounded, because an agent left iterating spends the organization's budget on an
    answer that may never be read. It was ten minutes, which cut off exactly the
    turns somebody walks away from - a research task, a long browse - and an hour
    by default now that the person is told when it lands (#2108):
    `CHAT_DETACHED_TURN_MINUTES`. The budget capability is the real ceiling; this
    is the one that applies when the reason to stop is that the reader has gone.
    """
    return settings.CHAT_DETACHED_TURN_MINUTES * 60


def _turn_failed(exc: Exception) -> str:
    """What a crashed turn is allowed to tell the client.

    The `error` frame used to carry `str(exc)` of whatever came out of the run.
    A provider SDK puts the failing request in its message, so that routinely
    means an endpoint, an internal host, or a URL with a key still in its query
    string - the leak #342 fixed in an HTTP body, reaching a member's chat panel
    and their browser console instead (#659).

    So the exception's own text stays in the `logger.exception` beside the send
    and goes no further, and the frame names only what the reader can act on.
    The class still goes out: it separates an upstream that timed out from one
    that refused a credential, and a class name has never carried a URL. Our own
    refusals do not come here at all - an `AppException`, a `BudgetExceeded` and a
    `GuardrailBlocked` are caught above and passed through whole, because their
    messages are written in this repository.
    """
    # A provider that answered with a status says something the reader can act
    # on - a key out of credit, a refused credential, a rate limit - and
    # `run_failure_summary` is where that sentence is written for the run's row,
    # so the chat says the same thing rather than only the class name.
    cause: BaseException = exc
    while isinstance(cause, BaseExceptionGroup):
        cause = cause.exceptions[0]
    if isinstance(cause, ContentFilterError | ModelHTTPError | UsageLimitExceeded):
        return run_failure_summary(cause)
    return (
        f"The agent could not finish this turn ({type(exc).__name__}). "
        "Try again; the server log has the full error."
    )


REQUEST_FILTERED_CODE = "request_filtered"
"""The `error` frame's code for a request a filter in front of the provider refused."""


def _failure_frame(exc: Exception) -> dict[str, str]:
    """A crashed turn's `error` frame: `_turn_failed`'s sentence, coded when a filter refused it.

    The code lets the chat say it in the reader's language, and tell a filter that
    matched the conversation apart from a key that stopped working.
    """
    cause: BaseException = exc
    while isinstance(cause, BaseExceptionGroup):
        cause = cause.exceptions[0]
    frame = {"message": _turn_failed(exc)}
    if proxy_block(cause) is not None:
        frame["code"] = REQUEST_FILTERED_CODE
    return frame


_ANSWER_NOT_SAVED = "the answer could not be saved."
"""What the away notice says when the run finished and its answer's write failed."""

_UNSAVED_REPLY_NOTICE = (
    "The assistant's reply could not be saved. "
    "Copy any text you need before leaving this conversation."
)


class _Answered(NamedTuple):
    """How one agent's answer ended, for the session deciding whether another follows."""

    finished: bool
    """It ended with an answer: not refused, failed, stopped or waiting on the person."""
    passed: Handover | None
    """Who it passed the turn to, if it did."""


def _participant_id(ref: MentionRequest) -> UUID:
    """A participant mention's agent id, refusing one that is not an id."""
    try:
        return UUID(ref.id)
    except ValueError as exc:
        raise BadRequestError(
            message="That agent could not be found", details={"mentions": ref.id}
        ) from exc


def _participant(agent: Agent) -> Participant:
    return Participant(
        agent_id=agent.id, name=agent.name, slug=agent.slug, description=agent.description
    )


def _participant_chip(agent: Agent) -> Mentionable:
    """An agent brought into the chat, as the person's message shows it."""
    return Mentionable(
        kind="participant",
        id=str(agent.id),
        name=agent.name,
        detail=agent.description,
        slug=agent.slug,
        has_avatar=agent.has_avatar,
        avatar_color=agent.avatar_color,
    )


def _handover_frame(
    conversation_id: str | None, handover: Handover, prompt: PersistedPrompt, thread: UUID | None
) -> dict[str, Any]:
    """`turn_passed`: another agent answers the same message next."""
    return {
        "conversation_id": conversation_id,
        "agent_id": str(handover.to.agent_id),
        **(
            {
                "reply_to": (
                    prompt.reply or MessageReplyRef(message_id=thread, role="user", excerpt="")
                ).model_dump(mode="json")
            }
            if thread is not None
            else {}
        ),
        "from_agent_id": None if handover.from_agent_id is None else str(handover.from_agent_id),
        "note": handover.note,
    }


def _handover_prompt(handover: Handover, *, question: str | None = None) -> str:
    """What an agent handed the turn reads in place of the person's message."""
    lines = [
        f"[{handover.from_name} passed the turn to you.]"
        if handover.from_name
        else "[The following room message names you too.]"
        if question is not None
        else "[The person's last message names you too.]"
    ]
    if handover.note:
        lines.append(handover.note)
    if question is not None:
        # People can keep writing while the first agent answers.
        lines.extend(
            ["Answer this original room message, building on the preceding answers:", question]
        )
        return "\n".join(lines)
    lines.append(
        "Answer the person's last message from your side, building on what was said "
        "above rather than repeating it."
    )
    return "\n".join(lines)


class _Outcome(NamedTuple):
    """How a turn ended, for telling somebody who was not there to see it."""

    run_id: UUID
    agent_id: UUID
    error: str | None


class _RoomNote(BaseSchema):
    """What a room member added to a turn somebody else asked, on its way to the writer."""

    sender: ChatPerson
    text: str


class _RunAnswerRequest(QuestionAnswers):
    """A socket answer correlated with the card that sent it."""

    request_id: str = Field(min_length=1, max_length=128)
    run_id: UUID


def _one_line(name: str) -> str:
    return " ".join(name.split())


def _cleared_answers(answers: list[Any]) -> list[Any]:
    """Each answer with every credential in its typed text replaced by its placeholder."""
    return [
        {**answer, "answer": scrubbed(answer["answer"])}
        if isinstance(answer, dict) and isinstance(answer.get("answer"), str)
        else answer
        for answer in answers
    ]


async def _runtime_label(runtime_name: str) -> str:
    """Who is asking, as the person reads it: the platform under the deployment's own name.

    A coding runtime names itself (Claude Code, Codex); the platform's own tools ask
    as the product, which an operator may have renamed. Read in a session of its own,
    since a live socket holds none between turns.
    """
    if runtime_name != PRODUCT_NAME:
        return runtime_name
    async with get_db_context() as db:
        return await DeploymentSettingsService(db).app_name_or(PRODUCT_NAME)


def _undecidable(approval: dict[str, Any]) -> dict[str, Any]:
    """A `tool_approval_required` frame for the rest of a room, which may not decide it.

    It goes to every member at once, so it also leaves out what only some of them
    may read: a platform call's description, written with the asker's own access,
    and a call's private fields. Each member reads their own from the run's parked
    calls.
    """
    return {
        **approval,
        "action_requests": [_followed(request) for request in approval["action_requests"]],
    }


def _followed(request: dict[str, Any]) -> dict[str, Any]:
    args, context = withhold(
        private_approval_fields(request["capability_tool_id"]),
        tool_args=request["args"],
        context=None if request["platform_call"] else request["context"],
    )
    return {**request, "args": args, "context": context, "may_decide": False, "may_approve": False}


def _refusal(exc: AppException) -> dict[str, str]:
    """A refused turn's error frame, with the refusal's `code` when it names one."""
    code = (exc.details or {}).get("code")
    return {"message": exc.message, **({"code": code} if isinstance(code, str) else {})}


class AgentSession:
    """One WebSocket session with the AI agent."""

    def __init__(
        self,
        websocket: WebSocket,
        user: User,
        organization: Organization,
        auth_token: str | None = None,
    ) -> None:
        self._admission_stack: AsyncExitStack | None = None
        self.websocket = websocket
        self.user = user
        self.organization_id = organization.id
        # The credential the socket was opened with, re-checked before every
        # frame so a revoked session cannot keep running (#1437). None only when
        # the socket carried no token to re-check - which the handshake refuses,
        # so it happens in tests alone; such a session is left to run.
        self._auth_token = auth_token
        self.current_conversation_id: str | None = None
        self._turn_task: asyncio.Task[None] | None = None
        self._ask_user_future: asyncio.Future[list[dict[str, Any]]] | None = None
        # A run waiting for the person to connect one of their own services;
        # completed by `connect_account_response`, one at a time under `_ask_lock`.
        self._connect_future: asyncio.Future[bool] | None = None
        # A run paused until the person grants their computer, completed by
        # `computer_access_response`, one at a time under `_ask_lock` too.
        self._computer_future: asyncio.Future[bool] | None = None
        # The running turn's timeline, so `_ask_one` can record a mid-turn
        # question and its answer as a part of the turn it happened in (#502).
        # None between turns; set and cleared by `process_message`.
        self._current_timeline: TurnTimeline | None = None
        # The questions awaiting answers, so the frame handler can record each
        # answered pair the moment they arrive - before a `stop` frame behind them
        # can cancel the turn and lose them (#502). One round at a time, under
        # `_ask_lock`: a delegate's single question or multiple-choice card.
        self._pending_questions: list[str] | None = None
        # Which delegate that question came from, read where the question is put
        # rather than where its answer lands: the delegation's state is bound for
        # the duration of the delegation, so it is bound inside `_ask_one` and
        # gone by the time the answer arrives on the receive loop (#1042).
        self._pending_asked_by: str | None = None
        self._runtime_question_id: str | None = None
        self._runtime_request: RuntimeQuestionRequest | None = None
        # Whether the agent answering this turn clears secrets from what the person
        # writes, so a typed answer is cleared before the timeline records it.
        self._turn_redacts = False
        # Whether this turn was asked in a room (#3902), where everybody following
        # it is somebody other than the person who asked.
        self._turn_room = False
        self._question_detached = False
        # One question round on the wire at a time. The client renders a single
        # `ask_user` form and its `ask_user_response` carries no correlation, and
        # `_ask_user_future` is one slot - so two delegates asking at once (a
        # fan-out of sync delegates, each reaching `ask_parent`) would otherwise
        # have the second overwrite the first's future and strand it. The lock
        # holds each round until its answer arrives, so questions queue rather
        # than collide.
        self._ask_lock = asyncio.Lock()
        # What the person adds to the running turn (#2087). Set for the length of
        # a turn by `process_message`, None between turns.
        self._steering: SteeringInbox | None = None
        # How the turn's drawings rendered in this tab (#2171), for the same span.
        self._visual_reports: VisualReports | None = None
        # The running turn's agent and run, and how the turn ended - read by
        # `shutdown` to tell a person who left before the answer came (#2108).
        self._turn_agent_id: UUID | None = None
        self._turn_runs: list[OpenedRun] = []
        # Whether this person sees an agent's hidden calls whole, by agent id,
        # with when the answer has to be asked again.
        self._sees_hidden: dict[str, tuple[bool, float]] = {}
        self._cancelled_turn: tuple[bool, str | None] | None = None
        self._outcome: _Outcome | None = None
        # The conversation whose running turn this socket is writing, and that
        # turn's handle, which every frame is also kept under for a person who
        # comes back to it; and the turn this socket is following instead, from
        # another socket (`attach`).
        self._live: str | None = None
        self._live_turn: live_turn.Turn | None = None
        self._follower: asyncio.Task[None] | None = None
        # The conversation this socket has open, as one of the people in its
        # room (`chat_room`), and the task keeping it there.
        self._room: str | None = None
        # The room whose call this socket is in, and how many introductions it
        # may still send in the minute `_signals_from` began.
        self._call: str | None = None
        self._signals_left = 0
        self._signals_from = float("-inf")
        # This socket's own entry in the room, beside the person's other tabs.
        self._socket = uuid4().hex
        self._room_task: asyncio.Task[None] | None = None
        # Until when the room this socket is in was last found readable - see
        # `ROOM_READS_FOR_SECONDS`.
        self._reads_until = float("-inf")
        # When this socket last told its room the person is typing - see `typing`.
        self._typed_at = float("-inf")
        # Set by `shutdown`. A room joined or a turn followed after it - by a turn
        # still running past the socket, or an `attach` that was mid-query when
        # the socket went - would count a closed tab as present until it expired.
        self._closed = False

    async def handle_frame(self, data: dict[str, Any]) -> None:
        """Dispatch one incoming WebSocket frame.

        A `stop` cancels the running turn; an `ask_user_response`, a
        `connect_account_response` or a `computer_access_response` unblocks a
        paused run; any other control frame is ignored; a bare message starts a
        new turn as a cancellable background task.

        A frame that will *act* on the session is refused first if that session
        has been revoked (#1437), so nothing - not a new turn, not the answer
        that resumes a parked one, not cancelling a turn that is still running -
        happens on a dead credential. A frame that would do nothing - an unknown
        control type, or a message arriving while a turn is already in progress -
        is dropped before that check, so it costs no credential query: an
        authenticated client cannot turn a stream of no-op frames into a stream
        of database reads (found reviewing #1437).
        """
        msg_type = data.get("type")

        if msg_type == "answer_run":
            request_id = data.get("request_id")
            if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
                return
            if not await self._reauthorize():
                return
            if self._turn_task is not None and not self._turn_task.done():
                await self._answer_failed(
                    request_id,
                    AlreadyExistsError(message="This chat session is already running a turn"),
                )
                return
            try:
                request = _RunAnswerRequest.model_validate(data)
            except ValidationError:
                await self._answer_failed(
                    request_id, BadRequestError(message="Invalid run answer request")
                )
                await self._emit("session_ready", {"conversation_id": self.current_conversation_id})
                return
            task = asyncio.create_task(self._run_answer(request))
            self._turn_task = task
            task.add_done_callback(self._on_turn_done)
            return

        if msg_type == "stop":
            if "turn_id" in data:
                await self._stop_attached_turn(data)
                return
            if self._turn_task is None or self._turn_task.done():
                return
            if not await self._reauthorize():
                return
            await self._cancel_turn()
            return

        if msg_type == "ask_user_response":
            fut = self._ask_user_future
            if fut is None or fut.done():
                return
            runtime_id = self._runtime_question_id
            if runtime_id is not None and data.get("runtime_question_id") != runtime_id:
                return
            if not await self._reauthorize_write():
                return
            if (
                self._ask_user_future is not fut
                or fut.done()
                or self._runtime_question_id != runtime_id
            ):
                return
            raw = data.get("answers")
            answers = raw if isinstance(raw, list) else []
            if self._turn_redacts:
                answers = _cleared_answers(answers)
            if self._runtime_request is not None:
                normalized = normalize_runtime_answers(self._runtime_request, answers)
                answers = [answer.model_dump() for answer in normalized.answers]
            fut.set_result(answers)
            # Recorded here, in the receive loop, rather than after the run
            # resumes past its await: a `stop` sent right behind the answer is
            # the next frame, so completing the pair now is what keeps a turn
            # cancelled a microtask later from losing the answered question
            # (#502).
            if self._pending_questions is not None and self._current_timeline is not None:
                for index, question in enumerate(self._pending_questions):
                    rendered = render_answer(answers[index] if index < len(answers) else None)
                    if (
                        self._runtime_request is not None
                        and index < len(self._runtime_request.questions)
                        and index < len(answers)
                    ):
                        runtime_question = self._runtime_request.questions[index]
                        answer = RuntimeAnswer.model_validate(answers[index])
                        if not answer.skipped and not answer.selected:
                            if runtime_question.multiline:
                                rendered = answer.answer or "(empty text)"
                            elif runtime_question.allow_empty and not answer.answer:
                                rendered = "(empty text)"
                    self._current_timeline.add_ask_user(
                        question, rendered, asked_by=self._pending_asked_by
                    )
            request_id = data.get("request_id")
            if isinstance(request_id, str):
                await self._emit(
                    "ask_user_answered",
                    {"request_id": request_id, "asked_by": self._pending_asked_by},
                )
            return

        if msg_type == "steer":
            text = str(data.get("text") or "").strip()
            if not text:
                return
            if "turn_id" in data:
                await self._add_to_attached_turn(data, text)
                return
            inbox = self._steering
            if inbox is None or self._turn_task is None or self._turn_task.done():
                # The turn ended between the click and the frame: nothing left to
                # steer, so the client sends it as an ordinary message instead.
                await self._emit("steer_unapplied", {"texts": [text]})
                return
            if not await self._reauthorize_write():
                return
            inbox.add(text)
            return

        if msg_type == "visual_report":
            reports = self._visual_reports
            call_id = data.get("tool_call_id")
            raw = data.get("errors")
            if reports is None or not isinstance(call_id, str) or not isinstance(raw, list):
                return
            if self._turn_task is None or self._turn_task.done():
                return
            if not await self._reauthorize():
                return
            reports.resolve(call_id, [str(error) for error in raw])
            return

        if msg_type == "connect_account_response":
            waiting = self._connect_future
            if waiting is None or waiting.done():
                return
            if not await self._reauthorize_write():
                return
            waiting.set_result(data.get("connected") is True)
            return

        if msg_type == "computer_access_response":
            waiting = self._computer_future
            if waiting is None or waiting.done():
                return
            if not await self._reauthorize_write():
                return
            waiting.set_result(data.get("granted") is True)
            return

        if msg_type == "attach":
            if not await self._reauthorize():
                return
            await self._attach(data.get("conversation_id"))
            return

        if msg_type == "unfollow":
            # Stop drawing a followed turn and stay in the room.
            await self._stop_following()
            return

        if msg_type == "typing":
            # Only into the room this socket is in, which `attach` checked; no
            # credential query, since a keystroke is not an action, and the
            # people hearing it are re-checked before it reaches them. At most
            # one per `TYPING_EVERY_SECONDS`, whatever the client sends: each
            # costs everybody else in the room a lookup of who is typing.
            now = time.monotonic()
            if self._room is not None and now - self._typed_at >= TYPING_EVERY_SECONDS:
                self._typed_at = now
                if data.get("thread_id") is None:
                    await chat_room.typing(self._room, self.user.id)
                else:
                    try:
                        thread = UUID(str(data["thread_id"]))
                    except ValueError:
                        return
                    await chat_room.typing(self._room, self.user.id, thread)
            return

        if msg_type == "call_join":
            if await self._reauthorize():
                await self._join_call(data.get("conversation_id"))
            return

        if msg_type == "call_leave":
            await self._leave_call()
            return

        if msg_type == "call_signal":
            await self._signal_call(data)
            return

        if msg_type == "room_message":
            # Its own path, not a turn's: a person's words for a room's members,
            # answered by nobody, so it neither waits behind this socket's agent
            # turn nor starts one (#3902).
            async with AsyncExitStack() as stack:
                if not await self._admit_room_post(stack):
                    await self._refuse_room_post(
                        data, "Too many room messages. Try again in a few seconds."
                    )
                    return
                if not await self._reauthorize():
                    return
                await self._post_in_room(data)
            return

        if msg_type is not None:
            return

        if self._turn_task is not None and not self._turn_task.done():
            logger.warning("Ignoring message received while a turn is already in progress")
            return

        if not await self._reauthorize():
            return
        # Asking something here is watching this socket's own turn, not another's.
        await self._stop_following()
        task = asyncio.create_task(self._run_turn(data))
        self._turn_task = task
        task.add_done_callback(self._on_turn_done)

    async def _reauthorize(self) -> bool:
        """Re-check the socket's credential before acting on a frame.

        The handshake authenticates once and the socket is then held open for
        its whole life, so a session revoked afterwards - an impersonation ended
        (#1044), an account suspended, a signed-out administrator behind an
        impersonation - would keep being served turn after turn if nothing
        re-checked it (#1437). Re-run the handshake's own check
        (`authenticate_socket_token`) on each inbound frame: on refusal, cancel
        any running turn and close the socket, so the next turn is never served
        on a dead session.

        The check is at the frame boundary, not mid-turn: a turn already
        streaming is left to finish, and the revocation lands on the next frame
        the client sends - which is what stops a legitimate long turn being cut
        off by it.

        `allow_expired=True`: the socket is authenticated once, at the handshake,
        and then held open past its access token's 30-minute lifetime - the
        connection outlives the token, and the client re-credentials by
        reconnecting, not per frame. So a token that has merely aged out is not a
        revocation and must not close a live socket; what closes it is a session
        or account state that says the access is gone, which this still reads.

        A session opened without a token has nothing to re-check (the handshake
        refuses a tokenless socket, so this is a test-only construction) and is
        left to run.
        """
        if self._auth_token is None:
            return True
        async with get_db_context() as db:
            try:
                await authenticate_socket_token(
                    db, self._auth_token, allow_expired=True, organization_id=self.organization_id
                )
            except AuthenticationError:
                await self._cancel_turn()
                with contextlib.suppress(RuntimeError):
                    await self.websocket.close(
                        code=_REVOKED_CLOSE_CODE, reason=_REVOKED_CLOSE_REASON
                    )
                return False
        return True

    async def _reauthorize_write(self) -> bool:
        """Do not resume a live prompt under a revoked conversation grant."""
        if not await self._reauthorize():
            return False
        if self.current_conversation_id is None:
            return True
        async with get_db_context() as db:
            try:
                ctx = await self._chat_context(db)
                await ConversationService(db).get_conversation(
                    UUID(self.current_conversation_id),
                    organization_id=self.organization_id,
                    user_id=self.user.id,
                    for_write=True,
                    turn=True,
                    include_favourite=False,
                    ctx=ctx,
                )
            except NotFoundError, AuthorizationError:
                await self._cancel_turn()
                with contextlib.suppress(RuntimeError):
                    await self.websocket.close(
                        code=4003, reason="Conversation write access revoked"
                    )
                return False
        return True

    def _on_turn_done(self, task: asyncio.Task[None]) -> None:
        """Clear the turn slot and surface unexpected crashes."""
        if self._turn_task is task:
            self._turn_task = None
        if not task.cancelled():
            exc = task.exception()
            if isinstance(exc, WebSocketDisconnect):
                logger.info("Client disconnected during agent turn")
            elif exc is not None:
                logger.error("Agent turn task crashed", exc_info=exc)

    async def _run_turn(self, data: dict[str, Any]) -> None:
        """Run one turn, emitting a terminal `complete` even when stopped."""
        self._turn_runs = []
        self._cancelled_turn = None
        try:
            async with AsyncExitStack() as admission:
                self._admission_stack = admission
                raw_id = data.get("conversation_id", self.current_conversation_id)
                if isinstance(raw_id, str):
                    try:
                        conversation_id = UUID(raw_id)
                    except ValueError:
                        conversation_id = None
                    if conversation_id is not None:
                        from app.services.conversation_turns import claim

                        async with get_db_context() as db:
                            await ConversationService(db).get_conversation(
                                conversation_id,
                                organization_id=self.organization_id,
                                user_id=self.user.id,
                                for_write=True,
                                turn=True,
                                include_favourite=False,
                            )
                        await admission.enter_async_context(
                            claim(conversation_id, background=False)
                        )
                await self.process_message(data)
        except asyncio.CancelledError:
            stopped, run_id = self._cancelled_turn or (not self._turn_runs, None)
            await self._emit(
                "complete",
                {
                    "conversation_id": self.current_conversation_id,
                    "stopped": stopped,
                    **({"run_id": run_id} if run_id is not None else {}),
                },
            )
            raise
        except AppException as exc:
            await self._emit("error", {"message": exc.message})
        finally:
            self._admission_stack = None
            # `complete` precedes persistence/trace cleanup. Free the slot before
            # inviting another prompt, so receiving this frame is an admission guarantee.
            self._turn_task = None
            await self._emit("session_ready", {"conversation_id": self.current_conversation_id})
            if self._room is not None and self._room == self.current_conversation_id:
                await self._follow_if_running(self._room)

    async def _cancel_turn(self) -> None:
        """Cancel the in-flight turn task and wait for it to unwind."""
        await _cancelled(self._turn_task)

    def _turn_owner(self, *, in_room: bool = False) -> live_turn.TurnOwner:
        """Who may stop a turn or add to it: its author, or anybody in the room it is in."""
        return live_turn.TurnOwner(self.organization_id, None if in_room else self.user.id)

    async def _reads_a_room(self, conversation_id: str) -> bool:
        """Whether this is a room, asked once this person was found to read it."""
        async with get_db_context() as db:
            return await RoomService(db).is_room(self.organization_id, UUID(conversation_id))

    async def _cancelled_turn_outcome(self, opened: list[OpenedRun]) -> tuple[bool, str | None]:
        """Confirm cancellation from the run row after the runner's terminal commit."""
        if not opened:
            return True, None
        run_id = opened[0].run_id
        try:
            async with get_db_context() as db:
                run = await agent_run_repo.get_run(db, run_id, organization_id=self.organization_id)
        except Exception:
            logger.exception("Could not confirm cancellation of chat run %s", run_id)
            return False, None
        if run is not None and run.status == RunStatus.CANCELLED.value:
            return True, str(run_id)
        if run is not None and run.status == RunStatus.COMPLETED.value:
            return False, str(run_id)
        return False, None

    async def _stop_attached_turn(self, data: dict[str, Any]) -> None:
        """Stop exactly the requested turn under the room's current access and owner."""
        conversation_id = _conversation_id(data.get("conversation_id"))
        token = data["turn_id"]
        if conversation_id is None or not isinstance(token, str) or len(token) != 32:
            return
        if (
            conversation_id == self._room
            and await self._still_reads(conversation_id)
            and await live_turn.request_stop(
                conversation_id,
                token,
                self._turn_owner(in_room=await self._reads_a_room(conversation_id)),
            )
        ):
            return
        await send_event(
            self.websocket,
            "turn_stop_failed",
            {"conversation_id": conversation_id, "turn_id": token},
        )

    async def _add_to_attached_turn(self, data: dict[str, Any], text: str) -> None:
        """Hand a room member's words to the agent somebody else in the room asked.

        The agent reads them as that person's, not as the asker's, and works on
        with the asker's authority alone: an addition approves nothing.
        """
        conversation_id = _conversation_id(data.get("conversation_id"))
        token = data["turn_id"]
        if (
            conversation_id is None
            or conversation_id != self._room
            or not isinstance(token, str)
            or len(token) != 32
        ):
            return
        async with AsyncExitStack() as stack:
            if (
                len(text) <= ROOM_MESSAGE_MAX
                and await self._admit_room_post(stack)
                and await self._still_reads(conversation_id)
                and await self._reads_a_room(conversation_id)
                and await live_turn.add_note(
                    conversation_id,
                    token,
                    self._turn_owner(in_room=True),
                    _RoomNote(sender=ChatPerson.of(self.user), text=text).model_dump_json(),
                )
            ):
                return
        await send_event(self.websocket, "steer_unapplied", {"texts": [text]})

    async def _answer_failed(self, request_id: str, error: AppException) -> None:
        """A safe, correlated refusal; a terminal run status stays in its details."""
        await self._emit(
            "run_answer_result",
            jsonable_encoder(
                {
                    "request_id": request_id,
                    "error": {
                        "status": error.status_code,
                        "message": error.message,
                        "code": error.code,
                        "details": error.details,
                    },
                }
            ),
        )

    async def _resume_frame(self, kind: str, payload: dict[str, Any]) -> None:
        """Send the owner its continuation; the runner publishes the shared trace."""
        shown = await self._shown(kind, payload)
        if shown is not None:
            await send_event(self.websocket, kind, shown)

    async def _chat_context(self, db: AsyncSession) -> Principal:
        """The socket's current membership, refreshed before paid work starts."""
        principal = await PrincipalService(db).for_socket_member(
            organization_id=self.organization_id, user=self.user
        )
        ctx = principal
        if ctx is None:
            raise AuthorizationError(message="You are no longer a member of this organization")
        return ctx

    async def _answer_context(
        self, db: AsyncSession, run_id: UUID
    ) -> tuple[Principal, AgentRun, UUID]:
        """Authorize an owned waiting web run in the socket's current room."""
        ctx = await self._chat_context(db)
        runner = AgentRunnerService(db)
        run = await runner.get_run(ctx, run_id)
        if run.surface != RunSurface.WEB.value or run.user_id != self.user.id:
            raise AuthorizationError(message="Only the person this web run asked may answer it")
        if run.status != RunStatus.AWAITING_ANSWER.value:
            raise BadRequestError(
                message="This run is not waiting for an answer",
                details={"run_id": str(run.id), "status": run.status},
            )
        if run.conversation_id is None or str(run.conversation_id) != self._room:
            raise BadRequestError(message="Open this run's conversation before answering")
        await ConversationService(db).get_conversation(
            run.conversation_id,
            organization_id=self.organization_id,
            user_id=self.user.id,
            for_write=True,
            turn=True,
            include_favourite=False,
            ctx=ctx,
        )
        return ctx, run, run.conversation_id

    async def _run_answer(self, request: _RunAnswerRequest) -> None:
        """Continue an owned web run with this session's live delegate channels.

        The persisted question is answered through the same runner as HTTP.
        The socket owns the cancellable turn and keeps delegate questions live;
        main questions still park and return in the correlated result.
        """
        self._outcome = None
        self._turn_runs = []
        self._turn_agent_id = None
        self._turn_redacts = False
        authorized: Principal | None = None
        try:
            async with AsyncExitStack() as admission:
                self._admission_stack = admission
                async with get_db_context() as db:
                    ctx, run, conversation_id = await self._answer_context(db, request.run_id)
                    # A reconnect has no preceding turn policy; a reused socket may
                    # hold another agent's. Native questions need this run's policy.
                    self._turn_redacts = await run_redacts_question_secrets(db, run)
                authorized = ctx
                from app.services.conversation_turns import claim

                await self._stop_following()
                self.current_conversation_id = str(conversation_id)
                self._live = self.current_conversation_id
                self._question_detached = False
                self._current_timeline = TurnTimeline()
                self._turn_agent_id = run.agent_id
                self._turn_runs = (
                    [OpenedRun(run.id, run.model_label, run.agent_version_id)]
                    if run.model_label is not None
                    else []
                )
                await admission.enter_async_context(claim(conversation_id, background=False))
                async with get_db_context() as db:
                    ctx = await self._chat_context(db)
                    runner = AgentRunnerService(db)
                    segment = await runner.answer(
                        ctx,
                        request.run_id,
                        request.responses,
                        live_surface=LiveRunSurface(
                            ask_user=self._ask_one,
                            ask_questions=self._ask_questions,
                            runtime_questions=self._runtime_questions,
                            emit=self._resume_frame,
                        ),
                    )
                    result = await run_result(runner, ctx, segment, for_caller=False)
                    if segment.run.status not in (
                        RunStatus.AWAITING_ANSWER.value,
                        RunStatus.AWAITING_APPROVAL.value,
                    ):
                        self._outcome = _Outcome(segment.run.id, segment.run.agent_id, None)
                await self._emit(
                    "run_answer_result",
                    {
                        "request_id": request.request_id,
                        "result": result.model_dump(mode="json"),
                        **result_stamp(result, segment.run.agent_id),
                    },
                )
        except asyncio.CancelledError:
            status = await self._stop_answered_run(authorized, request.run_id)
            await self._answer_failed(
                request.request_id,
                RunExecutionError(
                    message="The continuation was interrupted; check its saved status",
                    details={
                        "run_id": str(request.run_id),
                        **({"status": status} if status is not None else {}),
                    },
                ),
            )
            raise
        except AppException as error:
            await self._answer_failed(request.request_id, error)
        except Exception:
            logger.exception("Could not answer a run from its chat session")
            await self._answer_failed(
                request.request_id, AppException(message="The run could not be continued")
            )
        finally:
            self._admission_stack = None
            finished, self._live = self._live, None
            self._current_timeline = None
            self._turn_task = None
            if finished is not None and finished == self._room:
                await self._follow_if_running(finished)
            await self._emit("session_ready", {"conversation_id": self.current_conversation_id})

    async def _stop_answered_run(self, ctx: Principal | None, run_id: UUID) -> str | None:
        """Stop an authorized run still parked when cancellation reached it.

        A cancellation before the runner starts must close the saved question;
        a cancellation after its terminal commit must report that actual state.
        No run is touched until ownership and conversation access were checked.
        """
        if ctx is None:
            return None
        try:
            with anyio.CancelScope(shield=True):
                async with get_db_context() as db:
                    runner = AgentRunnerService(db)
                    run = await runner.get_run(ctx, run_id)
                    if run.status in (
                        RunStatus.AWAITING_ANSWER.value,
                        RunStatus.AWAITING_APPROVAL.value,
                    ):
                        await runner.cancel_parked(ctx, run_id)
                    return run.status
        except Exception:
            logger.exception("Could not read the interrupted continuation's saved state")
            return None

    async def shutdown(self) -> None:
        """Let the in-flight turn finish without its socket, then stop it.

        Called when the socket has gone - a closed tab, a dropped connection, a
        refreshed credential - and deliberately not the same act as `stop`.
        Nobody is waiting on the frames any more, but the answer is still worth
        having: it is written to the transcript by `process_message`, not to the
        socket, so the reader who comes back finds a finished turn rather than a
        half-written one marked *stopped*. See `_detached_grace_s`.

        An explicit Stop, through this socket or from the owner after reload,
        cancels the writer and waits for its terminal cleanup.
        """
        self._closed = True
        # Read before leaving the room, which waits on its tasks and on Redis: a
        # turn that ends meanwhile still ended with nobody watching it.
        task = self._turn_task
        if task is not None and task.done():
            task = None
        await self._stop_following()
        await self._leave_room()
        if task is None:
            return
        # Released before the wait: a delegate's live question cannot be
        # answered after its socket closes. Returning no answer lets the
        # delegate continue rather than spend the whole grace waiting.
        fut = self._ask_user_future
        if fut is not None and not fut.done():
            fut.set_result([])
        # The same for a run waiting on a connection: nobody is there to make it.
        waiting = self._connect_future
        if waiting is not None and not waiting.done():
            waiting.set_result(False)
        # And for one waiting on the computer: nobody is there to choose a folder.
        computer = self._computer_future
        if computer is not None and not computer.done():
            computer.set_result(False)
        # `shield` is what makes the two endings distinguishable: without it
        # `wait_for`'s timeout cancels the turn *through* the wait, and the
        # explicit cancellation below - the path every existing test covers, and
        # the one that unwinds delegations - would never run.
        try:
            await asyncio.wait_for(asyncio.shield(task), _detached_grace_s())
        except TimeoutError:
            logger.info("Turn ran past its detached grace with nobody watching; stopping it")
            await self._cancel_turn()
            if self._turn_runs and self._turn_agent_id is not None:
                minutes = round(settings.CHAT_DETACHED_TURN_MINUTES)
                await self._tell_the_absent(
                    _Outcome(
                        self._turn_runs[0].run_id,
                        self._turn_agent_id,
                        f"it was still working after {minutes} minutes with nobody "
                        "watching, so it was stopped",
                    )
                )
            return
        except asyncio.CancelledError:
            closing = asyncio.current_task()
            if task.cancelled() and closing is not None and not closing.cancelling():
                # An owner stopped the detached writer from a different socket.
                return
            # This session's own task tree is being torn down - a redeploy, or
            # uvicorn draining. Stop the turn, then let the cancellation carry on
            # unwinding rather than swallowing it here.
            await self._cancel_turn()
            raise
        # The turn reached its end with nobody watching: say how, where they
        # will see it. A turn that parked on an approval or a question has
        # already told them through `approval_requested` or the question's park.
        await self._tell_the_absent(self._outcome)

    async def _reply_with_model_setup(self, agent_id: UUID, name: str, *, connects: bool) -> None:
        """Persist an honest setup response without opening or charging an AI run.

        `connects` is whether the person can connect the model themselves
        (`ShippedAgentService.may_connect_model`); without it the reply sends
        them to an administrator rather than to settings they cannot change.
        """
        replies = _SETUP_REPLY_CONNECT if connects else _SETUP_REPLY_ASK_ADMIN
        text = replies.get(self.user.locale or "en", replies["en"]).format(name=name)
        await self._emit("model_setup_required", {"agent_id": str(agent_id), "text": text})
        if self.current_conversation_id is None:
            raise RuntimeError("A setup response requires a persisted conversation")
        saved = await persist_assistant_turn(
            self.current_conversation_id,
            text,
            None,
            [],
            organization_id=self.organization_id,
            agent_id=agent_id,
            parts=[
                MessagePart(type="text", text=text),
                MessagePart(type="model_setup", setup_agent_id=agent_id),
            ],
        )
        if saved is None:
            await self._emit(
                "error", {"message": _UNSAVED_REPLY_NOTICE, "code": "message_save_failed"}
            )
        else:
            await self._emit(
                "message_saved",
                {"message_id": saved, "conversation_id": self.current_conversation_id},
            )
        await self._emit("complete", {"conversation_id": self.current_conversation_id})

    async def _tell_mentioned(
        self,
        conversation_id: UUID,
        message_id: UUID,
        text: str,
        refs: list[MentionRequest],
    ) -> None:
        """Notify the teammates a written turn names, sharing the chat where asked (#3746).

        In a transaction of its own, after the turn's: the notice links to a
        message that has to exist. Whoever could not be told is said to the
        author, whose message already went out, as part of the turn.
        """
        async with get_db_context() as db:
            mfa_verified = False
            if self._auth_token is not None and any(ref.share is not None for ref in refs):
                try:
                    _, mfa_verified = await authenticate_socket_session(
                        db, self._auth_token, allow_expired=True
                    )
                except AuthenticationError:
                    return
            delivery = await ConversationMentionService(db).deliver(
                author=self.user,
                organization_id=self.organization_id,
                conversation_id=conversation_id,
                message_id=message_id,
                text=text,
                refs=refs,
                mfa_verified=mfa_verified,
            )
        if delivery.unreached:
            await self._emit("mentions_unreached", {"names": delivery.unreached})

    async def _admit_room_post(self, stack: AsyncExitStack) -> bool:
        """Bound all rooms and tabs before even the credential lookup."""
        for surface, owner, limit in (
            ("room_post", self.user.id, _ROOM_POSTS_PER_USER),
            ("room_post_org", self.organization_id, _ROOM_POSTS_PER_ORG),
        ):
            decision = await rate_limit.consume_floored(
                surface=surface, caller=str(owner), limit=limit
            )
            if not decision.allowed:
                return False
        return await rate_limit.reserve_slot(
            stack, "room_post", self.user.id, _PARALLEL_POSTS_PER_USER
        ) and await rate_limit.reserve_slot(
            stack, "room_post_org", self.organization_id, _PARALLEL_POSTS_PER_ORG
        )

    async def _refuse_room_post(self, data: dict[str, Any], message: str) -> None:
        # Only the submitting tab can retry. A turn's followers may be in a different chat.
        client_id = _wire_text(data.get("client_message_id"))
        await send_event(
            self.websocket,
            "error",
            {
                "message": message,
                "code": "room_message_refused",
                "client_message_id": client_id if client_id and len(client_id) <= 128 else None,
            },
        )

    async def _post_in_room(self, data: dict[str, Any]) -> None:
        """Write a person's message into a room, then hand it to the room.

        Committed before anybody is told, so whoever opens the room next finds
        it in the transcript; the writing tab is shown it directly as well, so a
        Redis that is away costs the others the live copy, never the writer
        their confirmation. The teammates it names are told after that, and a
        room is never shared on the way: it is reached by joining.
        """
        client_message_id = _wire_text(data.get("client_message_id"))

        try:
            room_id = UUID(str(_wire_text(data.get("conversation_id"))))
            reply_to = _wire_text(data.get("reply_to"))
            # Validated from the frame's raw values: what arrived may not be text.
            post = RoomMessagePost.model_validate(
                {
                    "content": data.get("message"),
                    "file_ids": data.get("file_ids", []),
                    "client_message_id": client_message_id,
                    "reply_to_message_id": UUID(reply_to) if reply_to is not None else None,
                    "quoted_excerpt": _wire_text(data.get("quoted_excerpt")),
                }
            )
            refs = requested_mentions(data)
        except ValueError:
            # A pydantic refusal is one: blank, too long, or not text at all.
            await self._refuse_room_post(data, "This message cannot be sent")
            return
        except AppException as exc:
            await self._refuse_room_post(data, exc.message)
            return
        if any(ref.kind != "member" for ref in refs):
            # The console sends a question to an agent as a turn; this frame carries
            # people's words only, and an agent named in one would go unanswered.
            await self._refuse_room_post(
                data, "A message naming an agent is a question to it; ask it again"
            )
            return
        people_refs = [ref.model_copy(update={"share": None}) for ref in refs]
        try:
            async with get_db_context() as db:
                ctx = await self._chat_context(db)
                named = (
                    await ConversationMentionService(db).people(self.organization_id, people_refs)
                    if people_refs
                    else []
                )
                posted, inserted = await RoomService(db).post_message(
                    ctx, room_id, post, mentions=named
                )
                # With the message: a replay of a message already saved tells nobody.
                told = (
                    await ConversationMentionService(db).deliver(
                        author=self.user,
                        organization_id=self.organization_id,
                        conversation_id=room_id,
                        message_id=posted.id,
                        text=posted.content,
                        refs=people_refs,
                    )
                    if inserted and people_refs
                    else None
                )
        except AppException as exc:
            await self._refuse_room_post(data, exc.message)
            return
        payload = posted.model_dump(mode="json")
        shown = await self._room_content(payload, replay=not inserted)
        await send_event(
            self.websocket, "room_message", {"conversation_id": str(room_id), "message": shown}
        )
        if not inserted:
            return
        await chat_room.message(str(room_id), payload, socket=self._socket)
        if told is not None and told.unreached:
            await send_event(self.websocket, "mentions_unreached", {"names": told.unreached})

    async def _turn_in_room(self, data: dict[str, Any]) -> bool:
        """Whether this turn is asked in a room: the conversation it names, or the socket's own.

        A null starts a new chat. Only omission continues the socket's conversation.
        """
        raw = data.get("conversation_id", self.current_conversation_id)
        if raw is None:
            return False
        canonical = _conversation_id(raw)
        if canonical is None:
            raise BadRequestError(message="Not a conversation id")
        conversation_id = UUID(canonical)
        async with get_db_context() as db:
            return await RoomService(db).is_room(self.organization_id, conversation_id)

    async def _thread_agent(self, data: dict[str, Any]) -> UUID | None:
        """The agent whose room thread this turn replies in, if the thread is one's.

        Read from the frame as `_turn_in_room` reads it. A frame replying to
        nothing, or to something that is not an id, is in nobody's thread.
        """
        raw = data.get("conversation_id", self.current_conversation_id)
        reply_to = _wire_text(data.get("reply_to"))
        if raw is None or reply_to is None:
            return None
        try:
            conversation_id = UUID(str(raw))
            answered = UUID(reply_to)
        except ValueError:
            return None
        async with get_db_context() as db:
            return await RoomService(db).thread_agent(
                self.organization_id, conversation_id, answered
            )

    async def _refuse_without_an_agent(self, ctx: Principal | None) -> None:
        """Refuse a frame naming no agent, in words fitting what the person may do.

        `ctx` is the membership the setup path already read, when it ran; a frame
        that asked for no setup reply reads it here. Losing the membership is the
        refusal that wins.
        """
        if ctx is None:
            try:
                async with get_db_context() as db:
                    ctx = await self._chat_context(db)
            except AppException as exc:
                await self._emit("error", {"message": exc.message})
                return
        await self._emit("error", {"message": _pick_an_agent(ctx)})

    async def _redacts_question_secrets(
        self, chat: ChatAgentRunner, agent_id: UUID, data: dict[str, Any]
    ) -> bool:
        """Whether this turn's agent clears secrets from what the person writes.

        A frame or an agent the run will refuse clears nothing here: the run refuses
        it once the turn is kept, and nothing reaches the model.
        """
        try:
            return await chat.turn_redacts_question_secrets(
                user=self.user,
                organization_id=self.organization_id,
                agent_id=agent_id,
                environment_id=requested_environment_id(data),
                draft=requested_testing(data).draft,
            )
        except AppException:
            return False

    async def _answering_redacts(self, agent_id: UUID, data: dict[str, Any]) -> bool:
        """Whether an agent handed the turn clears secrets from the person's answers."""
        async with get_db_context() as db:
            return await self._redacts_question_secrets(ChatAgentRunner(db), agent_id, data)

    async def process_message(self, data: dict[str, Any]) -> None:
        """Process one user turn: persist input, run the agent, stream events, persist output."""
        self._outcome = None
        self._turn_redacts = False
        user_message = data.get("message", "")
        file_ids = data.get("file_ids", [])
        quoted_excerpt = _wire_text(data.get("quoted_excerpt"))
        if quoted_excerpt is not None and len(quoted_excerpt) > QUOTED_EXCERPT_MAX_CHARS:
            await self._emit(
                "error",
                {"message": f"Quoted text must be at most {QUOTED_EXCERPT_MAX_CHARS} characters"},
            )
            return
        retry_of = _wire_text(data.get("retry_of"))
        if "retry_of" in data and (
            retry_of is None
            or not isinstance(user_message, str)
            or not isinstance(file_ids, list)
            or not all(isinstance(item, str) for item in file_ids)
        ):
            await self._emit("error", {"message": "Invalid retry request"})
            return

        if not user_message and not file_ids:
            await self._emit("error", {"message": "Empty message"})
            return
        # In a room only an agent named with `@` answers (#3902). The test panel
        # and the setup reply belong to a person's own chat, so neither runs here.
        try:
            in_room = await self._turn_in_room(data)
        except BadRequestError as exc:
            await self._emit("error", {"message": exc.message})
            return
        self._turn_room = in_room
        if in_room and data.get("local") is not None:
            await self._emit("error", {"message": "Rooms cannot use a personal computer"})
            return
        if in_room and requested_testing(data).test:
            await self._emit("error", {"message": "Test an agent in its own chat"})
            return
        # Refused before the user turn is persisted: a message nothing will
        # answer does not belong in the transcript.
        try:
            agent_id = requested_agent_id(data)
            model_profile_id = requested_model_profile_id(data)
        except AppException as exc:
            await self._emit("error", {"message": exc.message})
            return
        ctx: Principal | None = None
        setup_agent = None
        # Whether the setup reply may offer the person the connection choices.
        setup_connects = False
        if (
            data.get("allow_setup_reply") is True
            and not requested_testing(data).test
            and not in_room
        ):
            try:
                async with get_db_context() as db:
                    ctx = await self._chat_context(db)
                    setup_agent = await ShippedAgentService(db).setup_candidate(ctx, agent_id)
                    if setup_agent is not None:
                        default = await OnboardingService(db).member_chat_model(ctx, setup_agent)
                        model_profile_id = default or model_profile_id
                    if setup_agent is not None and model_profile_id is not None:
                        agent_id = setup_agent.id
                        if await AgentRegistryService(db).publish_starter_for_model(
                            ctx, agent_id, model_profile_id
                        ):
                            setup_agent = None
                    if setup_agent is not None:
                        setup_connects = ShippedAgentService.may_connect_model(ctx, setup_agent)
            except AppException as exc:
                await self._emit("error", {"message": exc.message})
                return
        if setup_agent is not None:
            agent_id = setup_agent.id
        if agent_id is None:
            await self._refuse_without_an_agent(ctx)
            return
        # What the person pointed at with `@`, resolved as them against what the
        # agent can reach (#2189). The teammates named among them are a note for
        # those people (#3746): shown in the transcript and told about once the
        # turn is written, never put in front of the model. An agent named as a
        # participant is who answers: the first one now, the rest after it.
        try:
            mention_refs = requested_mentions(data)
            page_note = requested_page_note(data)
            people_refs = [ref for ref in mention_refs if ref.kind == "member"]
            named_ids = list(
                dict.fromkeys(
                    _participant_id(ref) for ref in mention_refs if ref.kind == "participant"
                )
            )
            agent_refs = [ref for ref in mention_refs if ref.kind not in ("member", "participant")]
            mentioned: list[Mentionable] = []
            mention_note: str | None = None
            also_named: list[Participant] = []
            participant_agent_ids: list[UUID] = []
            if in_room and not named_ids:
                # A reply in an agent's thread asks that agent unnamed; any
                # other turn in a room names who it asks.
                thread_agent = await self._thread_agent(data)
                if thread_agent is None:
                    raise BadRequestError(
                        message="Name an agent with @ to ask it in a room",
                        details={"mentions": "participant"},
                    )
                agent_id = thread_agent
            if named_ids and (setup_agent is not None or requested_testing(data).test):
                raise BadRequestError(
                    message="Other agents can be brought into a chat, not into a test run",
                    details={"mentions": "participant"},
                )
            if setup_agent is None and not requested_testing(data).test:
                if named_ids:
                    agent_id = named_ids[0]
                async with get_db_context() as db:
                    admitted = await ChatParticipantService(db).admit(
                        user_id=self.user.id,
                        organization_id=self.organization_id,
                        agent_ids=[agent_id, *named_ids],
                    )
                by_id = {agent.id: agent for agent in admitted}
                participant_agent_ids = list(by_id)
                mentioned = [_participant_chip(by_id[named]) for named in named_ids]
                also_named = [_participant(by_id[named]) for named in named_ids[1:]]
            if agent_refs and setup_agent is None:
                async with get_db_context() as db:
                    resolved = await ChatAgentRunner(db).mentions(
                        user=self.user,
                        organization_id=self.organization_id,
                        agent_id=agent_id,
                        refs=agent_refs,
                        # The test panel's draft, so a mention resolves against
                        # what that run reaches rather than the published version.
                        draft=requested_testing(data).draft,
                    )
                mentioned.extend(resolved.mentions)
                mention_note = resolved.note
            if people_refs:
                async with get_db_context() as db:
                    mentioned = [
                        *mentioned,
                        *await ConversationMentionService(db).people(
                            self.organization_id, people_refs
                        ),
                    ]
        except AppException as exc:
            await send_event(self.websocket, "error", {"message": exc.message})
            return
        # `conversation_id: null` is the console's new chat, and it starts one. The
        # session used to read it as "no id given" and carry on in the conversation
        # this socket had open, so after New chat - or after deleting the open
        # conversation - the next message was written into the old thread, or
        # refused because that thread no longer existed. A frame without the key
        # still continues the session's conversation.
        if "conversation_id" in data and data["conversation_id"] is None:
            self.current_conversation_id = None
        try:
            async with get_db_context() as db:
                chat = ChatAgentRunner(db)
                await chat.refuse_system_agent(
                    user=self.user, organization_id=self.organization_id, agent_id=agent_id
                )
                # The setup card answers the turn without running the agent.
                redacts = setup_agent is None and await self._redacts_question_secrets(
                    chat, agent_id, data
                )
        except AppException as exc:
            await send_event(self.websocket, "error", {"message": exc.message})
            return
        self._turn_redacts = redacts
        if redacts and isinstance(user_message, str):
            # Before anything stores, echoes, traces or answers it.
            user_message = scrubbed(user_message)
        try:
            prompt = await persist_user_turn(
                self.user,
                user_message,
                file_ids,
                requested_conversation_id=data.get("conversation_id"),
                current_conversation_id=self.current_conversation_id,
                organization_id=self.organization_id,
                client_message_id=data.get("client_message_id"),
                # Read only when the turn starts a conversation: a chat is in
                # the project it was started in, and stays there.
                project_id=_wire_text(data.get("project_id")),
                # The message this turn answers, where the person replied to one.
                reply_to=_wire_text(data.get("reply_to")),
                quoted_excerpt=quoted_excerpt,
                mentions=mentioned,
                participant_agent_ids=participant_agent_ids,
                retry_of=retry_of,
            )
        except AppException as e:
            # Every refusal the write can raise, not only the cross-org one:
            # an archived conversation and an id that is not a UUID reach here
            # too, and both used to be logged inside `persist_user_turn` and
            # answered as though the turn had been recorded.
            await self._emit("error", {"message": e.message})
            return
        self.current_conversation_id = prompt.conversation_id
        self._question_detached = False
        if prompt.newly_created and self.current_conversation_id:
            await self._emit(
                "conversation_created",
                {"conversation_id": self.current_conversation_id},
            )
        if (
            retry_of is None
            and people_refs
            and prompt.message_id is not None
            and self.current_conversation_id
        ):
            await self._tell_mentioned(
                UUID(self.current_conversation_id),
                prompt.message_id,
                user_message if isinstance(user_message, str) else "",
                people_refs,
            )
        if (
            prompt.newly_created
            and self.current_conversation_id
            and self._admission_stack is not None
        ):
            from app.services.conversation_turns import claim

            await self._admission_stack.enter_async_context(
                claim(UUID(self.current_conversation_id), background=False)
            )
        if setup_agent is not None:
            await self._emit(
                "user_prompt",
                {
                    "content": user_message,
                    "message_id": None if prompt.message_id is None else str(prompt.message_id),
                },
            )
            await self._reply_with_model_setup(agent_id, setup_agent.name, connects=setup_connects)
            return
        # In a room the answer is a reply: in the thread it was asked in, which the
        # agent reads (#3902), or under a question asked outside one. A chat's reply
        # is a quote and changes neither.
        thread = None
        if in_room:
            thread = prompt.message_id if prompt.reply is None else prompt.reply.message_id
        answered = await self._answer(
            data,
            agent_id=agent_id,
            prompt=prompt,
            user_message=user_message,
            notes=(mention_note, page_note),
            file_ids=file_ids,
            model_profile_id=model_profile_id,
            handover=None,
            handovers_left=MAX_HANDOVERS,
            thread=thread,
        )
        # The other agents the message names answer after the first, in order,
        # and any of them may pass the turn on - a few times per message at most.
        named = [Handover(to=participant) for participant in also_named]
        handovers_left = MAX_HANDOVERS
        while answered.finished:
            handover = answered.passed
            if handover is not None:
                # A named agent the turn was passed to has had its say: it is
                # not run a second time for the same message.
                named = [n for n in named if n.to.agent_id != handover.to.agent_id]
                handovers_left -= 1
            elif named:
                handover = named.pop(0)
            else:
                break
            # Each agent clears secrets from the answers it is given by its own
            # guardrail, not by the one that answered first.
            self._turn_redacts = await self._answering_redacts(handover.to.agent_id, data)
            answered = await self._answer(
                data,
                agent_id=handover.to.agent_id,
                prompt=prompt,
                user_message=user_message,
                file_ids=file_ids,
                model_profile_id=model_profile_id,
                handover=handover,
                handovers_left=handovers_left,
                thread=thread,
            )

    async def _answer(
        self,
        data: dict[str, Any],
        *,
        agent_id: UUID,
        prompt: PersistedPrompt,
        user_message: str,
        file_ids: list[Any],
        model_profile_id: UUID | None,
        handover: Handover | None,
        handovers_left: int,
        thread: UUID | None = None,
        notes: tuple[str | None, ...] = (),
    ) -> _Answered:
        """Run one agent's answer to the thread, streamed and written down.

        The person's message has its first answer from the agent they chose. A
        `handover` is a further answer to the same message - an agent another
        passed the turn to, or another the person named - which reads the thread
        as it stands and is announced with `turn_passed` instead of the prompt.
        `handovers_left` is how many more the message may still have; at none the
        agent is not offered `pass_turn`. `thread` is the room's thread the message
        was asked in: what the agent reads, and where its answer is written.
        """
        collected_tool_calls: list[dict[str, Any]] = []
        # Everything the model produces, in the order it produces it - the text,
        # the reasoning and where the tool calls sat between them. It is what gets
        # stored, so a reloaded conversation is the one somebody watched rather
        # than a reconstruction of it; see `chat_timeline.TurnTimeline`.
        #
        # It also holds what the model has said so far, for every turn that does
        # not end with an answer: one that failed, was stopped or lost its socket,
        # and one that parked on an approval. `turn.output` is the answer where
        # there is one and empty where there is not; nothing can tell in advance
        # which path a turn is on, and the alternative is throwing away a
        # half-written answer on exactly the runs somebody opens afterwards.
        timeline = TurnTimeline()
        self._current_timeline = timeline

        # What others in the room added, as the model and the transcript read it,
        # each with the words its author's own tab is waiting to see delivered.
        from_room: dict[str, str] = {}

        async def steered(text: str, by: ChatPerson | None) -> None:
            sender = by or ChatPerson.of(self.user)
            said = None if by is None else from_room.get(text)
            # Where it reached the model is where the transcript shows it.
            timeline.add_steer(
                said or text, author=sender.user_id, name=_one_line(sender.name) if said else None
            )
            await self._emit(
                "steer_applied",
                {
                    "text": text,
                    **({"said": said} if said else {}),
                    "sender": sender.model_dump(mode="json"),
                },
            )

        steering = SteeringInbox(on_applied=steered)
        self._steering = steering

        def room_note(note: str) -> None:
            try:
                added = _RoomNote.model_validate_json(note)
            except ValidationError:
                # Left by an API process of another version. Its author's tab still holds it.
                return
            labelled = from_the_room(_one_line(added.sender.name), added.text)
            from_room[labelled] = added.text
            steering.add(labelled, by=added.sender)

        visual_reports = VisualReports(send_images=self._visual_images)
        self._visual_reports = visual_reports
        opened: list[OpenedRun] = []

        def remember_run(run: OpenedRun) -> None:
            opened.append(run)
            if self._live_turn is not None:
                self._live_turn.run_id = run.run_id

        self._turn_agent_id = agent_id
        self._turn_runs = opened
        # Whether the assistant turn reached the database. Read by the `finally`,
        # which exists for the paths where `turn` was never assigned and so
        # cannot be consulted.
        answered = False
        finished_run_id: str | None = None

        # Declared above the `try` because the `finally` reads all five, and a
        # failure inside it - the history, the attachment lookup - must not turn
        # a lost answer into a `NameError`.
        try:
            local_target = requested_local(data)
            if local_target is not None and local_target.folder is not None:
                timeline.file_source = LocalMessageFileSource(id=uuid4())
            elif self.current_conversation_id is not None:
                timeline.file_source = ConversationMessageFileSource(
                    id=UUID(self.current_conversation_id)
                )
            source_wire = (
                timeline.file_source.model_dump(mode="json")
                if timeline.file_source is not None
                else None
            )
            if self.current_conversation_id is not None:
                self._live = self.current_conversation_id
                self._live_turn = await live_turn.begin(
                    self._live, owner=self._turn_owner(in_room=self._turn_room)
                )
                if self._live_turn is not None and self._turn_room:
                    self._live_turn.hear = room_note
                await self._enter_room(self._live)
                if self._live_turn is not None and handover is not None:
                    await live_turn.publish(
                        self._live_turn,
                        "turn_passed",
                        _handover_frame(self._live, handover, prompt, thread),
                    )
                elif self._live_turn is not None:
                    # Who asked, and what: the others in the room follow this turn
                    # from its trace, and have no other way to see the question.
                    await live_turn.publish(
                        self._live_turn,
                        "turn_prompt",
                        {
                            "conversation_id": self._live,
                            "message_id": None
                            if prompt.message_id is None
                            else str(prompt.message_id),
                            "content": user_message,
                            "client_message_id": data.get("client_message_id"),
                            **({"in_room": True} if self._turn_room else {}),
                            "files": [file.model_dump(mode="json") for file in prompt.room_files],
                            "mentions": [
                                {"kind": item.kind, "id": item.id, "name": item.name}
                                for item in prompt.room_mentions
                            ],
                            "sender": ChatPerson.of(self.user).model_dump(mode="json"),
                            # The message it answers: "yes, do that" means nothing to
                            # a teammate without the quote above it.
                            "reply_to": None
                            if prompt.reply is None
                            else prompt.reply.model_dump(mode="json"),
                            # Which agent answers, so a follower draws its face and name
                            # on the answer from the first word rather than at the end.
                            "agent_id": str(agent_id),
                            "file_source": source_wire,
                        },
                    )
                await chat_room.turn_begun(self._live, self.user.id)
            if handover is not None:
                await self._emit(
                    "turn_passed",
                    _handover_frame(self.current_conversation_id, handover, prompt, thread),
                )
            else:
                await self._emit(
                    "user_prompt",
                    {
                        "content": user_message,
                        "file_source": source_wire,
                        "message_id": None if prompt.message_id is None else str(prompt.message_id),
                    },
                )

            # One session for the whole turn: the history and the files it is
            # given, the run row, the approvals it parks and the cost it books.
            # The two reads had a transaction each before, ahead of the first
            # token for nothing (#2248). `finish` writes back to the row
            # `prepare` opened.
            async with get_db_context() as db:
                question = prompt.for_model or user_message
                # A room may have lost a member since the previous answer. Lock
                # before reading the new posts and hold through run admission.
                if self._turn_room and self.current_conversation_id is not None:
                    conversations = ConversationService(db)
                    room = await conversations.get_conversation(
                        UUID(self.current_conversation_id),
                        organization_id=self.organization_id,
                        user_id=self.user.id,
                        for_write=True,
                        turn=True,
                        include_favourite=False,
                    )
                    quote = prompt.reply
                    if (
                        prompt.message_id is not None
                        and quote is not None
                        and (quote.passage or (quote.quoted is not None and quote.quoted.passage))
                    ):
                        # Withdrawal clears the excerpt on the saved reply under this lock.
                        message = await conversations.get_message(prompt.message_id)
                        question = await conversations.model_text(message, room)
                model_input = (
                    "\n\n".join([question, *(note for note in notes if note is not None)])
                    if handover is None
                    else _handover_prompt(handover, question=question if self._turn_room else None)
                )
                model_history = await self._history(
                    db,
                    prompt.message_id if handover is None or self._turn_room else None,
                    agent_id,
                    thread_root_id=thread,
                )
                # The files, not a prompt built from them. Where an attachment
                # goes depends on whether the agent has a workspace, and only
                # `prepare` knows that - so the routing happens one layer down.
                # `prompt.message_id` may be None when `persist_user_turn`
                # swallowed a transient write failure so the turn could still run.
                # The load path keeps the caller's still-unlinked uploads in that
                # case (a None message matches unlinked rows), so a lost prompt row
                # does not silently drop the files the user submitted and paid for
                # (#1654 review). An agent handed the turn gets them too: it
                # reads the thread as text, which only names a picture, and the
                # person asked every agent they named about the same file.
                attachments = (
                    await self._attached_files(
                        db, prompt.message_id, file_ids, retry=bool(data.get("retry_of"))
                    )
                    if file_ids
                    else []
                )
                passing = await self._passing(db, agent_id, data, handovers_left)
                polling = RoomPollTool() if self._turn_room else None

                frames = RunFrames(
                    emit=self._frame,
                    timeline=timeline,
                    tool_calls=collected_tool_calls,
                    prompt=user_message if handover is None else model_input,
                    draft_tools=lambda: opened[0].draft_tools if opened else (),
                )

                turn = await ChatAgentRunner(db).run(
                    user=self.user,
                    organization_id=self.organization_id,
                    agent_id=agent_id,
                    user_input=model_input,
                    message_history=model_history,
                    attachments=attachments,
                    conversation_id=(
                        UUID(self.current_conversation_id) if self.current_conversation_id else None
                    ),
                    room_prompt_id=prompt.message_id if self._turn_room else None,
                    prompt_message_id=prompt.message_id
                    if handover is None and not data.get("retry_of")
                    else None,
                    ask_user=self._ask_one,
                    ask_questions=self._ask_questions,
                    runtime_questions=self._runtime_questions,
                    stream=frames.drive,
                    on_run_open=remember_run,
                    subagent_events=self._subagent_event,
                    on_compaction=self._compaction_event,
                    browser_events=self._browser_event,
                    on_sandbox_wait=self._sandbox_wait_event,
                    on_personal_gaps=self._personal_gaps_event,
                    on_unavailable_skills=self._unavailable_skills_event,
                    request_connection=self._request_connection,
                    request_computer_access=None
                    if self._turn_room
                    else self._request_computer_access,
                    # The chat may run a published agent on another of the
                    # organization's models. Only the model changes; the run
                    # records which one, and the budget is the agent's.
                    # The model the person chose is for the agent they chose; one
                    # handed the turn answers on its own.
                    model_profile_id=model_profile_id if handover is None else None,
                    environment_id=requested_environment_id(data),
                    # How much this session wants to be asked. Validated inside
                    # `prepare` against the caller's `approvals:decide` and the
                    # organization's ceiling, and *refused* there rather than
                    # downgraded (#925).
                    approval_mode=requested_approval_mode(data),
                    local=local_target,
                    project_execution_target=requested_project_execution_target(data),
                    person_time_zone=requested_time_zone(data),
                    # The Builder's test panel: the draft, or a version, marked
                    # as a test either way (#2074).
                    testing=requested_testing(data),
                    steering=steering,
                    visual_reports=visual_reports,
                    pass_turn=passing,
                    room_poll=polling,
                )
            # `turn.output` is what the run *ended* with; a turn that parked ended
            # with nothing, so its words are on the timeline (#509).
            output = turn.output or timeline.text
            model_label = turn.model_label
            agent_version_id = turn.agent_version_id

            assistant_msg_id: str | None = None
            if self.current_conversation_id:
                assistant_msg_id = await persist_assistant_turn(
                    self.current_conversation_id,
                    output,
                    model_label,
                    collected_tool_calls,
                    organization_id=self.organization_id,
                    thinking=timeline.thinking,
                    parts=timeline.stored(),
                    agent_id=agent_id,
                    agent_version_id=agent_version_id,
                    usage=turn.usage,
                    run_id=turn.run_id,
                    # Stored as `awaiting_approval`, so reloading the page keeps
                    # saying the step is waiting on a person (#601). The frame
                    # below carries the same calls to whoever is watching live.
                    parked_tool_call_ids={parked.tool_call_id for parked in turn.parked}
                    | set(turn.questions),
                    question_tool_call_ids=turn.questions,
                    mcp_origins=turn.mcp_origins,
                    draft_tools=turn.draft_tools,
                    impersonated=turn.impersonated,
                    reply_to_message_id=thread,
                )
                # The save was attempted, so `finally` must not retry an uncertain
                # write. A failure is reported below, before the turn completes.
                answered = True
                if assistant_msg_id is not None and polling is not None and polling.asked:
                    async with get_db_context() as db:
                        await RoomActivityService(db).attach_poll(
                            UUID(assistant_msg_id), polling.asked, asked_by=self.user.id
                        )
                if assistant_msg_id is not None:
                    await self._remember_context(turn, through_message_id=assistant_msg_id)
                if turn.run_id is not None and not turn.parked and not turn.questions:
                    # Only an answer that is there to come back to. A write that
                    # failed returns no id, and "answered while you were away"
                    # would link to a conversation ending in the question.
                    self._outcome = _Outcome(
                        turn.run_id, agent_id, None if assistant_msg_id else _ANSWER_NOT_SAVED
                    )

            if assistant_msg_id:
                await self._emit(
                    "message_saved",
                    {
                        "message_id": assistant_msg_id,
                        "conversation_id": self.current_conversation_id,
                    },
                )

            # Before `complete`, so a client that draws the panel has it while the
            # turn is still on screen. The queue and the email carry the same rows;
            # this is a shortcut for whoever is already looking at the tab.
            if turn.parked:
                async with get_db_context() as db:
                    decider = await self._chat_context(db)
                    own_accounts = any(
                        parked.own_account for parked in turn.parked
                    ) and await ApprovalService(db).own_accounts_answerable(decider.organization_id)
                approval = {
                    "run_id": str(turn.run_id),
                    "action_requests": [
                        {
                            "id": str(parked.approval_id),
                            "tool_call_id": parked.tool_call_id,
                            "tool_name": parked.tool_name,
                            "subagent_name": parked.subagent,
                            "subagent_agent_id": (
                                None
                                if parked.subagent_agent_id is None
                                else str(parked.subagent_agent_id)
                            ),
                            "can_remember": turn.agent_version_id is not None
                            and parked.subagent is None
                            and not parked.always_asks,
                            "args": parked.tool_args,
                            "capability_tool_id": parked.capability_tool_id,
                            "context": parked.context,
                            "account": parked.account,
                            "always_asks": parked.always_asks,
                            "platform_call": parked.platform_call,
                            "may_decide": may_decide(
                                decider,
                                always_asks=parked.always_asks,
                                platform_call=parked.platform_call,
                                person_may_answer=parked.own_account and own_accounts,
                                person_id=self.user.id,
                            ),
                            "may_approve": may_approve(
                                decider,
                                tool_id=parked.tool_name,
                                always_asks=parked.always_asks,
                                platform_call=parked.platform_call,
                                person_may_answer=parked.own_account and own_accounts,
                                person_id=self.user.id,
                                content_hidden=False,
                            ),
                        }
                        for parked in turn.parked
                    ],
                    # Editing a parked call is not offered: the arguments were
                    # already recorded on the row the approver is deciding
                    # about, and letting the chat rewrite them would mean
                    # approving something other than what was asked.
                    "review_configs": [
                        {"tool_name": parked.tool_name, "allow_edit": False}
                        for parked in turn.parked
                    ],
                }
                # `may_decide` and `may_approve` are the asker's. The rest of a room
                # follows the same turn and reads its own from the run's parked
                # calls, so it is handed the calls without them.
                await self._emit(
                    "tool_approval_required",
                    approval,
                    followed=_undecidable(approval) if self._turn_room else None,
                )

            if turn.questions and not turn.parked and turn.run_id is not None:
                # The run and its waiting steps are committed before this card
                # is offered. Answering through the run's API then works after
                # a reload or from another tab, independently of this socket.
                calls = {call["tool_call_id"]: call for call in collected_tool_calls}
                await self._emit(
                    "user_question_required",
                    {
                        "run_id": str(turn.run_id),
                        "questions": [
                            {
                                "tool_call_id": call_id,
                                "questions": wire_questions(
                                    question_request(
                                        ToolCallPart(
                                            calls[call_id]["tool_name"],
                                            calls[call_id]["args"],
                                            tool_call_id=call_id,
                                        )
                                    )
                                ),
                            }
                            for call_id in turn.questions
                        ],
                    },
                )

            if self.current_conversation_id and assistant_msg_id is None:
                # Keep completion (and its usage) after the notice: the client
                # still needs to finish the streamed reply and any approval card.
                await self._emit(
                    "error", {"message": _UNSAVED_REPLY_NOTICE, "code": "message_save_failed"}
                )

            if turn.run_id is not None and not (turn.parked or turn.questions):
                finished_run_id = str(turn.run_id)
            await self._emit(
                "complete",
                {
                    "conversation_id": self.current_conversation_id,
                    "run_id": finished_run_id,
                    # What the turn cost, on the frame that says it is over.
                    # Its own event would be one the client could receive after
                    # `complete` and draw against the next turn.
                    "usage": usage_frame(turn.usage),
                },
            )
            # Only a turn that ended with an answer goes on to another agent: one
            # waiting on the person is theirs to continue.
            finished = assistant_msg_id is not None and not turn.parked and not turn.questions
            return _Answered(
                finished=finished,
                passed=None if passing is None or not finished else passing.passed,
            )
        except asyncio.CancelledError:
            self._cancelled_turn = await self._cancelled_turn_outcome(opened)
            _stopped, finished_run_id = self._cancelled_turn
            raise
        except WebSocketDisconnect:
            raise
        except (AppException, BudgetExceeded, GuardrailBlocked, ToolLoopStopped) as exc:
            # A refusal - an agent that is unpublished, archived, or not theirs
            # to see - a budget stop, and a guardrail block are the platform
            # working, not a crash. The client is told plainly; nothing answers
            # in the named agent's place.
            logger.info("Agent turn refused: %s", exc)
            await self._emit(
                "error", _refusal(exc) if isinstance(exc, AppException) else {"message": str(exc)}
            )
            if opened:
                self._outcome = _Outcome(opened[0].run_id, agent_id, str(exc))
        except Exception as exc:
            logger.exception("Error processing agent request")
            await self._emit("error", _failure_frame(exc))
            if opened:
                self._outcome = _Outcome(opened[0].run_id, agent_id, _turn_failed(exc))
        finally:
            try:
                # Before the trace ends: its end is what tells the others in the
                # room to re-read the transcript, which must already hold this.
                if not answered:
                    await self._persist_partial_turn(
                        opened,
                        agent_id=agent_id,
                        output=timeline.text,
                        tool_calls=collected_tool_calls,
                        thinking=timeline.thinking,
                        parts=timeline.stored(),
                        thread=thread,
                    )
            finally:
                stopped = self._cancelled_turn is not None and self._cancelled_turn[0]
                await self._end_live_turn(
                    steering, finished_run_id, stopped=stopped, from_room=from_room
                )

        return _Answered(finished=False, passed=None)

    async def _end_live_turn(
        self,
        steering: SteeringInbox,
        finished_run_id: str | None,
        *,
        stopped: bool,
        from_room: Collection[str] = (),
    ) -> None:
        """Close the turn this socket was writing: its trace, and what it held for it."""
        if self._live_turn is not None:
            if stopped:
                await live_turn.end(self._live_turn, run_id=finished_run_id, stopped=True)
            else:
                await live_turn.end(self._live_turn, run_id=finished_run_id)
        self._live = None
        self._live_turn = None
        self._current_timeline = None
        self._steering = None
        self._visual_reports = None
        # Another member's late note is theirs to send again; their own tab still holds it.
        late = [text for text in steering.unapplied() if text not in from_room]
        if late:
            # Sent after the agent's last request, so no request carried them.
            # Handed back rather than dropped: the client sends them as the
            # next message.
            with contextlib.suppress(Exception):
                await self._emit("steer_unapplied", {"texts": late})

    async def _tell_the_absent(self, outcome: _Outcome | None) -> None:
        """Notify the person a turn ended without, in the inbox and by email (#2108).

        Nothing when the turn ended with nothing to say - refused before its run
        existed, or parked waiting on somebody - or outside a conversation.
        """
        if outcome is None or self.current_conversation_id is None:
            return
        async with get_db_context() as db:
            run = await agent_run_repo.get_run(
                db, outcome.run_id, organization_id=self.organization_id
            )
            agent = await agent_repo.get(db, outcome.agent_id, organization_id=self.organization_id)
            if run is None or agent is None:  # pragma: no cover - the turn just wrote both
                return
            await NotificationService(db).answered_while_away(
                run,
                agent=agent,
                conversation_id=UUID(self.current_conversation_id),
                error=outcome.error,
            )

    async def _persist_partial_turn(
        self,
        opened: list[OpenedRun],
        *,
        agent_id: UUID,
        output: str,
        tool_calls: list[dict[str, Any]],
        thinking: str | None,
        parts: list[MessagePart] | None,
        thread: UUID | None = None,
    ) -> None:
        """Keep what the agent produced on a turn that did not finish.

        A run that failed, hit its budget, was stopped or lost its socket never
        returns a `ChatTurn`, so the write on the success path is skipped and
        everything the model had already streamed was discarded - leaving the run
        in history pointing at a transcript with the question and nothing else.
        That is the run somebody opens.

        Written from the collectors rather than from a result, because there is no
        result: this is the text that reached the client. `usage` is deliberately
        absent - the accounting is on the run row, written by `finish`, and a
        partial figure invented here would disagree with it.

        Nothing is written when nothing was produced. A turn refused before its
        run existed - an unpublished agent, a membership revoked mid-session - has
        an empty `opened` and no output, and a blank assistant message would read
        as the agent having answered with silence.

        A stored timeline counts as produced content: a turn that only asked a
        question and was then stopped before answering has no `output` and no
        tool call, but its `ask_user` part is the whole of what happened and has
        no column to fall back to - so leaving it out of this guard loses it on
        reload (#502).
        """
        if not opened or not (output or tool_calls or parts):
            return
        run = opened[0]
        if self.current_conversation_id is None:
            return
        assistant_msg_id = await persist_assistant_turn(
            self.current_conversation_id,
            output,
            run.model_label,
            tool_calls,
            organization_id=self.organization_id,
            thinking=thinking,
            parts=parts,
            agent_id=agent_id,
            agent_version_id=run.agent_version_id,
            run_id=run.run_id,
            mcp_origins=run.mcp_origins,
            draft_tools=run.draft_tools,
            impersonated=run.impersonated,
            reply_to_message_id=thread,
        )
        if assistant_msg_id is None:
            await self._emit(
                "error", {"message": _UNSAVED_REPLY_NOTICE, "code": "message_save_failed"}
            )
        else:
            await self._emit(
                "message_saved",
                {"message_id": assistant_msg_id, "conversation_id": self.current_conversation_id},
            )

    async def _ask_one(self, question: str, options: list[str]) -> str:
        """Put one question to the client and return the answer as a string.

        The shape `AgentDeps.ask_user` promises, and what a delegate's `ask_parent`
        calls. It adapts the one-question protocol to this surface's batch channel -
        a list of one - so the WebSocket keeps a single wire format for one question
        and several, and the delegate reads back the rendered answer.

        **Which delegate asked is read here and nowhere else.** `ask_parent` hands
        over the question and nothing else, but the delegation's state is bound for
        the duration of the delegation - so it is bound in this call, made from
        inside it, and unbound again by the time the answer comes back on the
        receive loop. `None` is the main agent asking the question itself (#1042).
        """
        item = QuestionItem(
            question=question, options=[QuestionChoice(label=option) for option in options]
        )
        asked_by = asking_delegate()
        # **Under the lock, with the round it belongs to.** The frame handler
        # records the answered pair onto the turn's timeline the moment the
        # answer arrives (#502), reading whichever question is marked open - so
        # marking one outside the lock let a second delegate reaching here while
        # the first was still waiting overwrite both fields, and the first
        # delegate's answer was then persisted as the second's question, asked by
        # the second's name. The lock already held the wire round; it holds what
        # names it now too.
        async with self._ask_lock:
            self._pending_questions = [question]
            self._pending_asked_by = asked_by
            try:
                answers = await self._send_and_wait([item.model_dump()])
            finally:
                self._pending_questions = None
                self._pending_asked_by = None
        return render_answer(answers[0] if answers else None)

    async def _runtime_questions(self, request: RuntimeQuestionRequest) -> RuntimeQuestionResponse:
        """Answer a native process live; parking would strand its pending RPC."""
        async with self._ask_lock:
            self._pending_questions = [question.question for question in request.questions]
            self._pending_asked_by = await _runtime_label(request.runtime_name)
            runtime_id = uuid4().hex
            self._runtime_question_id = runtime_id
            self._runtime_request = request
            try:
                raw = await self._send_and_wait(
                    [
                        question.model_dump(exclude={"id"}, exclude_none=True)
                        for question in request.questions
                    ]
                )
            finally:
                self._pending_questions = None
                self._pending_asked_by = None
                self._runtime_question_id = None
                self._runtime_request = None
                with anyio.move_on_after(2, shield=True):
                    await self._emit("runtime_question_closed", {"runtime_question_id": runtime_id})
        return normalize_runtime_answers(request, raw)

    async def _ask_questions(self, request: AskUserRequest) -> AskUserResponse:
        """Park the run's own questions; answer a delegate's card live.

        A main-agent question belongs to the persisted run, so losing this
        socket cannot strand it. A delegate cannot park on its own question and
        continues to use the live channel shared with `ask_parent`.
        """
        asked_by = asking_delegate()
        if asked_by is None:
            return await park_the_question(request)
        async with self._ask_lock:
            self._pending_questions = [question.question for question in request.questions]
            self._pending_asked_by = asked_by
            try:
                answers = await self._send_and_wait(wire_questions(request))
            finally:
                self._pending_questions = None
                self._pending_asked_by = None
        return answers_to_response(request, answers)

    async def _ask_user(self, questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Pause the run: ask the client questions and block until they answer.

        Emits an `ask_user` event with the whole batch, then awaits a future the
        frame dispatcher completes when the matching `ask_user_response` arrives.
        The client returns a list of answers parallel to the questions.

        Held under `_ask_lock` so a second round - another delegate's question -
        waits for this one's answer rather than overwriting its future.
        """
        async with self._ask_lock:
            return await self._send_and_wait(questions)

    async def _send_and_wait(self, questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """One round on the wire, with `_ask_lock` already held by the caller.

        Split from `_ask_user` so `_ask_one` can take the lock itself and mark
        which question is open *inside* it - the attribution has to be
        serialized with the round it names, and a nested acquire would deadlock.
        """
        if self._closed or self._question_detached:
            return []
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[list[dict[str, Any]]] = loop.create_future()
        self._ask_user_future = fut
        try:
            data: dict[str, Any] = {"questions": questions}
            if self._runtime_question_id is not None:
                data["runtime_question_id"] = self._runtime_question_id
            if not await self._emit("ask_user", data):
                return []
            return await fut
        finally:
            self._ask_user_future = None

    async def _request_connection(self, request: ConnectionRequest) -> bool:
        """Pause the run: ask the client to connect a service, and wait for the answer.

        Emits `connect_account`, then awaits the future the frame dispatcher
        completes when `connect_account_response` arrives. A confirmed connection
        returns true. Skipping, leaving the conversation, losing the socket or
        failing to deliver the card returns false. `_ask_lock` keeps prompts from
        overlapping and lets this request check whether the writer is still attached
        after any earlier prompt finishes.
        """
        async with self._ask_lock:
            if self._closed or self._question_detached:
                return False
            waiting: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            self._connect_future = waiting
            try:
                if not await self._emit(
                    "connect_account",
                    {"catalog_key": request.catalog_key, "name": request.name, "gap": request.gap},
                ):
                    return False
                return await waiting
            finally:
                self._connect_future = None

    async def _request_computer_access(self, request: ComputerAccessRequest) -> bool:
        """Pause the run: ask the client where the agent may work, and wait.

        Emits `computer_access`, then awaits `computer_access_response` - `granted`
        true once the person chose a folder or the whole computer in the desktop
        app, false when they declined or the client cannot offer one. A socket
        that goes away answers false.
        """
        async with self._ask_lock:
            if self._closed or self._question_detached:
                return False
            waiting: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            self._computer_future = waiting
            try:
                payload: dict[str, str | bool] = {"reason": request.reason}
                if request.coding:
                    payload["coding"] = True
                if self._turn_agent_id is not None:
                    payload["agent_id"] = str(self._turn_agent_id)
                if not await self._emit("computer_access", payload):
                    return False
                return await waiting
            finally:
                self._computer_future = None

    async def _subagent_event(self, event: SubagentEvent) -> None:
        """Forward one frame from inside a delegation, under the frame's own name.

        The wire `type` *is* the frame's `kind` rather than a name chosen here.
        Two spellings of one frame - the literal in the union and a string in this
        method - is a drift nothing would catch: the client would keep switching on
        a case the server had stopped sending, and a delegation would simply not
        appear. `kind` stays in the payload as well, so the client narrows the
        object it already parsed instead of re-deriving the discriminator from the
        envelope.

        `cost_usd` crosses as the Decimal string Pydantic serialises it to in JSON
        mode - the same shape `usage_report.usage_frame` and every REST surface
        report a cost in, so a delegation's share arrives in the shape the client
        already parses everywhere else (#545).

        Nothing is awaited on the client's behalf: `send_event` answers `False` on
        a closed socket rather than raising, so a background delegation whose
        frames outlive the tab does not take the run down with it.
        """
        await self._emit(event.kind, event.model_dump(mode="json"))

    async def _compaction_event(self, event: CompactionEvent) -> None:
        """Forward one frame from a summary in progress, under the frame's own name.

        The wire `type` *is* the frame's `kind`, for the reason
        :meth:`_subagent_event` gives: two spellings of one frame is a drift
        nothing catches, and the client would keep waiting on a case the server
        had stopped sending.

        Nothing is awaited on the client's behalf - `send_event` answers `False`
        on a closed socket rather than raising, so a tab that went away mid-summary
        does not take the run down with it.
        """
        frame = event.model_dump(mode="json")
        await self._emit(event.kind, frame)

    async def _visual_images(self, tool_call_id: str, images: Mapping[str, str]) -> None:
        """A drawing's images, for the tab about to render it (#2171)."""
        await send_event(
            self.websocket, "visual_images", {"tool_call_id": tool_call_id, "images": dict(images)}
        )

    async def _browser_event(self, event: BrowserEvent) -> bool:
        """Forward one frame from a browse in progress, under the frame's own name.

        The wire `type` *is* the frame's `kind`, for the reason
        :meth:`_subagent_event` gives.

        A `browser_frame` carries a JPEG as a data URL and is the largest thing
        this socket sends. It is still sent one frame at a time and awaited, which
        is deliberate back-pressure: a socket that cannot keep up slows the browse
        rather than growing a queue of screenshots behind it.

        **The answer is returned rather than discarded.** `send_event` reports
        `False` on a closed socket instead of raising, and a detached turn keeps
        running on purpose - so a browse whose reader closed the tab would go on
        capturing and encoding a picture per step for nobody. Handing the `False`
        back is what lets the loop stop taking them and carry on browsing.

        Returns:
            Whether the frame reached the client.
        """
        return await self._emit(event.kind, event.model_dump(mode="json"))

    async def _sandbox_wait_event(self, preparing: bool) -> None:
        """Say the run's sandbox is still being opened, and then that it is not (#2222).

        The first session after an update builds the runtime's image on the host,
        minutes in which nothing streams. The console shows a notice above the
        composer from `sandbox_preparing` until `sandbox_ready`, an error or the
        end of the turn.
        """
        await self._emit("sandbox_preparing" if preparing else "sandbox_ready", {})

    async def _personal_gaps_event(self, gaps: list[PersonalServiceGap]) -> None:
        """Say which of the agent's personal services this person cannot reach yet.

        Sent once per turn, before the model answers, so the chat can draw a card
        with the button that connects the account while the agent is still
        saying it cannot. The model is told the same thing in its instructions;
        this is the half a person can click. Not persisted: it is true of this
        person at this moment, and a transcript reopened after they connected
        would be wrong to repeat it.
        """
        frame = {"services": [gap.model_dump(mode="json") for gap in gaps]}
        await self._emit("personal_services_unavailable", frame)

    async def _unavailable_skills_event(self, skills: list[UnavailableSkillNotice]) -> None:
        """Say which of the agent's bound skills this turn could not load.

        Before the model answers, beside the sentence it was briefed to say. Not
        persisted, like the personal gaps: a skill restored or an agent
        republished makes a reopened transcript's copy wrong.
        """
        frame = {"skills": [skill.model_dump(mode="json") for skill in skills]}
        await self._emit("skills_unavailable", frame)

    async def _remember_context(self, turn: ChatTurn, *, through_message_id: str) -> None:
        """Record what this turn learned about the thread's own context.

        Its model-history checkpoint, so the next turn retains tool evidence
        and discovery; and what a request here carries before a single message,
        so the next turn can tell a window with no room for a summary from one
        that works before it has a response of its own to measure.

        After the turn's own rows, never before: what is stored beside the
        history is how far it reaches, and reaching short of the answer would
        replay that answer twice.

        Its own session because the turn's has been committed and closed by the
        time this runs, and its own for a second reason - a failure to record
        either must cost the record, not the answer somebody is reading.
        """
        if turn.history_snapshot is None and turn.overhead_tokens is None:
            return
        # Called from inside the branch that has one, which is also the branch
        # that has just written the rows this is measured against.
        conversation_id = UUID(str(self.current_conversation_id))
        async with get_db_context() as db:
            conversations = ConversationService(db)
            if turn.history_snapshot is not None:
                await conversations.keep_summary(
                    conversation_id,
                    turn.history_snapshot,
                    expected_revision=turn.history_revision,
                    expected_frontier=turn.history_frontier,
                    through_message_id=through_message_id,
                    provenance=turn.history_provenance,
                )
            if turn.overhead_tokens is not None:
                await conversations.keep_overhead(conversation_id, turn.overhead_tokens)

    async def _passing(
        self, db: AsyncSession, agent_id: UUID, data: dict[str, Any], handovers_left: int
    ) -> PassTurn | None:
        """`pass_turn` for this answer, where other agents take part in the chat."""
        if (
            handovers_left <= 0
            or self.current_conversation_id is None
            or requested_testing(data).test
        ):
            return None
        others = await ChatParticipantService(db).others(
            user_id=self.user.id,
            organization_id=self.organization_id,
            conversation_id=UUID(self.current_conversation_id),
            answering=agent_id,
        )
        if not others:
            return None
        agent = await agent_repo.get(db, agent_id, organization_id=self.organization_id)
        return PassTurn(
            participants=others,
            speaker_id=agent_id,
            speaker_name="" if agent is None else agent.name,
        )

    async def _history(
        self,
        db: AsyncSession,
        prompt_message_id: UUID | None,
        agent_id: UUID | None = None,
        *,
        thread_root_id: UUID | None = None,
    ) -> list[ModelMessage]:
        """What has already been said in this thread, without the turn being run.

        **The summary counts as what was said.** Where one has run, the thread
        starts from the history it reduced the older turns to rather than from
        the transcript, which is what stops the next turn buying the same summary
        again (#49) - see `ConversationService.model_history`.

        **Read from the database, not from this session.** It used to be a list on
        the socket, appended to as turns went by and loaded from nowhere - so a
        conversation the socket did not itself produce had no history at all. A
        page reload, a second tab, or a dropped connection was enough: the person
        was looking at the whole thread on screen while the model was handed an
        empty one, and the agent answered the follow-up as though the
        conversation had started with it. Nothing errored, and the symptom reads
        as the agent forgetting rather than as the platform not telling it (#771).

        The prompt is excluded by id because it is already a row by the time this
        runs - `persist_user_turn` writes it before the run so a message nothing
        answers is still in the transcript. Handing it back as history *and* as
        the prompt would ask the model the same question twice.

        Read on the turn's session, like `_attached_files`: a transaction of its
        own was a `BEGIN` and a `COMMIT` ahead of the first token, and the run
        commits before it asks the model anything, so the read holds nothing
        (#2248).

        The repository call carries no tenant predicate, which is safe here for
        one reason only: `current_conversation_id` is what `persist_user_turn`
        resolved a moment ago, and that refuses a conversation belonging to
        another organization before anything is written. The id never arrives
        here as the client sent it. The channel router and the embed session read
        their history unscoped on the same grounds.
        """
        if self.current_conversation_id is None:
            return []
        return await ConversationService(db).model_history(
            UUID(self.current_conversation_id),
            limit=HISTORY_MESSAGES,
            exclude_message_id=prompt_message_id,
            answering_agent_id=agent_id,
            include_transcript_tools=True,
            thread_root_id=thread_root_id,
        )

    async def _attached_files(
        self, db: AsyncSession, message_id: UUID | None, file_ids: list[Any], *, retry: bool = False
    ) -> list[ChatFile]:
        """The rows for the files this turn attached (#1756).

        Read on the turn's session, as `_history` is. Read by id and kept where the row is linked to this turn's message
        or still unlinked: `persist_user_turn` has already linked the frame's ids
        (and enforced ownership, #706), so re-validating them as unlinked would
        reject the turn's own just-linked files - while a file its best-effort
        link left unlinked must still reach the model rather than be dropped.
        """
        rows = await load_turn_attachments(
            db, message_id, [str(file_id) for file_id in file_ids], user_id=self.user.id
        )
        if retry and (
            len(rows) != len(file_ids) or any(row.message_id != message_id for row in rows)
        ):
            raise BadRequestError(message="The original attachments are no longer available")
        return rows

    async def _room_content(
        self, payload: dict[str, object], *, replay: bool = False
    ) -> dict[str, object]:
        """Filter shared quotes and replayed messages for just this socket's reader."""
        quote = payload.get("reply_to")
        inner = quote.get("quoted") if isinstance(quote, dict) else None
        parent = _wire_uuid(quote.get("message_id")) if isinstance(quote, dict) else None
        quoted = _wire_uuid(inner.get("message_id")) if isinstance(inner, dict) else None
        message = _wire_uuid(payload.get("message_id") or payload.get("id")) if replay else None
        ids = {mid for mid in (parent, quoted, message) if mid is not None}
        if not ids:
            return payload
        async with get_db_context() as db:
            hidden = await room_repo.hidden_ids(db, ids, self.user.id)
        if isinstance(quote, dict) and isinstance(inner, dict) and quoted in hidden:
            quote = {**quote, "quoted": {**inner, "excerpt": ""}}
            payload = {**payload, "reply_to": quote}
        if isinstance(quote, dict) and parent in hidden:
            payload = {**payload, "reply_to": {**quote, "excerpt": ""}}
        if message in hidden:
            # Keep the thread and sender, never replay a removed attachment or mention.
            address = {
                "id",
                "message_id",
                "client_message_id",
                "conversation_id",
                "created_at",
                "role",
                "agent_id",
                "sender",
                "reply_to",
            }
            return {
                **{key: value for key, value in payload.items() if key in address},
                "content": "",
                "room_removed": True,
            }
        return payload

    async def _shown(self, kind: str, payload: object) -> object | None:
        """The frame as this socket's person may see it; `None` when they may not see it.

        Room quotes and replayed questions carry the shared text in the trace.
        Each socket still honors the reader's own removals.
        """
        if kind == "turn_prompt" and isinstance(payload, dict) and payload.get("in_room"):
            return await self._room_content(payload, replay=True)
        if kind in {"turn_passed", "background_task_turn"} and isinstance(payload, dict):
            return await self._room_content(payload)
        if (
            kind in DELEGATION_FRAMES
            and isinstance(payload, dict)
            and isinstance(delegating := payload.get("delegation_agent_id"), str)
        ):
            payload = view_delegation_frame(
                kind, payload, may_see_hidden=await self._sees_hidden_calls(delegating)
            )
        if not isinstance(payload, dict) or kind not in HIDDEN_CALL_FRAMES:
            return payload
        agent_id = payload.get("agent_id")
        if not isinstance(agent_id, str) or (
            kind != "run_answer_result" and payload.get("ui_visibility") is None
        ):
            return payload
        return view_frame(kind, payload, may_see_hidden=await self._sees_hidden_calls(agent_id))

    async def _sees_hidden_calls(self, agent_id: str) -> bool:
        """Whether this socket's person sees the agent's hidden calls whole, cached briefly.

        A failed lookup shows the call as everyone else sees it.
        """
        cached = self._sees_hidden.get(agent_id)
        if cached is None or time.monotonic() >= cached[1]:
            try:
                async with get_db_context() as db:
                    sees = await AgentRegistryService(db).may_see_hidden_calls(
                        await self._chat_context(db), UUID(agent_id)
                    )
            except AuthorizationError, NotFoundError, ValueError:
                sees = False
            except SQLAlchemyError:
                logger.exception("hidden_tool_access_read_failed")
                sees = False
            cached = (sees, time.monotonic() + ROOM_READS_FOR_SECONDS)
            self._sees_hidden[agent_id] = cached
        return cached[0]

    async def _send_chat_frame(self, kind: str, payload: object) -> bool:
        shown = await self._shown(kind, payload)
        if shown is None:
            return True
        payload = shown
        accounting = cost_bearing_chat_frame(kind, payload)
        if accounting is None:
            return await send_event(self.websocket, kind, payload)
        try:
            async with get_db_context() as db:
                visible = await ChatCostVisibilityService(db).visible_for_user(
                    organization_id=self.organization_id, user_id=self.user.id
                )
        except NotFoundError:
            visible = False
        except SQLAlchemyError:
            # A failed policy read withholds the financial metadata. It must not
            # disclose spend, or discard an answer already persisted successfully.
            logger.exception("chat_cost_visibility_read_failed")
            visible = False
        return await send_event(
            self.websocket, kind, accounting.data if visible else accounting.redacted()
        )

    async def _emit(self, kind: str, payload: Any, *, followed: Any = None) -> bool:
        """Send one frame to this socket, and keep it for whoever follows the turn.

        Kept even when the socket is gone, which is the point: a person who left
        and came back follows the rest of the turn from another socket. Answers
        whether this socket took it, as `send_event` does. `followed` is what the
        followers are handed instead, where the frame says something true only
        for this socket's person.
        """
        sent = await self._send_chat_frame(kind, payload)
        if self._live_turn is not None:
            await live_turn.publish(
                self._live_turn, kind, payload if followed is None else followed
            )
        return sent

    async def _attach(self, raw: object) -> None:
        """Follow the turn running in a conversation the person may read, from its start.

        The person came back to a conversation whose agent is still answering -
        from another chat, another tab, a reloaded page. The turn's frames so far
        are sent as they were, then the rest as they come, so the answer is drawn
        exactly as it would have been. Nothing happens for a conversation with no
        turn running, one this socket is itself answering, or one they may not
        read - which is answered as nothing rather than as a refusal, so it says
        nothing about a conversation they cannot see.
        """
        await self._stop_following()
        conversation_id = _conversation_id(raw)
        if conversation_id is None:
            self._detach_questions_when_leaving(conversation_id)
            await self._leave_room()
            return
        async with get_db_context() as db:
            try:
                await ConversationService(db).get_conversation(
                    UUID(conversation_id),
                    organization_id=self.organization_id,
                    user_id=self.user.id,
                    include_favourite=False,
                )
            except NotFoundError:
                await self._leave_room()
                return
        self._detach_questions_when_leaving(conversation_id)
        await self._enter_room(conversation_id)
        await self._follow_if_running(conversation_id)

    def _detach_questions_when_leaving(self, conversation_id: str | None) -> None:
        """Skip unanswered cards when the writer leaves the chat that showed them."""
        self._question_detached = conversation_id != self._live
        if self._question_detached:
            pending = self._ask_user_future
            if pending is not None and not pending.done():
                pending.set_result([])
            for waiting in (self._connect_future, self._computer_future):
                if waiting is not None and not waiting.done():
                    waiting.set_result(False)

    async def _follow_if_running(self, conversation_id: str) -> None:
        """Follow the turn being written in the conversation, unless this socket writes it.

        One follower at a time: a turn somebody begins while another is followed
        is taken up when that one ends, by `_follow` itself.
        """
        if (
            self._closed
            or conversation_id == self._live
            or (conversation_id == self.current_conversation_id and self._turn_task is not None)
            or self._following()
        ):
            return
        token = await live_turn.live_token(conversation_id)
        # Asked again past the await: the socket may have closed, this socket
        # begun its own turn there, or another path started a follower meanwhile -
        # two followers would draw the same turn twice.
        if (
            token is None
            or self._closed
            or conversation_id == self._live
            or (conversation_id == self.current_conversation_id and self._turn_task is not None)
            or self._following()
        ):
            return
        if conversation_id != self._room:
            # Left for another conversation, or for none, while asking.
            return
        self._follower = asyncio.create_task(self._follow(conversation_id, token))

    def _following(self) -> bool:
        return self._follower is not None and not self._follower.done()

    async def _enter_room(self, conversation_id: str) -> None:
        """Be one of the people with this conversation open, and hear what happens in it."""
        if self._closed or self._room == conversation_id:
            return
        await self._leave_room()
        self._room = conversation_id
        # Found readable for the last room, not this one.
        self._reads_until = float("-inf")
        await chat_room.join(conversation_id, self.user.id, self._socket)
        if self._closed or self._room != conversation_id:
            # `shutdown` - or another room - came in while joining, and its leave
            # ran before this join landed: undo it rather than stay counted.
            await chat_room.leave(conversation_id, self.user.id, self._socket)
            return
        self._room_task = asyncio.create_task(self._in_room(conversation_id))

    async def _join_call(self, raw: object) -> None:
        """Take part in the voice call of a room this person is in.

        The answer names the browsers already there, and this one offers itself to
        each: only the newcomer offers, so no two offers cross.
        """
        conversation_id = _conversation_id(raw)
        if conversation_id is None or self._closed:
            return
        if self._call is not None and self._call != conversation_id:
            await self._leave_call()
        room_id = UUID(conversation_id)
        try:
            # Before being counted as here: entering shows who else is.
            async with get_db_context() as db:
                await RoomService(db).entered(await self._chat_context(db), room_id)
            # In the room before the call, so nobody's reply is announced before
            # this listens.
            await self._enter_room(conversation_id)
            async with get_db_context() as db:
                ctx = await self._chat_context(db)
                peers = await RoomCallService(db).join(ctx, room_id, self._socket)
                people = await conversation_repo.users_by_id(db, set(peers.values()))
                call = await room_call_repo.live(db, room_id)
                assert call is not None
        except AppException as refused:
            await send_event(
                self.websocket,
                "call_refused",
                {"conversation_id": conversation_id, "message": refused.message},
            )
            return
        self._call = conversation_id
        if self._closed:
            # The tab went while joining, after `shutdown` looked for a call.
            await self._leave_call()
            return
        await chat_room.call_joined(conversation_id, self.user.id, self._socket)
        await send_event(
            self.websocket,
            "call_joined",
            {
                "conversation_id": conversation_id,
                "call_id": str(call.id),
                "peers": [
                    {"peer": peer, "person": ChatPerson.of(people[one]).model_dump(mode="json")}
                    for peer, one in peers.items()
                    if one in people
                ],
                "ice_servers": [
                    server.model_dump(mode="json", exclude_none=True) for server in ice_servers()
                ],
            },
        )

    async def _leave_call(self) -> None:
        """Hang up, whether the person asked to, left the room or lost their place in it."""
        call, self._call = self._call, None
        if call is None:
            return
        async with get_db_context() as db:
            await RoomCallService(db).leave(self.organization_id, UUID(call), self._socket)

    async def _signal_call(self, data: dict[str, Any]) -> None:
        """Pass this browser's connection details to one other in the same call."""
        to, signal = data.get("to"), data.get("signal")
        call = self._call
        if (
            call is None
            or not isinstance(to, str)
            or not isinstance(signal, dict)
            or len(json.dumps(signal)) > CALL_SIGNAL_MAX_CHARS
        ):
            return
        now = time.monotonic()
        if now - self._signals_from >= 60:
            self._signals_from, self._signals_left = now, CALL_SIGNALS_PER_MINUTE
        if self._signals_left <= 0:
            return
        self._signals_left -= 1
        allowed = await self._still_reads(call)
        if self._call != call:
            return
        if not allowed:
            listener = self._room_task
            await self._lose_room_access(call)
            await _cancelled(listener)
            await chat_room.leave(call, self.user.id, self._socket)
            return
        await chat_room.call_signal(call, sender=self._socket, to=to, signal=signal)

    async def _hear_call(self, conversation_id: str, event: dict[str, Any]) -> None:
        """Pass on what the call says to this browser: who came, who went, a peer's details."""
        if event["type"] == chat_room.CALL_SIGNAL:
            await send_event(
                self.websocket,
                chat_room.CALL_SIGNAL,
                {
                    "conversation_id": conversation_id,
                    "from": event.get("sender"),
                    "signal": event.get("signal"),
                },
            )
            return
        by = _wire_uuid(event.get("by"))
        person = None
        if by is not None:
            async with get_db_context() as db:
                person = (await conversation_repo.users_by_id(db, {by})).get(by)
        await send_event(
            self.websocket,
            chat_room.CALL_PEER,
            {
                "conversation_id": conversation_id,
                "peer": event.get("peer"),
                "person": None if person is None else ChatPerson.of(person).model_dump(mode="json"),
            },
        )

    def _concerns_call(self, event: dict[str, Any]) -> bool:
        """Whether an event of the room's call is for this browser: in the call, and not its own."""
        if self._call is None:
            return False
        if event["type"] == chat_room.CALL_SIGNAL:
            return event.get("to") == self._socket
        return event.get("peer") != self._socket

    async def _leave_room(self) -> None:
        await self._leave_call()
        room, task = self._room, self._room_task
        self._room, self._room_task = None, None
        # Wound down before anything else: its heartbeat, cancelled and not
        # awaited, could count this socket back in after the leave below, and its
        # listener, still running, could start a new follower for this room
        # while the old one unwinds.
        await _cancelled(task)
        # A turn followed in the room is the room's: leaving stops drawing it.
        await self._stop_following()
        if room is not None:
            await chat_room.leave(room, self.user.id, self._socket)

    async def _in_room(self, conversation_id: str) -> None:
        """Keep this socket counted as here, and pass on the room's news.

        Who is here goes to the person as a `presence` frame; a turn somebody
        else began is followed like one they came back to, so a teammate's
        question and its answer appear as they are written.

        Access is asked again before each piece of news is passed on: the check
        at `attach` ran once, and a person removed from the organization or the
        project since must stop hearing the room - the socket of somebody idle
        sends no frame that would re-check it otherwise.
        """
        heartbeat = asyncio.create_task(self._heartbeat(conversation_id))
        try:
            while True:
                try:
                    await self._hear_room(conversation_id)
                except Exception as error:
                    # Redis went away under the subscription. The socket stays
                    # open and still in this room, so it listens again rather
                    # than stay deaf - and uncounted - until a reload.
                    redis_view.failed(logger, "chat_room_listen_failed", error)
                    await asyncio.sleep(ROOM_RETRY_SECONDS)
                    # Asked again before going back in: access may have gone while
                    # Redis was away, and rejoining shows who is here at once.
                    if not await self._still_reads(conversation_id):
                        await self._lose_room_access(conversation_id)
                        with contextlib.suppress(Exception):
                            await chat_room.leave(conversation_id, self.user.id, self._socket)
                        return
                    with contextlib.suppress(Exception):
                        await chat_room.join(conversation_id, self.user.id, self._socket)
                else:
                    return
        finally:
            await _cancelled(heartbeat)

    async def _lose_room_access(self, conversation_id: str) -> None:
        # Clear the subscription first so the writer's cleanup cannot rejoin it.
        self._room = self._room_task = None
        if self._call is not None:
            await self._leave_call()
            await send_event(
                self.websocket,
                "call_refused",
                {"conversation_id": conversation_id, "message": "You are no longer in this room"},
            )
        if self.current_conversation_id == conversation_id:
            await self._cancel_turn()
        await self._stop_following()

    async def _hear_room(self, conversation_id: str) -> None:
        """Pass on the room's news until it ends or this person may no longer read it."""
        await self._send_presence(conversation_id)
        async for event in chat_room.events(conversation_id):
            departure = event["type"] == chat_room.MEMBER_LEFT
            if departure and event["by"] != str(self.user.id):
                continue
            in_call = event["type"] in (chat_room.CALL_PEER, chat_room.CALL_SIGNAL)
            if in_call and not self._concerns_call(event):
                continue
            # Typing, reading, presence and peer rosters can reuse a recent check.
            # Connection details always require current access.
            # A departure also interrupts the active turn follower immediately.
            check = (
                self._reads_lately
                if event["type"]
                in (chat_room.CALL_PEER, chat_room.PRESENCE, chat_room.TYPING, chat_room.READ)
                else self._still_reads
            )
            if not await check(conversation_id):
                await self._lose_room_access(conversation_id)
                await chat_room.leave(conversation_id, self.user.id, self._socket)
                return
            if departure:
                continue
            if event["type"] == chat_room.LISTENING:
                await self._say_listening(conversation_id)
            elif event["type"] == chat_room.PRESENCE:
                await self._send_presence(conversation_id)
            elif in_call:
                await self._hear_call(conversation_id, event)
            elif event["type"] == chat_room.ACTIVITY:
                await send_event(
                    self.websocket, chat_room.ACTIVITY, {"conversation_id": conversation_id}
                )
            elif event["type"] == chat_room.READ:
                await send_event(
                    self.websocket,
                    chat_room.READ,
                    {"conversation_id": conversation_id, "reader": event["reader"]},
                )
            elif event["type"] == chat_room.NEXT_STEPS:
                await send_event(
                    self.websocket,
                    "next_steps",
                    {
                        "conversation_id": conversation_id,
                        "message_id": event["message_id"],
                        "steps": event["steps"],
                    },
                )
            elif event["type"] == chat_room.TYPING:
                await self._send_typing(conversation_id, event.get("by"), event.get("thread_id"))
            elif event["type"] == chat_room.REMOVED:
                if event.get("reader") in (None, str(self.user.id)):
                    await send_event(
                        self.websocket,
                        chat_room.REMOVED,
                        {"conversation_id": conversation_id, "message_ids": event["message_ids"]},
                    )
            elif event["type"] == chat_room.REACTIONS:
                mid = UUID(event["message_id"])
                async with get_db_context() as db:
                    groups = await reactions_by_message(db, [mid], self.user.id)
                await send_event(
                    self.websocket,
                    chat_room.REACTIONS,
                    {
                        "conversation_id": conversation_id,
                        "message_id": str(mid),
                        "reactions": [
                            group.model_dump(mode="json") for group in groups.get(mid, [])
                        ],
                    },
                )
            elif event["type"] == chat_room.MESSAGE:
                # The writing tab was shown its own message as it was saved.
                post = event.get("message")
                if event.get("socket") != self._socket and isinstance(post, dict):
                    await send_event(
                        self.websocket,
                        "room_message",
                        {
                            "conversation_id": conversation_id,
                            "message": await self._room_content(post),
                        },
                    )
            elif event["type"] == chat_room.APPROVAL_DECIDED:
                await send_event(
                    self.websocket,
                    "approval_decided",
                    {
                        "conversation_id": conversation_id,
                        "approval_id": event.get("approval_id"),
                        "run_id": event.get("run_id"),
                        "status": event.get("status"),
                        "decided_by": event.get("decided_by"),
                    },
                )
            else:
                await self._follow_if_running(conversation_id)

    async def _say_listening(self, conversation_id: str) -> None:
        """Say the room is heard from here on, and its newest message.

        A browser reads the transcript before it listens, so a message written between
        the two reaches it neither way until it compares this one.
        """
        async with get_db_context() as db:
            newest = await room_repo.newest_message(db, UUID(conversation_id))
        if newest is not None:
            await send_event(
                self.websocket,
                "room_listening",
                {"conversation_id": conversation_id, "message_id": str(newest)},
            )

    async def _reads_lately(self, conversation_id: str) -> bool:
        """`_still_reads`, answered from the last time it said yes when that was lately."""
        if time.monotonic() < self._reads_until:
            return True
        if not await self._still_reads(conversation_id):
            return False
        self._reads_until = time.monotonic() + ROOM_READS_FOR_SECONDS
        return True

    async def _still_reads(self, conversation_id: str) -> bool:
        """Whether this person may still read the conversation, as of now.

        Their credential first: a revoked session or a suspended account keeps
        its membership and its access, and an idle socket sends no frame that
        would re-check it - so the room's news re-checks it, and closes the
        socket on refusal as an inbound frame would.
        """
        if not await self._reauthorize():
            return False
        async with get_db_context() as db:
            if (
                await member_repo.get(
                    db, organization_id=self.organization_id, user_id=self.user.id
                )
                is None
            ):
                return False
            try:
                await ConversationService(db).get_conversation(
                    UUID(conversation_id),
                    organization_id=self.organization_id,
                    user_id=self.user.id,
                    include_favourite=False,
                )
            except NotFoundError:
                return False
        return True

    async def _heartbeat(self, conversation_id: str) -> None:
        while True:
            await asyncio.sleep(chat_room.HEARTBEAT_SECONDS)
            await chat_room.join(conversation_id, self.user.id, self._socket)
            if self._call == conversation_id:
                await chat_room.call_join(conversation_id, self.user.id, self._socket)

    async def _send_typing(
        self, conversation_id: str, by: object, thread_id: str | None = None
    ) -> None:
        """Say somebody else in the room is writing a message - never this person."""
        try:
            person_id = UUID(str(by))
        except ValueError:
            return
        if person_id == self.user.id:
            return
        async with get_db_context() as db:
            people = await conversation_repo.users_by_id(db, {person_id})
        person = people.get(person_id)
        if person is None:
            return
        await send_event(
            self.websocket,
            "typing",
            {
                "conversation_id": conversation_id,
                "person": ChatPerson.of(person).model_dump(mode="json"),
                **({"thread_id": thread_id} if thread_id else {}),
            },
        )

    async def _send_presence(self, conversation_id: str) -> None:
        here = await chat_room.present(conversation_id)
        if not here:
            # Not even this socket: no Redis to count anybody, so nothing to say.
            return
        # The socket's own person is known already, and alone in a room is the
        # common case: no session, and no query, to name them (#2248).
        people = {self.user.id: self.user} if self.user.id in here else {}
        others = [person for person in here if person != self.user.id]
        if others:
            async with get_db_context() as db:
                people |= await conversation_repo.users_by_id(db, others)
        await send_event(
            self.websocket,
            "presence",
            {
                "conversation_id": conversation_id,
                "people": [
                    ChatPerson.of(person).model_dump(mode="json")
                    for person in sorted(people.values(), key=lambda p: str(p.full_name or p.email))
                ],
            },
        )

    async def _follow(self, conversation_id: str, token: str) -> None:
        """Forward the conversation's running turns, one after another, until none is.

        A teammate's turn begun while another was followed found this follower
        busy and was not taken up then; so when a turn ends, the conversation is
        asked again, and the newer turn is followed from its start.

        A failure ends the following, not the socket: it is logged, and the tab
        is told the turn is over so it re-reads the transcript rather than spin.
        """
        try:
            while await self._follow_one(conversation_id, token):
                newer = await live_turn.live_token(conversation_id)
                if newer is None or newer == token or conversation_id == self._live:
                    return
                token = newer
        except Exception:
            logger.warning("chat_follow_failed", exc_info=True)
            await send_event(self.websocket, live_turn.END, {"conversation_id": conversation_id})

    async def _follow_one(self, conversation_id: str, token: str) -> bool:
        """Forward one turn's frames until it ends, then say it has.

        Whether to go on following the conversation: not when the socket closed
        or the person may no longer read it.
        """
        attached = {"conversation_id": conversation_id}
        in_room = await self._reads_a_room(conversation_id)
        owns_turn = await live_turn.may_stop(
            conversation_id, token, self._turn_owner(in_room=in_room)
        )
        if owns_turn:
            attached["turn_id"] = token
        await send_event(self.websocket, "turn_attached", attached)
        ended = False
        recheck = time.monotonic() + RECHECK_SECONDS
        async for frame in live_turn.follow(conversation_id, token):
            ended = frame["type"] == live_turn.END
            # A long turn is asked about again as it goes: somebody removed from
            # the project mid-answer must not read the rest of it.
            if time.monotonic() >= recheck and not ended:
                if not await self._still_reads(conversation_id):
                    await send_event(
                        self.websocket, live_turn.END, {"conversation_id": conversation_id}
                    )
                    return False
                recheck = time.monotonic() + RECHECK_SECONDS
            data = frame["data"]
            if ended and owns_turn and data.get("stopped") is True:
                data = {**data, "turn_id": token}
            if not await self._send_chat_frame(frame["type"], data):
                return False
        if not ended:
            # The turn ended between the check and the subscription: the
            # follower still needs to hear it is over.
            return await send_event(
                self.websocket, live_turn.END, {"conversation_id": conversation_id}
            )
        return True

    async def _stop_following(self) -> None:
        """Stop drawing the followed turn, once its task has wound down.

        Awaited rather than only cancelled: the follower's own `finally` closes
        its subscription, and left to run later it did so after the next room
        was joined and the next turn followed.
        """
        follower = self._follower
        self._follower = None
        await _cancelled(follower)

    async def _frame(self, kind: str, payload: dict[str, Any]) -> None:
        """Where this surface's frames go: to the member who is watching.

        The sink `RunFrames` is handed. Unfiltered, because a signed-in member of
        the organization that owns the agent may see everything it did - which is
        exactly the decision a public surface makes differently.
        """
        await self._emit(kind, payload)


async def _cancelled(task: asyncio.Future[None] | None) -> None:
    """Cancel a task and wait for it to unwind, so its cleanup runs before what follows."""
    if task is None or task.done():
        return
    if not isinstance(task, asyncio.Task) or not task.cancelling():
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def _wire_uuid(raw: object) -> UUID | None:
    if not isinstance(raw, str):
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


def _conversation_id(raw: object) -> str | None:
    """A conversation id off the wire, canonical, or None for anything that is not one."""
    parsed = _wire_uuid(raw)
    return str(parsed) if parsed is not None else None


def _wire_text(raw: object) -> str | None:
    """A frame's id field as text, or `None` for an empty or non-text one.

    Checked before anything parses it: a number or an object where an id
    belongs raised past the turn's refusal handling, and the client waited for
    an answer that was never coming.
    """
    return raw if isinstance(raw, str) and raw else None
