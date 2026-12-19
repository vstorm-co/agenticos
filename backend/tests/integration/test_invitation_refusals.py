"""Why an acceptance is refused, against a real database.

The unit suite pins the codes with the repositories mocked; this asks Postgres the
questions the refusals depend on - whether the person is already a member, what the
organization is called, what the row's status is - so a refusal that names the
wrong organization, or misses a membership, fails here (#3730).
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.exceptions import AlreadyExistsError, AuthorizationError, BadRequestError
from app.db.models.organization import (
    Invitation,
    InvitationStatus,
    Organization,
    OrganizationMember,
)
from app.db.models.user import User
from app.services.invitation import InvitationService

pytestmark = pytest.mark.anyio


async def _user(db, email: str | None = None) -> User:
    user = User(
        id=uuid.uuid4(),
        email=email or f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _invitation(
    db,
    *,
    email: str,
    status: str = InvitationStatus.PENDING.value,
    expires_at: datetime | None = None,
) -> Invitation:
    owner = await _user(db)
    org = Organization(
        id=uuid.uuid4(),
        name="Acme Research",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(org)
    await db.flush()
    invite = Invitation(
        id=uuid.uuid4(),
        organization_id=org.id,
        email=email,
        invited_by_user_id=owner.id,
        token=secrets.token_urlsafe(32),
        status=status,
        expires_at=expires_at or datetime.now(UTC) + timedelta(days=7),
    )
    db.add(invite)
    await db.flush()
    return invite


async def test_another_account_is_refused_with_the_invited_address_masked(db):
    invite = await _invitation(db, email="invitee@acme.test")
    other = await _user(db, "someone@personal.test")

    with pytest.raises(AuthorizationError) as refused:
        await InvitationService(db).accept(invite.token, accepting_user_id=other.id)

    assert refused.value.code == "INVITATION_WRONG_ACCOUNT"
    assert refused.value.details == {"invited_email": "i***@acme.test"}


async def test_a_member_reopening_a_spent_invitation_is_pointed_at_the_organization(db):
    invitee = await _user(db, "invitee@acme.test")
    invite = await _invitation(
        db, email="invitee@acme.test", status=InvitationStatus.ACCEPTED.value
    )
    db.add(
        OrganizationMember(
            organization_id=invite.organization_id, user_id=invitee.id, role="member"
        )
    )
    await db.flush()

    with pytest.raises(AlreadyExistsError) as refused:
        await InvitationService(db).accept(invite.token, accepting_user_id=invitee.id)

    assert refused.value.code == "INVITATION_ALREADY_MEMBER"
    assert refused.value.details == {
        "organization_id": invite.organization_id,
        "organization_name": "Acme Research",
    }


async def test_an_expired_invitation_says_it_expired(db):
    invitee = await _user(db, "invitee@acme.test")
    invite = await _invitation(
        db, email="invitee@acme.test", expires_at=datetime.now(UTC) - timedelta(hours=1)
    )

    with pytest.raises(BadRequestError) as refused:
        await InvitationService(db).accept(invite.token, accepting_user_id=invitee.id)

    assert refused.value.code == "INVITATION_EXPIRED"


async def test_a_withdrawn_invitation_says_it_was_withdrawn(db):
    invitee = await _user(db, "invitee@acme.test")
    invite = await _invitation(db, email="invitee@acme.test", status=InvitationStatus.REVOKED.value)

    with pytest.raises(BadRequestError) as refused:
        await InvitationService(db).accept(invite.token, accepting_user_id=invitee.id)

    assert refused.value.code == "INVITATION_REVOKED"
