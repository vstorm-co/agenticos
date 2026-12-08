"""Which agents a conversation shows, against real rows.

The sidebar draws an avatar per agent that answered, and several when several did.
It drew nothing for every conversation in existence, because the only source was
`messages.agent_id` and the call that writes a message silently dropped that field
for as long as web chat has existed.

Per-message attribution is not recoverable for the rows already written - `run_id`
links a turn to its run from here on, but nothing links the ones written before it -
while *participation* is: `agent_runs` has carried `conversation_id` and
`agent_id` since it existed. So the listing merges the two sources, and what has to
be true of the merge is exactly what a statement test cannot show: the join lands on
real rows, an agent recorded twice appears once, and the order is the order the
agents were last used, whichever source recorded them.

The run-sourced half also has to say *which* runs count. A delegation is written
with its parent's `conversation_id` and a terminal status, so the same query that
recovers an old conversation's agents would list every delegate the orchestrator
called as a participant the user never chose.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import conversation as conversation_repo

pytestmark = pytest.mark.anyio

_START = datetime(2026, 8, 3, 12, 0, tzinfo=UTC)


async def _user(db) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db) -> Organization:
    founder = await _user(db)
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=founder.id,
    )
    db.add(organization)
    await db.flush()
    return organization


async def _agent(db, organization: Organization, owner: User, name: str) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=organization.id,
        owner_user_id=owner.id,
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name=name).model_dump(mode="json"),
        visibility=Visibility.PRIVATE.value,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _conversation(db, organization: Organization, owner: User) -> Conversation:
    conversation = Conversation(
        id=uuid.uuid4(),
        user_id=owner.id,
        organization_id=organization.id,
        title="Quarterly numbers",
    )
    db.add(conversation)
    await db.flush()
    return conversation


async def _answer(db, conversation: Conversation, agent: Agent, *, at: datetime) -> None:
    db.add(
        Message(
            id=uuid.uuid4(),
            conversation_id=conversation.id,
            role="assistant",
            content="answered",
            agent_id=agent.id,
            created_at=at,
        )
    )
    await db.flush()


async def _run(
    db,
    conversation: Conversation,
    agent: Agent,
    *,
    at: datetime,
    status: str = "completed",
    parent: AgentRun | None = None,
) -> AgentRun:
    """A run in this conversation - or, given `parent`, a delegation inside one.

    A delegated run carries its parent's `conversation_id`, which is exactly why
    the filter this file pins cannot be inferred from the column being set.
    """
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=conversation.organization_id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        status=status,
        created_at=at,
        parent_run_id=None if parent is None else parent.id,
    )
    db.add(run)
    await db.flush()
    return run


async def _agents_of(db, conversation: Conversation) -> list[str]:
    found = await conversation_repo.agents_in_conversations(db, [conversation.id])
    return [agent.name for agent in found.get(conversation.id, [])]


class TestWhoAnsweredHere:
    async def test_the_agent_that_wrote_the_answer(self, db) -> None:
        organization = await _org(db)
        owner = await _user(db)
        agent = await _agent(db, organization, owner, "Analyst")
        conversation = await _conversation(db, organization, owner)
        await _answer(db, conversation, agent, at=_START)

        assert await _agents_of(db, conversation) == ["Analyst"]

    async def test_a_conversation_from_before_the_agent_was_recorded_on_the_message(
        self, db
    ) -> None:
        """The whole reason for the second source: the message carries no agent, and
        the run is the only thing left that knows one answered."""
        organization = await _org(db)
        owner = await _user(db)
        agent = await _agent(db, organization, owner, "Analyst")
        conversation = await _conversation(db, organization, owner)
        db.add(
            Message(
                id=uuid.uuid4(),
                conversation_id=conversation.id,
                role="assistant",
                content="answered",
                created_at=_START,
            )
        )
        await db.flush()
        await _run(db, conversation, agent, at=_START)

        assert await _agents_of(db, conversation) == ["Analyst"]

    async def test_two_agents_in_one_thread_both_appear(self, db) -> None:
        """The picker can be changed mid-thread, and naming only the last would be a
        quiet lie about the first half of the transcript."""
        organization = await _org(db)
        owner = await _user(db)
        first = await _agent(db, organization, owner, "Analyst")
        second = await _agent(db, organization, owner, "Writer")
        conversation = await _conversation(db, organization, owner)
        await _answer(db, conversation, first, at=_START)
        await _answer(db, conversation, second, at=_START + timedelta(minutes=5))

        assert await _agents_of(db, conversation) == ["Writer", "Analyst"]

    async def test_an_agent_recorded_by_both_sources_appears_once(self, db) -> None:
        organization = await _org(db)
        owner = await _user(db)
        agent = await _agent(db, organization, owner, "Analyst")
        conversation = await _conversation(db, organization, owner)
        await _answer(db, conversation, agent, at=_START)
        await _run(db, conversation, agent, at=_START)

        assert await _agents_of(db, conversation) == ["Analyst"]

    async def test_the_order_follows_the_latest_evidence_from_either_source(self, db) -> None:
        """One agent known only from a run, another only from a message: the list is
        ordered by most recent use."""
        organization = await _org(db)
        owner = await _user(db)
        early = await _agent(db, organization, owner, "Analyst")
        late = await _agent(db, organization, owner, "Writer")
        conversation = await _conversation(db, organization, owner)
        await _run(db, conversation, early, at=_START)
        await _answer(db, conversation, late, at=_START + timedelta(minutes=5))

        assert await _agents_of(db, conversation) == ["Writer", "Analyst"]

    @pytest.mark.parametrize("source", ["message", "run"])
    async def test_reusing_an_earlier_agent_moves_it_to_the_front(self, db, source: str) -> None:
        organization = await _org(db)
        owner = await _user(db)
        first = await _agent(db, organization, owner, "Analyst")
        second = await _agent(db, organization, owner, "Writer")
        conversation = await _conversation(db, organization, owner)
        await _answer(db, conversation, first, at=_START)
        await _run(db, conversation, second, at=_START + timedelta(minutes=5))
        if source == "message":
            await _answer(db, conversation, first, at=_START + timedelta(minutes=10))
        else:
            await _run(db, conversation, first, at=_START + timedelta(minutes=10))

        assert await _agents_of(db, conversation) == ["Analyst", "Writer"]

    @pytest.mark.parametrize("status", ["failed", "cancelled", "running"])
    async def test_an_agent_that_broke_or_is_still_answering_is_still_who_was_asked(
        self, db, status: str
    ) -> None:
        """The list is read as "who is this thread with". A thread whose agent failed
        on its first turn is still with that agent, and showed no face at all."""
        organization = await _org(db)
        owner = await _user(db)
        agent = await _agent(db, organization, owner, "Analyst")
        conversation = await _conversation(db, organization, owner)
        await _run(db, conversation, agent, at=_START, status=status)

        assert await _agents_of(db, conversation) == ["Analyst"]

    async def test_an_agent_the_orchestrator_delegated_to_is_not_a_participant(self, db) -> None:
        """A delegate answered the parent agent, not the conversation.

        Its run row carries the parent's `conversation_id` and a terminal status,
        so without the null test on `parent_run_id` a chip would appear for an
        agent the user never picked and cannot pick - one it has no way to
        interpret, on a thread it did not join.
        """
        organization = await _org(db)
        owner = await _user(db)
        orchestrator = await _agent(db, organization, owner, "Orchestrator")
        researcher = await _agent(db, organization, owner, "Researcher")
        conversation = await _conversation(db, organization, owner)
        parent = await _run(db, conversation, orchestrator, at=_START)
        await _run(
            db,
            conversation,
            researcher,
            at=_START + timedelta(seconds=30),
            parent=parent,
        )

        assert await _agents_of(db, conversation) == ["Orchestrator"]

    async def test_a_delegate_that_answered_in_its_own_right_still_appears(self, db) -> None:
        """The filter is on the row, not on the agent: an agent used as a delegate
        somewhere is an ordinary participant in a thread it was picked for."""
        organization = await _org(db)
        owner = await _user(db)
        orchestrator = await _agent(db, organization, owner, "Orchestrator")
        researcher = await _agent(db, organization, owner, "Researcher")
        delegated_in = await _conversation(db, organization, owner)
        picked_in = await _conversation(db, organization, owner)
        parent = await _run(db, delegated_in, orchestrator, at=_START)
        await _run(db, delegated_in, researcher, at=_START, parent=parent)
        await _run(db, picked_in, researcher, at=_START)

        assert await _agents_of(db, picked_in) == ["Researcher"]

    async def test_another_conversations_agent_stays_out_of_this_one(self, db) -> None:
        organization = await _org(db)
        owner = await _user(db)
        agent = await _agent(db, organization, owner, "Analyst")
        mine = await _conversation(db, organization, owner)
        theirs = await _conversation(db, organization, owner)
        await _answer(db, theirs, agent, at=_START)

        assert await _agents_of(db, mine) == []

    async def test_asking_about_nothing_asks_the_database_nothing(self, db) -> None:
        assert await conversation_repo.agents_in_conversations(db, []) == {}


class TestConversationCodingAgents:
    async def test_historical_reports_are_distinct_ordered_and_scoped(
        self, db: AsyncSession
    ) -> None:
        organization = await _org(db)
        owner = await _user(db)
        mine = await _conversation(db, organization, owner)
        other = await _conversation(db, organization, owner)
        first = Message(id=uuid.uuid4(), conversation_id=mine.id, role="assistant", content="done")
        second = Message(
            id=uuid.uuid4(), conversation_id=other.id, role="assistant", content="done"
        )
        db.add_all([first, second])
        await db.flush()
        reports = [
            (
                first,
                "run_coding_agent",
                json.dumps({"harness": "claude_code", "outcome": "completed"}),
            ),
            (
                first,
                "run_coding_agent",
                json.dumps({"kind": "coding_agent", "harness": "codex", "outcome": "failed"}),
            ),
            (
                first,
                "run_coding_agent",
                json.dumps({"harness": "claude_code", "outcome": "timed_out"}),
            ),
            (first, "run_coding_agent", "refused: folder not approved"),
            (first, "run_coding_agent", None),
            (first, "run_coding_agent", "42"),
            (first, "run_coding_agent", '{"harness":[],"outcome":[]}'),
            (first, "run_coding_agent", '{"harness":"unknown","outcome":"completed"}'),
            (first, "run_coding_agent", '{"harness":"codex","outcome":"not_started"}'),
            (first, "read_file", '{"harness":"codex","outcome":"completed"}'),
            (second, "run_coding_agent", '{"harness":"codex","outcome":"completed"}'),
        ]
        for index, (message, name, report) in enumerate(reports):
            db.add(
                ToolCall(
                    id=uuid.uuid4(),
                    message_id=message.id,
                    tool_call_id=f"call-{index}",
                    tool_name=name,
                    args={},
                    result=report,
                    status="completed",
                    started_at=_START + timedelta(seconds=index),
                )
            )
        await db.flush()
        assert await conversation_repo.coding_agents_in_conversations(db, [mine.id]) == {
            mine.id: ["claude_code", "codex"]
        }
        assert await conversation_repo.coding_agents_in_conversations(db, [other.id]) == {
            other.id: ["codex"]
        }

    async def test_no_history_or_no_conversations_has_no_harness(self, db: AsyncSession) -> None:
        assert await conversation_repo.coding_agents_in_conversations(db, []) == {}
        assert await conversation_repo.coding_agents_in_conversations(db, [uuid.uuid4()]) == {}


@pytest.mark.security
async def test_renamed_coding_reports_keep_the_badge_and_external_names_cannot_claim_it(
    db: AsyncSession,
) -> None:
    organization = await _org(db)
    owner = await _user(db)
    conversation = await _conversation(db, organization, owner)
    message = Message(
        id=uuid.uuid4(), conversation_id=conversation.id, role="assistant", content="done"
    )
    db.add(message)
    await db.flush()
    for name, tool_id, presentation, harness in [
        ("build", "run_coding_agent", None, "codex"),
        ("run_coding_agent", None, "generic", "claude_code"),
    ]:
        db.add(
            ToolCall(
                id=uuid.uuid4(),
                message_id=message.id,
                tool_call_id=name,
                tool_name=name,
                tool_id=tool_id,
                presentation_kind=presentation,
                args={},
                result=json.dumps({"harness": harness, "outcome": "completed"}),
                status="completed",
                started_at=_START,
            )
        )
    await db.flush()
    assert await conversation_repo.coding_agents_in_conversations(db, [conversation.id]) == {
        conversation.id: ["codex"]
    }


async def test_the_agents_taking_part_are_those_that_answered_in_first_order(
    db: AsyncSession,
) -> None:
    """Who may be passed the turn, and who counts towards the per-chat cap."""
    organization = await _org(db)
    owner = await _user(db)
    lead = await _agent(db, organization, owner, "Lead")
    legal = await _agent(db, organization, owner, "Legal")
    finance = await _agent(db, organization, owner, "Finance")
    conversation = await _conversation(db, organization, owner)
    other = await _conversation(db, organization, owner)
    await _answer(db, conversation, legal, at=_START)
    await _answer(db, conversation, lead, at=_START + timedelta(minutes=1))
    await _answer(db, conversation, legal, at=_START + timedelta(minutes=2))
    await _answer(db, other, finance, at=_START)
    db.add(Message(conversation_id=conversation.id, role="user", content="Hi"))
    db.add(Message(conversation_id=conversation.id, role="assistant", content="Before agents"))
    await db.flush()

    assert await conversation_repo.answering_agents(db, conversation.id) == [legal.id, lead.id]
