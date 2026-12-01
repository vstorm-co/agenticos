"""The sensitive account actions ask for a recent sign-in, against a real database.

What a session proves is a column on its own row: a sign-in sets it, typing the
password again through `POST /auth/step-up` sets it again, and a refresh - which
rotates the row in place - leaves it as it was. Only a real row shows the refresh
keeping an old proof old, and the step-up writing to the session the token names
and no other.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError, StepUpRequiredError
from app.core.security import create_access_token, create_refresh_token, get_password_hash
from app.db.models.user import User
from app.main import app
from app.repositories import session_repo, user_repo
from app.services.device_pairing import DevicePairingService
from app.services.session import STEP_UP_WINDOW, SessionService, hash_token
from app.services.user import UserService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"


@pytest.fixture
async def api(db) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def _user(db, *, password: str | None = _PASSWORD) -> User:
    return await user_repo.create(
        db,
        email=f"{uuid4().hex}@example.com",
        hashed_password=get_password_hash(password) if password else None,
    )


async def _session(db, user: User, *, proved: timedelta | None, refresh_token: str = "rt"):
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(refresh_token),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=None if proved is None else datetime.now(UTC) - proved,
    )
    return row


def _payload(session_id) -> dict[str, str]:
    return {"sub": "x", "type": "access", "sid": str(session_id)}


class TestWhatCountsAsRecent:
    async def test_a_session_that_signed_in_minutes_ago_may_act(self, db):
        user = await _user(db)
        row = await _session(db, user, proved=timedelta(minutes=1))

        await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)

    async def test_a_session_whose_sign_in_is_older_than_the_window_is_asked_again(self, db):
        user = await _user(db)
        row = await _session(db, user, proved=STEP_UP_WINDOW + timedelta(minutes=1))

        with pytest.raises(StepUpRequiredError) as refused:
            await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)

        assert refused.value.details == {"method": "password", "within_minutes": 10}

    async def test_a_session_with_no_proof_on_record_is_asked(self, db):
        user = await _user(db)
        row = await _session(db, user, proved=None)

        with pytest.raises(StepUpRequiredError):
            await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)

    async def test_an_account_without_a_password_is_asked_to_sign_in_again(self, db):
        user = await _user(db, password=None)
        row = await _session(db, user, proved=None)

        with pytest.raises(StepUpRequiredError) as refused:
            await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)

        assert refused.value.details is not None
        assert refused.value.details["method"] == "sign_in"

    async def test_a_token_naming_no_session_proves_nothing(self, db):
        user = await _user(db)

        with pytest.raises(StepUpRequiredError):
            await SessionService(db).require_recent_sign_in(
                payload={"sub": str(user.id), "type": "access"}, user=user
            )

    async def test_someone_elses_fresh_session_proves_nothing(self, db):
        user = await _user(db)
        other = await _user(db)
        theirs = await _session(db, other, proved=timedelta(seconds=5))

        with pytest.raises(StepUpRequiredError):
            await SessionService(db).require_recent_sign_in(payload=_payload(theirs.id), user=user)

    async def test_a_signed_out_session_proves_nothing(self, db):
        user = await _user(db)
        row = await _session(db, user, proved=timedelta(seconds=5))
        await session_repo.deactivate(db, row.id)

        with pytest.raises(StepUpRequiredError):
            await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)

    async def test_an_impersonation_is_refused_outright(self, db):
        user = await _user(db)
        row = await _session(db, user, proved=timedelta(seconds=5))
        payload = {**_payload(row.id), "act": str(uuid4())}

        with pytest.raises(AuthorizationError) as refused:
            await SessionService(db).require_recent_sign_in(payload=payload, user=user)

        assert not isinstance(refused.value, StepUpRequiredError)

    async def test_a_refresh_keeps_an_old_proof_old(self, db, api: AsyncClient):
        """Rotation re-keys the row in place; it does not sign anybody in again."""
        user = await _user(db)
        spent = create_refresh_token(subject=str(user.id), credential_version=0)
        row = await _session(
            db, user, proved=STEP_UP_WINDOW + timedelta(minutes=5), refresh_token=spent
        )
        before = row.authenticated_at

        refreshed = await api.post(
            f"{settings.API_V1_STR}/auth/refresh", json={"refresh_token": spent}
        )

        assert refreshed.status_code == 200
        rotated = await session_repo.get_by_id(db, row.id)
        assert rotated is not None and rotated.authenticated_at == before
        with pytest.raises(StepUpRequiredError):
            await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)


class TestHowASessionGetsItsProof:
    async def test_signing_in_with_the_password_records_the_proof(self, db, api: AsyncClient):
        user = await _user(db)

        response = await api.post(
            f"{settings.API_V1_STR}/auth/login",
            data={"username": user.email, "password": _PASSWORD},
        )

        assert response.status_code == 200
        [row] = await session_repo.get_user_sessions(db, user.id)
        assert row.authenticated_at is not None
        assert datetime.now(UTC) - row.authenticated_at < timedelta(minutes=1)

    async def test_a_device_paired_from_another_session_has_no_proof_of_its_own(self, db):
        """A pairing code is minted from an access token alone, so the device it signs
        in proved nothing itself."""
        user = await _user(db)
        store: dict[str, str] = {}

        class _Redis:
            async def set(self, key: str, value: str, ttl: int | None = None) -> None:
                store[key] = value

            async def getdel(self, key: str) -> str | None:
                return store.pop(key, None)

        sessions = SessionService(db)
        issuer = await _session(db, user, proved=timedelta(seconds=5), refresh_token="rt-issuer")
        pairing = DevicePairingService(_Redis(), UserService(db), sessions)  # type: ignore[arg-type]
        code = await pairing.issue(user, issuer_session_id=issuer.id)

        await pairing.redeem(code.code, ip_address=None, user_agent=None)

        [row] = [r for r in await session_repo.get_user_sessions(db, user.id) if r.id != issuer.id]
        assert row.authenticated_at is None


class TestConfirmingItIsYou:
    async def _headers(self, row) -> dict[str, str]:
        token = create_access_token(str(row.user_id), sid=str(row.id))
        return {"Authorization": f"Bearer {token}"}

    async def test_the_right_password_opens_the_window_for_this_session(self, db, api: AsyncClient):
        user = await _user(db)
        row = await _session(db, user, proved=None)
        other = await _session(db, user, proved=None, refresh_token="rt-other")

        response = await api.post(
            f"{settings.API_V1_STR}/auth/step-up",
            json={"password": _PASSWORD},
            headers=await self._headers(row),
        )

        assert response.status_code == 204
        await SessionService(db).require_recent_sign_in(payload=_payload(row.id), user=user)
        with pytest.raises(StepUpRequiredError):
            await SessionService(db).require_recent_sign_in(payload=_payload(other.id), user=user)

    async def test_a_wrong_password_is_named_and_opens_nothing(self, db, api: AsyncClient):
        user = await _user(db)
        row = await _session(db, user, proved=None)

        response = await api.post(
            f"{settings.API_V1_STR}/auth/step-up",
            json={"password": "not-it"},
            headers=await self._headers(row),
        )

        assert response.status_code == 400
        assert [p["field"] for p in response.json()["error"]["details"]["fields"]] == ["password"]
        reread = await session_repo.get_by_id(db, row.id)
        assert reread is not None and reread.authenticated_at is None

    async def test_an_account_without_a_password_is_told_to_sign_in_again(
        self, db, api: AsyncClient
    ):
        user = await _user(db, password=None)
        row = await _session(db, user, proved=None)

        response = await api.post(
            f"{settings.API_V1_STR}/auth/step-up",
            json={"password": "anything"},
            headers=await self._headers(row),
        )

        assert response.status_code == 400
        assert response.json()["error"]["details"] == {"method": "sign_in"}

    async def test_an_impersonation_cannot_confirm_for_the_person(self, db):
        user = await _user(db)
        row = await _session(db, user, proved=None)

        with pytest.raises(AuthorizationError):
            await SessionService(db).confirm_identity(
                payload={**_payload(row.id), "act": str(uuid4())}, user=user
            )

        assert row.authenticated_at is None

    async def test_a_token_for_no_live_session_confirms_nothing(self, db, api: AsyncClient):
        user = await _user(db)
        row = await _session(db, user, proved=None)
        headers = await self._headers(row)
        await session_repo.deactivate(db, row.id)

        response = await api.post(
            f"{settings.API_V1_STR}/auth/step-up", json={"password": _PASSWORD}, headers=headers
        )

        assert response.status_code == 401
