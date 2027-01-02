"""Reading a run's transcript, against Postgres - authorized, not owned.

The three claims this issue turns on are claims about which rows a query lands
on and which tenant a read is bounded to, so a mocked session cannot make them:

- a colleague holding `runs:view` reads a run *somebody else started*, because
  authority over a run is the organization's and not its starter's;
- the same read for *another tenant's* run is refused exactly as a run that never
  existed is - same exception, same message, same `details` keys - so the
  response cannot be used to discover that the run exists;
- the conversation endpoint one route over is left owner-scoped, so making a
  run's transcript readable by a colleague did not widen who can read the private
  thread it sits in. The last is what stops this being "fixed" by loosening the
  wrong thing.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.db.models.project import Project
from app.db.models.run_manifest import RunManifest
from app.db.models.user import User
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow
from app.schemas.agent_run import RunTranscriptMessage
from app.schemas.run_outcome import RunOutcomeCreate
from app.services.agent_runner import AgentRunnerService
from app.services.authz.types import Credential, Execution, Principal
from app.services.conversation import ConversationService
from app.services.run_outcome import RunOutcomeService

pytestmark = pytest.mark.anyio

_START = datetime(2026, 8, 6, 9, 0, tzinfo=UTC)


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


async def _org(db) -> tuple[Organization, User]:
    owner = await _user(db)
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(organization)
    await db.flush()
    return organization, owner


async def _agent(db, organization: Organization) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=organization.id,
        slug=f"clerk-{uuid.uuid4().hex[:8]}",
        name="Clerk",
        draft_spec={},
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


async def _run(
    db,
    organization: Organization,
    agent: Agent,
    *,
    conversation: Conversation | None,
) -> AgentRun:
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=organization.id,
        agent_id=agent.id,
        conversation_id=None if conversation is None else conversation.id,
        status="completed",
        started_at=_START,
        ended_at=_START + timedelta(minutes=1),
    )
    db.add(run)
    await db.flush()
    return run


async def _turn(
    db, conversation: Conversation, run: AgentRun, *, role: str, content: str, at: datetime
) -> Message:
    message = Message(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
        run_id=run.id,
        role=role,
        content=content,
        created_at=at,
    )
    db.add(message)
    await db.flush()
    return message


def _operator(organization: Organization, user_id: uuid.UUID) -> Principal:
    """A colleague who holds `runs:view` - operator does - and is not the owner."""
    return Principal(
        user_id=user_id,
        organization_id=organization.id,
        active_member_role=OrgRoleName.OPERATOR.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.mark.security
@pytest.mark.parametrize("whole_conversation", [False, True])
async def test_model_transcripts_filter_refused_turns_before_paging_and_counting(
    db, whole_conversation: bool
) -> None:
    organization, owner = await _org(db)
    agent = await _agent(db, organization)
    conversation = await _conversation(db, organization, owner)
    run = await _run(db, organization, agent, conversation=conversation)
    for index in range(3):
        turn = await _turn(
            db,
            conversation,
            run,
            role="assistant",
            content=f"turn-{index}",
            at=_START + timedelta(minutes=index),
        )
        turn.guardrail_refused = index == 1
    await db.flush()
    context = _operator(organization, owner.id)
    _, messages, total = await AgentRunnerService(db).get_run_transcript(
        context, run.id, skip=1, limit=1, whole_conversation=whole_conversation, for_model=True
    )
    assert total == 2 and [message.content for message in messages] == ["turn-2"]
    _, complete, count = await AgentRunnerService(db).get_run_transcript(
        context, run.id, whole_conversation=whole_conversation
    )
    assert count == 3 and len(complete) == 3


class TestAColleagueReadsARunTheyDidNotStart:
    async def test_the_transcript_is_the_runs_turns_in_order(self, db) -> None:
        organization, owner = await _org(db)
        agent = await _agent(db, organization)
        conversation = await _conversation(db, organization, owner)
        run = await _run(db, organization, agent, conversation=conversation)
        await _turn(db, conversation, run, role="user", content="how many are open?", at=_START)
        await _turn(
            db,
            conversation,
            run,
            role="assistant",
            content="two",
            at=_START + timedelta(minutes=1),
        )

        colleague = await _user(db)
        got_run, messages, total = await AgentRunnerService(db).get_run_transcript(
            _operator(organization, colleague.id), run.id
        )

        assert colleague.id != owner.id
        assert got_run.id == run.id
        assert [message.content for message in messages] == ["how many are open?", "two"]
        assert total == 2


class TestAnotherTenantsRunIsRefusedAsAMissingOne:
    @pytest.mark.security
    async def test_the_cross_tenant_read_and_the_unknown_id_answer_alike(self, db) -> None:
        home, owner = await _org(db)
        agent = await _agent(db, home)
        conversation = await _conversation(db, home, owner)
        theirs = await _run(db, home, agent, conversation=conversation)
        await _turn(db, conversation, theirs, role="user", content="secret", at=_START)

        # A caller in a different organization, holding `runs:view` there.
        outsider = await _user(db)
        other, _ = await _org(db)
        service = AgentRunnerService(db)
        ctx = _operator(other, outsider.id)

        with pytest.raises(NotFoundError) as cross_tenant:
            await service.get_run_transcript(ctx, theirs.id)
        with pytest.raises(NotFoundError) as unknown:
            await service.get_run_transcript(ctx, uuid.uuid4())

        # Same status, same body shape - the neighbour's run is indistinguishable
        # from one that never existed.
        assert cross_tenant.value.message == unknown.value.message == "Run not found"
        assert cross_tenant.value.code == unknown.value.code
        assert (
            set(cross_tenant.value.details or {}) == set(unknown.value.details or {}) == {"run_id"}
        )


class TestARunWithNoConversationReportsNoTranscript:
    async def test_a_null_conversation_reads_as_no_transcript_not_an_empty_thread(self, db) -> None:
        organization, _ = await _org(db)
        agent = await _agent(db, organization)
        run = await _run(db, organization, agent, conversation=None)

        colleague = await _user(db)
        got_run, messages, total = await AgentRunnerService(db).get_run_transcript(
            _operator(organization, colleague.id), run.id
        )

        assert got_run.conversation_id is None
        assert (messages, total) == ([], 0)


class TestTheConversationScopeReadsTurnsNoRunWrote:
    async def test_a_hand_appended_message_is_in_the_thread_but_not_in_the_runs_turns(
        self, db
    ) -> None:
        """`POST /conversations/{id}/messages` writes a turn with `run_id: null`,
        so iterating the thread's runs would never reach it - the conversation
        scope deliberately does, because that turn was the run's context, while
        the run scope stays exactly the turns the run wrote.
        """
        organization, owner = await _org(db)
        agent = await _agent(db, organization)
        conversation = await _conversation(db, organization, owner)
        run = await _run(db, organization, agent, conversation=conversation)
        await _turn(db, conversation, run, role="user", content="how many are open?", at=_START)
        await _turn(
            db,
            conversation,
            run,
            role="assistant",
            content="two",
            at=_START + timedelta(minutes=1),
        )
        db.add(
            Message(
                id=uuid.uuid4(),
                conversation_id=conversation.id,
                run_id=None,
                role="user",
                content="a note a member appended by hand",
                created_at=_START + timedelta(minutes=2),
            )
        )
        await db.flush()

        colleague = await _user(db)
        service = AgentRunnerService(db)
        ctx = _operator(organization, colleague.id)

        _, run_turns, run_total = await service.get_run_transcript(ctx, run.id)
        _, thread_turns, thread_total = await service.get_run_transcript(
            ctx, run.id, whole_conversation=True
        )

        assert [turn.content for turn in run_turns] == ["how many are open?", "two"]
        assert run_total == 2
        assert [turn.content for turn in thread_turns] == [
            "how many are open?",
            "two",
            "a note a member appended by hand",
        ]
        assert thread_total == 3


class TestTheConversationEndpointStaysOwnerScoped:
    async def test_a_colleague_who_may_read_the_run_still_cannot_read_the_thread(self, db) -> None:
        """The guard against fixing this by loosening the wrong route.

        The same colleague who reads the run's transcript above is refused the
        conversation the run sits in: a run is the organization's, a thread is a
        person's, and this proves the second rule was not relaxed to satisfy the
        first.
        """
        organization, owner = await _org(db)
        agent = await _agent(db, organization)
        conversation = await _conversation(db, organization, owner)
        run = await _run(db, organization, agent, conversation=conversation)
        await _turn(db, conversation, run, role="user", content="how many are open?", at=_START)

        colleague = await _user(db)
        with pytest.raises(NotFoundError):
            await ConversationService(db).transcript(
                conversation.id, organization_id=organization.id, user_id=colleague.id
            )


async def test_a_listing_previews_what_each_run_was_asked(db) -> None:
    """The first user turn, on one line and cut short - the transcript's own text."""
    organization, owner = await _org(db)
    agent = await _agent(db, organization)
    conversation = await _conversation(db, organization, owner)
    asked = await _run(db, organization, agent, conversation=conversation)
    await _turn(db, conversation, asked, role="assistant", content="Hi!", at=_START)
    await _turn(
        db,
        conversation,
        asked,
        role="user",
        content="Where   is\nmy order? " + "x" * 100,
        at=_START + timedelta(seconds=1),
    )
    await _turn(
        db, conversation, asked, role="user", content="And now?", at=_START + timedelta(seconds=2)
    )
    silent = await _run(db, organization, agent, conversation=None)
    graded = await _run(db, organization, agent, conversation=None)

    ctx = _operator(organization, owner.id)
    previews = await AgentRunnerService(db).previews(
        ctx, [asked.id, silent.id, graded.id], questions={graded.id: "Can I return it?"}
    )

    assert previews == {
        asked.id: "Where is my order? " + "x" * 60 + "…",
        graded.id: "Can I return it?",
    }
    assert len(previews[asked.id]) == 80
    assert await AgentRunnerService(db).previews(ctx, [], questions={}) == {}


