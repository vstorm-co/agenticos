"""The workflow-run WebSocket against a real Postgres (#1792).

The socket opens its own sessions, so each test points `get_db_context` at the
test database and replaces only the token check - everything the socket reads
and writes goes through the real services. The run is ended from outside, the
way a worker would, and the socket has to notice it on its own.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelRequest, SystemPromptPart, TextPart
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import AuthenticationError
from app.core.permissions import Perm
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import WorkflowRun
from app.repositories import conversation as conversation_repo
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated
from app.services import rate_limit, workflow_run_socket
from app.services.api_key import ApiKeyService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.conversation import ConversationService
from app.services.workflow_execution import WorkflowExecutionService, events
from app.services.workflow_run_socket import WorkflowRunSocket
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph
from tests.history_fixtures import CHECKPOINT_PROVENANCE as _PROVENANCE

pytestmark = pytest.mark.anyio


class _Socket:
    """What the session needs of a WebSocket: somewhere to send, a way to close."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: int | None = None
        self.arrived = asyncio.Event()

    async def send_json(self, data: dict[str, Any]) -> None:
        self.sent.append(data)
        self.arrived.set()

    async def close(self, code: int, reason: str) -> None:
        self.closed = code

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [frame for frame in self.sent if frame["type"] == kind]


@pytest.fixture(autouse=True)
def _quick(monkeypatch):
    monkeypatch.setattr(workflow_run_socket, "POLL_SECONDS", 0.01)


@pytest.fixture
def factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    made = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def context() -> AsyncIterator[AsyncSession]:
        async with made() as db:
            try:
                yield db
                await db.commit()
            except BaseException:
                await db.rollback()
                raise

    with patch.object(workflow_run_socket, "get_db_context", context):
        yield made


async def _tenant(factory) -> tuple[User, Organization, Workflow]:
    async with factory() as db:
        owner = User(
            id=uuid.uuid4(),
            email=f"{uuid.uuid4().hex}@example.com",
            hashed_password="x",
            is_active=True,
        )
        db.add(owner)
        await db.flush()
        org = Organization(
            id=uuid.uuid4(),
            name="Acme",
            slug=f"a-{uuid.uuid4().hex[:8]}",
            created_by_user_id=owner.id,
        )
        db.add(org)
        await db.flush()
        db.add(
            OrganizationMember(
                id=uuid.uuid4(), organization_id=org.id, user_id=owner.id, role="owner"
            )
        )
        entry = NodeInstance(
            id=uuid.uuid4(),
            definition_id="debug.echo",
            definition_version=1,
            config={"message": "hi"},
            layout=NodePosition(x=0, y=0),
        )
        graph = WorkflowGraph(entry_node_id=entry.id, nodes=(entry,)).model_dump(mode="json")
        workflow = Workflow(
            id=uuid.uuid4(),
            organization_id=org.id,
            owner_user_id=owner.id,
            slug=f"wf-{uuid.uuid4().hex[:8]}",
            name="Echo",
            status=WorkflowStatus.PUBLISHED.value,
            visibility=Visibility.PRIVATE.value,
            draft_graph=graph,
        )
        db.add(workflow)
        await db.flush()
        version = WorkflowVersion(
            id=uuid.uuid4(), workflow_id=workflow.id, organization_id=org.id, version=1, graph=graph
        )
        db.add(version)
        await db.flush()
        workflow.current_version_id = version.id
        await db.commit()
    return owner, org, workflow


def _session(socket: _Socket, org: Organization, *, auth_token: str = "token") -> WorkflowRunSocket:
    return WorkflowRunSocket(socket, organization_id=org.id, auth_token=auth_token)  # type: ignore[arg-type]


def _signed_in(user: User):
    return patch.object(
        workflow_run_socket, "authenticate_socket_token", new=AsyncMock(return_value=user)
    )


async def _until(socket: _Socket, kind: str, count: int = 1) -> None:
    # Only a guard against a hang: under a loaded parallel suite one poll of a
    # real run's events has taken longer than five seconds.
    async with asyncio.timeout(30):
        while len(socket.of(kind)) < count:
            socket.arrived.clear()
            await socket.arrived.wait()


async def _cancel(factory, owner: User, org: Organization, run_id: uuid.UUID) -> None:
    async with factory() as db:
        await WorkflowExecutionService(db).cancel(
            Principal(
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.NONE
                if Execution.REQUEST
                in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                else Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
                user_id=owner.id,
                organization_id=org.id,
            ),
            run_id,
        )
        await db.commit()


