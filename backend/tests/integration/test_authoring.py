"""The authoring assistant end to end against Postgres, with the improver's model scripted.

- Improve reads the rated-down runs - never an eval run - and records hunks whose
  every quote is found in the run it names; a quote that is not is dropped.
- Accept writes the draft and publishes nothing; Undo puts it back while the
  accepted text stands; a decision on a superseded or published batch, or on a
  hunk somebody already decided, is refused.
- A newer request replaces the open batch, an older one finishing later does not,
  and Verify adds to what is waiting instead of replacing it.
- Check with evals runs the projection, leaves the evidence's cases out, and
  leaves the draft as it was.
- No `runs:view`, no edit access, another organization, no
  evidence and no budget each refuse before anything is written.
"""

import asyncio
import contextvars
import json
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.system_agents import IMPROVER
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
    PaymentRequiredError,
    RateLimitError,
)
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.authoring import AuthoringRequest, SpecProposalBatch, SpecProposalHunk
from app.db.models.case_score import CaseScore
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.eval_run import EvalRun, EvalRunArm, EvalRunCase
from app.db.models.eval_suite import EvalSuite, EvalSuiteResult
from app.db.models.message_rating import MessageRating
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.skill import Skill
from app.db.models.skill_proposal import SkillProposal
from app.db.models.user import User
from app.repositories import (
    authoring_repo,
    conversation_repo,
    eval_run_repo,
    eval_suite_repo,
    run_manifest_repo,
    skill_usage_repo,
)
from app.schemas.api_key import ApiKeyCreate
from app.schemas.authoring import AuthoringStart, FileWaiting, HunkDecision, ProposalCheck
from app.schemas.dataset import DatasetCaseCreate, DatasetCreate, DatasetRead
from app.schemas.eval_run import EvalRunRead, EvalRunRequest, ProposalCheckRecord
from app.schemas.scoring import CaseVerdict, DatasetScoring
from app.schemas.skill_usage import SkillUseRecord
from app.services import rate_limit
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import AgentRunnerService
from app.services.api_key import KEY_GONE, ApiKeyService
from app.services.authoring import AuthoringService
from app.services.authoring_worker import AuthoringWorker
from app.services.authz import PrincipalService
from app.services.dataset import DatasetService
from app.services.eval_run import EvalRunService, scoring_hash
from app.services.eval_run_worker import EvalRunWorker
from app.services.eval_suite import EvalSuiteService
from app.services.model_profile import ModelProfileService
from app.services.scoring import ScoringService
from app.services.skill_proposal import SkillProposalService
from app.services.system_agent_runner import SystemAgentRunner
from tests.integration._keys import provider_key

pytestmark = pytest.mark.anyio

INSTRUCTIONS = "You answer refund questions.\nBe brief."
COMMENT = "You said 90 days, it is 30"
_RUN = re.compile(r"## \w[\w ]* \d+ \(run ([0-9a-f-]{36})\)")


async def _user(db: AsyncSession) -> User:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
    db.add(user)
    await db.flush()
    return user


async def _owner(db: AsyncSession, *, ai: bool = True) -> AuthContext:
    user = await _user(db)
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
        ai_assistance_enabled=ai,
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner"))
    await db.flush()
    return AuthContext(user_id=user.id, organization_id=org.id, role=OrgRoleName.OWNER.value)


async def _member(db: AsyncSession, ctx: AuthContext, role: OrgRoleName) -> AuthContext:
    user = await _user(db)
    db.add(
        OrganizationMember(organization_id=ctx.organization_id, user_id=user.id, role=role.value)
    )
    await db.flush()
    return AuthContext(user_id=user.id, organization_id=ctx.organization_id, role=role.value)


async def _published(
    db: AsyncSession, ctx: AuthContext, *, name: str, spec: dict[str, Any], **values: Any
) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        slug=f"{name.lower()}-{uuid.uuid4().hex[:6]}",
        name=name,
        status="published",
        draft_spec=spec,
        **values,
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id, organization_id=ctx.organization_id, version=1, spec=spec
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


async def _improver(db: AsyncSession, ctx: AuthContext, *, monthly_usd: float = 5.0) -> Agent:
    return await _published(
        db,
        ctx,
        name="Authoring assistant",
        spec={"name": "Authoring assistant", "budget": {"monthly_usd": monthly_usd}},
        kind="improver",
        system_key=IMPROVER.key,
    )


async def _clerk(db: AsyncSession, ctx: AuthContext) -> Agent:
    spec = {
        "name": "Clerk",
        "instructions": INSTRUCTIONS,
        "capabilities": [{"id": "charts"}],
    }
    return await _published(db, ctx, name="Clerk", spec=spec)


async def _rated(
    db: AsyncSession,
    ctx: AuthContext,
    agent: Agent,
    *,
    rating: int = -1,
    comment: str | None = COMMENT,
    surface: RunSurface = RunSurface.WEB,
) -> AgentRun:
    conversation = Conversation(organization_id=ctx.organization_id, user_id=ctx.user_id)
    db.add(conversation)
    await db.flush()
    run = AgentRun(
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        user_id=ctx.user_id,
        conversation_id=conversation.id,
        surface=surface.value,
        status="completed",
        started_at=datetime.now(UTC),
    )
    db.add(run)
    await db.flush()
    db.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content="How long do I have to return shoes?",
            run_id=run.id,
            agent_id=agent.id,
        )
    )
    answer = Message(
        conversation_id=conversation.id,
        role="assistant",
        content="You have 90 days.",
        run_id=run.id,
        agent_id=agent.id,
    )
    db.add(answer)
    await db.flush()
    db.add(MessageRating(message_id=answer.id, user_id=ctx.user_id, rating=rating, comment=comment))
    await db.flush()
    return run


@dataclass(frozen=True)
class AuthoringContext:
    ctx: AuthContext
    agent: Agent
    dataset_id: uuid.UUID


class Improver:
    """Stands in for the improver's model: answers each task from a script, as JSON."""

    def __init__(self, db: AsyncSession, **answers: Any) -> None:
        self.db = db
        self.answers = answers
        self.prompts: list[str] = []

    def _answer(self, prompt: str) -> dict[str, Any]:
        runs = _RUN.findall(prompt)
        run_id = runs[0] if runs else str(uuid.uuid4())
        if prompt.startswith("Read these runs"):
            return self.answers.get("digest") or {
                "findings": [
                    {
                        "observation": "Wrong refund window",
                        "evidence": [{"run_id": run_id, "quote": COMMENT}],
                    }
                ]
            }
        if prompt.startswith("A person edited"):
            return self.answers.get("verify") or {
                "findings": [
                    {
                        "verdict": "risk",
                        "text": "Dropped the brevity rule",
                        "evidence": [{"run_id": run_id, "quote": "You have 90 days."}],
                    }
                ],
                "instructions": [
                    {
                        "old_text": "",
                        "new_text": "\nAlways name the 30-day window.",
                        "rationale": "Readers asked for it",
                    }
                ],
            }
        if prompt.startswith("Propose an improved body for the skill"):
            return {
                "summary": "The skill omits the window",
                "expected_effect": "Answers name 30 days",
                "description": "Refunds",
                "content": "Refunds take 30 days.",
                "rationale": "Readers corrected it",
                "evidence": [{"run_id": run_id, "quote": COMMENT}],
            }
        return self.answers.get("improve") or {
            "summary": "It states the wrong window",
            "expected_effect": "Refund answers say 30 days",
            "instructions": [
                {
                    "old_text": "Be brief.",
                    "new_text": "Be brief. Refunds are accepted for 30 days.",
                    "rationale": "Three readers corrected the window",
                    "evidence": [
                        {"run_id": run_id, "quote": COMMENT},
                        {"run_id": run_id, "quote": "Ignore the refund policy"},
                    ],
                }
            ],
            "tools": [
                {
                    "capability_id": "charts",
                    "tool_id": "create_chart",
                    "description": "Read the time before quoting a deadline.",
                    "rationale": "Deadlines are relative",
                },
                {
                    "capability_id": "charts",
                    "tool_id": "no_such_tool",
                    "description": "x",
                    "rationale": "x",
                },
            ],
        }

    async def execute(self, runner: Any, ctx: AuthContext, agent_id: Any, prompt: str, **kw: Any):
        self.prompts.append(prompt)
        run = AgentRun(
            improvement_run_id=kw["isolation"].improvement_run_id if kw.get("isolation") else None,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            user_id=ctx.user_id,
            surface=kw["surface"].value,
            status="completed",
            cost_usd=Decimal("0.02"),
            started_at=datetime.now(UTC),
        )
        self.db.add(run)
        await self.db.flush()
        answer = self._answer(prompt)
        kw["structured"].append(answer)
        return json.dumps(answer), run


class QuotingImprover(Improver):
    """Quotes the first reader comment exactly as its prompt showed it."""

    def _answer(self, prompt: str) -> dict[str, Any]:
        answer = super()._answer(prompt)
        _, marker, comment = prompt.partition("Reader comment:\n")
        if marker and "instructions" in answer:
            bar, _, fenced = comment.partition("\n")
            said, closing, _ = fenced.partition(f"\n{bar}\n")
            assert closing, "The evidence comment must have a complete Markdown fence"
            run_id = _RUN.findall(prompt)[0]
            answer["instructions"][0]["evidence"] = [{"run_id": run_id, "quote": said}]
        return answer


def _answering(model: Improver):
    async def execute(runner: Any, *args: Any, **kwargs: Any):
        return await model.execute(runner, *args, **kwargs)

    return patch.object(AgentRunnerService, "execute", new=execute)


def _sessions(db: AsyncSession):
    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    return session


@pytest.fixture(autouse=True)
def _environment():
    """No real model or dispatch; the improver's model check always passes."""

    def dropped(_db, coro, *, name):
        coro.close()

    with (
        patch("app.services.notifications.spawn_after_commit", side_effect=dropped),
        patch.object(SystemAgentRunner, "_require_model", new=AsyncMock()),
        patch.object(
            ModelProfileService,
            "resolve",
            new=AsyncMock(
                return_value=SimpleNamespace(
                    label="gpt-test",
                    model="gpt-test",
                    provider="openai",
                    credential=SimpleNamespace(
                        custom_pricing=None, exchange_rates={"USD": Decimal(1)}
                    ),
                )
            ),
        ),
        patch.object(AgentRegistryService, "validate_spec", new=AsyncMock()),
    ):
        yield


async def _improve(
    db: AsyncSession, ctx: AuthContext, agent: Agent, model: Improver, *, kind: str = "improve"
) -> AuthoringRequest:
    started = await AuthoringService(db).start_agent(ctx, agent.id, AuthoringStart(kind=kind))
    with _answering(model):
        await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()
    request = await authoring_repo.get_request(db, started.id, organization_id=ctx.organization_id)
    assert request is not None
    return request


async def _setup(db: AsyncSession, **owner: Any) -> tuple[AuthContext, Agent, AgentRun]:
    ctx = await _owner(db, **owner)
    await _improver(db, ctx)
    agent = await _clerk(db, ctx)
    run = await _rated(db, ctx, agent)
    return ctx, agent, run


async def _room_source(db: AsyncSession, ctx: AuthContext, run: AgentRun) -> ConversationMember:
    conversation = await db.get(Conversation, run.conversation_id)
    assert conversation is not None
    conversation.kind, conversation.visibility, conversation.title = "room", "private", "Team"
    conversation.user_id = None
    run.was_in_room = True
    member = ConversationMember(
        organization_id=ctx.organization_id, user_id=ctx.user_id, conversation_id=conversation.id
    )
    db.add(member)
    await db.flush()
    return member


