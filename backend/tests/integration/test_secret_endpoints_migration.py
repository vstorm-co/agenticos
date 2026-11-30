"""The 0393 revision, run on keys that are already paired with addresses.

`tests/test_migrations.py` runs the chain on an empty database, where no key is
paired with anything. This writes the pairings the code before the revision
allowed - a model profile on a gateway, a sandbox service, a collection's
embedding endpoint, an external agent - upgrades, and asserts each key is stored
for exactly the base URLs it was already sent to, so nothing that runs today
stops; then downgrades and asserts the column is gone.

It owns a database of its own - created here, dropped when the module is done -
for the reason `test_migrations.py` does.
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

pytestmark = [pytest.mark.anyio, pytest.mark.security]

MIGRATION_DATABASE = f"agenticos_secret_endpoints_mig_test_p{os.getpid()}"
_MAINTENANCE_DATABASE = "postgres"
_BEFORE = "0392_mcp_app_approvals"
_REVISION = "0393_secret_endpoints"


def _url(database: str) -> str:
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


def _alembic(*args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        capture_output=True,
        text=True,
        cwd=".",
        env={**os.environ, "POSTGRES_DB": MIGRATION_DATABASE},
        timeout=120,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr}"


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


def _key(conn, org: uuid.UUID, name: str) -> uuid.UUID:
    secret = uuid.uuid4()
    conn.execute(
        text(
            "INSERT INTO organization_secrets (id, organization_id, name, kind, purpose, "
            "visibility, sealed_secret, hint, key_version, authorization_generation) "
            "VALUES (:id, :org, :name, 'api_key', 'openai', 'org', 'sealed', 'abcd', 1, :gen)"
        ),
        {"id": secret, "org": org, "name": name, "gen": uuid.uuid4()},
    )
    return secret


def _write_pairings() -> dict[str, uuid.UUID]:
    """Keys paired with addresses, and one paired with none, as rows held before 0393."""
    user, org = uuid.uuid4(), uuid.uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_app_admin) "
                    "VALUES (:id, 'owner@example.com', true, false)"
                ),
                {"id": user},
            )
            conn.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) "
                    "VALUES (:id, 'Acme', 'acme', false, :user)"
                ),
                {"id": org, "user": user},
            )
            keys = {
                name: _key(conn, org, name)
                for name in (
                    "gateway",
                    "sandbox",
                    "embedding",
                    "agent",
                    "coding",
                    "browser",
                    "desktop",
                    "e2b",
                    "connection",
                    "unpaired",
                )
            }
            for number, base_url in enumerate(
                [
                    "https://gateway.example.com/v1/acct-1?trace=1#top",
                    "https://gateway.example.com/v1/acct-1",
                    None,
                ]
            ):
                conn.execute(
                    text(
                        "INSERT INTO model_profiles (id, organization_id, label, provider, model, "
                        "secret_id, base_url) VALUES (:id, :org, :label, 'openai', 'gpt-4.1', "
                        ":key, :url)"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "org": org,
                        "label": f"Model {number}",
                        "key": keys["gateway"],
                        "url": base_url,
                    },
                )
            conn.execute(
                text(
                    "INSERT INTO sandbox_connections (id, organization_id, name, kind, base_url, "
                    "secret_id, is_default, is_active) VALUES (:id, :org, 'Remote', 'docker', "
                    "'http://sandbox.example.com:8080', :key, true, true)"
                ),
                {"id": uuid.uuid4(), "org": org, "key": keys["sandbox"]},
            )
            conn.execute(
                text(
                    "INSERT INTO knowledge_bases (id, organization_id, name, collection_name, "
                    "scope, visibility, is_default, embedding_model, embedding_dim, "
                    "embedding_base_url, embedding_secret_id) VALUES (:id, :org, 'Docs', "
                    "'docs', 'org', 'org', false, 'text-embedding-3-small', 1536, "
                    "'https://embeddings.example.com/api/v1', :key)"
                ),
                {"id": uuid.uuid4(), "org": org, "key": keys["embedding"]},
            )
            conn.execute(
                text(
                    "INSERT INTO external_agents (id, organization_id, name, slug, description, "
                    "card_url, endpoint_url, card, secret_id) VALUES (:id, :org, 'Partner', "
                    "'partner', '', 'https://partner.example.com/.well-known/agent.json', "
                    "'https://partner.example.com/a2a', '{}', :key)"
                ),
                {"id": uuid.uuid4(), "org": org, "key": keys["agent"]},
            )
            conn.execute(
                text(
                    "INSERT INTO service_connections (id, organization_id, kind, provider, name, "
                    "base_url, secret_id, requires_key, is_active) VALUES (:id, :org, "
                    "'embedding', 'openai_compatible', 'Gateway', "
                    "'https://embed.example.com/v1', :key, true, true)"
                ),
                {"id": uuid.uuid4(), "org": org, "key": keys["connection"]},
            )
            # A draft binding the coding agent to a gateway and computer use to a
            # daemon, and an inline delegate whose browser reaches a hosted service.
            # An E2B desktop sends its key to E2B, never to a leftover daemon_url.
            draft = {
                "name": "Coder",
                "capabilities": [
                    {
                        "id": "coding_agent",
                        "secret_id": str(keys["coding"]),
                        "config": {
                            "harness": "claude_code",
                            "base_url": "https://gw.example.com/api",
                        },
                    },
                    {
                        "id": "computer_use",
                        "secret_id": str(keys["desktop"]),
                        "config": {"desktop": "daemon", "daemon_url": "http://desk.example:7000"},
                    },
                    {
                        "id": "computer_use",
                        "secret_id": str(keys["e2b"]),
                        "config": {"desktop": "e2b", "daemon_url": "http://left.over:7000"},
                    },
                ],
                "subagents": [
                    {
                        "spec": {
                            "capabilities": [
                                {
                                    "id": "browser_use",
                                    "secret_id": str(keys["browser"]),
                                    "config": {
                                        "connection": "hosted",
                                        "hosted_url": "wss://browser.example.com?token=x",
                                        "proxy_url": "http://left.over:8080",
                                    },
                                }
                            ]
                        }
                    }
                ],
            }
            conn.execute(
                text(
                    "INSERT INTO agents (id, organization_id, visibility, slug, name, status, "
                    "draft_spec) VALUES (:id, :org, 'org', 'coder', 'Coder', 'draft', "
                    "CAST(:spec AS jsonb))"
                ),
                {"id": uuid.uuid4(), "org": org, "spec": json.dumps(draft)},
            )
    finally:
        engine.dispose()
    return keys


def _stored(keys: dict[str, uuid.UUID]) -> dict[str, list[str]]:
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, endpoints::text FROM organization_secrets")).all()
    finally:
        engine.dispose()
    by_id = {secret_id: json.loads(endpoints) for secret_id, endpoints in rows}
    return {name: by_id[secret_id] for name, secret_id in keys.items()}


def _columns() -> set[str]:
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as conn:
            return set(
                conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'organization_secrets'"
                    )
                ).scalars()
            )
    finally:
        engine.dispose()


def test_every_key_keeps_the_addresses_it_was_already_sent_to() -> None:
    _alembic("upgrade", _BEFORE)
    keys = _write_pairings()

    _alembic("upgrade", _REVISION)

    assert _stored(keys) == {
        "gateway": ["https://gateway.example.com/v1/acct-1"],
        "sandbox": ["http://sandbox.example.com:8080"],
        "embedding": ["https://embeddings.example.com/api/v1"],
        "agent": ["https://partner.example.com/a2a"],
        "coding": ["https://gw.example.com/api"],
        "browser": ["wss://browser.example.com"],
        "desktop": ["http://desk.example:7000"],
        "e2b": [],
        "connection": ["https://embed.example.com/v1"],
        "unpaired": [],
    }

    _alembic("downgrade", _BEFORE)

    assert "endpoints" not in _columns()