async def _watch(db, organization: Organization, owner: User, agent: Agent) -> Watch:
    connection = McpConnection(
        user_id=owner.id,
        scope="user",
        purpose="mcp",
        name="GitHub",
        catalog_key="github",
        url="https://github.example/mcp",
    )
    db.add(connection)
    await db.flush()
    watch = Watch(
        organization_id=organization.id,
        user_id=owner.id,
        agent_id=agent.id,
        connection_id=connection.id,
        approved_sources={},
        title="Reviews",
        instructions="Look for reviews\nwaiting on me",
        interval_minutes=60,
        next_run_at=_START,
    )
    db.add(watch)
    await db.flush()
    return watch


async def _check(db, watch: Watch, agent: Agent) -> AgentRun:
    run = AgentRun(
        organization_id=watch.organization_id,
        agent_id=agent.id,
        user_id=watch.user_id,
        status="completed",
        started_at=_START,
        ended_at=_START + timedelta(minutes=1),
        routine_kind="watch",
        routine_origin_id=watch.id,
        routine_policy={},
    )
    db.add(run)
    await db.flush()
    return run


@pytest.mark.security
async def test_a_check_says_what_it_looks_for_only_to_whoever_may_read_its_agent(db) -> None:
    """A check keeps no conversation, and its record needs the agent's configuration."""
    organization, owner = await _org(db)
    neighbour, _ = await _org(db)
    agent, successor = await _agent(db, organization), await _agent(db, organization)
    watch = await _watch(db, organization, owner, agent)
    check = await _check(db, watch, agent)
    in_room = await _check(db, watch, agent)
    in_room.was_in_room = True
    from_room = await _check(db, watch, agent)
    from_room.source_room_ids = [uuid.uuid4()]
    before = await _check(db, watch, successor)
    await db.flush()
    service = AgentRunnerService(db)
    ids = [check.id, in_room.id, from_room.id, before.id]
    builder = Principal(
        user_id=owner.id,
        organization_id=organization.id,
        active_member_role=OrgRoleName.BUILDER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    assert await service.previews(builder, ids, questions={}) == {
        check.id: "Look for reviews waiting on me"
    }
    assert await service.previews(_operator(organization, owner.id), ids, questions={}) == {}
    abroad = Principal(
        user_id=owner.id,
        organization_id=neighbour.id,
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await service.previews(abroad, ids, questions={}) == {}


@pytest.mark.security
async def test_a_check_by_a_workflows_own_agent_does_not_say_what_it_looks_for(db) -> None:
    """Such an agent is read through its workflow, whatever a role says of agents."""
    organization, owner = await _org(db)
    reader = await _user(db)
    agent = await _agent(db, organization)
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=organization.id,
        owner_user_id=owner.id,
        name="Triage",
        slug=f"triage-{uuid.uuid4().hex[:8]}",
        visibility="private",
        draft_graph={},
    )
    db.add(workflow)
    await db.flush()
    check = await _check(db, await _watch(db, organization, owner, agent), agent)
    ctx = Principal(
        user_id=reader.id,
        organization_id=organization.id,
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        role_perms=((Perm.RUNS_VIEW, Scope.ALL), (Perm.AGENTS_CONFIGURATION, Scope.ALL)),
    )
    service = AgentRunnerService(db)
    assert await service.previews(ctx, [check.id], questions={}) == {
        check.id: "Look for reviews waiting on me"
    }

    agent.workflow_id, agent.workflow_node_id = workflow.id, uuid.uuid4()
    await db.flush()
    assert await service.previews(ctx, [check.id], questions={}) == {}


class TestWhoAskedEachQuestion:
    """The names a transcript puts on its questions, against the run list's own data."""

    async def _thread(self, db) -> tuple[Organization, User, Conversation, AgentRun]:
        organization, owner = await _org(db)
        agent = await _agent(db, organization)
        conversation = await _conversation(db, organization, owner)
        return (
            organization,
            owner,
            conversation,
            await _run(db, organization, agent, conversation=conversation),
        )

    async def _asked(self, db, ctx: Principal, run: AgentRun) -> list[RunTranscriptMessage]:
        service = AgentRunnerService(db)
        got, messages, _ = await service.get_run_transcript(ctx, run.id, whole_conversation=True)
        askers = await service.transcript_askers(ctx, got, messages)
        return [
            RunTranscriptMessage.model_validate(m).model_copy(update=askers.get(m.id, {}))
            for m in messages
        ]

    async def test_a_question_names_the_member_who_signed_it(self, db) -> None:
        organization, owner, conversation, run = await self._thread(db)
        nora = await _user(db)
        nora.full_name = "Nora Lind"
        asked = await _turn(db, conversation, run, role="user", content="where is it?", at=_START)
        asked.author_user_id = nora.id
        # The run ran as somebody else: the account that signed the turn decides.
        run.user_id = owner.id
        await _turn(
            db,
            conversation,
            run,
            role="assistant",
            content="on its way",
            at=_START + timedelta(minutes=1),
        )

        question, answer = await self._asked(db, _operator(organization, owner.id), run)

        assert question.sender is not None
        assert (question.sender.user_id, question.sender.name) == (nora.id, "Nora Lind")
        assert (answer.sender, answer.asked_in_chat, answer.asked_by_visitor) == (None, None, False)

    async def test_an_unsigned_question_belongs_to_whoever_its_run_ran_as(self, db) -> None:
        organization, owner, conversation, run = await self._thread(db)
        nora = await _user(db)
        run.user_id = nora.id
        await _turn(db, conversation, run, role="user", content="and now?", at=_START)

        (question,) = await self._asked(db, _operator(organization, owner.id), run)

        assert question.sender is not None and question.sender.user_id == nora.id

    async def test_a_channel_account_without_a_member_is_named_as_the_list_names_it(
        self, db
    ) -> None:
        from app.db.models.channel_identity import ChannelIdentity

        organization, owner, conversation, run = await self._thread(db)
        identity = ChannelIdentity(
            platform="slack", platform_user_id=uuid.uuid4().hex, platform_display_name="ada"
        )
        db.add(identity)
        await db.flush()
        run.channel_identity_id = identity.id
        run.initiated_by_publisher_fallback = True
        run.user_id = owner.id
        asked = await _turn(db, conversation, run, role="user", content="hi", at=_START)
        asked.channel_identity_id = identity.id
        await db.flush()
        ctx = _operator(organization, owner.id)

        (question,) = await self._asked(db, ctx, run)

        listed = await AgentRunnerService(db).run_chat_askers(ctx, [run.id])
        assert question.asked_in_chat == listed[run.id] and listed[run.id].name == "ada"
        assert question.sender is None and question.asked_by_visitor is False

    async def test_a_visitor_is_not_the_publisher_the_run_acted_for(self, db) -> None:
        organization, owner, conversation, run = await self._thread(db)
        run.initiated_by_publisher_fallback = True
        run.user_id = owner.id
        await _turn(db, conversation, run, role="user", content="opening hours?", at=_START)

        (question,) = await self._asked(db, _operator(organization, owner.id), run)

        assert question.asked_by_visitor is True
        assert question.sender is None and question.asked_in_chat is None

    async def test_a_question_nobody_can_be_named_for_stays_unnamed(self, db) -> None:
        organization, owner, conversation, run = await self._thread(db)
        await _turn(db, conversation, run, role="user", content="by its own right", at=_START)
        loose = await _turn(db, conversation, run, role="user", content="by hand", at=_START)
        loose.run_id = None
        await db.flush()

        questions = await self._asked(db, _operator(organization, owner.id), run)

        assert [(q.sender, q.asked_in_chat, q.asked_by_visitor) for q in questions] == [
            (None, None, False)
        ] * 2

    async def test_a_project_question_whose_writer_left_says_so(self, db) -> None:
        organization, owner, conversation, run = await self._thread(db)
        project = Project(organization_id=organization.id, name="Launch", owner_user_id=owner.id)
        db.add(project)
        await db.flush()
        conversation.project_id = project.id
        run.user_id = owner.id
        await _turn(db, conversation, run, role="user", content="who wrote this?", at=_START)

        (question,) = await self._asked(db, _operator(organization, owner.id), run)

        assert question.sender_gone is True and question.sender is None

    @pytest.mark.security
    async def test_a_reader_who_may_not_see_members_gets_no_other_members_name(self, db) -> None:
        from app.db.models.channel_identity import ChannelIdentity

        organization, reader, conversation, own_run = await self._thread(db)
        nora = await _user(db)
        agent = await _agent(db, organization)
        identity = ChannelIdentity(
            platform="slack", platform_user_id=uuid.uuid4().hex, platform_display_name="ada"
        )
        db.add(identity)
        own_run.user_id = reader.id
        noras_run = await _run(db, organization, agent, conversation=conversation)
        noras_run.user_id = nora.id
        channel_run = await _run(db, organization, agent, conversation=conversation)
        channel_run.initiated_by_publisher_fallback = True
        channel_run.user_id = nora.id
        await db.flush()
        channel_run.channel_identity_id = identity.id
        questions = [
            ("signed by Nora in the reader's run", own_run, nora.id),
            ("signed by the reader in Nora's run", noras_run, reader.id),
            ("unsigned in Nora's run", noras_run, None),
            ("unsigned in the reader's run", own_run, None),
            ("from the channel", channel_run, None),
        ]
        for minute, (content, run, author_id) in enumerate(questions):
            turn = await _turn(
                db,
                conversation,
                run,
                role="user",
                content=content,
                at=_START + timedelta(minutes=minute),
            )
            turn.author_user_id = author_id
        await db.flush()
        ctx = Principal(
            user_id=reader.id,
            organization_id=organization.id,
            active_member_role=CUSTOM_ROLE,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            role_perms=((Perm.RUNS_VIEW, Scope.ALL),),
        )

        asked = await self._asked(db, ctx, own_run)

        assert [
            (q.content, q.sender and q.sender.user_id, q.asked_in_chat and q.asked_in_chat.name)
            for q in asked
        ] == [
            ("signed by Nora in the reader's run", None, None),
            ("signed by the reader in Nora's run", reader.id, None),
            ("unsigned in Nora's run", None, None),
            ("unsigned in the reader's run", reader.id, None),
            ("from the channel", None, "ada"),
        ]
        assert not any(q.sender_gone or q.asked_by_visitor for q in asked)

    async def test_a_transcript_without_a_question_asks_nothing(self, db) -> None:
        organization, owner, _, run = await self._thread(db)

        assert (
            await AgentRunnerService(db).transcript_askers(
                _operator(organization, owner.id), run, []
            )
            == {}
        )


@pytest.mark.security
async def test_run_asker_is_the_channel_account_not_publisher_and_is_tenant_scoped(db) -> None:
    from app.db.models.channel_identity import ChannelIdentity

    organization, owner = await _org(db)
    agent = await _agent(db, organization)
    conversation = await _conversation(db, organization, owner)
    run = await _run(db, organization, agent, conversation=conversation)
    identity = ChannelIdentity(
        platform="mattermost",
        platform_user_id=uuid.uuid4().hex,
        platform_username="participant",
        platform_display_name="@participant",
    )
    db.add(identity)
    await db.flush()
    run.channel_identity_id = identity.id
    run.initiated_by_publisher_fallback = True
    await db.flush()
    context = _operator(organization, owner.id)
    found = await AgentRunnerService(db).run_chat_askers(context, [run.id])
    assert found[run.id].name == "@participant" and found[run.id].platform == "mattermost"
    assert found[run.id].bot_name is None and identity.user_id is None
    foreign_org, foreign_owner = await _org(db)
    assert (
        await AgentRunnerService(db).run_chat_askers(
            _operator(foreign_org, foreign_owner.id), [run.id]
        )
        == {}
    )
    run.initiated_by_publisher_fallback = False
    await db.flush()
    assert await AgentRunnerService(db).run_chat_askers(context, [run.id]) == {}
    run.user_id, run.runs_as_agent = None, True
    await db.flush()
    assert await AgentRunnerService(db).run_chat_askers(context, [run.id]) == found
    assert await AgentRunnerService(db).run_chat_askers(context, []) == {}


async def _private_room(db, organization: Organization, member: User) -> Conversation:
    """A private room `member` is in, and nobody else."""
    room = Conversation(
        id=uuid.uuid4(),
        organization_id=organization.id,
        kind="room",
        title="Payroll",
        visibility="private",
    )
    db.add(room)
    await db.flush()
    db.add(
        ConversationMember(
            organization_id=organization.id,
            conversation_id=room.id,
            user_id=member.id,
            role="owner",
        )
    )
    await db.flush()
    return room


async def _said(db, room: Conversation, person: User, content: str) -> Message:
    """What a person wrote in a room to the others, with no run behind it."""
    message = Message(
        id=uuid.uuid4(),
        conversation_id=room.id,
        role="user",
        content=content,
        author_user_id=person.id,
        created_at=_START,
    )
    db.add(message)
    await db.flush()
    return message


async def _attached(db, person: User, message: Message) -> ChatFile:
    chat_file = ChatFile(
        id=uuid.uuid4(),
        user_id=person.id,
        message_id=message.id,
        filename="salaries.xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        size=64,
        storage_path=f"uploads/{uuid.uuid4().hex}.xlsx",
        file_type="spreadsheet",
    )
    db.add(chat_file)
    await db.flush()
    return chat_file


@pytest.mark.security
@pytest.mark.parametrize("whole", [False, True])
@pytest.mark.parametrize("for_model", [False, True])
async def test_room_transcripts_require_current_membership_even_for_run_turns(
    db, whole: bool, for_model: bool
) -> None:
    organization, member = await _org(db)
    outsider = await _user(db)
    agent = await _agent(db, organization)
    room = await _private_room(db, organization, member)
    run = await _run(db, organization, agent, conversation=room)
    run.was_in_room = True
    await _said(db, room, member, "The sheet")
    await _turn(
        db, room, run, role="user", content="Summarise salaries", at=_START + timedelta(seconds=1)
    )
    await _turn(
        db, room, run, role="assistant", content="Summarised.", at=_START + timedelta(seconds=2)
    )
    service = AgentRunnerService(db)
    for reader in (
        _operator(organization, outsider.id),
        Principal(
            user_id=outsider.id,
            organization_id=organization.id,
            active_member_role=OrgRoleName.BUILDER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
    ):
        _, outside, total = await service.get_run_transcript(
            reader, run.id, whole_conversation=whole, for_model=for_model
        )
        assert (outside, total) == ([], 0)
    _, inside, total = await service.get_run_transcript(
        _operator(organization, member.id), run.id, whole_conversation=whole, for_model=for_model
    )
    expected = ["Summarise salaries", "Summarised."]
    assert [turn.content for turn in inside] == (["The sheet", *expected] if whole else expected)
    assert total == len(inside)


@pytest.mark.security
async def test_room_previews_and_content_disappear_when_the_reader_leaves(db) -> None:
    organization, member = await _org(db)
    other = await _user(db)
    agent = await _agent(db, organization)
    room = await _private_room(db, organization, member)
    conversation = await _conversation(db, organization, other)
    run = await _run(db, organization, agent, conversation=room)
    ordinary = await _run(db, organization, agent, conversation=conversation)
    question = await _turn(db, room, run, role="user", content="Payroll", at=_START)
    file = await _attached(db, other, question)
    await _turn(db, conversation, ordinary, role="user", content="Schedule", at=_START)
    service = AgentRunnerService(db)
    reader = _operator(organization, member.id)
    ids = [ordinary.id, run.id]
    public = {ordinary.id: "Schedule"}
    assert await service.previews(reader, ids, questions={}) == {**public, run.id: "Payroll"}
    assert await service.previews(_operator(organization, other.id), ids, questions={}) == public
    no_person = Principal(
        user_id=None,
        organization_id=organization.id,
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await service.previews(no_person, ids, questions={}) == public
    # Keep a stale membership in the identity map, as a session can do
    # after another request has removed the reader.
    cached = await db.get(ConversationMember, (room.id, member.id))
    await db.execute(
        delete(ConversationMember)
        .where(ConversationMember.conversation_id == room.id)
        .execution_options(synchronize_session=False)
    )
    assert cached is not None and cached.user_id == reader.user_id
    assert await service.previews(reader, ids, questions={}) == public
    _, turns, total = await service.get_run_transcript(reader, run.id)
    assert (turns, total) == ([], 0)
    with pytest.raises(NotFoundError):
        await service.get_run_attachment(reader, run.id, file.id)


@pytest.mark.security
async def test_a_file_shared_in_a_private_room_is_not_reached_through_a_run_in_it(db) -> None:
    organization, member = await _org(db)
    outsider = await _user(db)
    agent = await _agent(db, organization)
    room = await _private_room(db, organization, member)
    run = await _run(db, organization, agent, conversation=room)
    shared = await _attached(db, member, await _said(db, room, member, "The sheet"))
    answer = await _turn(db, room, run, role="assistant", content="Chart.", at=_START)
    produced = await _attached(db, member, answer)
    service = AgentRunnerService(db)
    outside = _operator(organization, outsider.id)

    with pytest.raises(NotFoundError):
        await service.get_run_attachment(outside, run.id, shared.id)
    with pytest.raises(NotFoundError):
        await service.get_run_attachment(outside, run.id, produced.id)
    assert (
        await service.get_run_attachment(_operator(organization, member.id), run.id, produced.id)
    ).id == produced.id
    inside = await service.get_run_attachment(_operator(organization, member.id), run.id, shared.id)
    assert inside.id == shared.id


@pytest.mark.security
async def test_a_run_in_a_private_room_shows_what_its_model_read_only_to_its_members(db) -> None:
    """The recorded model input holds the room's history, so an administrator
    outside the room reads only the operational details."""
    organization, member = await _org(db)
    outsider = await _user(db)
    agent = await _agent(db, organization)
    room = await _private_room(db, organization, member)
    run = await _run(db, organization, agent, conversation=room)
    db.add(
        RunManifest(
            run_id=run.id,
            organization_id=organization.id,
            payload={
                "instructions": "Be brief.",
                "messages": [{"content": "Salaries are in the sheet"}],
                "code_runs": [{"code": "lookup('salaries')", "calls": [{"args": "salary"}]}],
                "reviews": [{"steer": "Use the salary sheet"}],
                "future_field": "salaries",
                "requests": [{"index": 0, "duration_ms": 42, "future_field": "salaries"}],
            },
        )
    )
    await db.flush()
    service = AgentRunnerService(db)

    def admin(user: User) -> Principal:
        return Principal(
            user_id=user.id,
            organization_id=organization.id,
            active_member_role=OrgRoleName.ADMIN.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    outside = await service.get_run_manifest(admin(outsider), run.id)
    inside = await service.get_run_manifest(admin(member), run.id)

    assert set(outside.payload) == {"configuration_redacted", "requests"}
    assert outside.payload["configuration_redacted"] is True
    assert outside.payload["requests"][0]["duration_ms"] == 42
    assert "salar" not in str(outside.payload).lower()
    assert inside.payload["code_runs"][0]["code"] == "lookup('salaries')"
    assert inside.payload["reviews"][0]["steer"] == "Use the salary sheet"
    assert inside.payload["messages"] == [{"content": "Salaries are in the sheet"}]

    # Retention removes the conversation and the FK, while the run survives.
    run.was_in_room = True
    await db.flush()
    await db.delete(room)
    await db.flush()
    await db.refresh(run)
    assert run.conversation_id is None
    retained = await service.get_run_manifest(admin(outsider), run.id)
    assert retained.payload == outside.payload


@pytest.mark.security
async def test_run_outcomes_stay_with_the_room_and_cannot_be_replaced_from_outside(
    db: AsyncSession,
) -> None:
    organization, member = await _org(db)
    outsider = await _user(db)
    room = await _private_room(db, organization, member)
    agent = await _agent(db, organization)
    run = await _run(db, organization, agent, conversation=room)
    run.was_in_room = True
    await db.flush()
    service = RunOutcomeService(db)
    reader = _operator(organization, member.id)
    data = RunOutcomeCreate(label="refund", verdict="bad", note="Private case", value=Decimal("12"))
    await service.report(reader, run.id, data)

    async def withheld(actor: Principal) -> None:
        assert await service.list_for_run(actor, run.id) == []
        with pytest.raises(NotFoundError):
            await service.report(actor, run.id, RunOutcomeCreate(label="refund", verdict="good"))

    await withheld(_operator(organization, outsider.id))
    await withheld(
        Principal(
            user_id=outsider.id,
            organization_id=organization.id,
            active_member_role=OrgRoleName.BUILDER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
    )
    [original] = await service.list_for_run(reader, run.id)
    assert original.note == data.note and original.value == data.value
    assert original.reported_by_user_id == member.id and original.verdict == "bad"
    await db.execute(
        delete(ConversationMember).where(ConversationMember.conversation_id == room.id)
    )
    await withheld(reader)
    await db.delete(room)
    await db.flush()
    await db.refresh(run)
    assert run.conversation_id is None and run.was_in_room
    await withheld(reader)
