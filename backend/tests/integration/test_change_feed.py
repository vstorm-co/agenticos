"""Live change events, end to end against a real database (#2061).

A write through the public API publishes what it changed; a console socket hears
it only when the subscriber could read the row. Both halves are joins between a
request, a membership and the rows' visibility, so they run against Postgres -
with Redis replaced by an in-memory bus, the one thing here that is transport.
"""

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any
from unittest.mock import MagicMock

import anyio
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.clients.redis import RedisClient
from app.core.config import settings
from app.core.permissions import OrgRoleName, Perm
from app.core.security import create_access_token
from app.db.models.agent import Agent
from app.db.models.dataset import Dataset
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import GrantLevel, ResourceGrant, Visibility
from app.db.models.user import User
from app.db.models.virtual_table import VirtualTable
from app.db.models.workflow import Workflow
from app.main import app
from app.schemas.api_key import ApiKeyCreate
from app.schemas.change_event import ChangeEvent
from app.schemas.task import BoardEnsure
from app.services import change_feed, org_presence, rate_limit, table_viewers
from app.services.api_key import ApiKeyService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.tasks import TaskService

pytestmark = pytest.mark.anyio


class _PubSub:
    def __init__(self, bus: _Bus) -> None:
        self.bus = bus
        self.send, self.receive = anyio.create_memory_object_stream[str](16)
        self.channels: tuple[str, ...] = ()
        self.closed = False

    async def subscribe(self, *channels: str) -> None:
        self.channels = channels
        for channel in channels:
            self.bus.subscribers.setdefault(channel, []).append(self)
        self.bus.listening.set()

    async def listen(self) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "subscribe", "data": 1}
        async for data in self.receive:
            yield {"type": "message", "data": data}

    async def end(self) -> None:
        """What Redis does to a subscription when its connection goes away."""
        await self.send.aclose()

    async def aclose(self) -> None:
        for channel in self.channels:
            self.bus.subscribers[channel].remove(self)
        self.closed = True


class _Bus:
    """Redis pub/sub, in memory: what was published, and who is listening."""

    def __init__(self) -> None:
        self.published: list[ChangeEvent] = []
        self.subscribers: dict[str, list[_PubSub]] = {}
        self.pubsubs: list[_PubSub] = []
        self.listening = anyio.Event()

    async def publish(self, channel: str, data: str) -> None:
        event = ChangeEvent.model_validate_json(data)
        # Presence has a channel of its own: a replica from before it existed
        # listens on `changes:` alone and cannot parse the resource (#3902).
        prefix = "presence-events" if event.resource in ("presence", "table_viewers") else "changes"
        assert channel == f"{prefix}:{event.organization_id}"
        self.published.append(event)
        for pubsub in self.subscribers.get(channel, []):
            await pubsub.send.send(data)

    def pubsub(self, *, ignore_subscribe_messages: bool) -> _PubSub:
        assert ignore_subscribe_messages
        pubsub = _PubSub(self)
        self.pubsubs.append(pubsub)
        return pubsub


