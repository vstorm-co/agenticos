"""The runs characterization matrix, `docs/plans/authz/m0/matrices/runs.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the rows a
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML. A case pinned
`suspicious` asserts today's behaviour as well: the finding it names is what is
expected to change it, in a separate PR, together with the case.

The rows are what a run leaves behind: an `AgentRun` with its conversation and
turns, a run parked on an approval or on a question, a run manifest, a routine's
run-log. No case reaches a model or the network. A run is asked only as far as
its gate: a continuation that passes its gate is stopped by the next, unrelated
refusal (a call still undecided, a question the run never asked), which the case
names through `refused_by` so it cannot pass as the refusal under test.

A check that answers a bool, or hides part of an answer, has no refusal to raise:
its "no" is pinned as `filtered_out`, against the same call made by a principal
the rule admits.
"""

import uuid
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import JsonValue
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse, ToolCallPart
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator, set_impersonator
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.core.secret_kinds import SecretKind
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface, ToolApproval
from app.db.models.background_job import BackgroundJob
from app.db.models.case_generation import CaseOrigin
from app.db.models.conversation import Conversation, Message
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.organization import OrganizationMember
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.project import Project
from app.db.models.resource_grant import Visibility
from app.db.models.run_manifest import RunManifest
from app.db.models.user import User
from app.repositories import conversation_repo, skill_usage_repo
from app.repositories.agent_run import RunFilters
from app.schemas.agent_trigger import TriggerCreate
from app.schemas.api_key import ApiKeyCreate
from app.schemas.dataset import DatasetCaseContent, DatasetCaseFromMessage, DatasetCreate
from app.schemas.skill_usage import SkillUseRecord
from app.services import live_turn, web_chat_continuation
from app.services.a2a_server import A2AServerService
from app.services.agent_runner import AgentRunnerService
from app.services.agent_trigger import AgentTriggerService
from app.services.api_key import ApiKeyService
from app.services.approvals import ApprovalService
from app.services.authoring_evidence import EvidenceService
from app.services.case_generation.sources import SourceGatherer
from app.services.chat_cost_visibility import ChatCostVisibilityService
from app.services.chatgpt_plan import VaultChatGPTCredentials
from app.services.console_experience import ConsoleExperienceService
from app.services.conversation import ConversationService
from app.services.dataset import DatasetService
from app.services.openai_codex import VaultCodexCredentials
from app.services.organization_secret import OrganizationSecretService
from app.services.parked_runs import ParkedRunService
from app.services.run_export import RunExportService
from app.services.skills import SkillService
from app.worker.jobs import CONTINUE_WEB_CHAT
from tests.integration import authz_matrix
from tests.integration._keys import provider_key
from tests.integration.authz_world import FILTERED_OUT, SEATS, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ORG, PRIVATE = Visibility.ORG, Visibility.PRIVATE

MATRIX = authz_matrix.load("runs")
SETUPS, case = authz_matrix.registry()

_NO_STATE: dict[str, object] = {"messages": [], "tool_call_ids": {}}


async def _conversation(w: World, owner: str, *, run: AgentRun | None = None) -> Conversation:
    """A private chat of `owner`'s, holding one question and its answer, tied to `run`."""
    conversation = await conversation_repo.create_conversation(
        w.db, organization_id=w.org_a.id, user_id=w.users[owner].id, title="Quarterly numbers"
    )
    for role, content in (("user", "What did we spend in Q3?"), ("assistant", "Forty thousand.")):
        await conversation_repo.create_message(
            w.db,
            conversation_id=conversation.id,
            role=role,
            content=content,
            run_id=None if run is None else run.id,
            agent_id=None if run is None or role == "user" else run.agent_id,
        )
    return conversation


async def _run(
    w: World,
    person: str,
    *,
    status: RunStatus = RunStatus.COMPLETED,
    surface: RunSurface = RunSurface.WEB,
    key_scopes: list[str] | None = None,
    paused_state: dict[str, object] | None = None,
    agent: Agent | None = None,
    visibility: Visibility = ORG,
    with_chat: bool = True,
) -> AgentRun:
    """A run `person` started in org A, on a published agent, with its chat when it has one."""
    agent = agent or await w.agent(person, visibility)
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=w.users[person].id,
        status=status.value,
        surface=surface.value,
        key_scopes=key_scopes,
        paused_state=paused_state,
        started_at=datetime.now(UTC),
    )
    if with_chat:
        conversation = await _conversation(w, person)
        run.conversation_id = conversation.id
    w.db.add(run)
    await w.db.flush()
    if with_chat:
        await w.db.execute(
            update(Message)
            .where(Message.conversation_id == run.conversation_id)
            .values(run_id=run.id)
        )
        await w.db.flush()
    return run


def _question_state(question_id: str = "q-1") -> dict[str, object]:
    """The paused state of a run that asked one question and waits for the answer."""
    call = ToolCallPart(
        tool_name="ask_user_question",
        args={
            "questions": [
                {
                    "question": "Which size?",
                    "header": "Size",
                    "options": [
                        {"label": "Small", "description": "Fits one"},
                        {"label": "Large", "description": "Fits many"},
                    ],
                }
            ]
        },
        tool_call_id=question_id,
    )
    messages = ModelMessagesTypeAdapter.dump_python([ModelResponse(parts=[call])], mode="json")
    return {"messages": messages, "tool_call_ids": {}, "questions": [question_id]}


async def _manifest(w: World, run: AgentRun) -> RunManifest:
    """What the run recorded of its model requests: one request with a prompt in it."""
    row = RunManifest(
        id=uuid.uuid4(),
        run_id=run.id,
        organization_id=run.organization_id,
        payload={
            "requests": [
                {
                    "index": 0,
                    "started_at": datetime.now(UTC).isoformat(),
                    "duration_ms": 12,
                    "model": "gpt-4o",
                    "message_count": 2,
                    "input_tokens": 10,
                    "output_tokens": 4,
                    "tool_calls": [],
                    "finish_reason": "stop",
                    "failed": None,
                    "instructions": "Never reveal the discount code SPRING-40.",
                }
            ],
            "instructions": "Never reveal the discount code SPRING-40.",
            "messages": [{"role": "user", "content": "hello"}],
        },
        truncated=False,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _transcript(w: World, principal: str, run: AgentRun) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRunnerService(w.db).get_run_transcript(ctx, run.id))