class TestStartAndFollow:
    async def test_a_started_run_is_announced_streamed_and_closed_when_it_ends(self, factory):
        owner, org, workflow = await _tenant(factory)
        socket = _Socket()
        session = _session(socket, org)
        with _signed_in(owner):
            await session.handle_frame(
                {"type": "start", "workflow_id": str(workflow.id), "input": {"lead": 3}}
            )
            await _until(socket, "run")
            run_id = uuid.UUID(socket.of("run")[0]["run"]["id"])
            await _cancel(factory, owner, org, run_id)
            await _until(socket, "run", 2)
            await session.stop()

        async with factory() as db:
            run = await db.get(WorkflowRun, run_id)
        assert run is not None
        assert (run.triggered_by, run.input, run.reply_conversation_id) == (
            "websocket",
            {"lead": 3},
            None,
        )
        kinds = [frame["event"]["kind"] for frame in socket.of("event")]
        assert kinds[0] == events.EventKind.RUN_STARTED
        assert kinds[-1] == events.EventKind.RUN_CANCELLED
        assert socket.of("run")[-1]["run"]["status"] == "cancelled"

    @pytest.mark.security
    async def test_a_start_over_the_run_allowance_is_refused_and_starts_nothing(self, factory):
        """The socket spends the allowance `POST /workflow-runs` does, so it is not
        a way to start runs past the per-minute limit."""
        owner, org, workflow = await _tenant(factory)
        socket = _Socket()
        session = _session(socket, org)
        refused = rate_limit.Decision(allowed=False, retry_after_seconds=12, metered=True)
        with (
            _signed_in(owner),
            patch.object(rate_limit, "consume", new=AsyncMock(return_value=refused)) as spent,
        ):
            await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})

        (error,) = socket.of("error")
        assert error["code"] == "RATE_LIMIT_EXCEEDED"
        assert spent.await_args.kwargs["surface"] == "workflow_run"
        assert spent.await_args.kwargs["caller"] == f"user:{owner.id}"
        async with factory() as db:
            assert (await db.execute(select(WorkflowRun))).first() is None

    async def test_a_reconnect_picks_up_after_its_last_cursor(self, factory):
        owner, org, workflow = await _tenant(factory)
        first = _Socket()
        with _signed_in(owner):
            session = _session(first, org)
            await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
            await _until(first, "event")
            await session.stop()
            run_id = first.of("run")[0]["run"]["id"]
            cursor = first.of("event")[-1]["cursor"]
            await _cancel(factory, owner, org, uuid.UUID(run_id))

            second = _Socket()
            again = _session(second, org)
            await again.handle_frame({"type": "attach", "run_id": run_id, "after": cursor})
            await _until(second, "run", 2)

        seen = [frame["event"]["kind"] for frame in first.of("event")]
        missed = [frame["event"]["kind"] for frame in second.of("event")]
        assert events.EventKind.RUN_STARTED in seen
        assert events.EventKind.RUN_STARTED not in missed
        assert missed[-1] == events.EventKind.RUN_CANCELLED
        async with factory() as db:
            assert len((await db.execute(select(WorkflowRun))).scalars().all()) == 1

    async def test_a_new_frame_replaces_the_run_being_followed(self, factory):
        owner, org, workflow = await _tenant(factory)
        socket = _Socket()
        session = _session(socket, org)
        with _signed_in(owner):
            await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
            await _until(socket, "run")
            following = session._stream
            await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
            await _until(socket, "run", 2)
            assert following is not None and following.cancelled()
            await session.stop()
        await session.stop()

    async def test_a_backlog_longer_than_a_page_is_read_again_at_once(self, factory, monkeypatch):
        owner, org, workflow = await _tenant(factory)
        monkeypatch.setattr(workflow_run_socket, "_PAGE", 1)
        socket = _Socket()
        session = _session(socket, org)
        with _signed_in(owner):
            await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
            await _until(socket, "run")
            await _cancel(factory, owner, org, uuid.UUID(socket.of("run")[0]["run"]["id"]))
            await _until(socket, "run", 2)
        kinds = [frame["event"]["kind"] for frame in socket.of("event")]
        assert kinds[-1] == events.EventKind.RUN_CANCELLED and len(kinds) >= 2


