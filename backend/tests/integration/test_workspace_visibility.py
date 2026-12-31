"""Who sees which workspace, asked of a real database.

`tests/test_agent_workspace_repo.py` reads the *statement* back - that the `OR` is
there, that it mentions `owner_ref`, `conversations` and `messages`. That is worth
having and it cannot prove the predicate is correct: a join in the wrong direction, a
subquery selecting the wrong column, or a `None` compared where a string was meant all
produce a statement that looks right and rows that are wrong.

The rows are the point here. A workspace listing crosses other people's
conversations, and the files in one are whatever somebody uploaded to a chat - so
"a member sees their own and not a colleague's" is a claim that has to be true of the
query and not only of its text.
"""

import uuid

import pytest

from app.agents.spec import AgentSpec
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import Organization
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import agent_workspace_repo
from app.services.authz import Action, AuthorizationService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio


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


async def _agent(db, organization: Organization, owner: User) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=organization.id,
        owner_user_id=owner.id,
        name="Analyst",
        slug=f"analyst-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name="Analyst").model_dump(mode="json"),
        visibility=Visibility.PRIVATE.value,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _conversation(db, organization: Organization, owner: User, agent: Agent) -> Conversation:
    conversation = Conversation(
        id=uuid.uuid4(),
        user_id=owner.id,
        organization_id=organization.id,
        title="Quarterly numbers",
    )
    db.add(conversation)
    await db.flush()
    # The agent is on the *message*, not the conversation - the picker can be changed
    # mid-thread - which is why the predicate joins through here.
    db.add(
        Message(
            id=uuid.uuid4(),
            conversation_id=conversation.id,
            role="assistant",
            content="here",
            agent_id=agent.id,
        )
    )
    await db.flush()
    return conversation


async def _workspace(db, organization: Organization, agent: Agent, **overrides) -> AgentWorkspace:
    fields: dict[str, object] = {
        "scope": "conversation",
        "scope_key": f"dc-{uuid.uuid4().hex[:16]}",
        "backend": "state",
        "files": {},
        "bytes_total": 0,
        "version": 0,
    }
    workspace = AgentWorkspace(
        id=uuid.uuid4(),
        organization_id=organization.id,
        agent_id=agent.id,
        **{**fields, **overrides},
    )
    db.add(workspace)
    await db.flush()
    return workspace


