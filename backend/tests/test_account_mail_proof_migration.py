"""`0409_account_mail_proof` confirms an existing address only from evidence already held.

Each kind of evidence confirms the account it belongs to, and nothing else does:
an address merely typed at registration, a sign-in that proved another address,
an invitation addressed elsewhere and a change to an earlier address all leave it
unconfirmed. Run against a scratch database holding just the tables the backfill
reads.
"""

import importlib.util
import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings

pytestmark = pytest.mark.security

SCRATCH_DATABASE = f"agenticos_account_mail_proof_test_p{os.getpid()}"
_MIGRATION = Path(__file__).parents[1] / "alembic" / "versions" / "0409_account_mail_proof.py"
_TABLES = (
    "CREATE TABLE users (id uuid PRIMARY KEY, email varchar(255) NOT NULL, "
    "oauth_provider varchar(50), hashed_password varchar(255))",
    "CREATE TABLE sessions (id uuid PRIMARY KEY, user_id uuid NOT NULL, proved_email varchar(255))",
    "CREATE TABLE invitations (id uuid PRIMARY KEY, email varchar(255), accepted_by_user_id uuid)",
    "CREATE TABLE app_admin_audit_logs (id uuid PRIMARY KEY, action varchar(100) NOT NULL, "
    "target_id varchar(36), details jsonb)",
)


def _url(database: str) -> str:
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


def _outside_a_transaction(url: str, statement: str) -> None:
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(statement)
    finally:
        engine.dispose()


def _server_reachable(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect():
            return True
    except Exception:
        return False
    finally:
        engine.dispose()


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("account_mail_proof_migration", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def engine() -> Iterator[Engine]:
    maintenance = _url("postgres")
    if not _server_reachable(maintenance):
        pytest.skip("No database reachable - start one with `make docker-db`")
    drop = f'DROP DATABASE IF EXISTS "{SCRATCH_DATABASE}" WITH (FORCE)'
    _outside_a_transaction(maintenance, drop)
    _outside_a_transaction(maintenance, f'CREATE DATABASE "{SCRATCH_DATABASE}"')
    scratch = create_engine(_url(SCRATCH_DATABASE))
    try:
        with scratch.begin() as connection:
            for table in _TABLES:
                connection.execute(text(table))
        yield scratch
    finally:
        scratch.dispose()
        _outside_a_transaction(maintenance, drop)


def _account(
    connection: Connection, *, provider: str | None = None, password: str | None = None
) -> tuple[uuid.UUID, str]:
    user_id = uuid.uuid4()
    email = f"{user_id.hex}@acme.com"
    connection.execute(
        text("INSERT INTO users VALUES (:id, :email, :provider, :password)"),
        {"id": user_id, "email": email, "provider": provider, "password": password},
    )
    return user_id, email


def _confirmed(connection: Connection) -> set[uuid.UUID]:
    rows = connection.execute(text("SELECT id FROM users WHERE email_verified_at IS NOT NULL"))
    return {row.id for row in rows}


def test_each_kind_of_evidence_confirms_its_own_account_and_nothing_else(
    engine: Engine,
) -> None:
    with engine.begin() as connection:
        provider, _ = _account(connection, provider="google")
        signed_in, signed_in_email = _account(connection)
        invited, invited_email = _account(connection)
        moved, moved_email = _account(connection)
        typed, _ = _account(connection)
        elsewhere, _ = _account(connection)
        statements = (
            ("INSERT INTO sessions VALUES (:id, :user, :email)", signed_in, signed_in_email),
            ("INSERT INTO sessions VALUES (:id, :user, :email)", elsewhere, "old@acme.com"),
            ("INSERT INTO invitations VALUES (:id, :email, :user)", invited, invited_email),
            ("INSERT INTO invitations VALUES (:id, :email, :user)", elsewhere, "x@acme.com"),
        )
        for statement, user, email in statements:
            connection.execute(
                text(statement), {"id": uuid.uuid4(), "user": user, "email": email.upper()}
            )
        for user, email in ((moved, moved_email), (elsewhere, "earlier@acme.com")):
            connection.execute(
                text(
                    "INSERT INTO app_admin_audit_logs VALUES "
                    "(:id, 'user.email_changed', :target, CAST(:details AS jsonb))"
                ),
                {"id": uuid.uuid4(), "target": str(user), "details": json.dumps({"email": email})},
            )
        with Operations.context(MigrationContext.configure(connection)):
            _migration().upgrade()

        assert _confirmed(connection) == {provider, signed_in, invited, moved}
        assert typed not in _confirmed(connection)


def test_an_account_with_a_password_and_a_provider_stays_unconfirmed(engine: Engine) -> None:
    """A provider once attached itself to any password account with the same address."""
    with engine.begin() as connection:
        mixed, mixed_email = _account(connection, provider="google", password="hash")
        connection.execute(
            text("INSERT INTO sessions VALUES (:id, :user, :email)"),
            {"id": uuid.uuid4(), "user": mixed, "email": mixed_email},
        )
        password_only, _ = _account(connection, password="hash")
        provider_only, _ = _account(connection, provider="google")
        with Operations.context(MigrationContext.configure(connection)):
            _migration().upgrade()

        assert _confirmed(connection) == {provider_only}
        assert {mixed, password_only}.isdisjoint(_confirmed(connection))


def test_downgrade_drops_the_column(engine: Engine) -> None:
    with engine.begin() as connection:
        _account(connection, provider="google")
        with Operations.context(MigrationContext.configure(connection)):
            _migration().upgrade()
            _migration().downgrade()
        columns = {
            row.column_name
            for row in connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'"
                )
            )
        }

    assert columns == {"id", "email", "oauth_provider", "hashed_password"}


def test_pending_invitation_is_nullable_referential_context_not_a_token(engine: Engine) -> None:
    with engine.begin() as connection:
        user_id, _ = _account(connection)
        invite_id = uuid.uuid4()
        connection.execute(text("INSERT INTO invitations (id) VALUES (:id)"), {"id": invite_id})
        with Operations.context(MigrationContext.configure(connection)):
            _migration().upgrade()
        read = text("SELECT pending_registration_invitation_id FROM users WHERE id=:id")
        assert connection.scalar(read, {"id": user_id}) is None
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                text("UPDATE users SET pending_registration_invitation_id=:invite WHERE id=:user"),
                {"invite": uuid.uuid4(), "user": user_id},
            )
        connection.execute(
            text("UPDATE users SET pending_registration_invitation_id=:invite WHERE id=:user"),
            {"invite": invite_id, "user": user_id},
        )
        assert connection.scalar(read, {"id": user_id}) == invite_id
        connection.execute(text("DELETE FROM invitations WHERE id=:id"), {"id": invite_id})
        assert connection.scalar(read, {"id": user_id}) is None