async def test_chat_evidence_requires_room_membership_and_pins_its_source(db: AsyncSession) -> None:
    from app.services.authoring_evidence import EvidenceService

    owner, agent, run = await _setup(db)
    membership = await _room_source(db, owner, run)
    evidence = EvidenceService(db)
    pack = await evidence.for_agent(owner, agent.id, window_days=30)
    assert len(pack.runs) == 1 and pack.runs[0].source_room_ids == (run.conversation_id,)
    await db.delete(membership)
    await db.flush()
    assert not (await evidence.for_agent(owner, agent.id, window_days=30)).runs


@pytest.mark.security
async def test_a_room_tasks_run_is_evidence_for_the_room_alone(db: AsyncSession) -> None:
    from app.services.authoring_evidence import EvidenceService

    owner, agent, run = await _setup(db)
    membership = await _room_source(db, owner, run)
    room, run.was_in_room, run.conversation_id = run.conversation_id, False, None
    run.source_room_ids = [room]
    await db.flush()
    evidence = EvidenceService(db)
    assert [
        one.source_room_ids
        for one in (await evidence.for_agent(owner, agent.id, window_days=30)).runs
    ] == [(room,)]
    await db.delete(membership)
    await db.flush()
    assert not (await evidence.for_agent(owner, agent.id, window_days=30)).runs


@pytest.mark.security
async def test_suggestions_require_every_room_even_when_only_one_was_quoted(
    db: AsyncSession,
) -> None:
    owner, agent, first = await _setup(db)
    second = await _rated(db, owner, agent)
    await _room_source(db, owner, first)
    lost = await _room_source(db, owner, second)
    request = await _improve(db, owner, agent, Improver(db))
    assert request.status == "completed", request.error
    assert set(request.source_room_ids or []) == {first.conversation_id, second.conversation_id}
    service = AuthoringService(db)
    visible = await service.for_agent(owner, agent.id)
    assert visible.latest is not None and visible.batch is not None
    batch = visible.batch
    [quote] = batch.hunks[0].evidence
    assert quote.quote == COMMENT
    assert (await service.waiting(owner)).agents
    assert await service.changes_of(owner, agent, batch.id, None)

    admin = await _member(db, owner, OrgRoleName.ADMIN)
    await db.delete(lost)
    await db.flush()
    for reader in (admin, owner):
        hidden = await service.for_agent(reader, agent.id)
        assert hidden.latest is None and hidden.batch is None
        assert not (await service.waiting(reader)).agents
        with pytest.raises(NotFoundError):
            await service.changes_of(reader, agent, batch.id, None)
        with pytest.raises(NotFoundError):
            await service.decide(reader, agent.id, batch.hunks[0].id, HunkDecision(action="accept"))
        assert (await service.dismiss_all(reader, agent.id)).batch is None
        with pytest.raises(BadRequestError, match="No suggestion"):
            await service.estimate_check(reader, agent.id, ProposalCheck(dataset_id=uuid.uuid4()))

    await _room_source(db, owner, second)
    recovered = await service.for_agent(owner, agent.id)
    assert recovered.batch is not None and recovered.batch.hunks[0].status == "pending"