async def _starts_from_chat(factory: async_sessionmaker[AsyncSession], workflow: Workflow) -> None:
    """What publishing a version that starts from a chat message records."""
    async with factory() as db:
        await db.execute(
            update(Workflow).where(Workflow.id == workflow.id).values(live_trigger="trigger.chat")
        )
        await db.commit()


class TestTheChatsDoor:
    async def test_a_chat_turn_writes_the_message_and_freezes_the_reply_destination(self, factory):
        owner, org, workflow = await _tenant(factory)
        await _starts_from_chat(factory, workflow)
        async with factory() as db:
            conversation = Conversation(id=uuid.uuid4(), organization_id=org.id, user_id=owner.id)
            db.add(conversation)
            await db.commit()
        socket = _Socket()
        session = _session(socket, org)
        with _signed_in(owner):
            await session.handle_frame(
                {
                    "type": "start",
                    "workflow_id": str(workflow.id),
                    "conversation_id": str(conversation.id),
                    "message": "Summarise the leads",
                }
            )
            await _until(socket, "run")
            await session.stop()

        run_id = uuid.UUID(socket.of("run")[0]["run"]["id"])
        async with factory() as db:
            run = await db.get(WorkflowRun, run_id)
            messages = (
                (
                    await db.execute(
                        select(Message).where(Message.conversation_id == conversation.id)
                    )
                )
                .scalars()
                .all()
            )
        assert run is not None
        assert (run.triggered_by, run.input, run.reply_conversation_id) == (
            "chat",
            {
                "prompt": "Summarise the leads",
                "conversation_id": str(conversation.id),
                "user_id": str(owner.id),
            },
            conversation.id,
        )
        assert sorted((m.role, m.content) for m in messages) == [
            ("assistant", ""),
            ("user", "Summarise the leads"),
        ]
        source = next(message for message in messages if message.role == "user")
        assert (run.source_conversation_id, run.source_message_id) == (conversation.id, source.id)
        pending = next(message for message in messages if message.role == "assistant")
        assert pending.parts is not None
        assert pending.parts[0]["run_id"] == str(run_id)
        assert pending.parts[0]["status"] == "running"

        # The saved card lets a reloaded chat discover a still-running workflow.
        # Terminal delivery updates that card instead of adding another reply.
        await _cancel(factory, owner, org, run_id)
        async with factory() as db:
            ended = await db.get(Message, pending.id)
            total = await db.execute(
                select(Message).where(Message.conversation_id == conversation.id)
            )
            assert len(total.scalars().all()) == 2
            assert ended is not None and ended.parts is not None
            assert ended.parts[0]["status"] == "cancelled"

    async def test_an_answer_delivered_after_a_summary_stays_in_the_model_history(self, factory):
        """The card is admitted early, but its answer can arrive after the person
        has chatted more and those turns have been compacted into a summary. The
        stable id must not leave the answer at the summary cutoff, where neither
        the saved summary nor the rows replayed after it would hold it (#2811)."""
        owner, org, _workflow = await _tenant(factory)
        run_id = uuid.uuid4()
        stable_id = uuid.uuid5(run_id, "workflow-chat-message")

        async with factory() as db:
            conversation = Conversation(id=uuid.uuid4(), organization_id=org.id, user_id=owner.id)
            db.add(conversation)
            await db.flush()

            await conversation_repo.save_workflow_message(
                db,
                conversation_id=conversation.id,
                workflow_run_id=run_id,
                content="",
                parts=[{"type": "workflow_run", "run_id": str(run_id), "status": "running"}],
            )
            # The person keeps talking while the run is parked.
            await conversation_repo.create_message(
                db, conversation_id=conversation.id, role="user", content="One more thing."
            )
            await conversation_repo.create_message(
                db, conversation_id=conversation.id, role="assistant", content="What is it?"
            )
            summary = ModelMessagesTypeAdapter.dump_python(
                [ModelRequest(parts=[SystemPromptPart(content="Earlier turns, summarised.")])],
                mode="json",
            )
            snapshot = await ConversationService(db).model_history(conversation.id, limit=50)
            await ConversationService(db).keep_summary(
                conversation.id,
                summary,
                expected_revision=snapshot.revision,
                expected_frontier=snapshot.frontier,
                provenance=_PROVENANCE,
            )
            cutoff = await conversation_repo.last_ordinal(db, conversation.id)

            await conversation_repo.save_workflow_message(
                db,
                conversation_id=conversation.id,
                workflow_run_id=run_id,
                content="Here is the finished plan.",
                parts=[
                    {"type": "workflow_run", "run_id": str(run_id), "status": "succeeded"},
                    {"type": "text", "text": "Here is the finished plan."},
                ],
            )

            delivered_ordinal = await db.scalar(
                select(Message.ordinal).where(Message.id == stable_id)
            )
            assert delivered_ordinal is not None and delivered_ordinal > cutoff

            rows = (
                (
                    await db.execute(
                        select(Message).where(Message.conversation_id == conversation.id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 3
            assert sum(1 for row in rows if row.id == stable_id) == 1

            history = await ConversationService(db).model_history(conversation.id, limit=50)
            texts = [
                part.content
                for message in history
                for part in message.parts
                if isinstance(part, TextPart)
            ]
            assert texts == ["Here is the finished plan."]

            # Fold the answer into a fresh summary, the way the next turn would,
            # so the answer is now accounted for by the summary rather than a row.
            await ConversationService(db).keep_summary(
                conversation.id,
                ModelMessagesTypeAdapter.dump_python(history, mode="json"),
                expected_revision=history.revision,
                expected_frontier=history.frontier,
                provenance=_PROVENANCE,
            )

            # An identical redelivery keeps the id and ordinal, so a terminal
            # answer already folded into a summary is not replayed twice.
            await conversation_repo.save_workflow_message(
                db,
                conversation_id=conversation.id,
                workflow_run_id=run_id,
                content="Here is the finished plan.",
                parts=[
                    {"type": "workflow_run", "run_id": str(run_id), "status": "succeeded"},
                    {"type": "text", "text": "Here is the finished plan."},
                ],
            )
            again = await db.scalar(select(Message.ordinal).where(Message.id == stable_id))
            assert again == delivered_ordinal
            rows = (
                (
                    await db.execute(
                        select(Message).where(Message.conversation_id == conversation.id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 3

            replayed = await ConversationService(db).model_history(conversation.id, limit=50)
            replayed_texts = [
                part.content
                for message in replayed
                for part in message.parts
                if isinstance(part, TextPart)
            ]
            assert replayed_texts.count("Here is the finished plan.") == 1

    async def test_a_workflow_that_does_not_start_from_a_chat_message_is_refused(self, factory):
        owner, org, workflow = await _tenant(factory)
        async with factory() as db:
            conversation = Conversation(id=uuid.uuid4(), organization_id=org.id, user_id=owner.id)
            db.add(conversation)
            await db.commit()
        socket = _Socket()
        with _signed_in(owner):
            await _session(socket, org).handle_frame(
                {
                    "type": "start",
                    "workflow_id": str(workflow.id),
                    "conversation_id": str(conversation.id),
                    "message": "Hello",
                }
            )
        assert socket.of("error")[0]["code"] == "WORKFLOW_TRIGGER_MISMATCH"
        async with factory() as db:
            assert (await db.execute(select(WorkflowRun))).first() is None

    @pytest.mark.security
    @pytest.mark.parametrize("whose", ["someone-else", "missing", "no-message"])
    async def test_a_reply_destination_that_is_not_the_members_own_is_refused(self, factory, whose):
        owner, org, workflow = await _tenant(factory)
        async with factory() as db:
            other = User(
                id=uuid.uuid4(),
                email=f"{uuid.uuid4().hex}@example.com",
                hashed_password="x",
                is_active=True,
            )
            db.add(other)
            await db.flush()
            conversation = Conversation(
                id=uuid.uuid4(),
                organization_id=org.id,
                user_id=other.id if whose == "someone-else" else owner.id,
            )
            db.add(conversation)
            await db.commit()
        frame: dict[str, Any] = {
            "type": "start",
            "workflow_id": str(workflow.id),
            "conversation_id": str(uuid.uuid4() if whose == "missing" else conversation.id),
        }
        if whose != "no-message":
            frame["message"] = "hi"
        socket = _Socket()
        with _signed_in(owner):
            await _session(socket, org).handle_frame(frame)

        assert socket.of("error")[0]["code"] == "NOT_FOUND"
        async with factory() as db:
            assert (await db.execute(select(WorkflowRun))).scalars().all() == []
            assert (await db.execute(select(Message))).scalars().all() == []


class TestAuthority:
    async def test_an_active_member_acts_with_their_current_role(self, factory):
        """Read straight off `_context` rather than through a streamed frame,
        whose background drive the coverage tracer does not always follow."""
        owner, org, _workflow = await _tenant(factory)

        with _signed_in(owner):
            ctx = await _session(_Socket(), org)._context()

        assert ctx is not None
        assert (ctx.user_id, ctx.organization_id) == (owner.id, org.id)


class TestRefusals:
    async def test_a_frame_it_does_not_know_is_ignored_without_a_query(self, factory):
        _owner, org, _workflow = await _tenant(factory)
        socket = _Socket()
        check = AsyncMock()
        with patch.object(workflow_run_socket, "authenticate_socket_token", new=check):
            await _session(socket, org).handle_frame({"type": "ping"})
        check.assert_not_awaited()
        assert socket.sent == []

    async def test_a_malformed_frame_is_answered_with_an_error(self, factory):
        owner, org, _workflow = await _tenant(factory)
        socket = _Socket()
        with _signed_in(owner):
            await _session(socket, org).handle_frame({"type": "attach", "run_id": "nope"})
        assert socket.of("error")[0]["code"] == "BAD_FRAME"

    @pytest.mark.security
    async def test_a_run_the_member_cannot_see_is_not_found(self, factory):
        owner, org, workflow = await _tenant(factory)
        socket = _Socket()
        session = _session(socket, org)
        with _signed_in(owner):
            await session.handle_frame({"type": "attach", "run_id": str(uuid.uuid4())})
            await session._stream
        assert socket.of("error")[0]["code"] == "WORKFLOW_RUN_NOT_FOUND"
        assert socket.of("run") == []

    @pytest.mark.security
    async def test_a_revoked_session_closes_the_socket_before_acting(self, factory):
        _owner, org, workflow = await _tenant(factory)
        socket = _Socket()
        with patch.object(
            workflow_run_socket,
            "authenticate_socket_token",
            new=AsyncMock(side_effect=AuthenticationError(message="revoked")),
        ):
            await _session(socket, org).handle_frame(
                {"type": "start", "workflow_id": str(workflow.id)}
            )
        assert socket.closed == 4001
        async with factory() as db:
            assert (await db.execute(select(WorkflowRun))).scalars().all() == []

    @pytest.mark.security
    async def test_a_member_removed_mid_stream_stops_being_served(self, factory):
        owner, org, workflow = await _tenant(factory)
        socket = _Socket()
        session = _session(socket, org)
        with _signed_in(owner):
            await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
            await _until(socket, "run")
            async with factory() as db:
                await db.execute(
                    delete(OrganizationMember).where(OrganizationMember.user_id == owner.id)
                )
                await db.commit()
            async with asyncio.timeout(5):
                await session._stream
        assert socket.closed == 4001

    async def test_a_send_to_a_socket_that_went_away_is_dropped(self, factory):
        owner, org, _workflow = await _tenant(factory)

        class _Gone(_Socket):
            async def send_json(self, data: dict[str, Any]) -> None:
                raise RuntimeError("closed")

            async def close(self, code: int, reason: str) -> None:
                raise RuntimeError("closed")

        socket = _Gone()
        with _signed_in(owner):
            await _session(socket, org).handle_frame({"type": "attach", "run_id": "nope"})
        with patch.object(
            workflow_run_socket,
            "authenticate_socket_token",
            new=AsyncMock(side_effect=AuthenticationError(message="revoked")),
        ):
            await _session(socket, org).handle_frame({"type": "start", "workflow_id": "x"})


@pytest.mark.security
async def test_app_admin_viewer_can_start_and_attach_like_the_http_api(factory):
    owner, org, workflow = await _tenant(factory)
    async with factory() as db:
        await db.execute(update(User).where(User.id == owner.id).values(is_app_admin=True))
        await db.execute(
            update(OrganizationMember)
            .where(
                OrganizationMember.organization_id == org.id, OrganizationMember.user_id == owner.id
            )
            .values(role="viewer")
        )
        await db.commit()
    owner.is_app_admin = True
    first = _Socket()
    with _signed_in(owner):
        session = _session(first, org)
        ctx = await session._context()
        assert ctx is not None and ctx.account_is_app_admin
        await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
        await _until(first, "run")
        await session.stop()
        second = _Socket()
        attached = _session(second, org)
        await attached.handle_frame({"type": "attach", "run_id": first.of("run")[0]["run"]["id"]})
        await _until(second, "run")
        await attached.stop()
    assert first.of("error") == [] and second.of("error") == []


async def _key(
    factory: async_sessionmaker[AsyncSession], owner: User, org: Organization, *scopes: Perm
) -> ApiKeyCreated:
    async with factory() as db:
        created = await ApiKeyService(db).create(
            Principal(
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.NONE
                if Execution.REQUEST
                in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                else Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
                user_id=owner.id,
                organization_id=org.id,
            ),
            ApiKeyCreate(name="workflow socket", scopes=list(scopes)),
        )
        await db.commit()
    return created


@pytest.mark.security
async def test_a_read_only_key_cannot_start_with_its_owners_authority(factory):
    owner, org, workflow = await _tenant(factory)
    key = await _key(factory, owner, org, Perm.WORKFLOWS_VIEW)
    socket = _Socket()
    session = _session(socket, org, auth_token=key.key)
    await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
    try:
        assert socket.of("error") and not socket.of("run")
        async with factory() as db:
            assert (await db.scalars(select(WorkflowRun))).all() == []
    finally:
        await session.stop()


@pytest.mark.security
async def test_an_execution_key_keeps_its_ceiling_on_the_worker_and_every_poll(factory):
    owner, org, workflow = await _tenant(factory)
    key = await _key(factory, owner, org, Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_RUN)
    socket = _Socket()
    session = _session(socket, org, auth_token=key.key)
    try:
        ctx = await session._context()
        assert ctx is not None and ctx.api_key_id == key.id
        assert ctx.key_scopes == frozenset({Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_RUN})
        await session.handle_frame({"type": "start", "workflow_id": str(workflow.id)})
        await _until(socket, "run")
        async with factory() as db:
            run = (await db.scalars(select(WorkflowRun))).one()
            assert run.execution_api_key_id == key.id and run.public_origin
            assert run.key_scopes == ["workflows:run", "workflows:view"]
            await ApiKeyService(db).revoke(
                Principal(
                    active_member_role="owner",
                    account_is_app_admin=False,
                    execution=Execution.REQUEST,
                    credential=Credential.NONE
                    if Execution.REQUEST
                    in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                    else Credential.SESSION,
                    impersonator_id=None,
                    key_scopes=None,
                    deployment_admin_granted=False,
                    user_id=owner.id,
                    organization_id=org.id,
                ),
                key.id,
            )
            await db.commit()
        async with asyncio.timeout(5):
            await session._stream
        assert socket.closed == 4001
    finally:
        await session.stop()


@pytest.mark.security
async def test_a_key_cannot_attach_to_its_issuers_private_run(factory):
    owner, org, workflow = await _tenant(factory)
    async with factory() as db:
        run = await WorkflowExecutionService(db).start(
            Principal(
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.NONE
                if Execution.REQUEST
                in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                else Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
                user_id=owner.id,
                organization_id=org.id,
            ),
            workflow.id,
        )
        await db.commit()
    key = await _key(factory, owner, org, Perm.WORKFLOWS_VIEW)
    socket = _Socket()
    session = _session(socket, org, auth_token=key.key)
    try:
        await session.handle_frame({"type": "attach", "run_id": str(run.id)})
        await _until(socket, "error")
        assert socket.of("error")[0]["code"] == "WORKFLOW_RUN_NOT_FOUND"
        assert socket.of("run") == socket.of("event") == []
    finally:
        await session.stop()


@pytest.mark.security
async def test_a_key_cannot_switch_the_sockets_organization(factory):
    owner, org, _workflow = await _tenant(factory)
    _other, second_org, second_workflow = await _tenant(factory)
    key = await _key(factory, owner, org, Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_RUN)
    socket = _Socket()
    session = _session(socket, second_org, auth_token=key.key)
    await session.handle_frame({"type": "start", "workflow_id": str(second_workflow.id)})
    assert socket.closed == 4001 and socket.sent == []


@pytest.mark.security
async def test_a_key_cannot_write_into_its_issuers_personal_chat(factory):
    owner, org, workflow = await _tenant(factory)
    await _starts_from_chat(factory, workflow)
    async with factory() as db:
        conversation = Conversation(id=uuid.uuid4(), organization_id=org.id, user_id=owner.id)
        db.add(conversation)
        await db.commit()
    key = await _key(factory, owner, org, Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_RUN)
    socket = _Socket()
    session = _session(socket, org, auth_token=key.key)
    try:
        await session.handle_frame(
            {
                "type": "start",
                "workflow_id": str(workflow.id),
                "conversation_id": str(conversation.id),
                "message": "private",
            }
        )
        assert socket.of("error")[0]["code"] == "NOT_FOUND"
        async with factory() as db:
            assert (await db.scalars(select(Message))).all() == []
    finally:
        await session.stop()
