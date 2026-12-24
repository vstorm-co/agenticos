"""0507, 0511 and 0512 against rows that are already there.

A draft saved on the new version names an approval reviewer even when it has none,
and the older code refuses a field it does not know: the downgrade takes the empty
one out and refuses where one was chosen. 0511 says how far a room was read from
when it was last read, for the rooms of before.
"""

import json
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text

from app.core.config import settings

pytestmark = pytest.mark.anyio

MIGRATION_DATABASE = f"agenticos_room_read_mig_test_p{os.getpid()}"
_MAINTENANCE_DATABASE = "postgres"
_BASE_REVISION = "0506_workspace_file_digests"
_TARGET_REVISION = "0512_chat_source_rooms"


def _url(database: str) -> str:
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


def _env() -> dict[str, str]:
    return {**os.environ, "POSTGRES_DB": MIGRATION_DATABASE}


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        capture_output=True,
        text=True,
        cwd=".",
        env=_env(),
        timeout=120,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr}"
    return result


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


@pytest.fixture(scope="module", autouse=True)
def migration_database() -> Iterator[None]:
    maintenance = _url(_MAINTENANCE_DATABASE)
    if not _server_reachable(maintenance):
        if os.getenv("CI"):
            raise RuntimeError(
                f"No database reachable at {maintenance} but CI is set - refusing to skip."
            )
        pytest.skip("No database reachable - start one with `make docker-db`")

    drop = f'DROP DATABASE IF EXISTS "{MIGRATION_DATABASE}" WITH (FORCE)'
    _outside_a_transaction(maintenance, drop)
    _outside_a_transaction(maintenance, f'CREATE DATABASE "{MIGRATION_DATABASE}"')
    try:
        yield
    finally:
        _outside_a_transaction(maintenance, drop)


def _run(statement: str, **values: object) -> list[object]:
    engine = create_engine(_url(MIGRATION_DATABASE), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            result = connection.execute(text(statement), values)
            return list(result.scalars()) if result.returns_rows else []
    finally:
        engine.dispose()


def test_rooms_keep_what_was_read_and_drafts_survive_going_back() -> None:
    user, org, agent, room = (uuid.uuid4() for _ in range(4))
    _alembic("upgrade", "0510_call_notes_author")
    _run(
        "INSERT INTO users (id, email, is_active, is_app_admin) VALUES (:id, :email, true, false)",
        id=user,
        email=f"{user.hex}@example.com",
    )
    _run(
        "INSERT INTO organizations (id, name, slug, created_by_user_id, is_personal,"
        " chat_may_waive_approvals) VALUES (:id, 'Acme', :slug, :owner, false, false)",
        id=org,
        slug=f"acme-{org.hex[:8]}",
        owner=user,
    )
    _run(
        "INSERT INTO agents (id, organization_id, slug, name, visibility, status, draft_spec)"
        " VALUES (:id, :org, 'scout', 'Scout', 'org', 'draft', CAST(:spec AS jsonb))",
        id=agent,
        org=org,
        spec=json.dumps({"name": "Scout", "approval_reviewer": None}),
    )
    _run(
        "INSERT INTO conversations (id, organization_id, kind, title, visibility, is_archived)"
        " VALUES (:id, :org, 'room', 'Launch', 'private', false)",
        id=room,
        org=org,
    )
    for ordinal, at in ((1, "2026-12-01"), (2, "2026-12-03")):
        _run(
            "INSERT INTO messages (id, conversation_id, role, content, ordinal, created_at)"
            " VALUES (:id, :room, 'user', 'x', :ordinal, CAST(:at AS timestamptz))",
            id=uuid.uuid4(),
            room=room,
            ordinal=ordinal,
            at=at,
        )
    _run(
        "INSERT INTO conversation_reads (user_id, conversation_id, read_at)"
        " VALUES (:user, :room, '2026-12-02')",
        user=user,
        room=room,
    )

    chat = uuid.uuid4()
    _run(
        "INSERT INTO conversations (id, organization_id, kind, title, is_archived)"
        " VALUES (:id, :org, 'chat', 'Quote it', false)",
        id=chat,
        org=org,
    )
    for _ in range(2):
        _run(
            "INSERT INTO agent_runs (id, organization_id, agent_id, conversation_id, surface,"
            " status, started_at, input_tokens, output_tokens, cost_usd, cost_is_partial,"
            " source_room_ids)"
            " VALUES (:id, :org, :agent, :chat, 'trigger', 'completed', now(), 0, 0, 0, false,"
            " CAST(:rooms AS uuid[]))",
            id=uuid.uuid4(),
            org=org,
            agent=agent,
            chat=chat,
            rooms=[room],
        )

    _alembic("upgrade", _TARGET_REVISION)
    kept = "SELECT source_room_ids FROM conversations ORDER BY kind"
    assert _run(kept) == [[room], None]
    assert _run("SELECT read_ordinal FROM conversation_reads") == [1]

    _run("UPDATE agents SET draft_spec = jsonb_set(draft_spec, '{approval_reviewer}', '{}'::jsonb)")
    with pytest.raises(AssertionError, match="approval reviewer"):
        _alembic("downgrade", _BASE_REVISION)
    _run(
        "UPDATE agents SET draft_spec = jsonb_set(draft_spec, '{approval_reviewer}', 'null'::jsonb)"
    )
    _alembic("downgrade", _BASE_REVISION)
    assert _run("SELECT draft_spec FROM agents") == [{"name": "Scout"}]