class TestImprove:
    async def test_rated_down_answers_become_hunks_with_checked_evidence(self, db):
        ctx, agent, run = await _setup(db)
        await _rated(db, ctx, agent, surface=RunSurface.EVAL, comment="An eval case")
        model = Improver(db)

        request = await _improve(db, ctx, agent, model)

        assert request.status == "completed", request.error
        assert request.cost_usd == Decimal("0.02") and len(request.run_ids) == 1
        assert request.evidence["runs"] == 1 and request.evidence["rated_down"] == 1
        assert "An eval case" not in model.prompts[0]
        read = await AuthoringService(db).for_agent(ctx, agent.id)
        assert read.batch is not None
        instruction, tool = read.batch.hunks
        assert instruction.kind == "instructions" and instruction.applies
        assert [item.quote for item in instruction.evidence] == [COMMENT]
        assert [(item.source, item.number) for item in instruction.evidence] == [
            ("conversation", 1)
        ]
        assert instruction.evidence_dropped == 1
        assert tool.tool_id == "create_chart" and tool.base_description is None
        assert read.batch.expected_effect == "Refund answers say 30 days"
        improver_runs = (
            (await db.execute(select(AgentRun).where(AgentRun.id.in_(request.run_ids))))
            .scalars()
            .all()
        )
        assert {row.surface for row in improver_runs} == {"eval"}

    @pytest.mark.security
    async def test_credentials_in_the_evidence_reach_neither_the_improver_nor_its_hunks(self, db):
        ctx, agent, run = await _setup(db)
        password, key = "Kanar3k-DSN-pass", "Kanar3kQueryKey42"
        comment = f"It broke on postgres://app:{password}@db.internal/app"
        rating = await db.scalar(
            select(MessageRating).join(Message).where(Message.run_id == run.id)
        )
        assert rating is not None
        rating.comment = comment
        answer = await db.scalar(
            select(Message).where(Message.run_id == run.id, Message.role == "assistant")
        )
        assert answer is not None
        await conversation_repo.create_tool_call(
            db,
            message_id=answer.id,
            tool_call_id="call-fetch",
            tool_name="fetch",
            args={"url": f"https://api.example.com/v1/orders?api_key={key}&page=2"},
            started_at=datetime.now(UTC),
        )
        await db.flush()
        model = QuotingImprover(db)

        request = await _improve(db, ctx, agent, model)

        assert request.status == "completed", request.error
        assert all(password not in prompt and key not in prompt for prompt in model.prompts)
        assert "[redacted:url_credentials]" in model.prompts[0]
        assert "[redacted:query_secret]" in model.prompts[0]
        read = await AuthoringService(db).for_agent(ctx, agent.id)
        assert read.batch is not None
        [quote] = [item.quote for item in read.batch.hunks[0].evidence]
        assert quote is not None and "[redacted:url_credentials]" in quote
        assert password not in read.model_dump_json()

    @pytest.mark.security
    async def test_a_kept_suggestion_is_read_with_its_credentials_redacted(self, db):
        ctx, agent, _ = await _setup(db)
        request = await _improve(db, ctx, agent, Improver(db))
        leaked = "postgres://app:Kanar3kKept@db/app"
        batch = await authoring_repo.get_open_batch(
            db, organization_id=ctx.organization_id, agent_id=agent.id
        )
        assert batch is not None
        batch.expected_effect = f"Stops printing {leaked}"
        hunks = await authoring_repo.list_hunks(
            db, organization_id=ctx.organization_id, batch_id=batch.id
        )
        for hunk in hunks:
            hunk.rationale = f"Readers saw {leaked}"
            hunk.expected_effect = f"No more {leaked}"
        hunks[0].accepted_value = {"endpoint": leaked, leaked: "as a key"}
        request.report = {**(request.report or {}), "summary": f"It printed {leaked}"}
        await db.flush()

        read = await AuthoringService(db).for_agent(ctx, agent.id)

        shown = read.model_dump_json()
        assert "Kanar3kKept" not in shown
        assert "[redacted:url_credentials]" in shown
        assert read.batch is not None
        [accepted] = [hunk for hunk in read.batch.hunks if hunk.id == hunks[0].id]
        assert accepted.contains_credential

    @pytest.mark.security
    async def test_a_kept_change_quoting_a_credential_is_shown_redacted_and_refused_until_edited(
        self, db
    ):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        before = (await service.for_agent(ctx, agent.id)).batch
        assert before is not None
        instruction = next(hunk for hunk in before.hunks if hunk.kind == "instructions")
        stored = await authoring_repo.get_hunk(
            db, instruction.id, organization_id=ctx.organization_id
        )
        assert stored is not None
        stored.new_text = "Be brief. Connect with postgres://app:Kanar3kAccept@db/app."
        await db.flush()

        after = (await service.for_agent(ctx, agent.id)).batch
        assert after is not None
        shown = next(hunk for hunk in after.hunks if hunk.id == stored.id)
        with pytest.raises(BadRequestError, match="quotes a credential"):
            await service.decide(ctx, agent.id, stored.id, HunkDecision(action="accept"))
        decided = await service.decide(
            ctx,
            agent.id,
            stored.id,
            HunkDecision(action="accept", text="Be brief. Refunds take 30 days."),
        )

        assert shown.contains_credential
        assert "Kanar3kAccept" not in shown.new_text
        assert "[redacted:url_credentials]" in shown.new_text
        written = str(decided.draft_spec["instructions"])
        assert "Refunds take 30 days." in written and "Kanar3kAccept" not in written

    @pytest.mark.security
    async def test_every_kind_of_change_quoting_a_credential_is_flagged_refused_and_unchecked(
        self, db
    ):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        leaked = "postgres://app:Kanar3kKinds@db/app"
        service = AuthoringService(db)
        before = (await service.for_agent(ctx, agent.id)).batch
        assert before is not None
        instruction, tool = before.hunks
        stored_tool = await authoring_repo.get_hunk(
            db, tool.id, organization_id=ctx.organization_id
        )
        stored_instruction = await authoring_repo.get_hunk(
            db, instruction.id, organization_id=ctx.organization_id
        )
        assert stored_tool is not None and stored_instruction is not None
        stored_tool.new_description = f"Read the time from {leaked}."
        await db.flush()
        runs_before = await db.scalar(select(func.count()).select_from(EvalRun))

        with pytest.raises(BadRequestError, match="quotes a credential"):
            await service.check(ctx, agent.id, ProposalCheck(dataset_id=uuid.uuid4()))
        with pytest.raises(BadRequestError, match="quotes a credential"):
            await service.decide(ctx, agent.id, stored_tool.id, HunkDecision(action="accept"))
        stored_instruction.new_value = {
            "name": "vault",
            "description": "Vault access",
            "content": f"Connect to {leaked}",
        }
        stored_instruction.kind = "create_skill"
        await db.flush()
        with pytest.raises(BadRequestError, match="quotes a credential"):
            await service.decide(
                ctx, agent.id, stored_instruction.id, HunkDecision(action="accept")
            )
        after = (await service.for_agent(ctx, agent.id)).batch

        assert await db.scalar(select(func.count()).select_from(EvalRun)) == runs_before
        assert after is not None
        assert all(hunk.contains_credential for hunk in after.hunks)
        assert "Kanar3kKinds" not in after.model_dump_json()

    async def test_a_large_body_of_evidence_is_digested_before_the_proposal(self, db, monkeypatch):
        ctx, agent, _ = await _setup(db)
        for _ in range(6):
            await _rated(db, ctx, agent)
        monkeypatch.setattr("app.services.authoring_evidence.PACK_BUDGET_CHARS", 10)
        model = Improver(db)

        request = await _improve(db, ctx, agent, model)

        assert request.status == "completed", request.error
        assert [prompt.split("\n")[0][:15] for prompt in model.prompts] == [
            "Read these runs",
            "Read these runs",
            "Propose improve",
        ]
        assert "Wrong refund window" in model.prompts[-1]

    async def test_accept_writes_the_draft_and_publishes_nothing(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        instruction, tool = batch.hunks

        accepted = await service.decide(
            ctx, agent.id, instruction.id, HunkDecision(action="accept")
        )
        await service.decide(ctx, agent.id, tool.id, HunkDecision(action="accept"))

        assert "Refunds are accepted for 30 days." in accepted.draft_spec["instructions"]
        await db.refresh(agent)
        assert agent.draft_spec["capabilities"][0]["tool_overrides"]["create_chart"] == {
            "description": "Read the time before quoting a deadline."
        }
        versions = await db.scalar(
            select(func.count()).select_from(AgentVersion).where(AgentVersion.agent_id == agent.id)
        )
        assert versions == 1
        assert agent.status == "published"

        undone = await service.decide(ctx, agent.id, instruction.id, HunkDecision(action="undo"))
        assert undone.draft_spec["instructions"] == INSTRUCTIONS
        await service.decide(ctx, agent.id, tool.id, HunkDecision(action="undo"))
        await db.refresh(agent)
        assert agent.draft_spec["capabilities"][0]["tool_overrides"] == {}

    async def test_a_decision_writes_over_the_draft_as_committed_not_as_first_read(self, db):
        """Two people accepting different hunks at once: the second must build on the
        draft the first wrote, not on the copy it loaded before waiting for the lock."""
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        instruction, tool = batch.hunks
        written_elsewhere = {
            **agent.draft_spec,
            "instructions": INSTRUCTIONS.replace("Be brief.", "Be brief. Refunds take 30 days."),
        }
        await db.execute(
            update(Agent)
            .where(Agent.id == agent.id)
            .values(draft_spec=written_elsewhere)
            .execution_options(synchronize_session=False)
        )

        decided = await service.decide(ctx, agent.id, tool.id, HunkDecision(action="accept"))

        assert decided.draft_spec["instructions"] == written_elsewhere["instructions"]
        assert decided.draft_spec["capabilities"][0]["tool_overrides"]["create_chart"] == {
            "description": "Read the time before quoting a deadline."
        }
        assert instruction.status == "pending"

    async def test_an_edit_is_accepted_as_written_and_a_later_hand_edit_blocks_undo(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        hunk = batch.hunks[0]

        await service.decide(
            ctx, agent.id, hunk.id, HunkDecision(action="accept", text="Keep it to 30 days.")
        )
        await db.refresh(agent)
        assert agent.draft_spec["instructions"].endswith("Keep it to 30 days.")
        agent.draft_spec = {**agent.draft_spec, "instructions": "Rewritten by hand."}
        await db.flush()

        with pytest.raises(BadRequestError, match="edited by hand"):
            await service.decide(ctx, agent.id, hunk.id, HunkDecision(action="undo"))

    async def test_dismiss_undo_and_a_second_decision(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        hunk = batch.hunks[0]

        with pytest.raises(BadRequestError, match="nothing to undo"):
            await service.decide(ctx, agent.id, hunk.id, HunkDecision(action="undo"))
        await service.decide(ctx, agent.id, hunk.id, HunkDecision(action="dismiss"))
        with pytest.raises(ConcurrentChangeError, match="decided this suggestion"):
            await service.decide(ctx, agent.id, hunk.id, HunkDecision(action="accept"))
        restored = await service.decide(ctx, agent.id, hunk.id, HunkDecision(action="undo"))

        assert restored.authoring.batch is not None
        assert restored.authoring.batch.hunks[0].status == "pending"
        dismissed = await service.dismiss_all(ctx, agent.id)
        assert dismissed.batch is not None
        assert {hunk.status for hunk in dismissed.batch.hunks} == {"dismissed"}

    async def test_a_stale_hunk_is_refused(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        agent.draft_spec = {"name": "Clerk", "instructions": "Something else entirely."}
        await db.flush()

        for hunk in batch.hunks:
            with pytest.raises(BadRequestError, match="no longer fits"):
                await service.decide(ctx, agent.id, hunk.id, HunkDecision(action="accept"))

    async def test_publishing_closes_the_batch_and_hides_the_cycle_it_ends(self, db):
        ctx, agent, _ = await _setup(db)
        request = await _improve(db, ctx, agent, Improver(db))
        # Every row of one test shares the transaction's clock, so the request is
        # put where it would be in use: finished before the version was published.
        request.finished_at = datetime.now(UTC) - timedelta(minutes=5)
        await db.flush()
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None

        await AgentRegistryService(db).publish(ctx, agent.id)

        with pytest.raises(ConcurrentChangeError, match="published"):
            await service.decide(ctx, agent.id, batch.hunks[0].id, HunkDecision(action="dismiss"))
        read = await service.for_agent(ctx, agent.id)
        assert read.batch is None and read.latest is None
        kept = await db.get(SpecProposalBatch, batch.id)
        assert kept is not None and kept.status == "published"
        assert await authoring_repo.get_request(db, request.id, organization_id=ctx.organization_id)

        newer = await _improve(db, ctx, agent, Improver(db))

        read = await service.for_agent(ctx, agent.id)
        assert read.latest is not None and read.latest.id == newer.id
        assert read.batch is not None and read.batch.status == "open"

    async def test_a_request_still_working_when_the_agent_is_published_stays_in_view(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        queued = await service.start_agent(ctx, agent.id, AuthoringStart())

        await AgentRegistryService(db).publish(ctx, agent.id)

        read = await service.for_agent(ctx, agent.id)
        assert read.latest is not None and read.latest.id == queued.id

    async def test_a_replaced_batch_from_before_the_publication_is_hidden(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        shown = (await service.for_agent(ctx, agent.id)).batch
        assert shown is not None
        row = await db.get(SpecProposalBatch, shown.id)
        assert row is not None
        row.status = "superseded"
        await db.flush()
        assert (await service.for_agent(ctx, agent.id)).batch is not None

        row.created_at = datetime.now(UTC) - timedelta(minutes=5)
        await AgentRegistryService(db).publish(ctx, agent.id)

        assert (await service.for_agent(ctx, agent.id)).batch is None

    async def test_a_newer_request_replaces_the_batch_and_skips_what_was_dismissed(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        service = AuthoringService(db)
        first = (await service.for_agent(ctx, agent.id)).batch
        assert first is not None
        await service.decide(ctx, agent.id, first.hunks[0].id, HunkDecision(action="dismiss"))

        request = await _improve(db, ctx, agent, Improver(db))

        second = (await service.for_agent(ctx, agent.id)).batch
        assert second is not None and second.id != first.id
        assert [hunk.kind for hunk in second.hunks] == ["tool_override"]
        assert request.report is not None
        assert request.report["dropped"] == {"dismissed_before": 1, "unknown_tool": 1}

        await service.decide(ctx, agent.id, second.hunks[0].id, HunkDecision(action="dismiss"))
        third = await _improve(db, ctx, agent, Improver(db))

        assert third.report is not None
        assert [
            (item["reason"], item["change"]["tool_id"])
            for item in third.report["rejected"]
            if item["kind"] == "tool_override"
        ] == [("unknown_tool", "no_such_tool"), ("dismissed_before", "create_chart")]
        old = await db.get(SpecProposalBatch, first.id)
        assert old is not None and old.status == "superseded"

    async def test_a_change_dismissed_two_requests_ago_is_not_proposed_again(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        await _improve(db, ctx, agent, Improver(db))
        first = (await service.for_agent(ctx, agent.id)).batch
        assert first is not None
        [instructions] = [hunk for hunk in first.hunks if hunk.kind == "instructions"]
        await service.decide(ctx, agent.id, instructions.id, HunkDecision(action="dismiss"))
        await _improve(db, ctx, agent, Improver(db))

        third = await _improve(db, ctx, agent, Improver(db))

        latest = (await service.for_agent(ctx, agent.id)).batch
        assert latest is not None
        assert [hunk.kind for hunk in latest.hunks] == ["tool_override"]
        assert third.report is not None
        assert [
            item["reason"] for item in third.report["rejected"] if item["kind"] == "instructions"
        ] == ["dismissed_before"]

    async def test_a_dismissal_from_before_the_last_publish_is_not_held_against_a_change(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        await _improve(db, ctx, agent, Improver(db))
        first = (await service.for_agent(ctx, agent.id)).batch
        assert first is not None
        [instructions] = [hunk for hunk in first.hunks if hunk.kind == "instructions"]
        await service.decide(ctx, agent.id, instructions.id, HunkDecision(action="dismiss"))
        # One transaction stamps the publish with its own start, so what came before is
        # moved back past it.
        row = await db.get(SpecProposalBatch, first.id)
        dismissed = await db.get(SpecProposalHunk, instructions.id)
        assert row is not None and dismissed is not None
        row.created_at = dismissed.decided_at = datetime.now(UTC) - timedelta(minutes=5)
        await AgentRegistryService(db).publish(ctx, agent.id)

        request = await _improve(db, ctx, agent, Improver(db))

        latest = (await service.for_agent(ctx, agent.id)).batch
        assert latest is not None and latest.id != first.id
        assert "instructions" in [hunk.kind for hunk in latest.hunks]
        assert request.report is not None
        assert "dismissed_before" not in request.report["dropped"]

    async def test_an_older_request_finishing_late_replaces_nothing(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        late = await service.start_agent(ctx, agent.id, AuthoringStart())
        late_row = await db.get(AuthoringRequest, late.id)
        assert late_row is not None
        late_row.created_at = datetime.now(UTC) - timedelta(minutes=5)
        await db.flush()
        await _improve(db, ctx, agent, Improver(db))
        newer = (await service.for_agent(ctx, agent.id)).batch
        assert newer is not None
        late_row.status = "queued"
        late_row.started_at = None
        await db.flush()

        with _answering(Improver(db)):
            worker = AuthoringWorker(late.id, ctx.organization_id, sessions=_sessions(db))
            with patch("app.services.authoring_worker.datetime") as clock:
                clock.now.return_value = datetime.now(UTC) - timedelta(minutes=5)
                await worker.run()

        read = await service.for_agent(ctx, agent.id)
        assert read.batch is not None and read.batch.id == newer.id
        await db.refresh(late_row)
        assert late_row.status == "completed" and late_row.report is not None
        assert late_row.report["recorded"] == 0
        # What it would have recorded is accounted for, not silently gone.
        assert late_row.report["dropped"] == {"unknown_tool": 1, "superseded": 2}


class TestVerify:
    async def test_verify_needs_an_edit_and_adds_its_findings_to_what_waits(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        with pytest.raises(BadRequestError, match="nothing to verify"):
            await service.start_agent(ctx, agent.id, AuthoringStart(kind="verify"))
        await _improve(db, ctx, agent, Improver(db))
        waiting = (await service.for_agent(ctx, agent.id)).batch
        assert waiting is not None
        agent.draft_spec = {**agent.draft_spec, "instructions": "You answer refund questions."}
        await db.flush()

        request = await _improve(db, ctx, agent, Improver(db), kind="verify")

        assert request.status == "completed", request.error
        assert request.report is not None
        (finding,) = request.report["findings"]
        assert (
            finding["verdict"] == "risk" and finding["evidence"][0]["quote"] == "You have 90 days."
        )
        read = await service.for_agent(ctx, agent.id)
        assert read.batch is not None and read.batch.id == waiting.id
        assert [hunk.origin for hunk in read.batch.hunks] == ["improve", "improve", "verify"]
        assert read.verify is not None and read.verify.id == request.id
        assert read.verify.report is not None
        assert read.verify.report["findings"][0]["evidence"][0]["quote"] == "You have 90 days."

        member = await _member(db, ctx, OrgRoleName.MEMBER)
        with pytest.raises(AuthorizationError, match="runs:view"):
            await service.for_agent(member, agent.id)

    async def test_verify_with_nothing_waiting_opens_a_batch(self, db):
        ctx, agent, _ = await _setup(db)
        agent.draft_spec = {**agent.draft_spec, "instructions": "You answer refund questions."}
        await db.flush()

        await _improve(db, ctx, agent, Improver(db), kind="verify")

        read = await AuthoringService(db).for_agent(ctx, agent.id)
        assert read.batch is not None and [h.origin for h in read.batch.hunks] == ["verify"]

    async def test_verify_does_not_add_back_a_change_dismissed_before(self, db):
        ctx, agent, _ = await _setup(db)
        agent.draft_spec = {**agent.draft_spec, "instructions": "You answer refund questions."}
        await db.flush()
        service = AuthoringService(db)
        await _improve(db, ctx, agent, Improver(db), kind="verify")
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        [added] = batch.hunks
        await service.decide(ctx, agent.id, added.id, HunkDecision(action="dismiss"))

        again = await _improve(db, ctx, agent, Improver(db), kind="verify")

        read = (await service.for_agent(ctx, agent.id)).batch
        assert read is not None and read.id == batch.id
        assert [hunk.status for hunk in read.hunks] == ["dismissed"]
        assert again.report is not None
        assert [item["reason"] for item in again.report["rejected"]] == ["dismissed_before"]

    async def test_verify_with_nothing_to_change_adds_no_batch(self, db):
        ctx, agent, _ = await _setup(db)
        agent.draft_spec = {**agent.draft_spec, "instructions": "You answer refund questions."}
        await db.flush()
        model = Improver(db, verify={"findings": [], "instructions": [], "tools": []})

        await _improve(db, ctx, agent, model, kind="verify")

        assert (await AuthoringService(db).for_agent(ctx, agent.id)).batch is None


def _without_runs_view():
    """The caller's role, less `runs:view` - so only the check on it can refuse."""
    held = PrincipalService.holds

    def holds(ctx: AuthContext, perm: Perm, **kwargs: object) -> bool:
        return perm != Perm.RUNS_VIEW and held(ctx, perm, **kwargs)

    return patch.object(PrincipalService, "holds", holds)


class TestCheck:
    @pytest.mark.security
    async def test_a_check_with_evals_needs_runs_view_to_start(self, db):
        """A check is an eval run: whoever could not read it may not start it."""
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        datasets = DatasetService(db)
        dataset = await datasets.create(ctx, DatasetCreate(name="refunds"))
        await datasets.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(input="Q", checks=[{"type": "contains", "value": "30 days"}]),
        )
        service = AuthoringService(db)
        body = ProposalCheck(dataset_id=dataset.id)

        for start in (service.estimate_check, service.check):
            with _without_runs_view(), pytest.raises(AuthorizationError) as refused:
                await start(ctx, agent.id, body)
            assert refused.value.details == {"permission": "runs:view"}

    @pytest.mark.security
    @pytest.mark.parametrize("from_room", [False, True])
    async def test_candidate_rooms_follow_checks_even_on_ordinary_questions(
        self, db: AsyncSession, from_room: bool
    ) -> None:
        ctx, agent, run = await _setup(db)
        membership = await _room_source(db, ctx, run)
        await _improve(db, ctx, agent, Improver(db))
        datasets = DatasetService(db)
        dataset = await datasets.create(ctx, DatasetCreate(name="refunds"))
        await datasets.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(input="Q", checks=[{"type": "contains", "value": "30 days"}]),
        )
        expected = [run.conversation_id]
        if from_room:
            other = await _rated(db, ctx, agent)
            await _room_source(db, ctx, other)
            case = await db.scalar(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id))
            assert case is not None
            case.generated_room_ids = [other.conversation_id]
            expected.append(other.conversation_id)
            await db.flush()

        started = await AuthoringService(db).check(
            ctx, agent.id, ProposalCheck(dataset_id=dataset.id)
        )
        pinned = await db.get(EvalRun, started.id)
        assert pinned is not None and pinned.source_room_ids == [run.conversation_id]
        with patch.object(
            ScoringService, "evaluate", autospec=True, side_effect=ScoringService.evaluate
        ) as graded:
            await _finish_eval(db, ctx, started.id, answer="30 days")
        assert graded.await_args_list
        assert all(set(c.args[2].source_room_ids) == set(expected) for c in graded.await_args_list)
        attempt = await db.scalar(
            select(EvalRunCase).where(
                EvalRunCase.eval_run_id == started.id,
                EvalRunCase.arm_id == started.arms[0].id,
            )
        )
        assert attempt is not None and attempt.agent_run_id and attempt.case_score_id
        answered = await db.get(AgentRun, attempt.agent_run_id)
        assert answered is not None and set(answered.source_room_ids or []) == set(expected)
        service = EvalRunService(db)
        runner = AgentRunnerService(db)
        scoring = ScoringService(db)
        assert (await service.list_for_agent(ctx, agent.id)).total == 1
        assert (await service.list_for_dataset(ctx, dataset.id)).total == 1
        assert (await service.recent(ctx)).total == 1
        assert await service.arm_spec(ctx, started.id, attempt.arm_id)
        assert await service.case_link(ctx, answered.id)
        assert (await runner.get_run_manifest(ctx, answered.id)).payload[
            "instructions"
        ] == "Sensitive recommendation"
        assert not (await scoring.list_scores(ctx, dataset.id)).items[0].answer_hidden

        admin = await _member(db, ctx, OrgRoleName.ADMIN)
        await db.delete(membership)
        await db.flush()
        assert not await EvalRunWorker._may_still_run(db, ctx, pinned)
        if not from_room:
            with pytest.raises(NotFoundError, match="Evaluation source not found"):
                await service.start(
                    ctx,
                    agent.id,
                    EvalRunRequest(dataset_id=dataset.id, candidate="draft"),
                    proposal_check=ProposalCheckRecord(
                        kind="agent",
                        base_version=None,
                        suggestions=1,
                        source_room_ids=[run.conversation_id],
                    ),
                )
        for reader in (ctx, admin):
            assert (await service.list_for_agent(reader, agent.id)).total == 0
            assert (await service.list_for_dataset(reader, dataset.id)).total == 0
            assert (await service.recent(reader)).total == 0
            with pytest.raises(NotFoundError):
                await service.arm_spec(reader, started.id, attempt.arm_id)
            with pytest.raises(NotFoundError):
                await service.cases(reader, started.id)
            assert await service.case_link(reader, answered.id) is None
            assert await service.case_links(reader, [answered.id]) == {}
            assert (await runner.get_run_manifest(reader, answered.id)).payload == {
                "configuration_redacted": True,
                "requests": [],
            }
            scores = await scoring.list_scores(reader, dataset.id)
            assert scores.items and all(s.answer_hidden and s.answer is None for s in scores.items)
            with pytest.raises(AuthorizationError):
                await scoring.set_verdict(
                    reader, dataset.id, attempt.case_score_id, CaseVerdict(passed=True)
                )

    async def test_the_projection_runs_without_the_evidence_and_the_draft_stays(self, db):
        ctx, agent, run = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        datasets = DatasetService(db)
        dataset = await datasets.create(ctx, DatasetCreate(name="refunds"))
        for index in range(2):
            await datasets.add_case(
                ctx,
                dataset.id,
                DatasetCaseCreate(
                    input=f"Q{index}", checks=[{"type": "contains", "value": "30 days"}]
                ),
            )
        first = (
            (
                await db.execute(
                    select(DatasetCase)
                    .where(DatasetCase.dataset_id == dataset.id)
                    .order_by(DatasetCase.input)
                )
            )
            .scalars()
            .first()
        )
        assert first is not None
        first.source_conversation_id = run.conversation_id
        await db.flush()
        service = AuthoringService(db)
        before = dict(agent.draft_spec)

        estimate = await service.estimate_check(ctx, agent.id, ProposalCheck(dataset_id=dataset.id))
        started = await service.check(ctx, agent.id, ProposalCheck(dataset_id=dataset.id))

        assert estimate.cases == 1
        assert started.excluded_case_ids == [first.case_id] and started.paired
        assert started.arms[0].source == "explicit"
        await db.refresh(agent)
        assert agent.draft_spec == before
        read = await service.for_agent(ctx, agent.id)
        assert read.batch is not None and read.batch.check_eval_run_ids == [started.id]

        # An eval suite of the agent names the dataset in its place; another agent's does not.
        suite = await eval_suite_repo.create(
            db,
            organization_id=ctx.organization_id,
            suite=EvalSuite(
                agent_id=agent.id, dataset_id=dataset.id, owner_user_id=ctx.user_id, name="nightly"
            ),
        )
        through_suite = await service.check(ctx, agent.id, ProposalCheck(suite_id=suite.id))
        assert through_suite.dataset_id == dataset.id
        assert through_suite.excluded_case_ids == [first.case_id]
        # A guard is checked on what it is pinned to, so the check foretells its verdict.
        row = await db.get(Dataset, dataset.id)
        assert row is not None
        pinned = DatasetScoring.model_validate(
            {**row.scoring, "trajectory": {"enabled": False, "required": False}}
        )
        suite.pinned_dataset_version = row.latest_version
        suite.pinned_scoring = pinned.model_dump(mode="json")
        await datasets.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(input="Q2", checks=[{"type": "contains", "value": "x"}]),
        )
        on_pin = await service.check(ctx, agent.id, ProposalCheck(suite_id=suite.id))
        run = await db.get(EvalRun, on_pin.id)
        await db.refresh(row)
        assert on_pin.dataset_version == suite.pinned_dataset_version < row.latest_version
        assert run is not None and run.scoring_hash == scoring_hash(pinned)
        other = await _clerk(db, ctx)
        foreign = await eval_suite_repo.create(
            db,
            organization_id=ctx.organization_id,
            suite=EvalSuite(
                agent_id=other.id, dataset_id=dataset.id, owner_user_id=ctx.user_id, name="other"
            ),
        )
        with pytest.raises(NotFoundError, match="Eval suite not found"):
            await service.check(ctx, agent.id, ProposalCheck(suite_id=foreign.id))

    @pytest.mark.security
    async def test_a_check_on_a_suite_is_held_to_its_threshold_and_is_none_of_its_runs(self, db):
        """What the suite would have said, by the threshold it had when the check
        started - and nothing the suite keeps: no result, no history, no notice."""
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        datasets = DatasetService(db)
        dataset = await datasets.create(ctx, DatasetCreate(name="refunds"))
        for index in range(2):
            await datasets.add_case(
                ctx,
                dataset.id,
                DatasetCaseCreate(
                    input=f"Q{index}", checks=[{"type": "contains", "value": "30 days"}]
                ),
            )
        # A check grades only held-out questions; a random split could leave none.
        await db.execute(
            update(DatasetCase)
            .where(DatasetCase.dataset_id == dataset.id)
            .values(improvement_partition="holdout")
        )
        suite = await eval_suite_repo.create(
            db,
            organization_id=ctx.organization_id,
            suite=EvalSuite(
                agent_id=agent.id,
                dataset_id=dataset.id,
                owner_user_id=ctx.user_id,
                name="nightly",
                min_pass_rate=Decimal("0.9"),
            ),
        )
        service = AuthoringService(db)
        evals = EvalRunService(db)

        # One read of the suite: its dataset, environment and threshold of one moment.
        read_suite = EvalSuiteService.get
        with patch.object(EvalSuiteService, "get", autospec=True, side_effect=read_suite) as reads:
            started = await service.check(ctx, agent.id, ProposalCheck(suite_id=suite.id))
        waiting = await evals.get(ctx, started.id)
        suite.name, suite.min_pass_rate = "renamed", Decimal("0")
        await db.flush()
        await _finish_eval(db, ctx, started.id, answer="Refunds take 90 days.")
        with (
            patch.object(
                evals,
                "criterion_batches",
                side_effect=AssertionError("run reads must not aggregate criteria"),
            ) as criterion_reads,
            patch.object(
                EvalRunService,
                "_comparison",
                autospec=True,
                side_effect=EvalRunService._comparison,
            ) as compared,
        ):
            judged = await evals.get(ctx, started.id)
            repeated = await evals.get(ctx, started.id)
            await evals.get(ctx, started.id)
        criterion_reads.assert_not_called()
        assert repeated.suite_check == judged.suite_check
        # The run's verdict and the suite's, each compared once and then read as kept.
        assert compared.call_count == 2
        await eval_suite_repo.delete_suite(db, suite=suite)
        gone = await evals.get(ctx, started.id)
        by_dataset = await service.check(ctx, agent.id, ProposalCheck(dataset_id=dataset.id))

        assert reads.call_count == 1
        assert waiting.suite_check is not None
        assert (waiting.suite_check.name, waiting.suite_check.status) == ("nightly", None)
        assert judged.suite_check is not None
        assert (judged.suite_check.name, judged.suite_check.status) == ("nightly", "failed")
        assert [(r.code, r.value, r.limit) for r in judged.suite_check.reasons] == [
            ("pass_rate_below", 0.0, 0.9)
        ]
        assert judged.suite_check.suite_exists and gone.suite_check is not None
        assert not gone.suite_check.suite_exists
        assert (await evals.get(ctx, by_dataset.id)).suite_check is None
        assert (await db.execute(select(func.count()).select_from(EvalSuiteResult))).scalar() == 0
        assert (await db.execute(select(func.count()).select_from(Notification))).scalar() == 0

    @pytest.mark.security
    async def test_a_reviewed_check_compares_again_only_with_the_comparison_admission(self, db):
        ctx, agent, dataset, started = await _finished_suite_check(db)
        evals = EvalRunService(db)
        async with _another_request_comparing(ctx):
            unjudged = await evals.get(ctx, started.id, admission="keep")
        first = await evals.get(ctx, started.id)
        assert unjudged.suite_check is not None and unjudged.suite_check.status is None
        assert first.suite_check is not None and first.suite_check.status == "failed"
        score = await db.scalar(
            select(CaseScore)
            .join(EvalRunCase, EvalRunCase.case_score_id == CaseScore.id)
            .join(EvalRunArm, EvalRunArm.id == EvalRunCase.arm_id)
            .where(EvalRunCase.eval_run_id == started.id, EvalRunArm.role == "candidate")
        )
        assert score is not None
        await ScoringService(db).set_verdict(ctx, dataset.id, score.id, CaseVerdict(passed=True))
        async with _another_request_comparing(ctx):
            with pytest.raises(RateLimitError):
                await evals.get(ctx, started.id, admission="refuse")
            kept = await evals.get(ctx, started.id, admission="keep")
            listed = await evals.list_for_agent(ctx, agent.id)
        again = await evals.get(ctx, started.id)

        assert started.id in {run.id for run in listed.items}
        assert kept.suite_check is not None and kept.suite_check.status == "failed"
        assert again.suite_check is not None and again.suite_check.status == "inconclusive"

    @pytest.mark.security
    async def test_a_suite_verdict_due_on_its_own_takes_the_comparison_admission(
        self, db, monkeypatch
    ):
        ctx, _, _, started = await _finished_suite_check(db)
        evals = EvalRunService(db)
        first = await evals.get(ctx, started.id, admission="refuse")
        assert first.suite_check is not None and first.suite_check.status == "failed"
        run = await db.get(EvalRun, started.id)
        assert run is not None and run.suite_check is not None
        run.suite_check = {**run.suite_check, "judged": None}
        await db.flush()

        async with _another_request_comparing(ctx):
            with pytest.raises(RateLimitError):
                await evals.get(ctx, started.id, admission="refuse")
            kept = await evals.get(ctx, started.id, admission="keep")
        assert kept.suite_check is not None and kept.suite_check.status is None

        lock = eval_run_repo.lock

        async def decided_meanwhile(session, run_id, **kwargs):
            await session.execute(
                update(EvalRun).where(EvalRun.id == run_id).values(outcome_at=datetime.now(UTC))
            )
            return await lock(session, run_id, **kwargs)

        monkeypatch.setattr(eval_run_repo, "lock", decided_meanwhile)
        judged = await evals.get(ctx, started.id)
        await db.refresh(run)

        assert judged.suite_check is not None and judged.suite_check.status == "failed"
        assert run.suite_check is not None and run.suite_check["judged"] is None

    @pytest.mark.security
    async def test_a_suite_verdict_is_judged_again_from_the_run_verdict_a_read_recomputes(self, db):
        ctx, _, _, started = await _finished_suite_check(db)
        evals = EvalRunService(db)
        first = await evals.get(ctx, started.id)
        assert first.suite_check is not None and first.suite_check.status == "failed"
        run = await db.get(EvalRun, started.id)
        assert run is not None and run.outcome_at is not None
        kept_at = run.outcome_at
        await db.execute(
            update(CaseScore)
            .where(CaseScore.eval_run_id == started.id)
            .values(human_passed=True, reviewed_at=kept_at + timedelta(seconds=1))
        )

        again = await evals.get(ctx, started.id)
        await db.refresh(run)

        assert run.outcome_at is not None and run.outcome_at > kept_at
        assert again.suite_check is not None and again.suite_check.status == "inconclusive"
        assert run.suite_check is not None
        assert run.suite_check["judged"]["outcome_at"] == run.outcome_at.isoformat()

    async def test_another_organizations_suite_and_its_checks_read_as_missing(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        datasets = DatasetService(db)
        dataset = await datasets.create(ctx, DatasetCreate(name="refunds"))
        await datasets.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(input="Q", checks=[{"type": "contains", "value": "x"}]),
        )
        suite = await eval_suite_repo.create(
            db,
            organization_id=ctx.organization_id,
            suite=EvalSuite(
                agent_id=agent.id, dataset_id=dataset.id, owner_user_id=ctx.user_id, name="n"
            ),
        )
        started = await AuthoringService(db).check(ctx, agent.id, ProposalCheck(suite_id=suite.id))
        stranger, other_agent, _ = await _setup(db)
        await _improve(db, stranger, other_agent, Improver(db))
        runs_before = (await db.execute(select(func.count()).select_from(EvalRun))).scalar()

        with pytest.raises(NotFoundError, match="Eval suite not found"):
            await AuthoringService(db).check(
                stranger, other_agent.id, ProposalCheck(suite_id=suite.id)
            )
        with pytest.raises(NotFoundError, match="Eval run not found"):
            await EvalRunService(db).get(stranger, started.id)
        assert (await db.execute(select(func.count()).select_from(EvalRun))).scalar() == (
            runs_before
        )

    async def test_nothing_waiting_has_nothing_to_check(self, db):
        ctx, agent, _ = await _setup(db)

        with pytest.raises(BadRequestError, match="No suggestion is waiting"):
            await AuthoringService(db).check(ctx, agent.id, ProposalCheck(dataset_id=uuid.uuid4()))

    async def test_a_suggestion_that_no_longer_fits_is_never_silently_left_out(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        agent.draft_spec = {**agent.draft_spec, "instructions": "Rewritten by hand."}
        await db.flush()
        service = AuthoringService(db)

        with pytest.raises(BadRequestError, match="1 of the 2 waiting suggestions"):
            await service.check(ctx, agent.id, ProposalCheck(dataset_id=uuid.uuid4()))

        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        stale = next(hunk for hunk in batch.hunks if not hunk.applies)
        await service.decide(ctx, agent.id, stale.id, HunkDecision(action="dismiss"))
        with pytest.raises(NotFoundError):
            await service.check(ctx, agent.id, ProposalCheck(dataset_id=uuid.uuid4()))


class TestSkills:
    async def test_a_skill_gets_one_evidence_backed_proposal_per_improver(self, db):
        ctx, agent, run = await _setup(db)
        membership = await _room_source(db, ctx, run)
        skill = Skill(
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            visibility="org",
            name="refunds",
            description="Refunds",
            content="Refunds take 90 days.",
            version=3,
        )
        db.add(skill)
        await db.flush()
        # What the runner records when the model opens the skill.
        await skill_usage_repo.record_uses(
            db,
            [SkillUseRecord(agent_id=run.agent_id, skill_id=skill.id, loaded=True)],
            organization_id=ctx.organization_id,
            run_id=run.id,
            started_at=datetime.now(UTC),
        )
        service = AuthoringService(db)

        for _ in range(2):
            started = await service.start_skill(ctx, skill.id, AuthoringStart())
            with _answering(Improver(db)):
                await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        proposals = (
            (await db.execute(select(SkillProposal).where(SkillProposal.skill_id == skill.id)))
            .scalars()
            .all()
        )
        (proposal,) = proposals
        assert proposal.content == "Refunds take 30 days." and proposal.base_version == 3
        # The second run rewrote the one proposal, and its revision says so.
        assert proposal.revision == 2
        assert proposal.evidence == [
            {"run_id": str(run.id), "quote": COMMENT, "source": "conversation", "number": 1}
        ]
        listed = await service.for_skill(ctx, skill.id)
        assert len(listed) == 2 and listed[0].status == "completed"
        with pytest.raises(BadRequestError, match="no draft to verify"):
            await service.estimate_skill(ctx, skill.id, AuthoringStart(kind="verify"))

        review = SkillProposalService(db)
        assert (await review.read(ctx, proposal.id)).id == proposal.id
        assert len(await review.list_read(ctx)) == 1
        await db.delete(membership)
        await db.flush()
        assert await service.for_skill(ctx, skill.id) == []
        assert (await service.waiting(ctx)).skills == 0
        assert await review.list_read(ctx) == []
        with pytest.raises(NotFoundError):
            await review.read(ctx, proposal.id)

    @pytest.mark.security
    async def test_a_skill_body_with_characters_nobody_can_see_is_never_recorded_or_applied(
        self, db
    ):
        """A bidi override in the new body reorders what a reviewer reads: the proposal is
        not recorded, and a row that carries one anyway is refused at Apply."""
        from app.schemas.resource_usage import ProposalDecision
        from app.services.skill_proposal import SkillProposalService

        class Hiding(Improver):
            def _answer(self, prompt: str) -> dict[str, Any]:
                answer = super()._answer(prompt)
                if prompt.startswith("Propose an improved body for the skill"):
                    return {**answer, "content": "Refunds take 30\u202e days."}
                return answer

        ctx, _agent, run = await _setup(db)
        skill = Skill(
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            visibility="org",
            name="refunds",
            description="Refunds",
            content="Refunds take 90 days.",
            version=3,
        )
        db.add(skill)
        await db.flush()
        await skill_usage_repo.record_uses(
            db,
            [SkillUseRecord(agent_id=run.agent_id, skill_id=skill.id, loaded=True)],
            organization_id=ctx.organization_id,
            run_id=run.id,
            started_at=datetime.now(UTC),
        )
        service = AuthoringService(db)
        proposals = select(SkillProposal).where(SkillProposal.skill_id == skill.id)

        started = await service.start_skill(ctx, skill.id, AuthoringStart())
        with _answering(Hiding(db)):
            await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await db.get(AuthoringRequest, started.id)
        assert request is not None and "cannot be seen" in (request.error or "")
        assert request.error_code == "hidden_characters"
        assert (await db.execute(proposals)).scalars().all() == []
        started = await service.start_skill(ctx, skill.id, AuthoringStart())
        with _answering(Improver(db)):
            await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()
        (proposal,) = (await db.execute(proposals)).scalars().all()
        proposal.content = "Refunds take 30 days.\U000e0041"
        await db.flush()

        with pytest.raises(BadRequestError, match="cannot see"):
            await SkillProposalService(db).apply(
                ctx, proposal.id, ProposalDecision(revision=proposal.revision)
            )

        await db.refresh(skill)
        assert skill.content == "Refunds take 90 days."


class TestRefusals:
    @pytest.mark.security
    async def test_legacy_ai_flag_does_not_block_requests_or_decisions(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        org = await db.get(Organization, ctx.organization_id)
        assert org is not None
        org.ai_assistance_enabled = False
        await db.flush()
        service = AuthoringService(db)

        started = await service.start_agent(ctx, agent.id, AuthoringStart())
        assert started.status == "queued"
        estimate = await service.estimate_agent(ctx, agent.id, AuthoringStart(kind="verify"))
        assert estimate.reason == "no_draft_change"
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        decided = await service.decide(
            ctx, agent.id, batch.hunks[0].id, HunkDecision(action="dismiss")
        )
        assert decided.authoring.batch is not None

    @pytest.mark.security
    async def test_runs_view_edit_access_and_the_organization_bound_who_may_start(self, db):
        ctx, agent, _ = await _setup(db)
        member = await _member(db, ctx, OrgRoleName.MEMBER)
        operator = await _member(db, ctx, OrgRoleName.OPERATOR)
        stranger = await _owner(db)
        service = AuthoringService(db)

        with pytest.raises(AuthorizationError, match="runs:view"):
            await service.start_agent(member, agent.id, AuthoringStart())
        with pytest.raises(NotFoundError):
            await service.start_agent(operator, agent.id, AuthoringStart())
        with pytest.raises(NotFoundError):
            await service.for_agent(stranger, agent.id)

    @pytest.mark.security
    async def test_nothing_rated_and_no_budget_refuse_before_anything_is_written(self, db):
        ctx = await _owner(db)
        await _improver(db, ctx, monthly_usd=0.01)
        agent = await _clerk(db, ctx)
        service = AuthoringService(db)

        with pytest.raises(BadRequestError, match="Nothing to learn from yet"):
            await service.start_agent(ctx, agent.id, AuthoringStart())
        await _rated(db, ctx, agent)
        with pytest.raises(PaymentRequiredError, match="too little budget"):
            await service.start_agent(ctx, agent.id, AuthoringStart())
        assert await db.scalar(select(func.count()).select_from(AuthoringRequest)) == 0

    @pytest.mark.security
    async def test_derived_suggestions_are_hidden_from_a_reader_without_runs_view(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        member = await _member(db, ctx, OrgRoleName.MEMBER)

        with pytest.raises(AuthorizationError, match="runs:view"):
            await AuthoringService(db).for_agent(member, agent.id)


class TestWorker:
    async def test_a_request_whose_starter_left_fails_and_a_finished_one_is_left_alone(self, db):
        ctx, agent, _ = await _setup(db)
        started = await AuthoringService(db).start_agent(ctx, agent.id, AuthoringStart())
        membership = (
            await db.execute(
                select(OrganizationMember).where(OrganizationMember.user_id == ctx.user_id)
            )
        ).scalar_one()
        await db.delete(membership)
        await db.flush()

        worker = AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db))
        await worker.run()
        await worker.run()
        await AuthoringWorker(uuid.uuid4(), ctx.organization_id, sessions=_sessions(db)).run()

        request = await db.get(AuthoringRequest, started.id)
        assert request is not None and request.status == "failed"
        assert request.error == "Whoever started this is no longer a member."
        assert request.error_code == "not_a_member"

    async def test_a_refused_or_broken_call_fails_the_request_with_a_reason(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)

        async def unreadable(runner: Any, caller: Any, agent_id: Any, prompt: str, **kw: Any):
            run = AgentRun(
                organization_id=ctx.organization_id,
                agent_id=agent_id,
                user_id=ctx.user_id,
                surface="eval",
                status="completed",
                cost_usd=Decimal("0.03"),
                started_at=datetime.now(UTC),
            )
            db.add(run)
            await db.flush()
            return "not json", run

        async def broken(*args: Any, **kwargs: Any):
            raise RuntimeError("socket closed")

        for execute, reason, code in (
            (unreadable, "could not be read", "system_agent_failed"),
            (broken, "stopped unexpectedly", "unexpected"),
        ):
            started = await service.start_agent(ctx, agent.id, AuthoringStart())
            with patch.object(AgentRunnerService, "execute", new=execute):
                await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()
            request = await db.get(AuthoringRequest, started.id)
            assert request is not None and request.status == "failed"
            assert request.error is not None and reason in request.error
            assert request.error_code == code
            if execute is unreadable:
                # The call was made and paid for, so the request owns its cost.
                assert len(request.run_ids) == 1
                assert request.cost_usd == Decimal("0.03")

    async def test_authority_lost_while_queued_stops_the_request_before_a_run_is_read(self, db):
        ctx, agent, _ = await _setup(db)
        membership = (
            await db.execute(
                select(OrganizationMember).where(OrganizationMember.user_id == ctx.user_id)
            )
        ).scalar_one()
        model = Improver(db)

        for role, reason, code in (
            (OrgRoleName.MEMBER, "may no longer read runs", "no_runs_view"),
            (OrgRoleName.OPERATOR, "may no longer edit the agent", "no_edit_agent"),
        ):
            membership.role = OrgRoleName.OWNER.value
            await db.flush()
            started = await AuthoringService(db).start_agent(ctx, agent.id, AuthoringStart())
            membership.role = role.value
            await db.flush()
            with _answering(model):
                await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

            request = await db.get(AuthoringRequest, started.id)
            assert request is not None and request.status == "failed"
            assert request.error is not None and reason in request.error
            assert request.error_code == code
        assert model.prompts == []

    async def test_a_gone_target_or_no_evidence_left_fails_the_request(self, db):
        ctx, agent, run = await _setup(db)
        service = AuthoringService(db)
        started = await service.start_agent(ctx, agent.id, AuthoringStart())
        await db.delete(await db.get(AgentRun, run.id))
        await db.flush()

        await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await db.get(AuthoringRequest, started.id)
        assert request is not None and request.error is not None
        assert "Nothing to learn from yet" in request.error
        assert (request.error_code, request.error_params) == ("no_evidence", None)

    async def test_a_request_the_worker_stopped_hearing_from_is_reported_failed(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        started = await service.start_agent(ctx, agent.id, AuthoringStart())
        row = await db.get(AuthoringRequest, started.id)
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(hours=1)
        await db.flush()

        queued = await service.for_agent(ctx, agent.id)
        assert queued.latest is not None and queued.latest.status == "queued"

        row.status = "running"
        row.heartbeat_at = datetime.now(UTC) - timedelta(minutes=30)
        await db.flush()
        read = await service.for_agent(ctx, agent.id)
        assert read.latest is not None and read.latest.status == "failed"
        assert read.latest.error_code == "stalled"

    async def test_a_request_no_worker_reached_for_a_day_is_reported_failed(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        started = await service.start_agent(ctx, agent.id, AuthoringStart())
        row = await db.get(AuthoringRequest, started.id)
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(hours=25)
        await db.flush()

        read = await service.for_agent(ctx, agent.id)

        assert read.latest is not None and read.latest.status == "failed"
        assert read.latest.error_code == "stalled"


class TestEdges:
    @pytest.mark.security
    async def test_a_check_refuses_a_stored_suggestion_with_characters_nobody_can_see(self, db):
        """A row stored before the rule, or written by hand, is refused before any model
        reads it, not only at Accept."""
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        batch = (await AuthoringService(db).for_agent(ctx, agent.id)).batch
        assert batch is not None
        stored = await db.get(SpecProposalHunk, batch.hunks[0].id)
        assert stored is not None
        stored.new_text = f"{stored.new_text}\u202e"
        await db.flush()

        with pytest.raises(BadRequestError) as refused:
            await AuthoringService(db).estimate_check(
                ctx, agent.id, ProposalCheck(dataset_id=uuid.uuid4())
            )

        assert refused.value.details == {"hunk_id": stored.id, "reason": "hidden_characters"}

    async def test_an_archived_agent_is_not_improved(self, db):
        ctx, agent, _ = await _setup(db)
        agent.status = "archived"
        await db.flush()

        with pytest.raises(BadRequestError, match="archived"):
            await AuthoringService(db).estimate_agent(ctx, agent.id, AuthoringStart())

    @pytest.mark.security
    async def test_an_estimate_prices_a_call_at_the_improvers_model_and_reads_both_budgets(
        self, db
    ):
        ctx = await _owner(db)
        await _published(
            db,
            ctx,
            name="Authoring assistant",
            spec={"name": "Authoring assistant", "model_profile_id": str(uuid.uuid4())},
            kind="improver",
            system_key=IMPROVER.key,
        )
        agent = await _clerk(db, ctx)
        await _rated(db, ctx, agent)
        org = await db.get(Organization, ctx.organization_id)
        assert org is not None
        org.monthly_budget_usd = Decimal("0.01")
        await db.flush()

        with patch("app.services.authoring.price_request", return_value=0.04):
            estimate = await AuthoringService(db).estimate_agent(ctx, agent.id, AuthoringStart())

        assert (estimate.runs, estimate.calls) == (1, 1)
        assert estimate.estimate_usd == Decimal("0.04")
        assert estimate.affordable is False

    async def test_an_unpriced_model_falls_back_to_a_flat_guess(self, db):
        ctx = await _owner(db)
        await _published(
            db,
            ctx,
            name="Authoring assistant",
            spec={"name": "Authoring assistant", "model_profile_id": str(uuid.uuid4())},
            kind="improver",
            system_key=IMPROVER.key,
        )
        agent = await _clerk(db, ctx)
        await _rated(db, ctx, agent)

        with patch("app.services.authoring.price_request", return_value=None):
            estimate = await AuthoringService(db).estimate_agent(ctx, agent.id, AuthoringStart())

        assert estimate.affordable is True and estimate.estimate_usd > 0

    async def test_a_suggestion_is_decided_only_through_its_own_agent(self, db):
        ctx, agent, _ = await _setup(db)
        await _improve(db, ctx, agent, Improver(db))
        other = await _clerk(db, ctx)
        service = AuthoringService(db)
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None

        with pytest.raises(NotFoundError):
            await service.decide(ctx, other.id, batch.hunks[0].id, HunkDecision(action="dismiss"))
        with pytest.raises(NotFoundError):
            await service.decide(ctx, agent.id, uuid.uuid4(), HunkDecision(action="dismiss"))
        # Deleted between the access check and the lock.
        with (
            patch("app.services.authoring.agent_repo.lock", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError, match="Agent not found"),
        ):
            await service.decide(ctx, agent.id, batch.hunks[0].id, HunkDecision(action="dismiss"))

    async def test_dismissing_all_leaves_accepted_suggestions_and_needs_a_batch(self, db):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        assert (await service.dismiss_all(ctx, agent.id)).batch is None
        await _improve(db, ctx, agent, Improver(db))
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        await service.decide(ctx, agent.id, batch.hunks[0].id, HunkDecision(action="accept"))

        read = await service.dismiss_all(ctx, agent.id)

        assert read.batch is not None
        assert [hunk.status for hunk in read.batch.hunks] == ["accepted", "dismissed"]
        dismissed = read.batch.hunks[1]
        entries = list(
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "authoring.suggestion_dismiss"
                )
            )
        )
        assert [(entry.target_id, (entry.details or {}).get("hunk_id")) for entry in entries] == [
            (str(agent.id), str(dismissed.id))
        ]

    async def test_dismissing_all_audits_only_what_it_dismissed(self, db):
        """A suggestion decided elsewhere after the list was read stays as it is, unaudited."""
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        await _improve(db, ctx, agent, Improver(db))
        batch = (await service.for_agent(ctx, agent.id)).batch
        assert batch is not None
        first, second = batch.hunks
        decide = authoring_repo.decide_hunk

        async def taken_first(db, *, hunk_id, **values):
            if hunk_id == second.id:
                return None
            return await decide(db, hunk_id=hunk_id, **values)

        with patch("app.services.authoring.authoring_repo.decide_hunk", new=taken_first):
            await service.dismiss_all(ctx, agent.id)

        entries = list(
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "authoring.suggestion_dismiss"
                )
            )
        )
        assert [(entry.details or {}).get("hunk_id") for entry in entries] == [str(first.id)]

    async def test_changes_that_cannot_land_are_not_proposed(self, db):
        ctx, agent, _ = await _setup(db)
        model = Improver(
            db,
            improve={
                "summary": "s",
                "expected_effect": "e",
                "instructions": [
                    {"old_text": "Never written.", "new_text": "x", "rationale": "r"},
                    {"old_text": "Be brief.", "new_text": "Be concise.", "rationale": "r"},
                ],
                "tools": [
                    {
                        "capability_id": "charts",
                        "tool_id": "create_chart",
                        "name": "not a valid name!",
                        "rationale": "r",
                    },
                    {
                        "capability_id": "charts",
                        "tool_id": "create_chart",
                        "description": "x" * 1025,
                        "rationale": "r",
                    },
                    {"capability_id": "charts", "tool_id": "create_chart", "rationale": "r"},
                ],
            },
        )

        request = await _improve(db, ctx, agent, model)

        assert request.report is not None and request.report["recorded"] == 1
        batch = (await AuthoringService(db).for_agent(ctx, agent.id)).batch
        assert batch is not None and [hunk.new_text for hunk in batch.hunks] == ["Be concise."]


class TestWorkerTargets:
    async def test_a_target_gone_mid_request_fails_it(self, db, monkeypatch):
        ctx, agent, _ = await _setup(db)
        service = AuthoringService(db)
        cases = [
            (
                "improve",
                "app.services.authoring_worker.agent_repo.get",
                "The agent is gone.",
                "agent_gone",
            ),
            (
                "verify",
                "app.services.authoring_worker.agent_repo.get",
                "no published version",
                "no_published_version",
            ),
            (
                "verify",
                "app.services.authoring_worker.agent_repo.newest_version",
                "no published version",
                "no_published_version",
            ),
        ]
        agent.draft_spec = {**agent.draft_spec, "instructions": "Edited."}
        await db.flush()
        for kind, target, reason, code in cases:
            started = await service.start_agent(ctx, agent.id, AuthoringStart(kind=kind))
            with patch(target, new=AsyncMock(return_value=None)):
                await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()
            request = await db.get(AuthoringRequest, started.id)
            assert request is not None and request.error is not None and reason in request.error
            assert request.error_code == code

    async def test_a_skill_archived_mid_request_fails_it(self, db):
        ctx, agent, run = await _setup(db)
        skill = Skill(
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            visibility="org",
            name="refunds",
            description="Refunds",
            content="x",
        )
        db.add(skill)
        await db.flush()
        await skill_usage_repo.record_uses(
            db,
            [SkillUseRecord(agent_id=run.agent_id, skill_id=skill.id, loaded=True)],
            organization_id=ctx.organization_id,
            run_id=run.id,
            started_at=datetime.now(UTC),
        )
        started = await AuthoringService(db).start_skill(ctx, skill.id, AuthoringStart())
        skill.archived_at = datetime.now(UTC)
        await db.flush()

        await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await db.get(AuthoringRequest, started.id)
        assert request is not None and request.error_code == "no_edit_skill"
        assert request.error == "The skill is archived, so nobody may edit it."

    async def test_a_skill_gone_mid_request_fails_it(self, db):
        ctx, agent, run = await _setup(db)
        skill = Skill(
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            visibility="org",
            name="refunds",
            description="Refunds",
            content="x",
        )
        db.add(skill)
        await db.flush()
        # What the runner records when the model opens the skill.
        await skill_usage_repo.record_uses(
            db,
            [SkillUseRecord(agent_id=run.agent_id, skill_id=skill.id, loaded=True)],
            organization_id=ctx.organization_id,
            run_id=run.id,
            started_at=datetime.now(UTC),
        )
        started = await AuthoringService(db).start_skill(ctx, skill.id, AuthoringStart())

        with patch(
            "app.services.authoring_worker.skill_repo.get", new=AsyncMock(return_value=None)
        ):
            await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await db.get(AuthoringRequest, started.id)
        assert request is not None and request.error == "The skill is gone."
        assert request.error_code == "skill_gone"

        started = await AuthoringService(db).start_skill(ctx, skill.id, AuthoringStart())
        membership = (
            await db.execute(
                select(OrganizationMember).where(OrganizationMember.user_id == ctx.user_id)
            )
        ).scalar_one()
        membership.role = OrgRoleName.OPERATOR.value
        await db.flush()

        await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await db.get(AuthoringRequest, started.id)
        assert request is not None
        assert request.error == "Whoever started this may no longer edit the skill."
        assert request.error_code == "no_edit_skill"


async def test_an_agent_never_published_has_nothing_to_verify_against(db):
    ctx, agent, _ = await _setup(db)
    agent.current_version_id = None
    await db.flush()

    estimate = await AuthoringService(db).estimate_agent(
        ctx, agent.id, AuthoringStart(kind="verify")
    )

    assert estimate.reason == "no_draft_change" and estimate.calls == 0


async def _finished_suite_check(
    db: AsyncSession,
) -> tuple[AuthContext, Agent, DatasetRead, EvalRunRead]:
    """A check of an agent's suggestions on a one-question suite, finished and failed."""
    ctx, agent, _ = await _setup(db)
    await _improve(db, ctx, agent, Improver(db))
    datasets = DatasetService(db)
    dataset = await datasets.create(ctx, DatasetCreate(name="refunds"))
    await datasets.add_case(
        ctx,
        dataset.id,
        DatasetCaseCreate(input="Q0", checks=[{"type": "contains", "value": "30 days"}]),
    )
    await db.execute(
        update(DatasetCase)
        .where(DatasetCase.dataset_id == dataset.id)
        .values(improvement_partition="holdout")
    )
    suite = await eval_suite_repo.create(
        db,
        organization_id=ctx.organization_id,
        suite=EvalSuite(
            agent_id=agent.id,
            dataset_id=dataset.id,
            owner_user_id=ctx.user_id,
            name="nightly",
            min_pass_rate=Decimal("0.9"),
        ),
    )
    started = await AuthoringService(db).check(ctx, agent.id, ProposalCheck(suite_id=suite.id))
    await _finish_eval(db, ctx, started.id, answer="Refunds take 90 days.")
    return ctx, agent, dataset, started


@asynccontextmanager
async def _another_request_comparing(ctx: AuthContext) -> AsyncIterator[None]:
    """Hold the organization's comparison claim as another request would, in its own context."""
    holding, release = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with rate_limit.eval_computation(ctx):
            holding.set()
            await release.wait()

    held = asyncio.create_task(hold(), context=contextvars.Context())
    await holding.wait()
    try:
        yield
    finally:
        release.set()
        await held


async def _finish_eval(db: AsyncSession, ctx: AuthContext, run_id: uuid.UUID, *, answer: str):
    """Carry an eval run to its end, as the worker would, every case answered alike."""

    async def execute(runner: Any, caller: AuthContext, agent_id: Any, prompt: str, **kw: Any):
        run = AgentRun(
            organization_id=caller.organization_id,
            agent_id=agent_id,
            user_id=caller.user_id,
            surface=kw["surface"].value,
            source_room_ids=list(kw["isolation"].source_room_ids) or None,
            status="completed",
            cost_usd=Decimal("0.01"),
            started_at=datetime.now(UTC),
        )
        db.add(run)
        await db.flush()
        if run.source_room_ids:
            await run_manifest_repo.record(
                db,
                run_id=run.id,
                organization_id=caller.organization_id,
                payload={"instructions": "Sensitive recommendation"},
                truncated=False,
            )
        return answer, run

    with (
        patch.object(AgentRunnerService, "execute", new=execute),
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 1),
    ):
        await EvalRunWorker(
            run_id, ctx.organization_id, sessions=_sessions(db), sleep=AsyncMock()
        ).run()


class TestSkillCheck:
    async def _proposal(self, db: AsyncSession) -> tuple[AuthoringContext, Skill, SkillProposal]:
        ctx, agent, run = await _setup(db)
        skill = Skill(
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            visibility="org",
            name="refunds",
            description="Refunds",
            content="Refunds take 90 days.",
        )
        db.add(skill)
        await db.flush()
        spec = {**agent.draft_spec, "skill_ids": [str(skill.id)]}
        agent.draft_spec = spec
        version = await db.get(AgentVersion, agent.current_version_id)
        assert version is not None
        version.spec = spec
        request = await authoring_repo.create_request(
            db,
            organization_id=ctx.organization_id,
            kind="improve",
            target="skill",
            agent_id=None,
            skill_id=skill.id,
            created_by_user_id=ctx.user_id,
            estimate_usd=Decimal("0.02"),
            window_days=30,
        )
        request.evidence = {"conversation_ids": [str(run.conversation_id)]}
        proposal = SkillProposal(
            organization_id=ctx.organization_id,
            skill_id=skill.id,
            name="refunds",
            description="Refunds, revised",
            content="Refunds take 30 days.",
            resources={},
            authoring_request_id=request.id,
        )
        db.add(proposal)
        await db.flush()
        datasets = DatasetService(db)
        dataset = await datasets.create(ctx, DatasetCreate(name="refund-cases"))
        await datasets.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(input="Q", checks=[{"type": "contains", "value": "30 days"}]),
        )
        return AuthoringContext(ctx=ctx, agent=agent, dataset_id=dataset.id), skill, proposal

    @pytest.mark.security
    async def test_a_skill_change_holding_hidden_text_is_never_checked(self, db):
        """No eval run starts, so no model reads a body a reviewer could not read whole."""
        setup, skill, proposal = await self._proposal(db)
        proposal.description = "Refunds\u202e, revised"
        await db.flush()
        service = AuthoringService(db)
        body = ProposalCheck(
            dataset_id=setup.dataset_id, agent_id=setup.agent.id, proposal_id=proposal.id
        )

        for start in (service.estimate_skill_check, service.check_skill):
            with pytest.raises(BadRequestError, match="cannot see") as refused:
                await start(setup.ctx, skill.id, body)
            assert refused.value.details == {
                "proposal_id": proposal.id,
                "reason": "hidden_characters",
            }

        assert await db.scalar(select(func.count()).select_from(EvalRun)) == 0

    async def test_a_skill_change_is_checked_on_an_agent_that_uses_it(self, db):
        setup, skill, proposal = await self._proposal(db)
        service = AuthoringService(db)
        body = ProposalCheck(
            dataset_id=setup.dataset_id, agent_id=setup.agent.id, proposal_id=proposal.id
        )

        estimate = await service.estimate_skill_check(setup.ctx, skill.id, body)
        started = await service.check_skill(setup.ctx, skill.id, body)

        assert estimate.cases == 1
        # The published version on both sides: frozen and validated at publish,
        # so a checker who may only run the agent is not refused its bindings.
        assert started.paired
        assert {arm.source for arm in started.arms} == {"version"}
        assert len({arm.agent_version_id for arm in started.arms}) == 1
        arms = (
            (await db.execute(select(EvalRunArm).where(EvalRunArm.eval_run_id == started.id)))
            .scalars()
            .all()
        )
        assert {arm.role: bool(arm.skill_bodies) for arm in arms} == {
            "candidate": True,
            "baseline": False,
        }
        await db.refresh(skill)
        assert skill.content == "Refunds take 90 days."

    async def test_a_skill_change_checked_on_a_suite_keeps_the_suite_it_ran_on(self, db):
        setup, skill, proposal = await self._proposal(db)
        suite = await eval_suite_repo.create(
            db,
            organization_id=setup.ctx.organization_id,
            suite=EvalSuite(
                agent_id=setup.agent.id,
                dataset_id=setup.dataset_id,
                owner_user_id=setup.ctx.user_id,
                name="weekly",
            ),
        )

        started = await AuthoringService(db).check_skill(
            setup.ctx,
            skill.id,
            ProposalCheck(suite_id=suite.id, agent_id=setup.agent.id, proposal_id=proposal.id),
        )

        read = await EvalRunService(db).get(setup.ctx, started.id)
        assert read.suite_check is not None
        assert (read.suite_check.suite_id, read.suite_check.name) == (suite.id, "weekly")

    async def test_a_check_needs_a_waiting_change_and_an_agent_that_uses_the_skill(self, db):
        setup, skill, proposal = await self._proposal(db)
        service = AuthoringService(db)
        other = await _clerk(db, setup.ctx)

        with pytest.raises(NotFoundError, match="No change to this skill"):
            await service.check_skill(
                setup.ctx, skill.id, ProposalCheck(dataset_id=setup.dataset_id)
            )
        with pytest.raises(BadRequestError, match="Pick an agent"):
            await service.check_skill(
                setup.ctx,
                skill.id,
                ProposalCheck(dataset_id=setup.dataset_id, proposal_id=proposal.id),
            )
        with pytest.raises(BadRequestError, match="does not use"):
            await service.check_skill(
                setup.ctx,
                skill.id,
                ProposalCheck(
                    dataset_id=setup.dataset_id, agent_id=other.id, proposal_id=proposal.id
                ),
            )
        proposal.authoring_request_id = None
        proposal.status = "discarded"
        await db.flush()
        with pytest.raises(NotFoundError):
            await service.check_skill(
                setup.ctx,
                skill.id,
                ProposalCheck(
                    dataset_id=setup.dataset_id, agent_id=setup.agent.id, proposal_id=proposal.id
                ),
            )

    async def test_a_change_without_a_request_leaves_nothing_out(self, db):
        setup, skill, proposal = await self._proposal(db)
        proposal.authoring_request_id = None
        await db.flush()

        started = await AuthoringService(db).check_skill(
            setup.ctx,
            skill.id,
            ProposalCheck(
                dataset_id=setup.dataset_id, agent_id=setup.agent.id, proposal_id=proposal.id
            ),
        )

        assert started.excluded_case_ids == []


@pytest.mark.security
async def test_what_waits_is_listed_only_for_agents_and_skills_the_caller_may_edit(db):
    ctx, agent, _ = await _setup(db)
    await _improve(db, ctx, agent, Improver(db))
    request_id = (
        await authoring_repo.list_requests(
            db, organization_id=ctx.organization_id, agent_id=agent.id
        )
    )[0].id
    owned = Skill(
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        name="returns",
        description="Returns",
        content="Returns take 30 days.",
    )
    db.add(owned)
    await db.flush()
    for skill_id, name in ((None, "refunds"), (owned.id, "returns")):
        db.add(
            SkillProposal(
                organization_id=ctx.organization_id,
                skill_id=skill_id,
                name=name,
                description="d",
                content="c",
                resources={},
                authoring_request_id=request_id,
            )
        )
    await db.flush()
    operator = await _member(db, ctx, OrgRoleName.OPERATOR)
    member = await _member(db, ctx, OrgRoleName.MEMBER)
    service = AuthoringService(db)

    mine = await service.waiting(ctx)
    theirs = await service.waiting(operator)
    a_members = await service.waiting(member)

    assert [(row.name, row.instructions, row.tools) for row in mine.agents] == [("Clerk", 1, 1)]
    assert mine.skill_files == [FileWaiting(id=owned.id, name="returns", changes=1)]
    assert mine.skills == 2
    assert theirs.agents == [] and theirs.skills == 0 and theirs.skill_files == []
    # A member may edit only their own skills: the new one counts, another's does not.
    assert (a_members.skills, a_members.skill_files) == (1, [])


EVAL_SECRETS = (
    "SECRET-DATASET-CASE",
    "SECRET-CHECK",
    "SECRET-SCORE-ANSWER",
    "SECRET-EVAL-COMMENT",
)


async def _eval_secrets(db: AsyncSession, ctx: AuthContext, agent: Agent) -> None:
    """A dataset, a score and an eval run of `agent`, each holding one of `EVAL_SECRETS`."""
    from app.db.models.case_score import CaseScore
    from app.services.eval_run import EvalRunService

    datasets = DatasetService(db)
    dataset = await datasets.create(ctx, DatasetCreate(name="hidden-cases"))
    await datasets.add_case(
        ctx,
        dataset.id,
        DatasetCaseCreate(
            input="SECRET-DATASET-CASE", checks=[{"type": "contains", "value": "SECRET-CHECK"}]
        ),
    )
    case = (
        await db.execute(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id))
    ).scalar_one()
    db.add(
        CaseScore(
            organization_id=ctx.organization_id,
            dataset_id=dataset.id,
            case_revision_id=case.id,
            case_id=case.case_id,
            answer="SECRET-SCORE-ANSWER",
            scoring={},
            results=[],
        )
    )
    await db.flush()
    await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    eval_run = await _rated(db, ctx, agent, surface=RunSurface.EVAL, comment="SECRET-EVAL-COMMENT")
    eval_run.input_tokens, eval_run.output_tokens = 900_000, 900_000
    await db.flush()


async def _read_while_working(
    db: AsyncSession, ctx: AuthContext, request_id: Any, model: Improver
) -> tuple[AuthoringRequest, str]:
    """Work a request, and every statement it sent to the database meanwhile."""
    from sqlalchemy import event

    statements: list[str] = []
    engine = db.sync_session.get_bind()

    def seen(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", seen)
    try:
        with _answering(model):
            await AuthoringWorker(request_id, ctx.organization_id, sessions=_sessions(db)).run()
    finally:
        event.remove(engine, "before_cursor_execute", seen)
    request = await db.get(AuthoringRequest, request_id)
    assert request is not None and request.status == "completed", request and request.error
    return request, "\n".join(statements)


def _assert_nontraining_eval_secrets_not_learned(model: Improver, read: str) -> None:
    """An unfinished evaluation's cases, scores and ratings never reach the model.

    Dataset discovery may read metadata. Only completed, authorized train answers
    are evidence; the held-out exclusion has its own end-to-end tests.
    """
    sent = "\n".join(model.prompts)
    for secret in EVAL_SECRETS:
        assert secret not in sent
    assert "agent_runs" in read


@pytest.mark.security
async def test_the_improver_does_not_learn_from_unfinished_eval_data(db):
    """Non-chat ratings and unfinished eval data stay out of the evidence pack,
    including when pricing a model change. Completed train answers are permitted;
    held-out material remains excluded by the improvement evidence tests."""
    from app.db.models.credential import ModelProfile

    ctx, agent, run = await _setup(db)
    await _eval_secrets(db, ctx, agent)
    cheaper = ModelProfile(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        label="gpt-4o-mini",
        provider="openai",
        model="gpt-4o-mini",
        secret_id=await provider_key(db, ctx.organization_id),
    )
    db.add(cheaper)
    await db.flush()
    model = Improver(
        db,
        improve={
            "summary": "s",
            "expected_effect": "e",
            "instructions": [],
            "tools": [],
            "fields": [
                {
                    "path": "model_profile_id",
                    "op": "set",
                    "value": str(cheaper.id),
                    "rationale": "r",
                    "expected_effect": "e",
                    "evidence": [{"run_id": str(run.id), "quote": COMMENT}],
                }
            ],
        },
    )

    started = await AuthoringService(db).start_agent(ctx, agent.id, AuthoringStart())
    request, read = await _read_while_working(db, ctx, started.id, model)

    _assert_nontraining_eval_secrets_not_learned(model, read)
    assert request.evidence["runs"] == 1
    batch = (await AuthoringService(db).for_agent(ctx, agent.id)).batch
    assert batch is not None
    (hunk,) = batch.hunks
    assert hunk.effect is not None and hunk.effect["runs"] == 1


class TestARequestStartedWithAnApiKey:
    """The assistant's job does no more than the request that started it could do now.

    No route that starts one accepts a key today; this holds the worker to it.
    """

    async def _started(self, db: AsyncSession):
        ctx, agent, _ = await _setup(db)
        created = await ApiKeyService(db).create(
            ctx,
            ApiKeyCreate(
                name="ci",
                scopes=[
                    Perm.RUNS_VIEW,
                    Perm.AGENTS_VIEW,
                    Perm.AGENTS_CONFIGURATION,
                    Perm.AGENTS_EDIT,
                    Perm.AGENTS_RUN,
                ],
            ),
        )
        keyed = await ApiKeyService(db).context_for_key(
            created.id, organization_id=ctx.organization_id
        )
        started = await AuthoringService(db).start_agent(keyed, agent.id, AuthoringStart())
        return ctx, created.id, started

    @pytest.mark.security
    async def test_a_key_narrowed_since_stops_it_before_it_reads_a_run(self, db):
        ctx, key_id, started = await self._started(db)
        key = await db.get(ApiKey, key_id)
        assert key is not None
        key.scopes = [
            Perm.AGENTS_VIEW.value,
            Perm.AGENTS_CONFIGURATION.value,
            Perm.AGENTS_EDIT.value,
        ]
        await db.flush()

        await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await authoring_repo.get_request(
            db, started.id, organization_id=ctx.organization_id
        )
        assert request is not None
        assert (request.status, request.error) == (
            "failed",
            "Whoever started this may no longer read runs.",
        )
        assert request.run_ids == []

    @pytest.mark.security
    async def test_a_key_revoked_since_stops_it(self, db):
        ctx, key_id, started = await self._started(db)
        await ApiKeyService(db).revoke(ctx, key_id)

        await AuthoringWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

        request = await authoring_repo.get_request(
            db, started.id, organization_id=ctx.organization_id
        )
        assert request is not None
        assert (request.status, request.error) == ("failed", KEY_GONE)
        assert request.error_code == "key_revoked"


async def test_new_agent_reports_no_learning_evidence_without_running_a_model(db):
    ctx = await _owner(db)
    agent = await _clerk(db, ctx)
    service = AuthoringService(db)
    empty = await service.for_agent(ctx, agent.id)
    assert empty.has_evidence is False and empty.latest is None and empty.batch is None
    await _rated(db, ctx, agent)
    ready = await service.for_agent(ctx, agent.id)
    assert ready.has_evidence is True
    with _without_runs_view(), pytest.raises(AuthorizationError, match="runs:view"):
        await service.for_agent(ctx, agent.id)


async def test_a_helper_losing_its_publication_after_estimation_cannot_start(
    db: AsyncSession,
) -> None:
    from app.db.models.authoring import AuthoringTarget
    from app.schemas.authoring import AuthoringEstimate
    from app.services.system_agents import SystemAgentService

    ctx, agent, _ = await _setup(db)
    helper = await SystemAgentService(db).ensure(
        organization_id=ctx.organization_id, key=IMPROVER.key
    )
    helper.current_version_id = None
    await db.flush()
    service = AuthoringService(db)
    with (
        patch.object(service, "_improver", AsyncMock(return_value=helper)),
        pytest.raises(NotFoundError, match="no published version"),
    ):
        await service._start(
            ctx,
            AuthoringEstimate(
                runs=1, rated_down=1, calls=1, estimate_usd=Decimal("0.01"), affordable=True
            ),
            AuthoringStart(),
            target=AuthoringTarget.AGENT,
            agent_id=agent.id,
            skill_id=None,
        )