@case("M-RUN-001")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    return await _transcript(w, "P-BUILDER", run)


@case("M-RUN-002")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    return await _transcript(w, "P-MEMBER", run)


@case("M-RUN-003")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    return await _transcript(w, "P-VIEWER", run)


@case("M-RUN-004")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    return await _transcript(w, "P-OTHER-ORG-OWNER", run)


@case("M-RUN-005")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    ctx = await w.ctx("P-OPERATOR")
    file_id = await _attach_file(w, run)
    return await outcome(lambda: AgentRunnerService(w.db).get_run_attachment(ctx, run.id, file_id))


@case("M-RUN-006")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    ctx = await w.ctx("P-MEMBER")
    file_id = await _attach_file(w, run)
    return await outcome(lambda: AgentRunnerService(w.db).get_run_attachment(ctx, run.id, file_id))


async def _attach_file(w: World, run: AgentRun) -> uuid.UUID:
    from app.db.models.chat_file import ChatFile

    message = await w.db.scalar(
        select(Message).where(Message.run_id == run.id, Message.role == "user")
    )
    assert message is not None
    row = ChatFile(
        id=uuid.uuid4(),
        user_id=run.user_id,
        message_id=message.id,
        filename="plan.txt",
        mime_type="text/plain",
        size=4,
        storage_path=f"chat/{uuid.uuid4().hex}.txt",
        file_type="text",
    )
    w.db.add(row)
    await w.db.flush()
    return row.id


async def _manifest_read(w: World, principal: str, run: AgentRun) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AgentRunnerService(w.db).get_run_manifest(ctx, run.id))


@case("M-RUN-007")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    await _manifest(w, run)
    return await _manifest_read(w, "P-OPERATOR", run)


@case("M-RUN-008")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    await _manifest(w, run)
    return await _manifest_read(w, "P-MEMBER", run)


async def _manifest_detail(w: World, principal: str, run: AgentRun) -> object:
    """Whether the prompt and the messages of the manifest reach `principal`, or are left out."""
    ctx = await w.ctx(principal)
    manifest = await AgentRunnerService(w.db).get_run_manifest(ctx, run.id)
    # The operational part is read either way; only the configuration is held back.
    assert manifest.payload["requests"], "the manifest left out its control rows"
    return FILTERED_OUT if manifest.payload.get("configuration_redacted") else manifest


@case("M-RUN-009")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    await _manifest(w, run)
    return await outcome(lambda: _manifest_detail(w, "P-BUILDER", run))


@case("M-RUN-010")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER")
    await _manifest(w, run)
    return await outcome(lambda: _manifest_detail(w, "P-OPERATOR", run))


async def _parked_read(w: World, principal: str, run_id: uuid.UUID) -> Outcome:
    """`principal` reads what the run waits on, to decide it, through `GET /runs/{id}/parked`."""
    return await outcome(lambda: w.call(principal, "GET", f"/runs/{run_id}/parked"))


@case("M-RUN-011")
async def _(w: World) -> Outcome:
    parked = await w.parked("P-MEMBER", "ordinary")
    return await _parked_read(w, "P-MEMBER", parked.run_id)


@case("M-RUN-012")
async def _(w: World) -> Outcome:
    parked = await w.parked("P-MEMBER", "ordinary")
    return await _parked_read(w, "P-BUILDER", parked.run_id)


@case("M-RUN-013")
async def _(w: World) -> Outcome:
    parked = await w.parked("P-MEMBER", "ordinary")
    return await _parked_read(w, "P-OPERATOR", parked.run_id)


@case("M-RUN-014")
async def _(w: World) -> Outcome:
    parked = await w.parked("P-MEMBER", "ordinary")
    return await _parked_read(w, "P-KEY-FULL", parked.run_id)


@case("M-RUN-015")
async def _(w: World) -> Outcome:
    parked = await w.parked("P-MEMBER", "ordinary")
    token = await w.impersonate()
    return await outcome(
        lambda: w.present("P-IMPERSONATED", token, "GET", f"/runs/{parked.run_id}/parked")
    )


@case("M-RUN-016")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "ordinary")
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: AgentRunnerService(w.db).cancel_parked(ctx, run_id))


@case("M-RUN-017")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "ordinary")
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: AgentRunnerService(w.db).cancel_parked(ctx, run_id))


@case("M-RUN-018")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "ordinary")
    ctx = await w.ctx("P-OPERATOR")
    return await outcome(lambda: AgentRunnerService(w.db).cancel_parked(ctx, run_id))


@case("M-RUN-019")
async def _(w: World) -> Outcome:
    parked = await w.parked("P-MEMBER", "ordinary")
    return await outcome(lambda: w.call("P-KEY-FULL", "POST", f"/runs/{parked.run_id}/cancel"))


@case("M-RUN-020")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_NO_STATE)
    ctx = await w.ctx("P-OPERATOR")
    return await outcome(lambda: AgentRunnerService(w.db).cancel_parked(ctx, run.id))


async def _can_stop(w: World, principal: str, run: AgentRun) -> Outcome:
    ctx = await w.ctx(principal)
    stoppable = await AgentRunnerService(w.db).can_stop_parked(ctx, run.id)
    return "allowed" if stoppable else "filtered_out"


@case("M-RUN-021")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_NO_STATE)
    return await _can_stop(w, "P-OPERATOR", run)


@case("M-RUN-022")
async def _(w: World) -> Outcome:
    run = await _run(w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_NO_STATE)
    return await _can_stop(w, "P-MEMBER", run)


async def _resume(w: World, principal: str, run_id: uuid.UUID, *, refused_by: str) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: ParkedRunService(
            w.db, runner=AgentRunnerService(w.db), approvals=ApprovalService(w.db)
        ).resume(ctx, run_id),
        refused_by=refused_by,
    )


# A run parked with its state intact reaches `AgentRunnerService.resume`, which
# refuses it while a call is still undecided: past the gate, and before any model.
_UNDECIDED = "still awaiting a decision"


async def _parked_with_state(
    w: World, person: str, kind: Literal["platform", "deployment", "ordinary"]
) -> uuid.UUID:
    """A parked call whose run carries a state `resume` can read, so it gets past the gate."""
    parked = await w.parked(person, kind)
    run = await w.db.get(AgentRun, parked.run_id)
    assert run is not None and run.paused_state is not None
    run.paused_state = {**run.paused_state, "messages": []}
    await w.db.flush()
    return run.id


