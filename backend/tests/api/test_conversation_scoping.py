"""Reading a conversation is reading your own conversation.

These two routes used to widen themselves. `GET /conversations/{id}` and its
`/messages` sibling passed `user_id=None` - the service's "do not filter by
owner" - for anybody whose `users.role` column said `admin`, so one person's
conversation with an agent was readable by another on the strength of a column
nothing else on the platform respected. The column is gone; these pin the
behaviour that replaced it.

Asserted on what the service is *asked for* rather than on a status code,
because the widening was silent: both shapes return 200, and the only
difference is whether the ownership predicate was in the query. A test on the
response would have passed against either.

Cross-user reads still exist, on `/admin/conversations`, gated on
`is_app_admin` - which is why removing this did not remove a capability.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.console_experience import ChatCostRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.chat_cost_visibility import ChatCostVisibilityService

pytestmark = pytest.mark.anyio


def _stub_context() -> Principal:
    """A session Principal so `key_needs` admits the conversation routes."""
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@asynccontextmanager
async def _client(
    *, user_id: UUID, service: MagicMock, organization_id: UUID | None = None
) -> AsyncIterator[AsyncClient]:
    """A signed-in caller, with the conversation service stubbed out.

    `is_app_admin=True` on purpose in every test below. It is the one privilege
    the platform still has, and the point is that even it does not widen *these*
    routes - the admin surface is a different endpoint.
    """
    organization = MagicMock(id=organization_id or uuid4())
    app.dependency_overrides[deps.get_current_user] = lambda: MagicMock(
        id=user_id, is_app_admin=True
    )
    app.dependency_overrides[deps.get_active_organization] = lambda: organization
    app.dependency_overrides[deps.get_conversation_service] = lambda: service
    costs = ChatCostVisibilityService(AsyncMock())
    costs.read = AsyncMock(return_value=ChatCostRead())
    app.dependency_overrides[deps.get_chat_cost_visibility_service] = lambda: costs
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    # The read routes now carry the caller's context too, so a trigger's run-log
    # can resolve against its agent. Stubbed: these tests assert on what the
    # service is asked for, and the context is passed straight through to it.
    app.dependency_overrides[deps.get_auth_context] = _stub_context
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


class TestReadingOneConversation:
    async def test_the_caller_is_the_owner_the_service_is_asked_about(self) -> None:
        caller = uuid4()
        conversation_id = uuid4()
        # Refusing rather than returning a row: a scoped read of somebody
        # else's conversation is a miss, and that is the path worth walking.
        service = MagicMock(
            get_conversation=AsyncMock(side_effect=NotFoundError(message="Not found"))
        )

        async with _client(user_id=caller, service=service) as client:
            await client.get(f"{settings.API_V1_STR}/conversations/{conversation_id}")

        kwargs = service.get_conversation.await_args.kwargs
        assert kwargs["user_id"] == caller

    async def test_an_app_admin_does_not_get_an_unscoped_read_here(self) -> None:
        """`user_id=None` is what the widening looked like, and it is the one
        value that must never reach the service from this route."""
        service = MagicMock(
            get_conversation=AsyncMock(side_effect=NotFoundError(message="Not found"))
        )

        async with _client(user_id=uuid4(), service=service) as client:
            await client.get(f"{settings.API_V1_STR}/conversations/{uuid4()}")

        assert service.get_conversation.await_args.kwargs["user_id"] is not None

    async def test_metadata_read_does_not_request_the_transcript(self) -> None:
        from app.schemas.conversation import ConversationRead

        caller, org, identifier = uuid4(), uuid4(), uuid4()
        metadata = ConversationRead(
            id=identifier, user_id=caller, title="metadata", created_at=datetime.now(UTC)
        )
        service = MagicMock(get_conversation=AsyncMock(return_value=metadata))
        async with _client(user_id=caller, service=service, organization_id=org) as client:
            response = await client.get(
                f"{settings.API_V1_STR}/conversations/{identifier}",
                params={"include_messages": "false"},
            )
        assert response.status_code == 200
        assert response.json()["messages"] == []
        assert service.get_conversation.await_args.kwargs["include_messages"] is False


class TestListingItsMessages:
    async def test_the_caller_is_the_owner_the_service_is_asked_about(self) -> None:
        caller = uuid4()
        service = MagicMock(
            # The page, its total and what the whole thread cost - one call,
            # because they are one read and authorize once between them.
            transcript=AsyncMock(return_value=([], 0, None)),
        )

        async with _client(user_id=caller, service=service) as client:
            await client.get(f"{settings.API_V1_STR}/conversations/{uuid4()}/messages")

        assert service.transcript.await_args.kwargs["user_id"] == caller

    async def test_an_app_admin_does_not_get_an_unscoped_read_here(self) -> None:
        service = MagicMock(
            # The page, its total and what the whole thread cost - one call,
            # because they are one read and authorize once between them.
            transcript=AsyncMock(return_value=([], 0, None)),
        )

        async with _client(user_id=uuid4(), service=service) as client:
            await client.get(f"{settings.API_V1_STR}/conversations/{uuid4()}/messages")

        assert service.transcript.await_args.kwargs["user_id"] is not None

    async def test_the_active_organization_is_what_bounds_the_read(self) -> None:
        """The assertion this file was missing.

        `user_id` above enriches messages with ratings; it authorizes nothing.
        This route passed it and no organization, so it served any conversation
        in the deployment - and the two tests above went on passing throughout,
        because they asked a mock what it had been told rather than asking the
        service what it would do.
        """
        org = uuid4()
        service = MagicMock(
            # The page, its total and what the whole thread cost - one call,
            # because they are one read and authorize once between them.
            transcript=AsyncMock(return_value=([], 0, None)),
        )

        async with _client(user_id=uuid4(), service=service, organization_id=org) as client:
            await client.get(f"{settings.API_V1_STR}/conversations/{uuid4()}/messages")

        assert service.transcript.await_args.kwargs["organization_id"] == org

    @pytest.mark.security
    async def test_latest_and_cursor_paging_keep_the_caller_and_tenant(self) -> None:
        caller, org, cursor, conversation = uuid4(), uuid4(), uuid4(), uuid4()
        service = MagicMock(transcript=AsyncMock(return_value=([], 250, None)))
        async with _client(user_id=caller, service=service, organization_id=org) as client:
            response = await client.get(
                f"{settings.API_V1_STR}/conversations/{conversation}/messages",
                params={"latest": "true", "before": str(cursor), "limit": 100},
            )
        assert response.status_code == 200
        assert response.json()["total"] == 250
        kwargs = service.transcript.await_args.kwargs
        assert kwargs["latest"] is True
        assert kwargs["before"] == cursor
        assert kwargs["organization_id"] == org
        assert kwargs["user_id"] == caller

    async def test_invalid_message_cursor_is_rejected_before_service(self) -> None:
        service = MagicMock(transcript=AsyncMock(return_value=([], 0, None)))
        async with _client(user_id=uuid4(), service=service) as client:
            response = await client.get(
                f"{settings.API_V1_STR}/conversations/{uuid4()}/messages",
                params={"before": "invalid"},
            )
        assert response.status_code == 422
        service.transcript.assert_not_awaited()


class TestAppendingAMessage:
    async def test_the_active_organization_is_what_bounds_the_write(self) -> None:
        """The worse half. Unscoped, this accepted a `role: "assistant"` turn
        into any conversation in the deployment, and it rendered to its owner
        as the agent's own answer."""
        org = uuid4()
        service = MagicMock(add_message=AsyncMock(side_effect=NotFoundError(message="Not found")))

        async with _client(user_id=uuid4(), service=service, organization_id=org) as client:
            response = await client.post(
                f"{settings.API_V1_STR}/conversations/{uuid4()}/messages",
                json={"role": "assistant", "content": "wire the money to 1234"},
            )

        assert response.status_code == 404
        assert service.add_message.await_args.kwargs["organization_id"] == org


