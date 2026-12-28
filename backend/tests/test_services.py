"""Tests for service layer."""

import asyncio
import threading
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import (
    AlreadyExistsError,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
)
from app.db.models.user import User
from app.schemas.credential_revocation import ActingCredentialList
from app.schemas.user import CurrentUserUpdate, UserCreate, UserUpdate
from app.services.user import _DUMMY_HASH, UserService, _LockedAccount


def _lock_phase(
    service: UserService, user: MockUser, *, app_admins: tuple[UUID, ...] = ()
) -> AbstractContextManager[AsyncMock]:
    """`_lock_account` patched to hold `user`: what it locks is tested on its own
    in `tests/test_account_delete_lock_order.py`."""
    locked = _LockedAccount(user=cast(User, user), heirs=frozenset(), app_admins=app_admins)
    return patch.object(service, "_lock_account", new=AsyncMock(return_value=locked))


class MockUser:
    """Mock user for testing."""

    def __init__(
        self,
        id=None,
        email="test@example.com",
        full_name="Test User",
        hashed_password="$2b$12$hashedpassword",
        is_active=True,
        role="user",
        credential_version=0,
        email_verified_at: datetime | None = datetime(2026, 1, 1, tzinfo=UTC),
    ):
        self.id = id or uuid4()
        self.email = email
        self.full_name = full_name
        self.hashed_password = hashed_password
        self.is_active = is_active
        self.role = role
        self.credential_version = credential_version
        self.email_verified_at = email_verified_at
        self.joins_default_on_confirmation = False
        self.pending_registration_invitation_id = None