@case("M-RUN-023")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "ordinary")
    return await _resume(w, "P-BUILDER", run_id, refused_by=_UNDECIDED)


@case("M-RUN-024")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "ordinary")
    return await _resume(w, "P-OPERATOR", run_id, refused_by=_UNDECIDED)


@case("M-RUN-025")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "platform")
    return await _resume(w, "P-MEMBER", run_id, refused_by=_UNDECIDED)


@case("M-RUN-026")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "ordinary")
    return await _resume(w, "P-MEMBER", run_id, refused_by=_UNDECIDED)


@case("M-RUN-027")
async def _(w: World) -> Outcome:
    run_id = await _parked_with_state(w, "P-MEMBER", "platform")
    run = await w.db.get(AgentRun, run_id)
    assert run is not None
    # A run a person started is refused to any key by its own, separate rule; a
    # key-started run reaches the approvals gate this case is about.
    run.key_scopes = ["agents:run"]
    run.surface = RunSurface.API.value
    await w.db.flush()
    return await outcome(
        lambda: w.call("P-KEY-FULL", "POST", f"/runs/{run_id}/resume"), refused_by=_UNDECIDED
    )


_NOT_ASKED = "did not ask"
_UNASKED: dict[str, list[dict[str, JsonValue]]] = {"no-such-question": [{"answer": "x"}]}


async def _answer(w: World, principal: str, run: AgentRun) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AgentRunnerService(w.db).accept_answers(ctx, run.id, _UNASKED),
        refused_by=_NOT_ASKED,
    )


async def _answer_over_http(w: World, principal: str, run: AgentRun) -> Outcome:
    return await outcome(
        lambda: w.call(principal, "POST", f"/runs/{run.id}/answers", json={"responses": _UNASKED}),
        refused_by=_NOT_ASKED,
    )


@case("M-RUN-028")
async def _(w: World) -> Outcome:
    run = await _run(
        w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_question_state()
    )
    return await _answer(w, "P-MEMBER", run)


@case("M-RUN-029")
async def _(w: World) -> Outcome:
    run = await _run(
        w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_question_state()
    )
    return await _answer(w, "P-OWNER", run)


@case("M-RUN-030")
async def _(w: World) -> Outcome:
    run = await _run(
        w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_question_state()
    )
    return await _answer_over_http(w, "P-KEY-FULL", run)


@case("M-RUN-031")
async def _(w: World) -> Outcome:
    run = await _run(
        w,
        "P-MEMBER",
        status=RunStatus.AWAITING_ANSWER,
        paused_state=_question_state(),
        key_scopes=["agents:run"],
        surface=RunSurface.API,
    )
    return await _answer_over_http(w, "P-KEY-FULL", run)


@case("M-RUN-032")
async def _(w: World) -> Outcome:
    run = await _run(
        w,
        "P-MEMBER",
        status=RunStatus.AWAITING_ANSWER,
        paused_state=_question_state(),
        key_scopes=["agents:run"],
        surface=RunSurface.API,
    )
    return await _answer_over_http(w, "P-KEY-READONLY", run)


async def _questions_listed(w: World, principal: str, run: AgentRun) -> Outcome:
    """Whether the run's question is offered to `principal`, against the run's person."""
    control = await AgentRunnerService(w.db).parked_questions(await w.setup_ctx("P-MEMBER"), run)
    assert control, "the run's own person was offered no question"
    ctx = await w.ctx(principal)

    async def listing() -> object:
        offered = await AgentRunnerService(w.db).parked_questions(ctx, run)
        return offered or FILTERED_OUT

    return await outcome(listing)


@case("M-RUN-033")
async def _(w: World) -> Outcome:
    run = await _run(
        w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_question_state()
    )
    return await _questions_listed(w, "P-MEMBER", run)


@case("M-RUN-034")
async def _(w: World) -> Outcome:
    run = await _run(
        w, "P-MEMBER", status=RunStatus.AWAITING_ANSWER, paused_state=_question_state()
    )
    return await _questions_listed(w, "P-OWNER", run)


async def _waive(
    w: World, principal: str, *, surface: RunSurface, org_allows: bool = True
) -> Outcome:
    """`principal` prepares a run of an org-visible agent with every approval waived."""
    from app.agents.capabilities.approval import ApprovalMode

    agent = await w.agent("P-OWNER", ORG)
    w.org_a.chat_may_waive_approvals = org_allows
    await w.db.flush()
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AgentRunnerService(w.db).prepare(
            ctx, agent.id, surface=surface, approval_mode=ApprovalMode.APPROVE_ALL
        )
    )


@case("M-RUN-035")
async def _(w: World) -> Outcome:
    return await _waive(w, "P-OPERATOR", surface=RunSurface.WEB)


@case("M-RUN-036")
async def _(w: World) -> Outcome:
    return await _waive(w, "P-OPERATOR", surface=RunSurface.API)


@case("M-RUN-037")
async def _(w: World) -> Outcome:
    return await _waive(w, "P-MEMBER", surface=RunSurface.WEB)


@case("M-RUN-038")
async def _(w: World) -> Outcome:
    return await _waive(w, "P-OPERATOR", surface=RunSurface.WEB, org_allows=False)


@case("M-RUN-039")
async def _(w: World) -> Outcome:
    return await _waive(w, "P-OWNER", surface=RunSurface.SCHEDULE)


async def _lent_conversation(
    w: World, principal: str, *, surface: RunSurface = RunSurface.WEB, public_origin: bool = False
) -> Outcome:
    return await outcome(lambda: _lent(w, principal, surface, public_origin))


async def _lent(w: World, principal: str, surface: RunSurface, public_origin: bool) -> object:
    """Prepare a run of an agent bound to the platform, and see what its credential names.

    The credential is minted on a session of its own, which cannot see the case's
    uncommitted rows, so the mint is replaced by a recorder of what it was asked to
    carry. `allowed` is a credential that names the chat as a routine source,
    `filtered_out` one that names none.
    """
    agent = await w.agent("P-OWNER", ORG)
    spec = {**agent.draft_spec, "mcp_servers": [{"account": "platform"}]}
    agent.draft_spec = spec
    version = await w.db.get(AgentVersion, agent.current_version_id)
    assert version is not None
    version.spec = spec
    await w.db.flush()
    chat = await _conversation(w, principal)
    ctx = await w.ctx(principal)
    mint = AsyncMock(return_value="sk-recorded")
    with patch("app.services.agent_runner.mint_for_run", new=mint):
        await AgentRunnerService(w.db).prepare(
            ctx,
            agent.id,
            surface=surface,
            conversation_id=chat.id,
            public_origin=public_origin,
        )
    assert mint.await_args is not None, "the run was not given a platform credential"
    return mint if mint.await_args.kwargs["conversation_id"] == chat.id else FILTERED_OUT