def _principal(organization: Organization, user: User, *, role: str) -> Principal:
    return Principal(
        user_id=user.id,
        organization_id=organization.id,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def _listed(db, organization: Organization, user: User, *, operator: bool = False):
    principal = _principal(
        organization,
        user,
        role=OrgRoleName.ADMIN.value if operator else OrgRoleName.MEMBER.value,
    )
    query = agent_workspace_repo.listing_select(organization_id=organization.id)
    query = await AuthorizationService(db).filter_query(principal, Action.WORKSPACES_LIST, query)
    return await agent_workspace_repo.list_for_reader(db, query)


async def _visible(db, organization: Organization, user: User) -> set[uuid.UUID]:
    return {row.id for row in await _listed(db, organization, user)}


class TestWhatAMemberSees:
    async def test_the_workspace_of_their_own_conversation(self, db) -> None:
        organization = await _org(db)
        member = await _user(db)
        agent = await _agent(db, organization, member)
        conversation = await _conversation(db, organization, member, agent)
        mine = await _workspace(db, organization, agent, conversation_id=conversation.id)

        assert await _visible(db, organization, member) == {mine.id}

    async def test_not_a_colleagues_conversation(self, db) -> None:
        """The files in one are whatever somebody uploaded to a chat, and a chat is
        not the organization's to read."""
        organization = await _org(db)
        member, colleague = await _user(db), await _user(db)
        agent = await _agent(db, organization, colleague)
        theirs = await _conversation(db, organization, colleague, agent)
        await _workspace(db, organization, agent, conversation_id=theirs.id)

        assert await _visible(db, organization, member) == set()

    async def test_their_own_user_scoped_files(self, db) -> None:
        organization = await _org(db)
        member = await _user(db)
        agent = await _agent(db, organization, member)
        mine = await _workspace(db, organization, agent, scope="user", owner_ref=str(member.id))

        assert await _visible(db, organization, member) == {mine.id}

    async def test_not_somebody_elses_user_scoped_files(self, db) -> None:
        organization = await _org(db)
        member, colleague = await _user(db), await _user(db)
        agent = await _agent(db, organization, member)
        await _workspace(db, organization, agent, scope="user", owner_ref=str(colleague.id))

        assert await _visible(db, organization, member) == set()

    async def test_the_shared_workspace_of_an_agent_they_have_talked_to(self, db) -> None:
        """`agent` scope shares one workspace across the agent's users, and the chat
        panel already shows those files to anybody in a conversation with it."""
        organization = await _org(db)
        member = await _user(db)
        agent = await _agent(db, organization, member)
        await _conversation(db, organization, member, agent)
        shared = await _workspace(db, organization, agent, scope="agent")

        assert await _visible(db, organization, member) == {shared.id}

    async def test_not_the_shared_workspace_of_an_agent_they_have_not(self, db) -> None:
        """ "Have talked to" rather than "could open": being able to open an agent is a
        wider claim than "these files are partly yours"."""
        organization = await _org(db)
        member, colleague = await _user(db), await _user(db)
        agent = await _agent(db, organization, colleague)
        await _conversation(db, organization, colleague, agent)
        await _workspace(db, organization, agent, scope="agent")

        assert await _visible(db, organization, member) == set()

    async def test_not_a_channel_workspace(self, db) -> None:
        """Its people are identified by Slack or Telegram rather than by a row in
        `users`, so no member predicate can name them - it is an operator's to see."""
        organization = await _org(db)
        member = await _user(db)
        agent = await _agent(db, organization, member)
        await _conversation(db, organization, member, agent)
        await _workspace(db, organization, agent, scope="channel")

        assert await _visible(db, organization, member) == set()


class TestWhatAnOperatorSees:
    async def test_an_operator_cannot_list_a_colleagues_private_conversation(self, db) -> None:
        organization = await _org(db)
        operator, colleague = await _user(db), await _user(db)
        agent = await _agent(db, organization, colleague)
        theirs = await _conversation(db, organization, colleague, agent)
        one = await _workspace(db, organization, agent, conversation_id=theirs.id)
        two = await _workspace(db, organization, agent, scope="channel")

        rows = await _listed(db, organization, operator, operator=True)

        assert {row.id for row in rows} == {two.id}
        assert await _visible(db, organization, colleague) == {one.id}

    async def test_and_never_another_organizations(self, db) -> None:
        """`see_all` widens the reader, not the tenant. This is the read the platform
        refuses however much authority somebody holds."""
        mine, theirs = await _org(db), await _org(db)
        operator = await _user(db)
        their_agent = await _agent(db, theirs, await _user(db))
        await _workspace(db, theirs, their_agent, scope="agent")

        rows = await _listed(db, mine, operator, operator=True)

        assert rows == []


class TestWhatAListingCarries:
    async def test_a_stored_file_keeps_its_modified_time_through_the_database(self, db) -> None:
        """The state backend is the one every deployment has, and its per-file
        timestamps live inside the JSONB document - so the round trip through
        Postgres is the part worth proving, not the in-memory dict (#500)."""
        from pydantic_ai_backends import StateBackend

        from app.services.sandbox_workspace import stored_entries

        organization = await _org(db)
        member = await _user(db)
        agent = await _agent(db, organization, member)
        stored = StateBackend()
        stored.write_bytes("/report.md", b"# findings")
        workspace = await _workspace(db, organization, agent, files=dict(stored.files))

        await db.refresh(workspace)
        (entry,) = stored_entries(dict(workspace.files))

        assert entry.get("modified_at") == stored.files["/report.md"]["modified_at"]


class TestWhatAListingReads:
    """#2248: the reader query read every stored workspace's whole content."""

    async def test_the_stored_files_are_read_only_for_the_rows_that_need_them(self, db) -> None:
        from sqlalchemy.exc import InvalidRequestError

        organization = await _org(db)
        owner = await _user(db)
        agent = await _agent(db, organization, owner)
        stored = await _workspace(
            db, organization, agent, scope="agent", files={"/a.md": {"content": ["a"]}}
        )
        hosted = await _workspace(
            db, organization, agent, scope="agent", backend="service", session_id="dc-1", files=None
        )
        db.expunge_all()

        query = agent_workspace_repo.listing_select(organization_id=organization.id)
        rows = await agent_workspace_repo.list_for_reader(db, query)
        by_id = {row.id: row for row in rows}

        # Left out, and loudly: a read of it without `load_files` is a bug, not a query.
        with pytest.raises(InvalidRequestError):
            _ = by_id[stored.id].files

        await agent_workspace_repo.load_files(db, rows)
        await agent_workspace_repo.load_files(db, rows)

        assert by_id[stored.id].files == {"/a.md": {"content": ["a"]}}
        assert by_id[stored.id] not in db.dirty
        assert by_id[hosted.id].backend == "service"