class TestUserServicePostgresql:
    """Tests for UserService with PostgreSQL."""

    @pytest.fixture
    def mock_db(self) -> AsyncMock:
        """Create mock database session."""
        return AsyncMock()

    @pytest.fixture
    def user_service(self, mock_db: AsyncMock) -> UserService:
        """Create UserService instance with mock db."""
        return UserService(mock_db)

    @pytest.fixture
    def mock_user(self) -> MockUser:
        """Create a mock user."""
        return MockUser()

    @pytest.mark.anyio
    async def test_get_by_id_success(self, user_service: UserService, mock_user: MockUser):
        """Test getting user by ID successfully."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)

            result = await user_service.get_by_id(mock_user.id)

            assert result == mock_user
            mock_repo.get_by_id.assert_called_once()

    @pytest.mark.anyio
    async def test_get_by_id_not_found(self, user_service: UserService):
        """Test getting non-existent user raises NotFoundError."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_id = AsyncMock(return_value=None)

            with pytest.raises(NotFoundError):
                await user_service.get_by_id(uuid4())

    @pytest.mark.anyio
    async def test_get_by_email(self, user_service: UserService, mock_user: MockUser):
        """Test getting user by email."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_email = AsyncMock(return_value=mock_user)

            result = await user_service.get_by_email("test@example.com")

            assert result == mock_user

    @pytest.mark.anyio
    async def test_get_multi(self, user_service: UserService, mock_user: MockUser):
        """Test getting multiple users."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_multi = AsyncMock(return_value=[mock_user])

            result = await user_service.get_multi(skip=0, limit=10)

            assert len(result) == 1
            assert result[0] == mock_user

    @pytest.mark.anyio
    async def test_register_success(self, user_service: UserService, mock_user: MockUser):
        """Test registering a new user."""
        # Stub the count-of-users SELECT used by the first-user → app-admin
        # promotion. Side effects we don't care about (welcome email, personal
        # org creation, count query) are mocked out so the test stays focused
        # on user_repo.create being invoked.
        scalar_one_result = MagicMock()
        scalar_one_result.scalar_one.return_value = 1
        # And the deployment settings row the sign-up policy reads: no row means
        # every default, which is `open`. Left as a bare MagicMock it is a truthy
        # row whose `allowed_email_domains` is also truthy, so the policy refuses
        # for a rule nobody configured.
        scalar_one_result.scalar_one_or_none.return_value = None
        user_service.db.execute = AsyncMock(return_value=scalar_one_result)

        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.OrganizationService") as mock_org_svc,
            patch("app.services.user.get_email_service") as mock_email,
        ):
            mock_repo.has_accounts = AsyncMock(return_value=True)
            mock_repo.claim_first_account = AsyncMock(return_value=False)
            mock_repo.get_by_email = AsyncMock(return_value=None)
            mock_repo.create = AsyncMock(return_value=mock_user)
            mock_org_svc.return_value.settle_new_account = AsyncMock()
            mock_email.return_value.send_welcome = AsyncMock()

            user_in = UserCreate(
                email="new@example.com",
                password="password123",
                full_name="New User",
            )
            result = await user_service.register(user_in)

            assert result == mock_user
            mock_repo.create.assert_called_once()

    @pytest.mark.anyio
    async def test_register_duplicate_email(self, user_service: UserService, mock_user: MockUser):
        """Test registering with existing email raises AlreadyExistsError."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_email = AsyncMock(return_value=mock_user)

            user_in = UserCreate(
                email="existing@example.com",
                password="password123",
                full_name="Test",
            )

            with pytest.raises(AlreadyExistsError):
                await user_service.register(user_in)

    @pytest.mark.anyio
    async def test_authenticate_success(self, user_service: UserService, mock_user: MockUser):
        """Test successful authentication."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.verify_password", return_value=True),
        ):
            mock_repo.get_by_email = AsyncMock(return_value=mock_user)

            result = await user_service.authenticate("test@example.com", "password123")

            assert result == mock_user

    @pytest.mark.anyio
    async def test_authenticate_invalid_password(
        self, user_service: UserService, mock_user: MockUser
    ) -> None:
        """Test authentication with wrong password."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.verify_password", return_value=False),
        ):
            mock_repo.get_by_email = AsyncMock(return_value=mock_user)

            with pytest.raises(AuthenticationError) as refusal:
                await user_service.authenticate("test@example.com", "wrongpassword")
            assert refusal.value.code == "AUTHENTICATION_ERROR"
            assert refusal.value.details == {"reason": "invalid_credentials"}

    @pytest.mark.anyio
    async def test_authenticate_user_not_found(self, user_service: UserService) -> None:
        """Test authentication with non-existent user."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_email = AsyncMock(return_value=None)

            with pytest.raises(AuthenticationError) as refusal:
                await user_service.authenticate("unknown@example.com", "password")
            assert refusal.value.details == {"reason": "invalid_credentials"}

    @pytest.mark.anyio
    async def test_authenticate_inactive_user(self, user_service: UserService) -> None:
        """Test authentication with inactive user."""
        inactive_user = MockUser(is_active=False)
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.verify_password", return_value=True),
        ):
            mock_repo.get_by_email = AsyncMock(return_value=inactive_user)

            with pytest.raises(AuthenticationError) as refusal:
                await user_service.authenticate("test@example.com", "password")
            assert refusal.value.details is None

    @pytest.mark.anyio
    async def test_authenticate_runs_bcrypt_off_the_event_loop(
        self, user_service: UserService, mock_user: MockUser
    ):
        """bcrypt is ~170ms with no suspension point, so an unmetered /login flood
        saturates a worker's event loop (#947). It runs in a thread now: while it
        blocks in there, the loop keeps turning. If it ran on the loop, the poll
        below could never observe `in_bcrypt` and the test would hang.
        """
        gate = threading.Event()
        in_bcrypt = threading.Event()

        def blocking_verify(_password: str, _hash: str) -> bool:
            in_bcrypt.set()
            gate.wait(timeout=5)
            return True

        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.verify_password", blocking_verify),
        ):
            mock_repo.get_by_email = AsyncMock(return_value=mock_user)
            login = asyncio.create_task(user_service.authenticate("test@example.com", "password"))
            try:
                # Waiting off the loop, so the loop stays free to run `login` up to
                # its own bcrypt. If bcrypt ran on the loop, `login` would block it
                # here and this would only resume once bcrypt finished - by which
                # point `login` is done and the assertion below fails.
                assert await asyncio.to_thread(in_bcrypt.wait, 5) is True
                assert not login.done()
            finally:
                gate.set()
            assert await login is mock_user

    @pytest.mark.anyio
    async def test_authenticate_runs_bcrypt_even_for_an_unknown_address(
        self, user_service: UserService
    ):
        """The timing oracle: an address with no account used to skip bcrypt and be
        refused in milliseconds, where a known one took ~170ms - two orders of
        magnitude, measurable over the internet (#947). An unknown address is now
        verified against `_DUMMY_HASH`, so both refuse in the same time.
        """
        checked: list[str] = []

        def recording_verify(_password: str, stored_hash: str) -> bool:
            checked.append(stored_hash)
            return False

        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.verify_password", recording_verify),
        ):
            mock_repo.get_by_email = AsyncMock(return_value=None)

            with pytest.raises(AuthenticationError):
                await user_service.authenticate("nobody@example.com", "password")

        assert checked == [_DUMMY_HASH]

    @pytest.mark.anyio
    async def test_update_success(self, user_service: UserService, mock_user: MockUser):
        """Test updating user."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)

            user_update = UserUpdate(full_name="Updated Name")
            result = await user_service.update(mock_user.id, user_update)

            assert result == mock_user

    @pytest.mark.anyio
    async def test_update_with_password(self, user_service: UserService, mock_user: MockUser):
        """Test updating user with password change."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)

            user_update = UserUpdate(password="newpassword123")
            result = await user_service.update(mock_user.id, user_update)

            assert result == mock_user
            # Verify hashed_password was passed to update
            call_args = mock_repo.update.call_args
            assert "hashed_password" in call_args[1]["update_data"]

    @pytest.mark.anyio
    async def test_a_password_change_revokes_the_accounts_other_sessions(
        self, user_service: UserService, mock_user: MockUser
    ):
        """A changed password must not leave another browser's refresh token valid;
        the session that made the change is spared, the rest are closed (#1439)."""
        current = uuid4()
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
        ):
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock(return_value=1)

            await user_service.update(
                mock_user.id, UserUpdate(password="newpassword123"), current_session_id=current
            )

            mock_sessions.deactivate_all_user_sessions.assert_awaited_once_with(
                user_service.db, mock_user.id, except_session_id=current
            )

    @pytest.mark.anyio
    async def test_a_password_change_bumps_the_credential_version(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The bump is what a refresh racing the revocation is caught by: the token
        it would rotate carries the version from before the change (#1517)."""
        mock_user.credential_version = 3
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
        ):
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()

            await user_service.update(mock_user.id, UserUpdate(password="newpassword123"))

            assert mock_repo.update.call_args.kwargs["update_data"]["credential_version"] == 4

    @pytest.mark.anyio
    async def test_a_profile_update_without_a_password_leaves_the_version_alone(
        self, user_service: UserService, mock_user: MockUser
    ):
        """Only a password change moves the version; renaming yourself does not."""
        mock_user.credential_version = 3
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
        ):
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()

            await user_service.update(mock_user.id, UserUpdate(full_name="Renamed"))

            assert "credential_version" not in mock_repo.update.call_args.kwargs["update_data"]

    @pytest.mark.anyio
    async def test_a_profile_update_without_a_password_leaves_sessions_alone(
        self, user_service: UserService, mock_user: MockUser
    ):
        """Only a password change revokes sessions; renaming yourself does not."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
        ):
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()

            await user_service.update(mock_user.id, UserUpdate(full_name="Renamed"))

            mock_sessions.deactivate_all_user_sessions.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_password_reset_with_no_current_session_spares_none(
        self, user_service: UserService, mock_user: MockUser
    ):
        """An admin resetting another account names no session to keep, so every
        one of that account's sessions is closed - the safe reading of a change
        its holder did not make (#1439)."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
        ):
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock(return_value=2)

            await user_service.update(mock_user.id, UserUpdate(password="newpassword123"))

            mock_sessions.deactivate_all_user_sessions.assert_awaited_once_with(
                user_service.db, mock_user.id, except_session_id=None
            )

    @pytest.mark.anyio
    async def test_an_explicit_null_password_is_a_no_op_not_a_crash(
        self, user_service: UserService, mock_user: MockUser
    ):
        """`PATCH /users/{id}` (and /users/me) with `{"password": null}` reaches
        here as an explicit None that `writable` keeps - there is no `password`
        column. It must be a no-op: nothing hashed, no version bump, no session
        revoked - not `get_password_hash(None)` reaching bcrypt as a 500 (#1497)."""
        mock_user.credential_version = 3
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
        ):
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()

            await user_service.update(mock_user.id, UserUpdate(password=None, full_name="Renamed"))

            update_data = mock_repo.update.call_args.kwargs["update_data"]
            assert "password" not in update_data
            assert "hashed_password" not in update_data
            assert "credential_version" not in update_data
            assert update_data["full_name"] == "Renamed"
            mock_sessions.deactivate_all_user_sessions.assert_not_awaited()

    @pytest.mark.anyio
    async def test_change_password_proves_the_current_one_then_revokes_every_session(
        self, user_service: UserService, mock_user: MockUser
    ):
        """A signed-in change proves the old password, then revokes every session -
        the caller's own included, since the cv gate would refuse its stale token
        anyway; the route re-establishes this device at the new version (#1517)."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
            patch("app.services.user.verify_password", return_value=True),
            patch(
                "app.services.credential_revocation.CredentialRevocationService.list_for",
                AsyncMock(return_value=ActingCredentialList(items=[], total=0)),
            ),
        ):
            mock_repo.get_by_id_for_no_key_update = AsyncMock(return_value=mock_user)
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock(return_value=2)

            await user_service.change_password(
                mock_user, current_password="old-password", new_password="newpassword123"
            )

            mock_repo.get_by_id_for_no_key_update.assert_awaited_once()
            mock_sessions.deactivate_all_user_sessions.assert_awaited_once_with(
                user_service.db, mock_user.id, except_session_id=None
            )

    @pytest.mark.anyio
    async def test_change_password_verifies_the_locked_row_not_the_passed_user(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The proof is checked against the row locked for the change, not the
        request's own user object - so an overlapping change cannot slip a stale
        hash past it (#1517)."""
        locked = MockUser()
        locked.hashed_password = "the-locked-hash"
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
            patch("app.services.user.verify_password", return_value=True) as verify,
            patch(
                "app.services.credential_revocation.CredentialRevocationService.list_for",
                AsyncMock(return_value=ActingCredentialList(items=[], total=0)),
            ),
        ):
            mock_repo.get_by_id_for_no_key_update = AsyncMock(return_value=locked)
            mock_repo.get_by_id = AsyncMock(return_value=locked)
            mock_repo.update = AsyncMock(return_value=locked)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()

            await user_service.change_password(
                mock_user, current_password="old", new_password="newpassword123"
            )

            assert verify.call_args.args == ("old", "the-locked-hash")

    @pytest.mark.anyio
    async def test_change_password_refuses_a_wrong_current_password(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The proof is the whole point: a wrong current password changes nothing
        and revokes no session (#1517)."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
            patch("app.services.user.verify_password", return_value=False),
        ):
            mock_repo.get_by_id_for_no_key_update = AsyncMock(return_value=mock_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()
            with pytest.raises(AuthenticationError):
                await user_service.change_password(
                    mock_user, current_password="wrong", new_password="newpassword123"
                )
            mock_sessions.deactivate_all_user_sessions.assert_not_awaited()

    @pytest.mark.anyio
    async def test_change_password_refuses_an_account_with_no_password(
        self, user_service: UserService, mock_user: MockUser
    ):
        """An OAuth-only account has no password to prove, so there is nothing to
        change here - and bcrypt is never run against a null hash (#1517)."""
        oauth_user = MockUser()
        oauth_user.hashed_password = None
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.session_repo") as mock_sessions,
            patch("app.services.user.verify_password") as verify,
        ):
            mock_repo.get_by_id_for_no_key_update = AsyncMock(return_value=oauth_user)
            mock_sessions.deactivate_all_user_sessions = AsyncMock()
            with pytest.raises(AuthenticationError):
                await user_service.change_password(
                    mock_user, current_password="anything", new_password="newpassword123"
                )
            verify.assert_not_called()
            mock_sessions.deactivate_all_user_sessions.assert_not_awaited()

    @pytest.mark.anyio
    async def test_delete_success(self, user_service: UserService, mock_user: MockUser):
        """Test deleting user."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            # The two erasure steps of `delete` are repositories of their own:
            # the files to unlink, and the purge of what no cascade reaches.
            # `tests/integration/test_personal_data.py` is where both are tested
            # against a real database (#1421).
            patch("app.services.user.personal_data_repo") as mock_personal,
            patch("app.services.user.PersonalDataService") as mock_purge,
            patch("app.services.user.GeneratedMediaService") as mock_generated,
            patch("app.services.user.RoomService") as mock_rooms,
            _lock_phase(user_service, mock_user),
            patch.object(user_service, "_release_owned_rows", new=AsyncMock()),
        ):
            mock_personal.attachment_paths_of = AsyncMock(return_value=[])
            mock_purge.return_value.purge = AsyncMock()
            mock_generated.return_value.forget_user = AsyncMock()
            mock_rooms.return_value.leave_everywhere = AsyncMock()
            mock_repo.delete = AsyncMock(return_value=mock_user)

            result = await user_service.delete(mock_user.id)

            assert result == mock_user
            # The rooms are left before the cascade takes the memberships (#3902).
            mock_rooms.return_value.leave_everywhere.assert_awaited_once_with(mock_user.id)

    @pytest.mark.anyio
    async def test_deleting_an_account_unlinks_the_files_it_uploaded(
        self, user_service: UserService, mock_user: MockUser
    ):
        """`chat_files` cascades from `users`, so the rows naming each upload go
        and the bytes stay. The unlink is handed to the after-commit hook, not
        run inside the transaction a rollback could undo (#1421)."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.personal_data_repo") as mock_personal,
            patch("app.services.user.PersonalDataService") as mock_purge,
            patch("app.services.user.GeneratedMediaService") as mock_generated,
            patch("app.services.user.RoomService") as mock_rooms,
            patch("app.services.user.spawn_after_commit") as spawned,
            _lock_phase(user_service, mock_user),
            patch.object(user_service, "_release_owned_rows", new=AsyncMock()),
        ):
            mock_repo.delete = AsyncMock(return_value=mock_user)
            mock_personal.attachment_paths_of = AsyncMock(return_value=["chat/a/receipt.pdf"])
            mock_purge.return_value.purge = AsyncMock()
            mock_generated.return_value.forget_user = AsyncMock()
            mock_rooms.return_value.leave_everywhere = AsyncMock()

            await user_service.delete(mock_user.id)

        assert spawned.call_count == 1
        assert spawned.call_args.kwargs["name"] == "delete-account-attachments"

    @pytest.mark.anyio
    async def test_deleting_an_account_forgets_what_its_agents_generated(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The person's own conversations cascade with the account, which would leave
        their generated media conversation-less and readable by the organization.
        Forgotten after the project chats are handed to the team, so those keep
        theirs (#2310)."""
        order: list[str] = []

        async def released(*_args: object, **_kwargs: object) -> None:
            order.append("released")

        async def forgot(user_id: object) -> None:
            order.append("forgot")

        with (
            patch("app.services.user.user_repo") as mock_repo,
            patch("app.services.user.personal_data_repo") as mock_personal,
            patch("app.services.user.PersonalDataService") as mock_purge,
            patch("app.services.user.GeneratedMediaService") as mock_generated,
            patch("app.services.user.RoomService") as mock_rooms,
            _lock_phase(user_service, mock_user),
            patch.object(user_service, "_release_owned_rows", new=released),
        ):
            mock_repo.delete = AsyncMock(return_value=mock_user)
            mock_personal.attachment_paths_of = AsyncMock(return_value=[])
            mock_purge.return_value.purge = AsyncMock()
            mock_generated.return_value.forget_user = AsyncMock(side_effect=forgot)
            mock_rooms.return_value.leave_everywhere = AsyncMock()

            await user_service.delete(mock_user.id)

        mock_generated.assert_called_once_with(user_service.db)
        mock_generated.return_value.forget_user.assert_awaited_once_with(mock_user.id)
        assert order == ["released", "forgot"]

    @pytest.mark.anyio
    async def test_delete_not_found(self, user_service: UserService):
        """A missing user is refused up front, before any teardown is attempted."""
        with (
            patch.object(
                user_service,
                "_lock_account",
                new=AsyncMock(side_effect=NotFoundError(message="User not found")),
            ),
            patch.object(user_service, "_release_owned_rows", new=AsyncMock()) as released,
        ):
            with pytest.raises(NotFoundError):
                await user_service.delete(uuid4())

            released.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize("enabled", [False, True])
    async def test_calendar_preference_is_personal_and_announced_to_each_organization(
        self, user_service: UserService, enabled: bool
    ) -> None:
        assert "calendar_presence" not in UserUpdate.model_fields
        user = User(id=uuid4(), calendar_presence=not enabled)
        changed = User(id=user.id, calendar_presence=enabled)
        orgs = [uuid4(), uuid4()]
        with (
            patch.object(user_service, "get_by_id", AsyncMock(return_value=user)),
            patch("app.services.user.user_repo.update", AsyncMock(return_value=changed)) as write,
            patch(
                "app.services.user.member_repo.list_organization_ids", AsyncMock(return_value=orgs)
            ),
            patch("app.services.change_feed.announce_presence") as announce,
            patch("app.services.user.spawn_after_commit") as spawn,
        ):
            await user_service.update(user.id, CurrentUserUpdate(calendar_presence=enabled))
        assert write.await_args.kwargs["update_data"] == {"calendar_presence": enabled}
        assert [call.kwargs["organization_id"] for call in announce.call_args_list] == orgs
        for call in spawn.call_args_list:
            call.args[1].close()
        assert spawn.call_count == (0 if enabled else len(orgs))

    @pytest.mark.anyio
    async def test_repeated_calendar_saves_skip_events_and_never_limit_withdrawal(
        self, user_service: UserService
    ) -> None:
        from app.services import rate_limit

        user = User(id=uuid4(), calendar_presence=True)
        blocked = rate_limit.Decision(allowed=False, retry_after_seconds=60)
        with (
            patch.object(user_service, "get_by_id", AsyncMock(return_value=user)) as fetch,
            patch("app.services.user.user_repo.update", AsyncMock(return_value=user)) as write,
            patch(
                "app.services.user.member_repo.list_organization_ids", AsyncMock(return_value=[])
            ) as orgs,
            patch.object(rate_limit, "consume_floored", AsyncMock(return_value=blocked)) as consume,
        ):
            assert (
                await user_service.update(user.id, CurrentUserUpdate(calendar_presence=True))
                is user
            )
            fetch.assert_awaited_once_with(user.id, for_update=True)
            write.assert_not_awaited()
            await user_service.update(
                user.id, CurrentUserUpdate(calendar_presence=True, full_name="Anna")
            )
            assert write.await_args.kwargs["update_data"] == {"full_name": "Anna"}
            orgs.assert_not_awaited()
            await user_service.update(user.id, CurrentUserUpdate(calendar_presence=False))
            assert write.await_args.kwargs["update_data"] == {"calendar_presence": False}
            consume.assert_not_awaited()
            user.calendar_presence = False
            with pytest.raises(RateLimitError):
                await user_service.update(user.id, CurrentUserUpdate(calendar_presence=True))
            assert write.await_count == 2

    @pytest.mark.anyio
    async def test_an_admin_cannot_suspend_their_own_account(self, user_service: UserService):
        """is_active is enforced on the next request, so this signs the admin out
        of a deployment they administer - refused before the repo is touched (#941)."""
        me = uuid4()
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.update = AsyncMock()

            with pytest.raises(AuthorizationError):
                await user_service.admin_update(me, UserUpdate(is_active=False), acting_admin_id=me)

            mock_repo.update.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_app_admin_cannot_suspend_themselves_through_the_self_route(
        self, user_service: UserService
    ):
        """`/users/me` reaches the same `is_active` column as the admin route, so
        without the same guard it is the way around #941 - an app admin suspends
        themselves and the next request signs them out."""
        me = MagicMock(id=uuid4(), is_app_admin=True)
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.update = AsyncMock()

            with pytest.raises(AuthorizationError):
                await user_service.update_current(me, UserUpdate(is_active=False))

            mock_repo.update.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_non_admin_may_deactivate_their_own_account_through_the_self_route(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The guard is the app admin's alone - a member deactivating their own
        row only affects themselves, and an admin can restore it."""
        mock_user.is_app_admin = False
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)

            await user_service.update_current(mock_user, UserUpdate(is_active=False))

            mock_repo.update.assert_awaited_once()

    @pytest.mark.anyio
    async def test_self_update_refuses_a_password(
        self, user_service: UserService, mock_user: MockUser
    ):
        """`/users/me` proves no current password, so honouring one would be the
        bypass `/auth/password/change` exists to close - it is refused, and the
        hash is never touched (#1517)."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.update = AsyncMock()
            with pytest.raises(BadRequestError):
                await user_service.update_current(mock_user, UserUpdate(password="newpassword123"))
            mock_repo.update.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_admin_may_suspend_another_user(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The refusal is about your own row, not about suspension."""
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.get_by_id = AsyncMock(return_value=mock_user)
            mock_repo.update = AsyncMock(return_value=mock_user)
            # Taken before the row is written, in the order `admin_delete` takes
            # it - see the method's own note on why it is FOR UPDATE (#1763).
            mock_repo.app_admin_ids_for_update = AsyncMock(return_value=[])

            await user_service.admin_update(
                mock_user.id, UserUpdate(is_active=False), acting_admin_id=uuid4()
            )

            mock_repo.app_admin_ids_for_update.assert_awaited_once()
            mock_repo.update.assert_awaited_once()

    @pytest.mark.anyio
    async def test_an_admin_cannot_delete_their_own_account(self, user_service: UserService):
        """Deleting your own row takes administration with it on a single-admin
        install; because is_app_admin cannot be cleared over the API, refusing this
        is what keeps the last admin from being removed (#941)."""
        me = uuid4()
        with patch("app.services.user.user_repo") as mock_repo:
            mock_repo.delete = AsyncMock()

            with pytest.raises(AuthorizationError):
                await user_service.admin_delete(me, acting_admin_id=me)

            mock_repo.delete.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize("admin", [False, True])
    async def test_self_deletion_requires_proof_and_preserves_admins(
        self, user_service: UserService, admin: bool
    ):
        user = User(id=uuid4(), email="self-delete@example.com", is_app_admin=admin)
        locked = _LockedAccount(user=user, heirs=frozenset(), app_admins=())
        verify = AsyncMock()
        with (
            patch.object(user_service, "_lock_account", new=AsyncMock(return_value=locked)),
            patch.object(user_service, "_delete_locked", new=AsyncMock()) as erase,
        ):
            if admin:
                with pytest.raises(AuthorizationError):
                    await user_service.delete_own(user.id, verify_sign_in=verify)
                verify.assert_not_awaited()
                erase.assert_not_awaited()
            else:
                verify.side_effect = AuthorizationError(message="Sign in to do this")
                with pytest.raises(AuthorizationError):
                    await user_service.delete_own(user.id, verify_sign_in=verify)
                erase.assert_not_awaited()

                verify.reset_mock(side_effect=True)
                await user_service.delete_own(user.id, verify_sign_in=verify)
                verify.assert_awaited_once()
                erase.assert_awaited_once_with(locked)

    @pytest.mark.anyio
    async def test_an_admin_may_delete_another_user(
        self, user_service: UserService, mock_user: MockUser
    ):
        with (
            patch("app.services.user.user_repo") as mock_repo,
            # The two erasure steps of `delete` are repositories of their own:
            # the files to unlink, and the purge of what no cascade reaches.
            # `tests/integration/test_personal_data.py` is where both are tested
            # against a real database (#1421).
            patch("app.services.user.personal_data_repo") as mock_personal,
            patch("app.services.user.PersonalDataService") as mock_purge,
            patch("app.services.user.GeneratedMediaService") as mock_generated,
            patch("app.services.user.RoomService") as mock_rooms,
            _lock_phase(user_service, mock_user, app_admins=(uuid4(), uuid4())),
            patch.object(user_service, "_release_owned_rows", new=AsyncMock()),
        ):
            mock_personal.attachment_paths_of = AsyncMock(return_value=[])
            mock_purge.return_value.purge = AsyncMock()
            mock_generated.return_value.forget_user = AsyncMock()
            mock_rooms.return_value.leave_everywhere = AsyncMock()
            mock_repo.delete = AsyncMock(return_value=mock_user)

            await user_service.admin_delete(mock_user.id, acting_admin_id=uuid4())

            mock_repo.delete.assert_awaited_once()

    @pytest.mark.anyio
    async def test_the_last_app_admin_cannot_be_deleted_by_another_one(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The not-self check states a lockout invariant and only held for one
        request at a time: A and B deleting each other both passed it, locked
        different rows and both committed (#1208). The check is on the set now, so
        whichever request re-reads it after the other commits is refused."""
        with (
            patch("app.services.user.user_repo") as mock_repo,
            _lock_phase(user_service, mock_user, app_admins=(mock_user.id,)),
            patch.object(user_service, "_release_owned_rows", new=AsyncMock()),
        ):
            mock_repo.delete = AsyncMock()

            with pytest.raises(AuthorizationError):
                await user_service.admin_delete(mock_user.id, acting_admin_id=uuid4())

            mock_repo.delete.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_ordinary_user_is_deletable_when_one_admin_is_left(
        self, user_service: UserService, mock_user: MockUser
    ):
        """The refusal is about the *set*, not about how small it is: a lone
        administrator deleting somebody else is the ordinary case."""
        lone_admin = uuid4()
        with (
            patch("app.services.user.user_repo") as mock_repo,
            # The two erasure steps of `delete` are repositories of their own:
            # the files to unlink, and the purge of what no cascade reaches.
            # `tests/integration/test_personal_data.py` is where both are tested
            # against a real database (#1421).
            patch("app.services.user.personal_data_repo") as mock_personal,
            patch("app.services.user.PersonalDataService") as mock_purge,
            patch("app.services.user.GeneratedMediaService") as mock_generated,
            patch("app.services.user.RoomService") as mock_rooms,
            _lock_phase(user_service, mock_user, app_admins=(lone_admin,)),
            patch.object(user_service, "_release_owned_rows", new=AsyncMock()),
        ):
            mock_personal.attachment_paths_of = AsyncMock(return_value=[])
            mock_purge.return_value.purge = AsyncMock()
            mock_generated.return_value.forget_user = AsyncMock()
            mock_rooms.return_value.leave_everywhere = AsyncMock()
            mock_repo.delete = AsyncMock(return_value=mock_user)

            await user_service.admin_delete(mock_user.id, acting_admin_id=lone_admin)

            mock_repo.delete.assert_awaited_once()


@pytest.fixture(autouse=True)
def discard_welcome_task(monkeypatch: pytest.MonkeyPatch) -> None:
    from collections.abc import Coroutine

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.background import spawn_after_commit

    def defer(session: AsyncSession, coro: Coroutine[object, object, object], *, name: str) -> None:
        if name == "welcome-email":
            coro.close()
        else:
            spawn_after_commit(session, coro, name=name)

    monkeypatch.setattr("app.services.user.spawn_after_commit", defer)


@pytest.fixture(autouse=True)
def no_subscription_memberships(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.subscription_accounts.member_repo.list_organization_ids",
        AsyncMock(return_value=[]),
    )