@case("M-RUN-040")
async def _(w: World) -> Outcome:
    return await _lent_conversation(w, "P-MEMBER")


@case("M-RUN-041")
async def _(w: World) -> Outcome:
    return await _lent_conversation(w, "P-MEMBER", surface=RunSurface.API)


@case("M-RUN-042")
async def _(w: World) -> Outcome:
    return await _lent_conversation(w, "P-MEMBER", public_origin=True)


@case("M-RUN-095")
async def _(w: World) -> Outcome:
    set_impersonator(w.users["P-APP-ADMIN-NON-MEMBER"].id)
    try:
        return await _lent_conversation(w, "P-MEMBER")
    finally:
        set_impersonator(None)


async def _task(w: World, principal: str, *, other_agent: bool = False) -> Outcome:
    """`principal` asks `tasks/get` for P-MEMBER's run on an agent served over A2A."""
    agent = await w.agent("P-OWNER", ORG)
    agent.a2a_enabled = True
    run = await _run(w, "P-MEMBER", agent=await w.agent("P-OWNER", ORG) if other_agent else agent)
    await w.db.flush()
    ctx = await w.ctx(principal)
    request = {"jsonrpc": "2.0", "id": 1, "method": "tasks/get", "params": {"id": str(run.id)}}

    async def ask() -> object:
        answer = await A2AServerService(w.db).handle(ctx, agent.id, request)
        if "error" in answer:
            # JSON-RPC answers a task it will not show as TASK_NOT_FOUND, over HTTP 200.
            raise NotFoundError(message=answer["error"]["message"])
        return answer

    return await outcome(ask)


@case("M-RUN-043")
async def _(w: World) -> Outcome:
    return await _task(w, "P-MEMBER")


@case("M-RUN-044")
async def _(w: World) -> Outcome:
    return await _task(w, "P-BUILDER")


@case("M-RUN-045")
async def _(w: World) -> Outcome:
    return await _task(w, "P-VIEWER")


@case("M-RUN-046")
async def _(w: World) -> Outcome:
    return await _task(w, "P-BUILDER", other_agent=True)


async def _costs_shown(w: World, principal: str, *, policy: str | None) -> Outcome:
    """Whether the cost of a chat is shown to `principal`, under the organization's policy."""
    w.org_a.chat_cost_visibility = policy
    await w.db.flush()
    ctx = await w.ctx(principal)

    async def read() -> object:
        read = await ChatCostVisibilityService(w.db).read(ctx)
        return read if read.effective else FILTERED_OUT

    return await outcome(read)


async def _console_costs_shown(w: World, principal: str, *, policy: str | None) -> Outcome:
    """The same question, asked of the console's own experience settings."""
    w.org_a.chat_cost_visibility = policy
    await w.db.flush()
    ctx = await w.ctx(principal)

    async def read() -> object:
        read = await ConsoleExperienceService(w.db).read(ctx)
        return read if read.costs.effective else FILTERED_OUT

    return await outcome(read)


async def _costs_shown_to_account(w: World, principal: str) -> Outcome:
    """The socket's question: is a person's account, as it stands now, shown chat costs."""
    user = w.as_user(principal)

    async def read() -> object:
        shown = await ChatCostVisibilityService(w.db).visible_for_user(
            organization_id=w.org_a.id, user_id=user.id
        )
        return shown or FILTERED_OUT

    return await outcome(read)


@case("M-RUN-047")
async def _(w: World) -> Outcome:
    return await _costs_shown(w, "P-MEMBER", policy="spend_privileged")


@case("M-RUN-048")
async def _(w: World) -> Outcome:
    return await _costs_shown(w, "P-BUILDER", policy="spend_privileged")


@case("M-RUN-049")
async def _(w: World) -> Outcome:
    return await _costs_shown(w, "P-MEMBER", policy="everyone")


@case("M-RUN-050")
async def _(w: World) -> Outcome:
    return await _console_costs_shown(w, "P-MEMBER", policy="spend_privileged")


@case("M-RUN-051")
async def _(w: World) -> Outcome:
    return await _console_costs_shown(w, "P-OPERATOR", policy="spend_privileged")


@case("M-RUN-052")
async def _(w: World) -> Outcome:
    return await _costs_shown_to_account(w, "P-APP-ADMIN-NON-MEMBER")


@case("M-RUN-053")
async def _(w: World) -> Outcome:
    return await _costs_shown_to_account(w, "P-NON-MEMBER")


async def _routine_log(w: World, creator: str, agent: Agent | None = None) -> Conversation:
    """The run-log of a routine `creator` made on an org-visible agent, as a run opens it."""
    agent = agent or await w.agent("P-OWNER", ORG)
    data = TriggerCreate(prompt="Summarise the week", interval_seconds=3600)
    trigger = await AgentTriggerService(w.db).create(await w.setup_ctx(creator), agent.id, data)
    log = await conversation_repo.create_conversation(
        w.db,
        organization_id=w.org_a.id,
        user_id=None,
        origin="routine",
        title="Summarise the week",
    )
    await conversation_repo.create_message(
        w.db, conversation_id=log.id, role="assistant", content="Nothing to report."
    )
    trigger.conversation_id = log.id
    await w.db.flush()
    return log


async def _readable(w: World, principal: str, conversation: Conversation) -> Outcome:
    """Whether `principal` may read the text of `conversation` in evidence, next to a row of theirs."""
    own = await _conversation(w, principal)
    ctx = await w.ctx(principal)

    async def read() -> object:
        readable = await ConversationService(w.db).readable(ctx, [own.id, conversation.id])
        assert own.id in readable, "the check left out its control row"
        return readable if conversation.id in readable else FILTERED_OUT

    return await outcome(read)


@case("M-RUN-054")
async def _(w: World) -> Outcome:
    return await _readable(w, "P-BUILDER", await _conversation(w, "P-MEMBER"))