class _Socket:
    """The accepted console socket: what it was sent, and how it was closed."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: tuple[int, str] | None = None
        self.heard = anyio.Event()
        self._send, self._receive = anyio.create_memory_object_stream[dict[str, Any]](4)

    async def receive(self) -> dict[str, Any]:
        return await self._receive.receive()

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))
        self.heard.set()

    async def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)

    async def frame(self, message: dict[str, Any]) -> None:
        await self._send.send(message)


@pytest.fixture
def bus() -> AsyncIterator[_Bus]:
    bus = _Bus()
    redis = MagicMock(spec=RedisClient)
    redis.raw = bus
    change_feed.configure(redis)
    yield bus
    change_feed.configure(None)


@pytest.fixture
async def http(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    app.dependency_overrides[deps.get_db_session] = session
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def _person(db: AsyncSession, name: str | None = None) -> User:
    user = User(
        email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True, full_name=name
    )
    db.add(user)
    await db.flush()
    return user


async def _organization(db: AsyncSession, owner: User) -> Organization:
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=owner.id, role="owner"))
    await db.flush()
    return organization


async def _join(db: AsyncSession, organization: Organization, role: str) -> User:
    person = await _person(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=person.id, role=role))
    await db.flush()
    return person


async def _key(
    db: AsyncSession,
    organization: Organization,
    owner: User,
    *scopes: Perm,
) -> str:
    ctx = Principal(
        user_id=owner.id,
        organization_id=organization.id,
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    created = await ApiKeyService(db).create(
        ctx,
        ApiKeyCreate(
            name="script",
            scopes=list(scopes) or [Perm.AGENTS_VIEW, Perm.AGENTS_EDIT, Perm.AGENTS_CREATE],
        ),
    )
    return created.key


async def _agent(
    db: AsyncSession, organization: Organization, owner: User, visibility: str
) -> Agent:
    agent = Agent(
        organization_id=organization.id,
        owner_user_id=owner.id,
        name="Refunds",
        slug=f"refunds-{uuid.uuid4().hex[:8]}",
        visibility=visibility,
        draft_spec={"name": "Refunds", "instructions": "Answer refund questions."},
    )
    db.add(agent)
    await db.flush()
    return agent


def _event(organization: Organization, actor: User, **overrides: Any) -> ChangeEvent:
    values: dict[str, Any] = {
        "organization_id": organization.id,
        "resource": "agent",
        "id": None,
        "action": "updated",
        "surface": "mcp",
        "actor_user_id": actor.id,
        "actor_name": "Ada",
    }
    values.update(overrides)
    return ChangeEvent(**values)


def _ctx(organization: Organization, user: User, role: str) -> Principal:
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


class TestPublishing:
    async def test_a_key_s_writes_publish_what_they_changed_and_who_made_them(
        self, db: AsyncSession, http: AsyncClient, bus: _Bus
    ) -> None:
        owner = await _person(db, "Ada Lovelace")
        organization = await _organization(db, owner)
        key = await _key(
            db,
            organization,
            owner,
            Perm.AGENTS_VIEW,
            Perm.AGENTS_CONFIGURATION,
            Perm.AGENTS_EDIT,
            Perm.AGENTS_CREATE,
        )
        headers = {"Authorization": f"Bearer {key}"}
        base = f"{settings.API_V1_STR}/agents"

        created = await http.post(
            base, headers=headers, json={"spec": {"name": "Refunds", "instructions": "Be kind."}}
        )
        agent_id = created.json()["id"]
        detail = await http.get(f"{base}/{agent_id}", headers=headers)
        await http.put(
            f"{base}/{agent_id}/draft",
            headers=headers,
            json={
                "spec": {"name": "Refunds", "instructions": "Be brief."},
                "expected_revision": detail.json()["draft_revision"],
            },
        )
        await http.delete(f"{base}/{agent_id}", headers=headers)

        assert [(event.action, str(event.id)) for event in bus.published] == [
            ("created", agent_id),
            ("updated", agent_id),
            ("deleted", agent_id),
        ]
        first = bus.published[0]
        assert first.resource == "agent"
        assert first.surface == "api_key"
        assert first.actor_user_id == owner.id
        assert first.actor_name == "Ada Lovelace"
        assert first.organization_id == organization.id

    async def test_a_refused_write_publishes_nothing(
        self, db: AsyncSession, http: AsyncClient, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        token = create_access_token(str(viewer.id))

        refused = await http.post(
            f"{settings.API_V1_STR}/agents",
            headers={"Authorization": f"Bearer {token}", "X-Organization-Id": str(organization.id)},
            json={"spec": {"name": "Refunds", "instructions": "Be kind."}},
        )

        assert refused.status_code == 403
        assert bus.published == []

    async def test_a_console_session_is_attributed_to_the_console_and_named_by_email(
        self, db: AsyncSession, http: AsyncClient, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        token = create_access_token(str(owner.id))

        await http.patch(
            f"{settings.API_V1_STR}/orgs/{organization.id}",
            headers={"Authorization": f"Bearer {token}"},
            json={"name": "Acme Ltd"},
        )

        [event] = bus.published
        assert (event.resource, event.id, event.action) == (
            "organization",
            organization.id,
            "updated",
        )
        assert (event.surface, event.actor_name) == ("console", owner.email)

    async def test_sharing_from_the_console_reaches_the_member_it_was_shared_with(
        self, db: AsyncSession, http: AsyncClient, bus: _Bus
    ) -> None:
        """Sharing is a console-only route; it publishes all the same (#2099), and
        the event is one the grantee may now hear, about the row they now see."""
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        private = await _agent(db, organization, owner, Visibility.PRIVATE)
        token = create_access_token(str(owner.id))

        shared = await http.put(
            f"{settings.API_V1_STR}/agents/{private.id}/sharing/grants",
            headers={"Authorization": f"Bearer {token}", "X-Organization-Id": str(organization.id)},
            json={"subject_user_id": str(viewer.id), "level": "read"},
        )

        assert shared.status_code == 200
        [event] = bus.published
        assert (event.resource, event.id, event.action) == ("agent", private.id, "updated")
        assert await change_feed.visible(db, _ctx(organization, viewer, OrgRoleName.VIEWER), event)

    @pytest.mark.security
    async def test_source_grant_and_revocation_publish_anonymous_access_hints(
        self, db: AsyncSession, http: AsyncClient, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        other_owner = await _person(db)
        other_org = await _organization(db, other_owner)
        headers = {
            "Authorization": f"Bearer {create_access_token(str(owner.id))}",
            "X-Organization-Id": str(organization.id),
        }
        base = f"{settings.API_V1_STR}/event-sources"
        created = await http.post(
            base,
            headers=headers,
            json={
                "name": "Private webhook",
                "auth": {"method": "api_key", "header_name": "x-api-key", "signature_prefix": ""},
                "credentials": {"secret": "synthetic-source-secret"},
            },
        )
        assert created.status_code == 201
        source_id = created.json()["id"]
        viewer_headers = {
            "Authorization": f"Bearer {create_access_token(str(viewer.id))}",
            "X-Organization-Id": str(organization.id),
        }
        sharing = f"{base}/{source_id}/sharing/grants"
        shared = await http.put(
            sharing, headers=headers, json={"subject_user_id": str(viewer.id), "level": "use"}
        )
        assert shared.status_code == 200
        readable = await http.get(f"{base}/{source_id}", headers=viewer_headers)
        assert readable.status_code == 200 and readable.json()["can_use"] is True

        revoked = await http.delete(f"{sharing}/{viewer.id}", headers=headers)
        assert revoked.status_code == 204
        denied = await http.get(f"{base}/{source_id}", headers=viewer_headers)
        assert denied.status_code == 404

        assert len(bus.published) == 3
        ctx = Principal(
            user_id=viewer.id,
            organization_id=organization.id,
            active_member_role=OrgRoleName.VIEWER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset({Perm.EVENT_SOURCES_VIEW}),
            deployment_admin_granted=False,
        )
        for event in bus.published:
            assert (event.resource, event.id, event.action) == ("organization", None, "updated")
            assert await change_feed.visible(db, ctx, event)
            heard = change_feed.as_heard(ctx, event)
            assert heard.actor_user_id is None and heard.actor_name is None
            assert source_id not in heard.model_dump_json()
            assert "synthetic-source-secret" not in heard.model_dump_json()
            assert not await change_feed.visible(
                db, _ctx(other_org, other_owner, OrgRoleName.OWNER), event
            )


class TestVisibility:
    @pytest.mark.security
    @pytest.mark.parametrize("resource", ["agent", "eval_suite", "eval_run"])
    async def test_a_viewer_hears_nothing_about_an_agent_they_cannot_read(
        self, db: AsyncSession, resource: str
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        private = await _agent(db, organization, owner, Visibility.PRIVATE)
        shared = await _agent(db, organization, owner, Visibility.ORG)
        ctx = _ctx(organization, viewer, OrgRoleName.VIEWER)

        hidden = _event(organization, owner, id=private.id, resource=resource)
        seen = _event(organization, owner, id=shared.id, resource=resource)

        assert not await change_feed.visible(db, ctx, hidden)
        assert await change_feed.visible(db, ctx, seen)

    @pytest.mark.security
    @pytest.mark.parametrize("resource", ["agent", "trigger", "eval_suite", "eval_run"])
    async def test_chat_only_grants_receive_operational_invalidation_without_configuration(
        self, db: AsyncSession, resource: str
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        agent = await _agent(db, organization, owner, Visibility.PRIVATE)
        db.add(
            ResourceGrant(
                organization_id=organization.id,
                resource_type="agent",
                resource_id=agent.id,
                subject_user_id=viewer.id,
                level=GrantLevel.USE_ONLY,
            )
        )
        await db.flush()
        ctx = _ctx(organization, viewer, OrgRoleName.VIEWER)
        from app.services.agent_registry import AgentRegistryService

        assert not await AgentRegistryService(db).may_view_configuration(ctx, agent)
        assert await change_feed.visible(
            db, ctx, _event(organization, owner, id=agent.id, resource=resource)
        )

    async def test_a_grant_on_the_row_lets_the_viewer_hear_it(self, db: AsyncSession) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        private = await _agent(db, organization, owner, Visibility.PRIVATE)
        db.add(
            ResourceGrant(
                organization_id=organization.id,
                resource_type="agent",
                resource_id=private.id,
                subject_user_id=viewer.id,
                level=GrantLevel.READ,
            )
        )
        await db.flush()

        assert await change_feed.visible(
            db,
            _ctx(organization, viewer, OrgRoleName.VIEWER),
            _event(organization, owner, id=private.id),
        )

    @pytest.mark.security
    async def test_a_deletion_reaches_only_a_role_that_sees_every_row(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        gone = _event(organization, owner, id=uuid.uuid4(), action="deleted")
        unnamed = _event(organization, owner, action="created")

        assert await change_feed.visible(db, _ctx(organization, owner, OrgRoleName.OWNER), gone)
        assert not await change_feed.visible(
            db, _ctx(organization, viewer, OrgRoleName.VIEWER), gone
        )
        assert not await change_feed.visible(
            db, _ctx(organization, viewer, OrgRoleName.VIEWER), unnamed
        )

    async def test_a_deletion_reaches_the_other_tabs_of_whoever_deleted_it(
        self, db: AsyncSession
    ) -> None:
        """Codex on #2062: a member deleting their own agent was not told in their
        other tabs, whose view scope is not the whole organization's."""
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        theirs = _event(organization, member, id=uuid.uuid4(), action="deleted")

        assert await change_feed.visible(db, _ctx(organization, member, OrgRoleName.MEMBER), theirs)
        assert not await change_feed.visible(
            db, _ctx(organization, viewer, OrgRoleName.VIEWER), theirs
        )

    async def test_a_row_that_no_longer_exists_is_not_announced(self, db: AsyncSession) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        ctx = _ctx(organization, viewer, OrgRoleName.VIEWER)

        for resource in (
            "agent",
            "skill",
            "context",
            "knowledge_base",
            "artifact",
            "table",
            "workflow",
        ):
            event = _event(organization, owner, resource=resource, id=uuid.uuid4())
            assert not await change_feed.visible(db, ctx, event)

    @pytest.mark.security
    async def test_a_viewer_hears_of_a_table_or_workflow_only_when_they_may_read_it(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        ctx = _ctx(organization, viewer, OrgRoleName.VIEWER)
        rows: dict[str, dict[str, uuid.UUID]] = {"table": {}, "workflow": {}}
        for visibility in (Visibility.PRIVATE, Visibility.ORG):
            table = VirtualTable(
                organization_id=organization.id,
                owner_user_id=owner.id,
                name=f"orders-{visibility.value}",
                visibility=visibility.value,
            )
            workflow = Workflow(
                organization_id=organization.id,
                owner_user_id=owner.id,
                slug=f"flow-{visibility.value}",
                name="Flow",
                visibility=visibility.value,
            )
            db.add_all([table, workflow])
            await db.flush()
            rows["table"][visibility.value] = table.id
            rows["workflow"][visibility.value] = workflow.id

        for resource, ids in rows.items():
            private = _event(organization, owner, resource=resource, id=ids["private"])
            shared = _event(organization, owner, resource=resource, id=ids["org"])
            assert not await change_feed.visible(db, ctx, private)
            assert await change_feed.visible(db, ctx, shared)
            assert await change_feed.visible(
                db, _ctx(organization, owner, OrgRoleName.OWNER), private
            )

    @pytest.mark.security
    async def test_invitations_reach_only_whoever_manages_members(self, db: AsyncSession) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        invited = _event(organization, owner, resource="invitation", action="created")
        joined = _event(organization, owner, resource="member", id=member.id)

        assert await change_feed.visible(db, _ctx(organization, owner, OrgRoleName.OWNER), invited)
        assert not await change_feed.visible(
            db, _ctx(organization, member, OrgRoleName.MEMBER), invited
        )
        assert await change_feed.visible(db, _ctx(organization, member, OrgRoleName.MEMBER), joined)

    async def test_a_change_to_the_organization_is_heard_by_everyone_in_it(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        renamed = _event(organization, owner, resource="organization", id=organization.id)

        assert await change_feed.visible(
            db, _ctx(organization, viewer, OrgRoleName.VIEWER), renamed
        )

    @pytest.mark.security
    async def test_a_routine_is_heard_by_whoever_may_read_its_agent(self, db: AsyncSession) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        private = await _agent(db, organization, owner, Visibility.PRIVATE)
        shared = await _agent(db, organization, owner, Visibility.ORG)
        ctx = _ctx(organization, viewer, OrgRoleName.VIEWER)

        assert not await change_feed.visible(
            db, ctx, _event(organization, owner, resource="trigger", id=private.id)
        )
        assert await change_feed.visible(
            db, ctx, _event(organization, owner, resource="trigger", id=shared.id)
        )

    @pytest.mark.security
    async def test_a_private_key_or_server_is_not_announced_to_others(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        secret = OrganizationSecret(
            organization_id=organization.id,
            owner_user_id=owner.id,
            visibility=Visibility.PRIVATE,
            name="stripe",
            kind="api_key",
            sealed_secret="x",
            hint="1234",
        )
        db.add(secret)
        await db.flush()
        ctx = _ctx(organization, member, OrgRoleName.MEMBER)

        assert not await change_feed.visible(
            db, ctx, _event(organization, owner, resource="secret", id=secret.id)
        )
        assert not await change_feed.visible(
            db, ctx, _event(organization, owner, resource="mcp_connection", id=uuid.uuid4())
        )

    @pytest.mark.security
    async def test_an_inbox_change_reaches_its_owner_alone(self, db: AsyncSession) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        read = _event(organization, member, resource="notification", action="updated")

        assert await change_feed.visible(db, _ctx(organization, member, OrgRoleName.MEMBER), read)
        assert not await change_feed.visible(db, _ctx(organization, owner, OrgRoleName.OWNER), read)

    @pytest.mark.security
    async def test_channel_bots_and_runs_reach_only_the_roles_that_list_them(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        bot = _event(organization, owner, resource="channel", id=uuid.uuid4())
        run = _event(
            organization,
            owner,
            resource="run",
            id=uuid.uuid4(),
            surface="run",
            actor_name=None,
        )
        admin, outsider = (
            _ctx(organization, owner, OrgRoleName.OWNER),
            _ctx(organization, viewer, OrgRoleName.VIEWER),
        )

        assert await change_feed.visible(db, admin, bot)
        assert await change_feed.visible(db, admin, run)
        assert not await change_feed.visible(db, outsider, bot)
        assert not await change_feed.visible(db, outsider, run)

    @pytest.mark.security
    async def test_another_organization_s_change_reaches_nobody_here(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        elsewhere = await _organization(db, await _person(db))
        foreign = _event(elsewhere, owner, resource="organization", id=elsewhere.id)

        assert not await change_feed.visible(
            db, _ctx(organization, owner, OrgRoleName.OWNER), foreign
        )


async def _stream(
    socket: _Socket, organization: Organization, token: str, conversation_events: bool = False
) -> None:
    await change_feed.stream_changes(
        socket,
        organization_id=organization.id,
        auth_token=token,
        conversation_events=conversation_events,
    )


async def _settled(event: anyio.Event) -> None:
    """Wait for the stream to act: each event is a database read on its own session,
    which a scheduler cannot tell from waiting."""
    with anyio.fail_after(5):
        await event.wait()


class TestStream:
    async def test_a_subscriber_hears_what_it_may_read_until_it_disconnects(
        self, db: AsyncSession, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        private = await _agent(db, organization, owner, Visibility.PRIVATE)
        shared = await _agent(db, organization, owner, Visibility.ORG)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(viewer.id)))
            await _settled(bus.listening)
            await change_feed.publish(_event(organization, owner, id=private.id))
            await change_feed.publish(_event(organization, owner, id=shared.id))
            await _settled(socket.heard)
            await socket.frame({"type": "websocket.receive", "text": "ignored"})
            await socket.frame({"type": "websocket.disconnect"})

        assert [frame["id"] for frame in socket.sent] == [str(shared.id)]
        assert socket.sent[0]["surface"] == "mcp"
        assert bus.pubsubs[0].closed

    @pytest.mark.security
    async def test_a_subscriber_removed_from_the_organization_is_cut_off(
        self, db: AsyncSession, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        await db.commit()
        member = await _join(db, organization, "member")
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(member.id)))
            await _settled(bus.listening)
            await db.execute(
                delete(OrganizationMember).where(OrganizationMember.user_id == member.id)
            )
            await db.commit()
            await change_feed.publish(_event(organization, owner, resource="member", id=owner.id))

        assert socket.sent == []
        assert socket.closed == (4403, "Access revoked")
        assert bus.pubsubs[0].closed

    @pytest.mark.security
    async def test_a_revoked_credential_is_cut_off(self, db: AsyncSession, bus: _Bus) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        await db.commit()
        socket = _Socket()

        await _stream(socket, organization, "not-a-token")
        assert socket.closed == (4403, "Access revoked")
        assert not bus.pubsubs

    @pytest.mark.security
    async def test_live_socket_cap_is_per_principal_and_releases_on_disconnect(
        self, db: AsyncSession, bus: _Bus, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(change_feed, "_SOCKETS_PER_PRINCIPAL", 1)
        owner = await _person(db)
        organization = await _organization(db, owner)
        second = await _join(db, organization, "member")
        await db.commit()
        token = create_access_token(str(owner.id))
        opened, blocked, other, replacement = (_Socket() for _ in range(4))
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, opened, organization, token)
            await _settled(bus.listening)
            with anyio.fail_after(5):
                await _stream(blocked, organization, token)
            assert blocked.closed == (1008, "Too many live update connections")
            assert len(bus.pubsubs) == 1
            await other.frame({"type": "websocket.disconnect"})
            await _stream(other, organization, create_access_token(str(second.id)))
            await opened.frame({"type": "websocket.disconnect"})
        await replacement.frame({"type": "websocket.disconnect"})
        await _stream(replacement, organization, token)
        assert other.closed is None and replacement.closed is None
        assert len(bus.pubsubs) == 3 and all(sub.closed for sub in bus.pubsubs)

    @pytest.mark.security
    @pytest.mark.parametrize("by_org", [False, True])
    async def test_live_feed_caps_keys_by_issuer_and_organization(
        self, db: AsyncSession, bus: _Bus, monkeypatch: pytest.MonkeyPatch, by_org: bool
    ) -> None:
        monkeypatch.setattr(change_feed, "_SOCKETS_PER_PRINCIPAL", 1)
        monkeypatch.setattr(change_feed, "_SOCKETS_PER_ORGANIZATION", 1 if by_org else 3)
        owner = await _person(db)
        org = await _organization(db, owner)
        second = await _join(db, org, "member")
        first_key = await _key(db, org, owner)
        other_key = await _key(db, org, owner, Perm.AGENTS_VIEW)
        await db.commit()
        first = _Socket()
        other = create_access_token(str(second.id)) if by_org else other_key
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, first, org, first_key)
            await _settled(bus.listening)
            for credential in (other, create_access_token(str(owner.id))):
                blocked = _Socket()
                with anyio.fail_after(5):
                    await _stream(blocked, org, credential)
                assert blocked.closed == (1008, "Too many live update connections")
            assert len(bus.pubsubs) == 1
            await first.frame({"type": "websocket.disconnect"})
        replacement = _Socket()
        await replacement.frame({"type": "websocket.disconnect"})
        await _stream(replacement, org, other)
        assert replacement.closed is None and len(bus.pubsubs) == 2

    async def test_a_key_holder_is_judged_by_the_key(self, db: AsyncSession, bus: _Bus) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        key = await _key(db, organization, owner)
        directory = await _key(db, organization, owner, Perm.AGENTS_VIEW, Perm.MEMBERS_VIEW)
        await db.commit()
        heard: dict[str, list[dict[str, Any]]] = {}

        for name, token, frames in (("agents", key, 2), ("directory", directory, 2)):
            socket = _Socket()
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(_stream, socket, organization, token)
                await _settled(bus.listening)
                await change_feed.publish(
                    _event(organization, owner, resource="member", id=owner.id)
                )
                await change_feed.publish(_event(organization, owner))
                with anyio.fail_after(5):
                    # A count, not one event: the fake socket sets `heard` once.
                    while len(socket.sent) < frames:  # noqa: ASYNC110
                        await anyio.sleep(0.01)
                await socket.frame({"type": "websocket.disconnect"})
            heard[name] = socket.sent
            bus.listening = anyio.Event()

        # Access changes survive directory revocation as anonymous hints.
        assert [frame["resource"] for frame in heard["agents"]] == ["organization", "agent"]
        assert heard["agents"][0]["id"] is None
        assert heard["agents"][0]["action"] == "updated"
        assert heard["agents"][0]["actor_name"] is None
        assert heard["agents"][0]["actor_user_id"] is None
        assert [frame["resource"] for frame in heard["directory"]] == ["member", "agent"]
        assert heard["directory"][1]["actor_name"] == "Ada"

    async def test_a_disconnect_mid_query_lets_the_session_finish_and_sends_nothing(
        self, db: AsyncSession, bus: _Bus, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#2241: the read the disconnect lands in completes, and its session closes whole."""
        owner = await _person(db)
        organization = await _organization(db, owner)
        shared = await _agent(db, organization, owner, Visibility.ORG)
        await db.commit()
        socket = _Socket()
        reading, release = anyio.Event(), anyio.Event()
        finished: list[bool] = []
        real = change_feed._subscriber

        async def slow_subscriber(*args: Any) -> Principal | None:
            # The check as the socket opens - whose console it is - passes straight
            # through; the read #2241 is about is the one made for an event.
            if not bus.listening.is_set():
                return await real(*args)
            reading.set()
            await release.wait()
            ctx = await real(*args)
            finished.append(ctx is not None)
            return ctx

        monkeypatch.setattr(change_feed, "_subscriber", slow_subscriber)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(owner.id)))
            await _settled(bus.listening)
            await change_feed.publish(_event(organization, owner, id=shared.id))
            await _settled(reading)
            await socket.frame({"type": "websocket.disconnect"})
            await anyio.sleep(0.05)
            release.set()

        assert finished == [True]
        assert socket.sent == []
        assert socket.closed is None

    async def test_a_subscription_redis_ends_closes_the_socket_for_a_retry(
        self, db: AsyncSession, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(owner.id)))
            await _settled(bus.listening)
            await bus.pubsubs[0].end()

        assert socket.closed == (1011, "Live updates were interrupted")
        assert bus.pubsubs[0].closed

    @pytest.mark.security
    async def test_a_console_session_keeps_its_person_online_and_nobody_else_does(
        self, db: AsyncSession, bus: _Bus, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        outsider = await _person(db)
        key = await _key(db, organization, owner)
        await db.commit()
        viewer_token = create_access_token(str(viewer.id))
        beats: list[tuple[uuid.UUID, uuid.UUID]] = []
        beaten = anyio.Event()

        async def seen(organization_id: uuid.UUID, user_id: uuid.UUID) -> bool:
            beats.append((organization_id, user_id))
            beaten.set()
            return False

        monkeypatch.setattr(org_presence, "seen", seen)

        # The script holding the owner's key, a dead credential and someone from
        # outside the organization; the viewer last, whose beat ends the wait.
        for token in (key, "not-a-token", create_access_token(str(outsider.id)), viewer_token):
            socket = _Socket()
            if token not in (key, viewer_token):
                await _stream(socket, organization, token)
                assert socket.closed == (4403, "Access revoked")
                assert not bus.listening.is_set()
                continue
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(_stream, socket, organization, token)
                await _settled(bus.listening)
                if token == viewer_token:
                    await _settled(beaten)
                await socket.frame({"type": "websocket.disconnect"})
            bus.listening = anyio.Event()

        assert beats == [(organization.id, viewer.id)]

    async def test_a_console_hears_an_arrival_on_the_presence_channel(
        self, db: AsyncSession, bus: _Bus
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(viewer.id)))
            await _settled(bus.listening)
            await change_feed.publish(change_feed.presence_event(organization.id, owner.id))
            await _settled(socket.heard)
            await socket.frame({"type": "websocket.disconnect"})

        assert [(frame["resource"], frame["id"]) for frame in socket.sent] == [
            ("presence", str(owner.id))
        ]
        assert bus.subscribers == {
            f"changes:{organization.id}": [],
            f"presence-events:{organization.id}": [],
        }


class TestDatasetVisibility:
    @pytest.mark.security
    async def test_a_dataset_s_change_reaches_only_who_may_read_it(self, db: AsyncSession) -> None:
        """A generation finishing on a private dataset says it exists and changed."""
        owner = await _person(db)
        organization = await _organization(db, owner)
        viewer = await _join(db, organization, OrgRoleName.VIEWER)
        granted = await _join(db, organization, OrgRoleName.VIEWER)
        private, shared = (
            Dataset(
                organization_id=organization.id,
                owner_user_id=owner.id,
                visibility=visibility,
                name=f"refunds-{visibility}",
            )
            for visibility in (Visibility.PRIVATE, Visibility.ORG)
        )
        db.add_all([private, shared])
        await db.flush()
        db.add(
            ResourceGrant(
                organization_id=organization.id,
                resource_type="dataset",
                resource_id=private.id,
                subject_user_id=granted.id,
                level=GrantLevel.READ,
            )
        )
        await db.flush()
        hidden = _event(organization, owner, resource="dataset", id=private.id, surface="run")
        seen = _event(organization, owner, resource="dataset", id=shared.id, surface="run")

        assert not await change_feed.visible(
            db, _ctx(organization, viewer, OrgRoleName.VIEWER), hidden
        )
        assert await change_feed.visible(db, _ctx(organization, viewer, OrgRoleName.VIEWER), seen)
        assert await change_feed.visible(
            db, _ctx(organization, granted, OrgRoleName.VIEWER), hidden
        )
        assert await change_feed.visible(db, _ctx(organization, owner, OrgRoleName.OWNER), hidden)


@pytest.mark.parametrize("opted_in", [False, True])
async def test_conversation_changes_preserve_legacy_socket_vocabulary(
    db: AsyncSession, bus: _Bus, opted_in: bool
) -> None:
    from app.db.models.conversation import Conversation

    owner = await _person(db)
    organization = await _organization(db, owner)
    chat = Conversation(organization_id=organization.id, user_id=owner.id, title="Private")
    db.add(chat)
    await db.commit()
    socket = _Socket()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(
            _stream, socket, organization, create_access_token(str(owner.id)), opted_in
        )
        await _settled(bus.listening)
        await change_feed.publish(_event(organization, owner, resource="conversation", id=chat.id))
        await change_feed.publish(
            _event(organization, owner, resource="organization", id=organization.id)
        )
        await bus.pubsubs[0].end()
    assert [event["resource"] for event in socket.sent] == (
        ["conversation", "organization"] if opted_in else ["organization"]
    )


class _Transaction:
    """A MULTI/EXEC: the commands are queued and run together at `execute`."""

    def __init__(self, store: _Hashes) -> None:
        self.store = store
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    async def __aenter__(self) -> _Transaction:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def hget(self, *args: object) -> _Transaction:
        self.calls.append(("hget", args))
        return self

    def hset(self, *args: object) -> _Transaction:
        self.calls.append(("hset", args))
        return self

    def expire(self, *args: object) -> _Transaction:
        self.calls.append(("expire", args))
        return self

    async def execute(self) -> list[object]:
        self.store.transactions.append([name for name, _ in self.calls])
        return [await getattr(self.store, name)(*args) for name, args in self.calls]


class _Hashes:
    """Redis hashes, in memory: who has which table open."""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.transactions: list[list[str]] = []

    def pipeline(self, *, transaction: bool) -> _Transaction:
        assert transaction
        return _Transaction(self)

    async def hget(self, key: str, field: str) -> str | None:
        return self.hashes.get(key, {}).get(field)

    async def hset(self, key: str, field: str, value: str) -> int:
        self.hashes.setdefault(key, {})[field] = value
        return 1

    async def hdel(self, key: str, *fields: str) -> int:
        held = self.hashes.get(key, {})
        return sum(held.pop(field, None) is not None for field in fields)

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    def here(self) -> list[str]:
        return [field for fields in self.hashes.values() for field in fields]


@pytest.fixture
def viewing() -> Iterator[_Hashes]:
    hashes = _Hashes()
    redis = MagicMock(spec=RedisClient)
    redis.raw = hashes
    table_viewers.configure(redis)
    yield hashes
    table_viewers.configure(None)


async def _table(
    db: AsyncSession, organization: Organization, owner: User, visibility: str
) -> VirtualTable:
    table = VirtualTable(
        organization_id=organization.id,
        owner_user_id=owner.id,
        name=f"orders-{uuid.uuid4().hex[:6]}",
        visibility=visibility,
    )
    db.add(table)
    await db.flush()
    return table


def _on(table: VirtualTable | None) -> dict[str, Any]:
    """The frame a console tab sends to say which table it is on, or that it left."""
    return {
        "type": "websocket.receive",
        "text": json.dumps({"type": "viewing", "table_id": str(table.id) if table else None}),
    }


async def _announced(bus: _Bus, count: int) -> None:
    with anyio.fail_after(5):
        while len(bus.published) < count:  # noqa: ASYNC110
            await anyio.sleep(0.01)


class TestTableViewing:
    """The console's socket also says which table its tab is on (#3902)."""

    @pytest.mark.security
    async def test_viewing_budget_is_shared_by_tabs_before_access_checks(
        self, db: AsyncSession, bus: _Bus, viewing: _Hashes, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(change_feed, "_VIEWING_LIMIT", rate_limit.Limit(attempts=1))
        owner = await _person(db)
        org = await _organization(db, owner)
        table = await _table(db, org, owner, Visibility.ORG.value)
        await db.commit()
        token = create_access_token(str(owner.id))
        first = change_feed._TableWatch(org.id, token, owner.id)
        second = change_feed._TableWatch(org.id, token, owner.id)
        await first.frame(_on(table)["text"])
        assert first.table_id == table.id

        # After the first admission, even a fresh tab cannot reach the database.
        def unexpected_db() -> None:
            pytest.fail("an over-budget tab reached the database")

        monkeypatch.setattr(change_feed, "get_db_context", unexpected_db)
        await first.frame(_on(None)["text"])
        await second.frame(_on(table)["text"])
        await first.frame(_on(table)["text"])
        assert first.table_id is None and second.table_id is None
        assert not viewing.here()
        assert len(bus.published) == 2

    async def test_a_tab_on_a_table_is_kept_and_announced_until_it_leaves_or_closes(
        self, db: AsyncSession, bus: _Bus, viewing: _Hashes
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        table = await _table(db, organization, owner, Visibility.ORG.value)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(owner.id)))
            await _settled(bus.listening)
            await socket.frame(_on(table))
            await _announced(bus, 1)
            assert [field.partition(":")[0] for field in viewing.here()] == [str(owner.id)]
            # A heartbeat on the same table is not news.
            await socket.frame(_on(table))
            await socket.frame(_on(None))
            await _announced(bus, 2)
            assert viewing.here() == []
            await socket.frame(_on(table))
            await _announced(bus, 3)
            await socket.frame({"type": "websocket.disconnect"})

        assert [(event.resource, event.id, event.actor_user_id) for event in bus.published] == [
            ("table_viewers", table.id, owner.id)
        ] * 4
        assert viewing.here() == []
        # The person's own tab hears it too: their other tabs show who is on the table.
        assert socket.sent
        assert {frame["resource"] for frame in socket.sent} == {"table_viewers"}

    @pytest.mark.security
    async def test_a_table_the_person_may_not_read_keeps_and_announces_nothing(
        self, db: AsyncSession, bus: _Bus, viewing: _Hashes
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        private = await _table(db, organization, owner, Visibility.PRIVATE.value)
        shared = await _table(db, organization, owner, Visibility.ORG.value)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(member.id)))
            await _settled(bus.listening)
            await socket.frame(_on(private))
            await socket.frame(_on(shared))
            await _announced(bus, 1)
            await socket.frame({"type": "websocket.disconnect"})

        assert [event.id for event in bus.published] == [shared.id, shared.id]

    @pytest.mark.security
    async def test_a_person_removed_while_the_socket_is_open_is_not_kept(
        self, db: AsyncSession, bus: _Bus, viewing: _Hashes
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        table = await _table(db, organization, owner, Visibility.ORG.value)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(member.id)))
            await _settled(bus.listening)
            await db.execute(
                delete(OrganizationMember).where(OrganizationMember.user_id == member.id)
            )
            await db.commit()
            await socket.frame(_on(table))
            await socket.frame({"type": "websocket.disconnect"})

        assert viewing.here() == []
        assert bus.published == []

    @pytest.mark.security
    async def test_a_key_s_socket_is_not_somebody_looking_at_a_table(
        self, db: AsyncSession, bus: _Bus, viewing: _Hashes
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        table = await _table(db, organization, owner, Visibility.ORG.value)
        key = await _key(db, organization, owner, Perm.TABLES_VIEW)
        await db.commit()
        socket = _Socket()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, key)
            await _settled(bus.listening)
            await socket.frame(_on(table))
            await socket.frame({"type": "websocket.disconnect"})

        assert viewing.here() == []
        assert bus.published == []

    async def test_a_frame_that_is_not_a_place_in_a_table_is_dropped(
        self, db: AsyncSession, bus: _Bus, viewing: _Hashes
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        table = await _table(db, organization, owner, Visibility.ORG.value)
        await db.commit()
        socket = _Socket()
        record_alone = json.dumps({"type": "viewing", "record_id": str(uuid.uuid4())})

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stream, socket, organization, create_access_token(str(owner.id)))
            await _settled(bus.listening)
            for text in ("not json", record_alone, "x" * 5000, json.dumps({"type": "other"})):
                await socket.frame({"type": "websocket.receive", "text": text})
            await socket.frame({"type": "websocket.receive", "bytes": b"binary"})
            await socket.frame(_on(table))
            await _announced(bus, 1)
            await socket.frame({"type": "websocket.disconnect"})

        assert [event.id for event in bus.published] == [table.id, table.id]

    @pytest.mark.security
    async def test_who_is_viewing_a_table_is_heard_only_by_a_console_that_may_read_it(
        self, db: AsyncSession
    ) -> None:
        owner = await _person(db)
        organization = await _organization(db, owner)
        member = await _join(db, organization, OrgRoleName.MEMBER)
        private = await _table(db, organization, owner, Visibility.PRIVATE.value)
        event = change_feed.table_viewers_event(organization.id, private.id, owner.id)
        key = Principal(
            user_id=owner.id,
            organization_id=organization.id,
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset({Perm.TABLES_VIEW}),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
        )

        assert await change_feed.visible(db, _ctx(organization, owner, OrgRoleName.OWNER), event)
        assert not await change_feed.visible(
            db, _ctx(organization, member, OrgRoleName.MEMBER), event
        )
        assert not await change_feed.visible(db, key, event)

    @pytest.mark.security
    async def test_who_is_viewing_a_task_board_is_heard_only_by_whoever_may_read_the_board(
        self, db: AsyncSession
    ) -> None:
        """Codex on #3945: a board is read through its private, project or group
        scope, which a role reaching every table does not settle - an owner does
        not see another member's private board, so is not told who has it open."""
        owner = await _person(db)
        organization = await _organization(db, owner)
        other_owner = await _join(db, organization, OrgRoleName.OWNER)
        mine = _ctx(organization, owner, OrgRoleName.OWNER)
        board = await TaskService(db).ensure_board(mine, BoardEnsure())
        event = change_feed.table_viewers_event(organization.id, board.table_id, owner.id)

        assert await change_feed.visible(db, mine, event)
        assert not await change_feed.visible(
            db, _ctx(organization, other_owner, OrgRoleName.OWNER), event
        )
