"""The skill-changes API, through the app.

A reviewer needs the complete draft to make a decision. A member who can
edit skills but cannot read runs keeps the empty list returned by the
original endpoint. Proposal text and decisions still require runs:view.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AlreadyExistsError
from app.core.permissions import OrgRoleName
from app.main import app
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

_ORGANIZATION_ID = uuid.uuid4()
_PROPOSAL_ID = uuid.uuid4()


def _row(**overrides: Any) -> MagicMock:
    row = MagicMock()
    row.id = _PROPOSAL_ID
    row.skill_id = uuid.uuid4()
    row.agent_id = uuid.uuid4()
    row.conversation_id = uuid.uuid4()
    row.name = "refunds"
    row.description = "How refunds work now."
    row.content = "Ask for the receipt."
    row.resources = {"reconcile.py": "print(1)"}
    row.status = "pending"
    row.decided_by_user_id = None
    row.decided_at = None
    row.base_version = None
    row.fork_id = None
    row.source = None
    row.authoring_request_id = None
    row.rationale = ""
    row.evidence = []
    row.evidence_dropped = 0
    row.expected_effect = ""
    row.created_at = datetime.now(UTC)
    row.updated_at = None
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


@pytest.fixture
def service() -> MagicMock:
    stub = MagicMock()
    stub.list_read = AsyncMock(return_value=[_row()])
    stub.read = AsyncMock(return_value=_row())
    stub.apply = AsyncMock(return_value=_row(status="applied"))
    stub.discard = AsyncMock(return_value=_row(status="discarded"))
    return stub


@pytest.fixture
def client(service: MagicMock, mock_redis: MagicMock) -> Iterator[Any]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_skill_proposal_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _url(tail: str) -> str:
    return f"{settings.API_V1_STR}/skill-changes{tail}"


class TestListing:
    @pytest.mark.security
    async def test_member_without_run_access_still_gets_an_empty_list(
        self, mock_redis: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        context = Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION_ID,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        db = AsyncMock()
        monkeypatch.setitem(app.dependency_overrides, deps.get_auth_context, lambda: context)
        monkeypatch.setitem(app.dependency_overrides, deps.get_redis, lambda: mock_redis)
        monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, lambda: db)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            listing = await http.get(_url(""))
            assert listing.status_code == 200
            assert listing.json() == {"items": [], "total": 0}
            url = _url(f"/{_PROPOSAL_ID}")
            assert (await http.get(url)).status_code == 403
            for action in ("apply", "discard"):
                response = await http.post(f"{url}/{action}", json={"revision": 1})
                assert response.status_code == 403
        assert not db.method_calls

    async def test_a_change_arrives_with_the_body_a_reviewer_has_to_read(self, client) -> None:
        async with client() as opened:
            response = await opened.get(_url(""))

        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["name"] == "refunds"
        assert body["items"][0]["content"] == "Ask for the receipt."
        assert body["items"][0]["resources"] == {"reconcile.py": "print(1)"}

    async def test_the_filter_is_passed_through(self, client, service) -> None:
        async with client() as opened:
            await opened.get(_url(""), params={"status": "pending"})

        assert service.list_read.await_args.kwargs == {"status": "pending"}

    async def test_one_change_can_be_read_on_its_own(self, client) -> None:
        async with client() as opened:
            response = await opened.get(_url(f"/{_PROPOSAL_ID}"))

        assert response.status_code == 200
        assert response.json()["id"] == str(_PROPOSAL_ID)


class TestDeciding:
    @pytest.mark.parametrize(
        ("decision", "status"), [("apply", "applied"), ("discard", "discarded")]
    )
    async def test_deciding_a_proposal_returns_its_new_status(
        self,
        client: Callable[[], AbstractAsyncContextManager[AsyncClient]],
        decision: str,
        status: str,
    ) -> None:
        async with client() as opened:
            response = await opened.post(_url(f"/{_PROPOSAL_ID}/{decision}"), json={"revision": 1})

        assert response.status_code == 200
        assert response.json()["status"] == status

    async def test_a_second_decision_is_a_conflict_rather_than_a_silent_no_op(
        self, client, service
    ) -> None:
        """Applying twice would bump a version against a body already stored."""
        service.apply = AsyncMock(
            side_effect=AlreadyExistsError(message="This change was already applied.")
        )

        async with client() as opened:
            response = await opened.post(_url(f"/{_PROPOSAL_ID}/apply"), json={"revision": 1})

        assert response.status_code == 409
