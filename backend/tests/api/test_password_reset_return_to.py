"""Where a password reset lands once the new password is set.

Somebody who opened an invitation, reached the sign-in form and found they had
forgotten the password used to lose the invitation there: the reset link went to
`/reset-password` with nothing else, and the new password signed them in to the
default page. The reset request now takes the path they were headed to, and the
link carries it on. It is a path on this deployment or nothing - the link arrives
by email, where a stored redirect is the attack - so it is refused at the request
with the rule the magic link uses.
"""

from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_db_session, get_redis, get_user_service
from app.api.routes.v1 import auth as auth_routes
from app.core.config import settings
from app.main import app
from app.repositories import deployment_settings_repo
from app.services.user import UserService

pytestmark = pytest.mark.anyio

REQUEST = f"{settings.API_V1_STR}/auth/password-reset/request"
LANDING = "/invitations/pending?flow=0123456789abcdef0123456789abcdef"


@pytest.fixture
async def client(
    mock_redis: MagicMock, mock_db_session, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[AsyncClient]:
    monkeypatch.setattr(deployment_settings_repo, "get", AsyncMock(return_value=None))
    mail = MagicMock()
    mail.send_password_reset = AsyncMock()
    monkeypatch.setattr(auth_routes, "get_email_service", lambda: mail)
    service = MagicMock()
    user = MagicMock(full_name="Kacper")
    service.issue_password_reset_token = AsyncMock(return_value=(user, "a-reset-token"))
    service.password_reset_url = MagicMock(side_effect=UserService.password_reset_url)
    app.dependency_overrides[get_user_service] = lambda: service
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        ac.mail = mail  # ty: ignore[unresolved-attribute]
        yield ac
    app.dependency_overrides.clear()


def _query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


class TestTheLinkCarriesTheDestination:
    async def test_the_reset_link_names_where_the_visitor_was_headed(
        self, client: AsyncClient
    ) -> None:
        response = await client.post(
            REQUEST, json={"email": "kacper@example.com", "return_to": LANDING}
        )

        assert response.status_code == 200
        mail = client.mail  # ty: ignore[unresolved-attribute]
        sent = mail.send_password_reset.await_args.kwargs["reset_url"]
        assert _query(sent) == {"token": ["a-reset-token"], "returnTo": [LANDING]}

    async def test_a_request_with_no_destination_links_the_token_alone(
        self, client: AsyncClient
    ) -> None:
        response = await client.post(REQUEST, json={"email": "kacper@example.com"})

        assert response.status_code == 200
        mail = client.mail  # ty: ignore[unresolved-attribute]
        sent = mail.send_password_reset.await_args.kwargs["reset_url"]
        assert sent == f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token=a-reset-token"

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param("https://evil.example", id="absolute"),
            pytest.param("//evil.example", id="protocol_relative"),
            pytest.param("/\\evil.example", id="backslash"),
            pytest.param("/\tevil", id="control_character"),
            pytest.param("agents", id="relative"),
        ],
    )
    async def test_anything_but_a_path_here_is_refused_before_it_is_mailed(
        self, client: AsyncClient, path: str
    ) -> None:
        response = await client.post(
            REQUEST, json={"email": "kacper@example.com", "return_to": path}
        )

        assert response.status_code == 422
        assert [problem["field"] for problem in response.json()["error"]["details"]["fields"]] == [
            "return_to"
        ]
        mail = client.mail  # ty: ignore[unresolved-attribute]
        mail.send_password_reset.assert_not_awaited()
