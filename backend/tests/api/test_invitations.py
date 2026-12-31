"""What the invitation endpoints put on the wire.

An invitation token is a bearer credential: whoever holds one joins the
organization as the role that was offered to somebody else's email address.
`GET /orgs/{id}/invitations` used to return every pending one, which put the
whole set in an administrator's browser on every visit to the members page, in
any response log, and in anything that cached the reply.

`tests/test_secret_exposure.py` holds the schema side of that statically. These
go through the app, because the schema is only half of it: a token must not turn
up as a *path segment* of an authenticated request either, where it lands in the
server's access log and the admin's history. Revoking as an administrator
therefore addresses the invitation by id, and the token route stays for the
invitee, who has nothing else.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.api.routes.v1 import invitations as invitation_routes
from app.core.config import settings
from app.core.exceptions import AuthorizationError, NotFoundError, PaymentRequiredError
from app.core.permissions import OrgRoleName
from app.main import app
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

_ORGANIZATION_ID = uuid4()
_INVITATION_ID = uuid4()
_TOKEN = "a-live-bearer-credential"


def _invitation() -> SimpleNamespace:
    """A pending row as the repository hands it to the route - token included."""
    return SimpleNamespace(
        id=_INVITATION_ID,
        organization_id=_ORGANIZATION_ID,
        email="invitee@example.com",
        role="member",
        status="pending",
        # A row with an address is an email invitation; the link fields are the
        # shape a link takes and an invitation simply does not use.
        max_uses=None,
        used_count=0,
        reserved_emails=[],
        email_domain=None,
        token=_TOKEN,
        expires_at=datetime.now(UTC) + timedelta(days=7),
        created_at=datetime.now(UTC),
        custom_role_id=None,
        custom_role=None,
    )


@pytest.fixture
def service() -> MagicMock:
    invitation = _invitation()
    stub = MagicMock()
    # `(invite, delivered)`: the second half is what the route puts on the wire
    # as `email_delivered`, and it used to be discarded by the service (#1484).
    stub.invite = AsyncMock(return_value=(invitation, True))
    stub.create_link = AsyncMock(return_value=invitation)
    stub.list_for_org = AsyncMock(return_value=[invitation])
    stub.revoke_by_id = AsyncMock(return_value=invitation)
    stub.revoke = AsyncMock(return_value=invitation)
    stub.ensure_stageable = AsyncMock(return_value=None)
    stub.preview = AsyncMock(
        return_value={
            "organization_name": "Acme",
            "role": "member",
            "email": "invitee@example.com",
        }
    )
    stub.accept = AsyncMock(return_value=invitation)
    stub.accept_received = AsyncMock(return_value=invitation)
    stub.received = AsyncMock(
        return_value=[
            {
                "id": invitation.id,
                "organization_id": invitation.organization_id,
                "organization_name": "Acme",
                "role": invitation.role,
                "expires_at": invitation.expires_at,
            }
        ]
    )
    return stub


@pytest.fixture
def staging() -> MagicMock:
    """The Redis exchange, stubbed: a handle out, and the token back on redeem."""
    stub = MagicMock()
    stub.stage = AsyncMock(return_value="an-opaque-handle")
    stub.redeem = AsyncMock(return_value=_TOKEN)
    stub.peek = AsyncMock(return_value=_TOKEN)
    return stub


@pytest.fixture
async def client(service: MagicMock, staging: MagicMock) -> AsyncIterator[AsyncClient]:
    """A client whose caller is signed in and whose service is the stub above.

    Who may call these routes is decided in `InvitationService` and tested in
    `tests/test_services_members.py`. What is under test here is the shape of
    the request and of the response.
    """
    caller = uuid4()
    app.dependency_overrides[deps.get_current_user] = lambda: SimpleNamespace(id=caller)
    app.dependency_overrides[deps.get_path_org_context] = lambda: Principal(
        user_id=caller,
        organization_id=_ORGANIZATION_ID,
        active_member_role=OrgRoleName.ADMIN,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_invitation_service] = lambda: service
    app.dependency_overrides[deps.get_invitation_staging_service] = lambda: staging
    app.dependency_overrides[deps.require_recent_sign_in_unless_key] = lambda: None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    app.dependency_overrides.clear()


def _org_url(tail: str) -> str:
    return f"{settings.API_V1_STR}/orgs/{_ORGANIZATION_ID}{tail}"


class TestListingDoesNotHandOutTokens:
    async def test_no_listed_invitation_carries_its_token(self, client: AsyncClient) -> None:
        """The bug. The token is on the row the service returns and must not reach the reply."""
        response = await client.get(_org_url("/invitations"))

        assert response.status_code == 200
        assert _TOKEN not in response.text
        assert "token" not in response.json()["items"][0]

    async def test_it_still_returns_what_an_administrator_decides_on(
        self, client: AsyncClient
    ) -> None:
        """Removing a field is easy to overdo - the members page still has to work."""
        item = (await client.get(_org_url("/invitations"))).json()["items"][0]

        assert item["id"] == str(_INVITATION_ID)
        assert item["email"] == "invitee@example.com"
        assert item["role"] == "member"
        assert item["status"] == "pending"
        assert item["expires_at"]

    async def test_a_links_capacity_is_reported_as_the_ceiling_measures_it(
        self, client: AsyncClient, service: MagicMock
    ) -> None:
        """`max_uses` is compared against the acceptances *plus* the people who
        registered under the link and have not joined yet, so a page showing only
        `used_count` would say a spent link had a place left. The count, never the
        addresses: who registered under a link is not something this list publishes."""
        link = _invitation()
        link.email = None
        link.max_uses = 2
        link.used_count = 1
        link.reserved_emails = ["waiting@example.com"]
        service.list_for_org = AsyncMock(return_value=[link])

        item = (await client.get(_org_url("/invitations"))).json()["items"][0]

        assert (item["used_count"], item["reserved_count"], item["max_uses"]) == (1, 1, 2)
        assert "waiting@example.com" not in (await client.get(_org_url("/invitations"))).text


class TestCreatingReturnsTheTokenOnce:
    async def test_the_inviter_gets_the_token_back(self, client: AsyncClient) -> None:
        """Sending the email can fail - the service logs it and carries on - so the
        person who just invited somebody gets the link they can pass on by hand."""
        response = await client.post(
            _org_url("/invitations"), json={"email": "invitee@example.com", "role": "member"}
        )

        assert response.status_code == 201
        assert response.json()["invitation_token"] == _TOKEN

    async def test_the_reply_says_whether_the_email_actually_went(
        self, client: AsyncClient, service: MagicMock
    ) -> None:
        """Without it a caller has to assume, and the one we shipped assumed yes -
        so a deployment with no mail service told the inviter "invitation sent"
        while mailing nobody (#1484)."""
        service.invite = AsyncMock(return_value=(_invitation(), False))

        response = await client.post(
            _org_url("/invitations"), json={"email": "invitee@example.com", "role": "member"}
        )

        assert response.json()["email_delivered"] is False

    async def test_a_link_reports_no_delivery_rather_than_a_failed_one(
        self, client: AsyncClient
    ) -> None:
        """A link has no address, so no email is attempted - which is a third state
        and not a failure. `null` is what says so."""
        response = await client.post(_org_url("/invitations/link"), json={"role": "member"})

        assert response.status_code == 201
        assert response.json()["email_delivered"] is None


class TestRevokingAsAnAdministrator:
    async def test_it_is_addressed_by_id_under_the_organization(
        self, client: AsyncClient, service: MagicMock
    ) -> None:
        response = await client.delete(_org_url(f"/invitations/{_INVITATION_ID}"))

        assert response.status_code == 204
        org_id, invitation_id, authority = service.revoke_by_id.await_args.args
        assert (org_id, invitation_id) == (_ORGANIZATION_ID, _INVITATION_ID)
        assert (
            authority.organization_id == org_id
            and authority.active_member_role == OrgRoleName.ADMIN
        )

    async def test_a_token_cannot_be_passed_where_the_id_goes(self, client: AsyncClient) -> None:
        """The segment is typed as a UUID, so this route can never carry a credential.

        Which is the point of moving it: an authenticated admin action must not
        put a live token in a URL.
        """
        response = await client.delete(_org_url(f"/invitations/{_TOKEN}"))

        assert response.status_code == 422


def _token_url(tail: str) -> str:
    return f"{settings.API_V1_STR}/invitations{tail}"


class TestStagingKeepsTheTokenOffTheSignInTrip:
    """The server-side exchange (#1414): a token in, an opaque handle out, and the
    handle back for a token only inside the server on redeem."""

    async def test_a_valid_token_is_exchanged_for_a_handle(
        self, client: AsyncClient, staging: MagicMock
    ) -> None:
        response = await client.post(_token_url("/stage"), json={"token": _TOKEN})

        assert response.status_code == 200
        assert response.json() == {"handle": "an-opaque-handle"}
        assert staging.stage.await_args.args[0] == _TOKEN

    async def test_the_reply_carries_nothing_but_the_handle(self, client: AsyncClient) -> None:
        """Not the token, not the organization: a handle a script briefly holds
        before the server sets it as an httpOnly cookie must reveal neither."""
        response = await client.post(_token_url("/stage"), json={"token": _TOKEN})

        assert _TOKEN not in response.text
        assert str(_ORGANIZATION_ID) not in response.text

    async def test_a_forged_token_is_refused_and_never_staged(
        self, client: AsyncClient, service: MagicMock, staging: MagicMock
    ) -> None:
        service.ensure_stageable = AsyncMock(
            side_effect=NotFoundError(message="Invitation not found or no longer valid")
        )

        response = await client.post(_token_url("/stage"), json={"token": "forged"})

        assert response.status_code == 404
        staging.stage.assert_not_awaited()

    async def test_a_staged_handle_redeems_to_the_token_and_accepts_it(
        self, client: AsyncClient, service: MagicMock, staging: MagicMock
    ) -> None:
        response = await client.post(
            _token_url("/staged/accept"), headers={"X-Invitation-Handle": "an-opaque-handle"}
        )

        assert response.status_code == 200
        assert response.json() == {"organization_id": str(_ORGANIZATION_ID)}
        assert staging.peek.await_args.args[0] == "an-opaque-handle"
        assert service.accept.await_args.args[0] == _TOKEN
        # Spent by the acceptance, so a replay finds nothing.
        assert staging.redeem.await_args.args[0] == "an-opaque-handle"

    @pytest.mark.parametrize(
        "refusal",
        [
            AuthorizationError(
                message="This invitation was sent to a different email address.",
                code="INVITATION_WRONG_ACCOUNT",
                details={"invited_email": "i***@example.com"},
            ),
            PaymentRequiredError(message="Seat limit reached"),
        ],
        ids=["wrong_account", "no_free_seat"],
    )
    async def test_a_refusal_the_person_can_fix_leaves_the_handle_unspent(
        self, client: AsyncClient, service: MagicMock, staging: MagicMock, refusal: Exception
    ) -> None:
        """Signing in as the invited address, or a seat freeing up, still has the
        invitation to close; spending the handle first lost it on exactly these."""
        service.accept = AsyncMock(side_effect=refusal)

        response = await client.post(
            _token_url("/staged/accept"), headers={"X-Invitation-Handle": "an-opaque-handle"}
        )

        assert response.status_code in {402, 403}
        staging.redeem.assert_not_awaited()

    async def test_the_wrong_account_is_named_by_code_not_answered_as_a_dead_session(
        self, client: AsyncClient, service: MagicMock
    ) -> None:
        """A 401 here reads to the console as an expired session and signs the person out."""
        service.accept = AsyncMock(
            side_effect=AuthorizationError(
                message="This invitation was sent to a different email address.",
                code="INVITATION_WRONG_ACCOUNT",
                details={"invited_email": "i***@example.com"},
            )
        )

        response = await client.post(
            _token_url("/staged/accept"), headers={"X-Invitation-Handle": "an-opaque-handle"}
        )

        assert response.status_code == 403
        error = response.json()["error"]
        assert error["code"] == "INVITATION_WRONG_ACCOUNT"
        assert error["details"] == {"invited_email": "i***@example.com"}
        assert "invitee@example.com" not in response.text

    async def test_accepting_by_token_names_the_organization_joined(
        self, client: AsyncClient, service: MagicMock
    ) -> None:
        """So the console can switch to it, rather than staying where it was (#2156)."""
        response = await client.post(_token_url(f"/{_TOKEN}/accept"))

        assert response.status_code == 200
        assert response.json() == {"organization_id": str(_ORGANIZATION_ID)}

    async def test_a_replayed_or_expired_handle_is_a_clean_miss(
        self, client: AsyncClient, service: MagicMock, staging: MagicMock
    ) -> None:
        staging.peek = AsyncMock(return_value=None)

        response = await client.post(
            _token_url("/staged/accept"), headers={"X-Invitation-Handle": "spent"}
        )

        assert response.status_code == 404
        service.accept.assert_not_awaited()

    async def test_a_staged_handle_previews_without_being_spent(
        self, client: AsyncClient, service: MagicMock, staging: MagicMock
    ) -> None:
        """The sign-in pages read it first, and the accept after sign-in still redeems it."""
        response = await client.get(
            _token_url("/staged"), headers={"X-Invitation-Handle": "an-opaque-handle"}
        )

        assert response.status_code == 200
        assert response.json() == {
            "organization_name": "Acme",
            "organization_avatar_color": None,
            "role": "member",
            "custom_role_name": None,
            "email": "invitee@example.com",
        }
        assert staging.peek.await_args.args[0] == "an-opaque-handle"
        staging.redeem.assert_not_awaited()
        assert service.preview.await_args.args[0] == _TOKEN

    async def test_previewing_a_spent_handle_is_a_clean_miss(
        self, client: AsyncClient, service: MagicMock, staging: MagicMock
    ) -> None:
        staging.peek = AsyncMock(return_value=None)

        response = await client.get(_token_url("/staged"), headers={"X-Invitation-Handle": "spent"})

        assert response.status_code == 404
        service.preview.assert_not_awaited()

    async def test_accepting_without_a_handle_is_refused(self, client: AsyncClient) -> None:
        """The header is the credential; a request without one cannot be an accept."""
        response = await client.post(_token_url("/staged/accept"))

        assert response.status_code == 422


class TestRevokingAsTheInvitee:
    async def test_the_token_route_is_still_served(
        self, client: AsyncClient, service: MagicMock
    ) -> None:
        """An invitee knows the token and nothing else - no id, no organization.

        Retiring this route along with the admin one would leave declining an
        invitation impossible for the only person entitled to.
        """
        response = await client.delete(f"{settings.API_V1_STR}/invitations/{_TOKEN}")

        assert response.status_code == 204
        assert service.revoke.await_args.args[0] == _TOKEN


@pytest.mark.security
async def test_a_member_without_members_manage_cannot_invite(
    client: AsyncClient, service: MagicMock
) -> None:
    """The gate is a permission on the caller's context, so an API key issued
    without `members:manage` is refused here exactly as a Member is (#2057)."""
    app.dependency_overrides[deps.get_path_org_context] = lambda: Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    response = await client.post(
        f"/api/v1/orgs/{uuid4()}/invitations", json={"email": "ada@example.com", "role": "member"}
    )

    assert response.status_code == 403
    service.invite.assert_not_called()


async def test_received_invitations_need_no_organization_and_expose_no_token(client, service):
    response = await client.get(f"{settings.API_V1_STR}/invitations/received")
    assert response.status_code == 200
    assert response.json()[0]["organization_name"] == "Acme"
    assert _TOKEN not in response.text
    assert "token" not in response.json()[0]
    service.received.assert_awaited_once()


async def test_recipient_accepts_by_id_without_returning_a_bearer_token(client, service):
    response = await client.post(
        f"{settings.API_V1_STR}/invitations/received/{_INVITATION_ID}/accept"
    )
    assert response.status_code == 200
    assert response.json() == {"organization_id": str(_ORGANIZATION_ID)}
    assert service.accept_received.await_args.args[0] == _INVITATION_ID


async def test_received_invitations_require_authentication(client):
    app.dependency_overrides.pop(deps.get_current_user)
    response = await client.get(f"{settings.API_V1_STR}/invitations/received")
    assert response.status_code == 401


@pytest.mark.parametrize("available", [True, False])
async def test_received_logo_streams_only_an_image_or_returns_not_found(
    client, service, monkeypatch, available
):
    service.received_avatar = AsyncMock(return_value="avatars/org.png")
    image = AsyncMock(
        return_value=Response(b"image", media_type="image/png") if available else None
    )
    monkeypatch.setattr(invitation_routes, "stored_image_response", image)
    response = await client.get(
        f"{settings.API_V1_STR}/invitations/received/{_INVITATION_ID}/avatar"
    )
    assert response.status_code == (200 if available else 404)
    service.received_avatar.assert_awaited_once()
    assert service.received_avatar.await_args.args[0] == _INVITATION_ID
    image.assert_awaited_once_with(
        "avatars/org.png",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


async def test_received_logo_requires_authentication(client):
    app.dependency_overrides.pop(deps.get_current_user, None)
    response = await client.get(
        f"{settings.API_V1_STR}/invitations/received/{_INVITATION_ID}/avatar"
    )
    assert response.status_code == 401