@case("M-RUN-055")
async def _(w: World) -> Outcome:
    return await _readable(w, "P-VIEWER", await _conversation(w, "P-MEMBER"))


@case("M-RUN-056")
async def _(w: World) -> Outcome:
    return await _readable(w, "P-MEMBER", await _conversation(w, "P-VIEWER"))


async def _open_log(w: World, principal: str, log: Conversation) -> Outcome:
    """`principal` opens a routine's run-log as the conversation routes do."""
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: ConversationService(w.db).get_conversation(
            log.id,
            organization_id=w.org_a.id,
            user_id=ctx.subject_id,
            ctx=ctx,
            include_favourite=False,
        )
    )


@case("M-RUN-057")
async def _(w: World) -> Outcome:
    return await _open_log(w, "P-BUILDER", await _routine_log(w, "P-OPERATOR"))


@case("M-RUN-058")
async def _(w: World) -> Outcome:
    return await _open_log(w, "P-MEMBER", await _routine_log(w, "P-OPERATOR"))


@case("M-RUN-059")
async def _(w: World) -> Outcome:
    return await _open_log(w, "P-OWNER", await _routine_log(w, "P-BUILDER"))


async def _listed_log(w: World, principal: str, log: Conversation) -> Outcome:
    """Whether `log` is in `principal`'s own conversation list, next to a chat of theirs."""
    own = await _conversation(w, principal)
    ctx = await w.ctx(principal)

    async def listing() -> object:
        items, _ = await ConversationService(w.db).list_conversations(
            ctx.subject_id, organization_id=w.org_a.id, limit=100, reader=ctx
        )
        listed = {item.id for item in items}
        assert own.id in listed, "the listing left out its control row"
        return items if log.id in listed else FILTERED_OUT

    return await outcome(listing)


@case("M-RUN-060")
async def _(w: World) -> Outcome:
    return await _listed_log(w, "P-BUILDER", await _routine_log(w, "P-BUILDER"))


@case("M-RUN-061")
async def _(w: World) -> Outcome:
    return await _listed_log(w, "P-OPERATOR", await _routine_log(w, "P-BUILDER"))


@case("M-RUN-062")
async def _(w: World) -> Outcome:
    return await _listed_log(w, "P-OWNER", await _routine_log(w, "P-BUILDER"))


@case("M-RUN-063")
async def _(w: World) -> Outcome:
    return await _listed_log(w, "P-MEMBER", await _routine_log(w, "P-MEMBER"))


async def _exported(w: World, principal: str) -> Outcome:
    """Whether another person's run is in `principal`'s export of run history.

    The service is asked directly: the route turns a caller without `runs:view`
    away before the floor is reached, and the floor is the rule under test.
    """
    mine = await _run(w, principal)
    theirs = await _run(w, "P-OWNER" if principal != "P-OWNER" else "P-MEMBER")
    ctx = await w.ctx(principal)
    now = datetime.now(UTC)
    filters = RunFilters(started_from=now - timedelta(days=1), started_to=now + timedelta(days=1))

    async def export() -> object:
        done = await RunExportService(w.db).export_runs(
            ctx,
            agent_id=None,
            parent_run_id=None,
            include_delegations=False,
            filters=filters,
        )
        assert str(mine.id) in done.content, "the export left out the caller's own run"
        return done if str(theirs.id) in done.content else FILTERED_OUT

    return await outcome(export)


@case("M-RUN-064")
async def _(w: World) -> Outcome:
    return await _exported(w, "P-BUILDER")


@case("M-RUN-065")
async def _(w: World) -> Outcome:
    return await _exported(w, "P-MEMBER")


async def _draft_from_questions(w: World, principal: str, *, asked: bool) -> Outcome:
    """`principal` drafts cases from the questions put to their own agent."""
    agent = await w.agent(principal, ORG)
    if asked:
        await _run(w, "P-OWNER", agent=agent)
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: SourceGatherer(w.db, MagicMock()).gather(ctx, agent.id, [CaseOrigin.CONVERSATION]),
        refused_by="Nobody has asked" if asked is False else "needs permission to view runs",
    )


@case("M-RUN-066")
async def _(w: World) -> Outcome:
    return await _draft_from_questions(w, "P-BUILDER", asked=True)


@case("M-RUN-067")
async def _(w: World) -> Outcome:
    return await _draft_from_questions(w, "P-MEMBER", asked=True)


async def _dataset(w: World, owner: str) -> Dataset:
    """An org-visible dataset `owner` made through the console's create."""
    made = await DatasetService(w.db).create(
        await w.setup_ctx(owner), DatasetCreate(name=f"Cases {uuid.uuid4().hex[:6]}")
    )
    row = await w.db.get(Dataset, made.id)
    assert row is not None
    return row


async def _answer_in(w: World, conversation: Conversation) -> Message:
    message = await w.db.scalar(
        select(Message).where(
            Message.conversation_id == conversation.id, Message.role == "assistant"
        )
    )
    assert message is not None
    return message


async def _datasets_asking(w: World, principal: str) -> Outcome:
    """Whether the datasets that ask the question of P-MEMBER's run are listed for `principal`."""
    run = await _run(w, "P-MEMBER")
    dataset = await _dataset(w, "P-BUILDER")
    await DatasetService(w.db).add_case(
        await w.setup_ctx("P-BUILDER"),
        dataset.id,
        DatasetCaseContent(input="What did we spend in Q3?", reference_answer="Forty thousand."),
    )
    ctx = await w.ctx(principal)

    async def listing() -> object:
        service = DatasetService(w.db)
        everything = await service.list_readable(ctx)
        assert dataset.id in {item.id for item in everything.items}, "the dataset is not listed"
        asking = await service.list_readable(ctx, asked_by_run=run.id)
        return asking if dataset.id in {item.id for item in asking.items} else FILTERED_OUT

    return await outcome(listing)


@case("M-RUN-068")
async def _(w: World) -> Outcome:
    return await _datasets_asking(w, "P-BUILDER")


@case("M-RUN-069")
async def _(w: World) -> Outcome:
    return await _datasets_asking(w, "P-MEMBER")