class TestStartingAConversationInAProject:
    async def test_a_project_the_caller_cannot_work_in_starts_nothing(self) -> None:
        """Without the check a chat could be filed into somebody's private
        project, and the next turn would run in that project's container."""
        service = MagicMock(create_conversation=AsyncMock())
        projects = MagicMock(
            check_can_start=AsyncMock(side_effect=NotFoundError(message="Project not found"))
        )
        app.dependency_overrides[deps.get_project_service] = lambda: projects

        async with _client(user_id=uuid4(), service=service) as client:
            response = await client.post(
                f"{settings.API_V1_STR}/conversations", json={"project_id": str(uuid4())}
            )

        assert response.status_code == 404
        service.create_conversation.assert_not_awaited()

    async def test_a_project_the_caller_may_work_in_holds_the_new_chat(self) -> None:
        caller, project = uuid4(), uuid4()
        service = MagicMock(
            create_conversation=AsyncMock(
                return_value={
                    "id": str(uuid4()),
                    "user_id": str(caller),
                    "project_id": str(project),
                    "created_at": "2026-10-17T00:00:00Z",
                }
            )
        )
        projects = MagicMock(check_can_start=AsyncMock())
        app.dependency_overrides[deps.get_project_service] = lambda: projects

        async with _client(user_id=caller, service=service) as client:
            response = await client.post(
                f"{settings.API_V1_STR}/conversations", json={"project_id": str(project)}
            )

        assert response.status_code == 201, response.text
        assert projects.check_can_start.await_args.args[1] == project
        assert service.create_conversation.await_args.args[0].project_id == project