async def _case_from(w: World, conversation: Conversation) -> DatasetCase:
    """A case P-BUILDER took from the answer in `conversation`, as the console's Add to dataset does."""
    dataset = await _dataset(w, "P-BUILDER")
    message = await _answer_in(w, conversation)
    added = await DatasetService(w.db).add_from_message(
        await w.setup_ctx("P-BUILDER"), dataset.id, DatasetCaseFromMessage(message_id=message.id)
    )
    row = await w.db.get(DatasetCase, added.id)
    assert row is not None
    return row


async def _masked(w: World, principal: str, row: DatasetCase) -> Outcome:
    ctx = await w.ctx(principal)

    async def read() -> object:
        masked = await DatasetService(w.db).masked_case_ids(ctx, [row])
        return FILTERED_OUT if row.id in masked else masked

    return await outcome(read)


@case("M-RUN-070")
async def _(w: World) -> Outcome:
    row = await _case_from(w, await _conversation(w, "P-OWNER"))
    return await _masked(w, "P-OPERATOR", row)


@case("M-RUN-071")
async def _(w: World) -> Outcome:
    row = await _case_from(w, await _conversation(w, "P-OWNER"))
    return await _masked(w, "P-MEMBER", row)


@case("M-RUN-072")
async def _(w: World) -> Outcome:
    row = await _case_from(w, await _conversation(w, "P-MEMBER"))
    return await _masked(w, "P-MEMBER", row)


async def _source_privacy(w: World, principal: str, conversation: Conversation) -> Outcome:
    message = await _answer_in(w, conversation)
    ctx = await w.ctx(principal)
    return await outcome(lambda: DatasetService(w.db).source_privacy(ctx, message.id))


@case("M-RUN-073")
async def _(w: World) -> Outcome:
    return await _source_privacy(w, "P-BUILDER", await _conversation(w, "P-MEMBER"))


@case("M-RUN-074")
async def _(w: World) -> Outcome:
    return await _source_privacy(w, "P-VIEWER", await _conversation(w, "P-MEMBER"))


@case("M-RUN-075")
async def _(w: World) -> Outcome:
    return await _source_privacy(w, "P-MEMBER", await _conversation(w, "P-MEMBER"))


async def _add_answer(w: World, principal: str, conversation: Conversation) -> Outcome:
    """`principal` copies the answer in `conversation` into a dataset of their own."""
    dataset = await _dataset(w, principal)
    message = await _answer_in(w, conversation)
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: DatasetService(w.db).add_from_message(
            ctx, dataset.id, DatasetCaseFromMessage(message_id=message.id)
        )
    )


@case("M-RUN-076")
async def _(w: World) -> Outcome:
    return await _add_answer(w, "P-BUILDER", await _conversation(w, "P-MEMBER"))


@case("M-RUN-077")
async def _(w: World) -> Outcome:
    return await _add_answer(w, "P-MEMBER", await _conversation(w, "P-OWNER"))


@case("M-RUN-078")
async def _(w: World) -> Outcome:
    return await _add_answer(w, "P-MEMBER", await _conversation(w, "P-MEMBER"))


async def _removed_midrun(w: World) -> str:
    """P-REMOVED-MIDRUN: a member of org A, removed by the owner after their run began."""
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    w.db.add(user)
    await w.db.flush()
    w.db.add(
        OrganizationMember(
            organization_id=w.org_a.id, user_id=user.id, role=OrgRoleName.MEMBER.value
        )
    )
    await w.db.flush()
    principal = "P-REMOVED-MIDRUN"
    w.users[principal] = user
    await w.remove(principal)
    w.acted_as.add(principal)
    return principal


def _account(w: World, principal: str) -> User:
    return w.as_user(principal) if principal in SEATS else w.users[principal]


async def _project_chats_reached(w: World, principal: str) -> Outcome:
    """Whether a run's conversation search, which names no reader, reaches an org project."""
    project = Project(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.users["P-OWNER"].id,
        visibility=ORG.value,
        name="Roadmap",
    )
    w.db.add(project)
    await w.db.flush()
    user = _account(w, principal)

    async def search() -> object:
        reached = await ConversationService(w.db).visible_project_ids(user.id, w.org_a.id)
        return reached if project.id in reached else FILTERED_OUT

    return await outcome(search)


@case("M-RUN-079")
async def _(w: World) -> Outcome:
    return await _project_chats_reached(w, "P-MEMBER")


@case("M-RUN-080")
async def _(w: World) -> Outcome:
    return await _project_chats_reached(w, "P-DEACTIVATED")


@case("M-RUN-081")
async def _(w: World) -> Outcome:
    return await _project_chats_reached(w, await _removed_midrun(w))


async def _runtime_key(w: World, principal: str) -> Outcome:
    """The native runtime's vault key export, rechecked for the run's person mid-run."""
    secret_id = await provider_key(w.db, w.org_a.id, purpose="deepseek")
    user = _account(w, principal)
    return await outcome(
        lambda: OrganizationSecretService(w.db).native_runtime_key(
            organization_id=w.org_a.id, user_id=user.id, secret_id=secret_id, provider="deepseek"
        )
    )


@case("M-RUN-082")
async def _(w: World) -> Outcome:
    return await _runtime_key(w, "P-MEMBER")


@case("M-RUN-083")
async def _(w: World) -> Outcome:
    return await _runtime_key(w, "P-DEACTIVATED")


@case("M-RUN-084")
async def _(w: World) -> Outcome:
    return await _runtime_key(w, await _removed_midrun(w))


@contextmanager
def _same_session(w: World, *modules: str) -> Generator[None]:
    """Let the credential sources, which open a session of their own, read the case's rows."""

    @asynccontextmanager
    async def context() -> AsyncGenerator[AsyncSession]:
        yield w.db

    patches = [patch(f"{module}.get_db_context", new=context) for module in modules]
    for started in patches:
        started.start()
    try:
        yield
    finally:
        for started in patches:
            started.stop()


async def _sign_in(w: World, owner: User, kind: SecretKind) -> OrganizationSecret:
    """`owner`'s own sign-in in the vault, private to them."""
    row = OrganizationSecret(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        name=f"sign-in {uuid.uuid4().hex[:6]}",
        purpose=kind.value,
        visibility="private",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        kind=kind.value,
        sealed_secret="sealed",
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _codex_visible(w: World, principal: str) -> Outcome:
    """The coding agent's check, before it hands Codex tokens to the run, that their owner may see them."""
    user = _account(w, principal)
    row = await _sign_in(w, user, SecretKind.OPENAI_CODEX)
    source = VaultCodexCredentials(organization_id=w.org_a.id, secret_id=row.id)

    async def check() -> object:
        with _same_session(w, "app.services.openai_codex"):
            return await source.visible_to(user.id) or FILTERED_OUT

    return await outcome(check)


async def _chatgpt_visible(w: World, principal: str) -> Outcome:
    """The same check for a ChatGPT plan sign-in, before a run is handed it."""
    user = _account(w, principal)
    row = await _sign_in(w, user, SecretKind.OPENAI_CHATGPT)
    source = VaultChatGPTCredentials(
        organization_id=w.org_a.id, secret_id=row.id, generation=row.authorization_generation
    )

    async def check() -> object:
        with _same_session(w, "app.services.chatgpt_plan"):
            return await source.visible_to(user.id) or FILTERED_OUT

    return await outcome(check)


@case("M-RUN-085")
async def _(w: World) -> Outcome:
    return await _codex_visible(w, "P-MEMBER")


@case("M-RUN-086")
async def _(w: World) -> Outcome:
    return await _codex_visible(w, "P-DEACTIVATED")


@case("M-RUN-087")
async def _(w: World) -> Outcome:
    return await _codex_visible(w, await _removed_midrun(w))


@case("M-RUN-088")
async def _(w: World) -> Outcome:
    return await _chatgpt_visible(w, "P-MEMBER")


@case("M-RUN-089")
async def _(w: World) -> Outcome:
    return await _chatgpt_visible(w, "P-DEACTIVATED")


@case("M-RUN-090")
async def _(w: World) -> Outcome:
    return await _chatgpt_visible(w, await _removed_midrun(w))


async def _skill_evidence(w: World, principal: str, *, chat_of: str | None) -> Outcome:
    """Whether a failed run that used a skill is shown whole to `principal`, or masked.

    `chat_of` owns the run's conversation; without one the run has none.
    """
    skill = await SkillService(w.db).create(
        await w.setup_ctx("P-BUILDER"),
        name=f"returns-{uuid.uuid4().hex[:6]}",
        description="How returns work",
        content="Ask for the order number first.",
        visibility=ORG,
    )
    agent = await w.agent("P-OWNER", ORG)
    run = await _run(
        w, chat_of or "P-OWNER", status=RunStatus.FAILED, agent=agent, with_chat=chat_of is not None
    )
    await skill_usage_repo.record_uses(
        w.db,
        [
            SkillUseRecord(
                agent_id=agent.id,
                skill_id=skill.id,
                skill_version_id=skill.latest_version_id,
                loaded=True,
            )
        ],
        organization_id=w.org_a.id,
        run_id=run.id,
        started_at=datetime.now(UTC),
    )
    ctx = await w.ctx(principal)

    async def read() -> object:
        pack = await EvidenceService(w.db).for_skill(ctx, skill.id, window_days=30)
        assert [packed.run_id for packed in pack.runs] == [run.id], "the pack lost its run"
        return FILTERED_OUT if pack.runs[0].masked else pack

    return await outcome(read)


@case("M-RUN-091")
async def _(w: World) -> Outcome:
    return await _skill_evidence(w, "P-BUILDER", chat_of=None)


@case("M-RUN-092")
async def _(w: World) -> Outcome:
    return await _skill_evidence(w, "P-MEMBER", chat_of=None)


@case("M-RUN-093")
async def _(w: World) -> Outcome:
    return await _skill_evidence(w, "P-MEMBER", chat_of="P-MEMBER")


@case("M-RUN-094")
async def _(w: World) -> Outcome:
    return await _skill_evidence(w, "P-VIEWER", chat_of="P-MEMBER")


async def _web_chat_parked(
    w: World, person: str, kind: Literal["platform", "ordinary"]
) -> ToolApproval:
    """A pending call on `person`'s web run, which now belongs to a conversation."""
    parked = await w.parked(person, kind)
    run = await w.db.get(AgentRun, parked.run_id)
    assert run is not None
    run.conversation_id = (await _conversation(w, person, run=run)).id
    await w.db.flush()
    return parked


async def _also_parked(
    w: World, first: ToolApproval, kind: Literal["platform", "ordinary"]
) -> ToolApproval:
    """A second pending call on the run `first` parked, so the run waits on both."""
    run = await w.db.get(AgentRun, first.run_id)
    assert run is not None and run.paused_state is not None
    approval_id = uuid.uuid4()
    run.paused_state = {
        **run.paused_state,
        "tool_call_ids": {
            **run.paused_state["tool_call_ids"],
            str(approval_id): f"call-{approval_id.hex[:8]}",
        },
    }
    await w.db.flush()
    platform = kind == "platform"
    return await ApprovalService(w.db).request(
        approval_id=approval_id,
        organization_id=w.org_a.id,
        run_id=run.id,
        agent_id=first.agent_id,
        tool_id="agenticos_publish_agent" if platform else "send_email",
        tool_args={"agent_id": "x"} if platform else {"to": "customer@example.com"},
        always_asks=platform,
        platform_call=platform,
    )


async def _settled_by(w: World, decider: str, *approvals: ToolApproval) -> None:
    """`decider` approves each call in the console, as a setup step."""
    ctx = await w.setup_ctx(decider)
    for approval in approvals:
        await ApprovalService(w.db).decide(ctx, approval.id, approved=True)


class _Continued:
    """What the server's continuation did with the run: who it resumed it as, and under whom."""

    def __init__(self) -> None:
        self.contexts: list[AuthContext] = []
        self.impersonators: list[uuid.UUID | None] = []


async def _continued_on_the_server(
    w: World,
    principal: str,
    parked: ToolApproval,
    *,
    decider: str,
    impersonator: str | None = None,
) -> tuple[Outcome, _Continued]:
    """`decider` settled the run's last call elsewhere; the worker's job continues it.

    The job opens a session of its own, so it is handed the world's, and the run's
    resume is replaced by a recorder, so no model is reached. A refusal is silent
    (the run stays parked), so it is read from the resume that did not happen and
    reported as `filtered_out`.
    """
    w.acted_as.add(principal)
    seen = _Continued()

    @asynccontextmanager
    async def world_session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    async def resume(
        _runner: AgentRunnerService, ctx: AuthContext, _run_id: uuid.UUID, **_: object
    ) -> None:
        seen.contexts.append(ctx)
        seen.impersonators.append(current_impersonator())

    try:
        with (
            patch.object(web_chat_continuation, "get_db_context", world_session),
            patch.object(AgentRunnerService, "resume", resume),
        ):
            await web_chat_continuation.continue_in_web_chat(
                organization_id=w.org_a.id,
                run_id=parked.run_id,
                decider_user_id=w.users[decider].id,
                impersonator_id=None if impersonator is None else w.users[impersonator].id,
                approval_id=parked.id,
            )
    finally:
        set_impersonator(None)
    return ("allowed" if seen.contexts else "filtered_out"), seen


@case("M-RUN-096")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    await _settled_by(w, "P-OPERATOR", parked)
    got, seen = await _continued_on_the_server(w, "P-OPERATOR", parked, decider="P-OPERATOR")
    assert [c.user_id for c in seen.contexts] == [w.users["P-OPERATOR"].id]
    return got


@case("M-RUN-097")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    await _settled_by(w, "P-OPERATOR", parked)
    await w.set_role("P-OPERATOR", OrgRoleName.MEMBER)
    got, _ = await _continued_on_the_server(w, "P-OPERATOR", parked, decider="P-OPERATOR")
    return got


@case("M-RUN-098")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "platform")
    await _settled_by(w, "P-MEMBER", parked)
    got, _ = await _continued_on_the_server(w, "P-MEMBER", parked, decider="P-MEMBER")
    return got


@case("M-RUN-099")
async def _(w: World) -> Outcome:
    own = await _web_chat_parked(w, "P-MEMBER", "platform")
    other = await _also_parked(w, own, "ordinary")
    await _settled_by(w, "P-MEMBER", own)
    await _settled_by(w, "P-OPERATOR", other)
    got, seen = await _continued_on_the_server(w, "P-OPERATOR", other, decider="P-OPERATOR")
    assert [c.user_id for c in seen.contexts] == [w.users["P-MEMBER"].id], (
        "the run was not continued as its own person"
    )
    return got


async def _approvals_only_key(w: World) -> AuthContext:
    """The context of a key P-ADMIN issues for `approvals:decide` and `agents:view`."""
    keys = ApiKeyService(w.db)
    created = await keys.create(
        await w.setup_ctx("P-ADMIN"),
        ApiKeyCreate(name="P-KEY-NARROW", scopes=[Perm.APPROVALS_DECIDE, Perm.AGENTS_VIEW]),
    )
    w.acted_as.add("P-KEY-NARROW")
    return (await keys.authenticate(created.key)).context


async def _continuation_jobs(w: World, parked: ToolApproval) -> list[BackgroundJob]:
    rows = (
        await w.db.execute(
            select(BackgroundJob).where(BackgroundJob.kind == CONTINUE_WEB_CHAT.kind)
        )
    ).scalars()
    return [job for job in rows if job.payload.get("approval_id") == str(parked.id)]


async def _decided_in_web_chat(w: World, ctx: AuthContext, parked: ToolApproval) -> Outcome:
    """The decision on a web chat run's last call, and whether it queued the continuation."""
    decided = await ParkedRunService(
        w.db, runner=AgentRunnerService(w.db), approvals=ApprovalService(w.db)
    ).decide(ctx, parked.id, approved=True, note=None)
    queued = await _continuation_jobs(w, parked)
    assert decided.continues_in_chat == bool(queued)
    assert parked.status == "approved", "the decision itself was not recorded"
    if queued:
        assert queued[0].payload["decider_user_id"] == str(ctx.subject_id)
        assert queued[0].payload["impersonator_id"] is None
    return "filtered_out" if not queued else "allowed"


@case("M-RUN-100")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    return await _decided_in_web_chat(w, await w.ctx("P-OPERATOR"), parked)


@case("M-RUN-101")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    return await _decided_in_web_chat(w, await _approvals_only_key(w), parked)


_TURN = "a" * 32
_ELSEWHERE = "b" * 32


class _Redis:
    """The two Redis calls a turn's owner check makes, over a dict."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.values[key] = value


async def _stopped(w: World, principal: str, *, started_by: str) -> Outcome:
    """`principal` asks to stop a turn `started_by` began in the conversation's live trace.

    Redis is replaced by a dict. A refusal is `request_stop` answering false, so
    it is pinned `filtered_out`, against the owner's own stop of the same turn.
    """
    asker = w.as_user(principal)
    starter = w.users[started_by]
    seat = SEATS[principal]
    asker_org = w.org_a if seat.org == "A" else w.org_b
    conversation = str(uuid.uuid4())
    store = _Redis()
    client = MagicMock()
    client.raw = store
    store.values[live_turn.Turn(conversation, _TURN).key("alive")] = live_turn.TurnOwner(
        w.org_a.id, starter.id
    ).marker()
    live_turn.configure(client)
    try:
        stopped = await live_turn.request_stop(
            conversation, _TURN, live_turn.TurnOwner(asker_org.id, asker.id)
        )
    finally:
        live_turn.configure(None)
    marked = live_turn.Turn(conversation, _TURN).key("stop") in store.values
    assert stopped == marked
    return "allowed" if stopped else "filtered_out"


@case("M-RUN-102")
async def _(w: World) -> Outcome:
    return await _stopped(w, "P-MEMBER", started_by="P-MEMBER")


@case("M-RUN-103")
async def _(w: World) -> Outcome:
    return await _stopped(w, "P-OPERATOR", started_by="P-MEMBER")


@case("M-RUN-104")
async def _(w: World) -> Outcome:
    return await _stopped(w, "P-OTHER-ORG-OWNER", started_by="P-MEMBER")


@case("M-RUN-105")
async def _(w: World) -> Outcome:
    parked = await _web_chat_parked(w, "P-MEMBER", "ordinary")
    ctx = await _approvals_only_key(w)
    service = ParkedRunService(
        w.db, runner=AgentRunnerService(w.db), approvals=ApprovalService(w.db)
    )
    # The key's decision is the setup: it is recorded and queues no continuation (M-RUN-101).
    assert await _decided_in_web_chat(w, ctx, parked) == "filtered_out"

    async def resumed() -> object:
        try:
            return await service.resume(ctx, parked.run_id)
        except AuthorizationError as error:
            assert "A run a person started" in error.message, "refused for another reason"
            raise

    return await outcome(resumed)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_runs_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in runs.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
