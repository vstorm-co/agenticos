"""The 0397 revision, run on keys that are already paired with addresses.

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

from app.agents.spec import AgentSpec
from app.core.config import settings

pytestmark = [pytest.mark.anyio, pytest.mark.security]

MIGRATION_DATABASE = f"agenticos_secret_endpoints_mig_test_p{os.getpid()}"
_MAINTENANCE_DATABASE = "postgres"
_BEFORE = "0396_mfa_attempt_budgets"
_REVISION = "0397_secret_endpoints"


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
    """Keys paired with addresses, and one paired with none, as rows held before 0397."""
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


def _write_preserved_state(keys: dict[str, uuid.UUID]) -> None:
    """Existing security authority and both spec formats outlive endpoint migration."""
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as conn:
            user = conn.execute(
                text("SELECT id FROM users WHERE email = 'owner@example.com'")
            ).scalar_one()
            org = conn.execute(
                text("SELECT id FROM organizations WHERE slug = 'acme'")
            ).scalar_one()
            agent = conn.execute(text("SELECT id FROM agents WHERE slug = 'coder'")).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO resource_grants (id, organization_id, subject_user_id, "
                    "resource_type, resource_id, level) VALUES (:id, :org, :user, "
                    "'agent', :agent, 'use_only')"
                ),
                {"id": uuid.uuid4(), "org": org, "user": user, "agent": agent},
            )
            conn.execute(
                text(
                    "INSERT INTO user_mfa_attempts (user_id, totp_failures, recovery_failures, "
                    "totp_locked_at) VALUES (:user, 100, 7, '2026-11-30T00:00:00+00:00')"
                ),
                {"user": user},
            )
            for version in (15, 16):
                spec = {
                    "spec_version": version,
                    "name": f"Stored {version}",
                    "capabilities": [
                        {
                            "id": "coding_agent",
                            "secret_id": str(keys["coding"]),
                            "config": {
                                "harness": "claude_code",
                                "base_url": f"https://draft-{version}.example.com/api",
                            },
                        }
                    ],
                    "mcp_servers": [
                        {"account": "organization", "connection_id": str(uuid.uuid4())}
                    ],
                }
                agent_id = uuid.uuid4()
                params = {
                    "id": agent_id,
                    "org": org,
                    "slug": f"stored-{version}",
                    "spec": json.dumps(spec),
                }
                conn.execute(
                    text(
                        "INSERT INTO agents (id, organization_id, visibility, slug, name, status, "
                        "draft_spec) VALUES (:id, :org, 'org', :slug, :slug, 'published', CAST(:spec AS jsonb))"
                    ),
                    params,
                )
                published_spec = {
                    **spec,
                    "capabilities": [
                        {
                            "id": "coding_agent",
                            "secret_id": str(keys["coding"]),
                            "config": {
                                "harness": "claude_code",
                                "base_url": f"https://published-{version}.example.com/api",
                            },
                        }
                    ],
                }
                conn.execute(
                    text(
                        "INSERT INTO agent_versions (id, agent_id, organization_id, version, spec) "
                        "VALUES (:version_id, :id, :org, 1, CAST(:spec AS jsonb))"
                    ),
                    {**params, "version_id": uuid.uuid4(), "spec": json.dumps(published_spec)},
                )
    finally:
        engine.dispose()


def _preserved_state() -> dict[str, list[str]]:
    """Compare complete stored rows, including spent attempts and chat-only grants."""
    queries = {
        "drafts": "SELECT jsonb_build_array(id, draft_spec)::text FROM agents ORDER BY id",
        "versions": "SELECT jsonb_build_array(id, spec)::text FROM agent_versions ORDER BY id",
        "grants": "SELECT to_jsonb(resource_grants)::text FROM resource_grants ORDER BY id",
        "mfa": "SELECT to_jsonb(user_mfa_attempts)::text FROM user_mfa_attempts ORDER BY user_id",
    }
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as conn:
            return {
                name: [str(row) for row in conn.execute(text(query)).scalars()]
                for name, query in queries.items()
            }
    finally:
        engine.dispose()


def _write_other_organization_references(keys: dict[str, uuid.UUID]) -> None:
    """Incomplete references never authorize changes to another organization's key."""
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as conn:
            user = conn.execute(
                text("SELECT id FROM users WHERE email = 'owner@example.com'")
            ).scalar_one()
            owner_org = conn.execute(
                text("SELECT id FROM organizations WHERE slug = 'acme'")
            ).scalar_one()
            other_org, agent = uuid.uuid4(), uuid.uuid4()
            conn.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, is_personal, created_by_user_id) "
                    "VALUES (:id, 'Other', 'other', false, :user)"
                ),
                {"id": other_org, "user": user},
            )
            spec = {
                "name": "Incomplete",
                "capabilities": [
                    {
                        "id": "coding_agent",
                        "secret_id": str(keys["coding"]),
                        "config": {"base_url": "https://other.example.test/coding"},
                    },
                    {
                        "id": "computer_use",
                        "secret_id": str(keys["desktop"]),
                        "config": {
                            "desktop": "daemon",
                            "daemon_url": "https://other.example.test/desktop",
                        },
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
                                        "connection": "proxy",
                                        "proxy_url": "https://other.example.test/browser",
                                    },
                                }
                            ]
                        }
                    }
                ],
            }
            conn.execute(
                text(
                    "INSERT INTO agents (id, organization_id, visibility, slug, name, status, draft_spec) "
                    "VALUES (:id, :org, 'org', 'incomplete', 'Incomplete', 'draft', CAST(:spec AS jsonb))"
                ),
                {"id": agent, "org": other_org, "spec": json.dumps(spec)},
            )
            # A version must agree with its owning agent, not merely claim the key's organization.
            for version, organization in enumerate((other_org, owner_org), start=1):
                conn.execute(
                    text(
                        "INSERT INTO agent_versions (id, agent_id, organization_id, version, spec) "
                        "VALUES (:id, :agent, :org, :version, CAST(:spec AS jsonb))"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "agent": agent,
                        "org": organization,
                        "version": version,
                        "spec": json.dumps(spec),
                    },
                )
            for statement in (
                "INSERT INTO model_profiles (id, organization_id, secret_id, label, provider, model, base_url) "
                "SELECT :id, :org, secret_id, 'Other model', provider, model, :url FROM model_profiles "
                "WHERE organization_id = :owner AND secret_id IS NOT NULL LIMIT 1",
                "INSERT INTO sandbox_connections (id, organization_id, secret_id, name, kind, base_url, "
                "is_default, is_active) SELECT :id, :org, secret_id, 'Other sandbox', kind, :url, false, true "
                "FROM sandbox_connections WHERE organization_id = :owner AND secret_id IS NOT NULL LIMIT 1",
                "INSERT INTO external_agents (id, organization_id, secret_id, name, slug, description, "
                "card_url, endpoint_url, card) SELECT :id, :org, secret_id, 'Other external', 'other-external', "
                "description, card_url, :url, card FROM external_agents "
                "WHERE organization_id = :owner AND secret_id IS NOT NULL LIMIT 1",
                "INSERT INTO service_connections (id, organization_id, secret_id, kind, provider, name, "
                "base_url, requires_key, is_active) SELECT :id, :org, secret_id, kind, provider, "
                "'Other connection', :url, true, true FROM service_connections "
                "WHERE organization_id = :owner AND secret_id IS NOT NULL LIMIT 1",
            ):
                conn.execute(
                    text(statement),
                    {
                        "id": uuid.uuid4(),
                        "org": other_org,
                        "owner": owner_org,
                        "url": "https://other.example.test/service",
                    },
                )
            conn.execute(
                text(
                    "INSERT INTO knowledge_bases (id, organization_id, name, collection_name, scope, "
                    "visibility, is_default, embedding_model, embedding_dim, embedding_base_url, embedding_secret_id) "
                    "SELECT :id, :org, 'Other docs', 'other-docs', scope, visibility, false, "
                    "embedding_model, embedding_dim, :url, embedding_secret_id FROM knowledge_bases "
                    "WHERE organization_id = :owner LIMIT 1"
                ),
                {
                    "id": uuid.uuid4(),
                    "org": other_org,
                    "owner": owner_org,
                    "url": "https://other.example.test/embedding",
                },
            )
    finally:
        engine.dispose()


def _assert_stored_approval_semantics() -> None:
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT draft_spec::text FROM agents WHERE slug IN ('stored-15', 'stored-16') "
                    "UNION ALL SELECT v.spec::text FROM agent_versions v JOIN agents a ON a.id = v.agent_id "
                    "WHERE a.slug IN ('stored-15', 'stored-16')"
                )
            ).scalars()
            specs = [AgentSpec.model_validate_json(str(raw)) for raw in rows]
    finally:
        engine.dispose()
    assert len(specs) == 4
    assert sorted((spec.spec_version, spec.mcp_servers[0].approval) for spec in specs) == [
        (15, "none"),
        (15, "none"),
        (16, "writes"),
        (16, "writes"),
    ]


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


def _account_package_round_trip(keys: dict[str, uuid.UUID]) -> None:
    """New account tables preserve prior MFA proof, budgets, grants and stored specs."""
    session_id = uuid.uuid4()
    engine = create_engine(_url(MIGRATION_DATABASE))
    try:
        with engine.begin() as conn:
            user = conn.execute(
                text("SELECT id FROM users WHERE email = 'owner@example.com'")
            ).scalar_one()
            conn.execute(
                text(
                    "UPDATE users SET totp_secret = 'existing-sealed-totp', totp_secret_key_version = 1, "
                    "totp_last_step = 123, totp_recovery_hashes = CAST(:recovery AS jsonb), "
                    "oidc_mfa_verified_at = '2026-11-30T00:00:00+00:00' WHERE id = :id"
                ),
                {"id": user, "recovery": json.dumps(["a" * 64, "b" * 64])},
            )
            before_user = conn.execute(
                text("SELECT to_jsonb(u)::text FROM users u WHERE id = :id"), {"id": user}
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO sessions (id, user_id, refresh_token_hash, expires_at, mfa_method, "
                    "is_active, created_at, last_used_at) "
                    "VALUES (:id, :user, 'existing-refresh-hash', now() + interval '1 day', 'totp', true, now(), now())"
                ),
                {"id": session_id, "user": user},
            )
            before_session = conn.execute(
                text("SELECT to_jsonb(s)::text FROM sessions s WHERE id = :id"), {"id": session_id}
            ).scalar_one()
        protected = _preserved_state()
        endpoints = _stored(keys)
        for target in ("0399_account_sessions", "0397_secret_endpoints", "0399_account_sessions"):
            command = "downgrade" if target == "0397_secret_endpoints" else "upgrade"
            _alembic(command, target)
            assert _preserved_state() == protected
            assert _stored(keys) == endpoints
            with engine.connect() as conn:
                current = conn.execute(
                    text(
                        "SELECT (to_jsonb(s) - 'authenticated_at')::text FROM sessions s WHERE id = :id"
                    ),
                    {"id": session_id},
                ).scalar_one()
                assert json.loads(current) == json.loads(before_session)
                stored_user = conn.execute(
                    text(
                        "SELECT (to_jsonb(u) - 'email_change_nonce' - 'magic_link_nonce')::text "
                        "FROM users u WHERE id = :id"
                    ),
                    {"id": user},
                ).scalar_one()
                assert json.loads(stored_user) == json.loads(before_user)
                if target == "0399_account_sessions":
                    assert (
                        conn.execute(
                            text("SELECT authenticated_at FROM sessions WHERE id = :id"),
                            {"id": session_id},
                        ).scalar_one()
                        is None
                    )
                    assert (
                        conn.execute(
                            text("SELECT count(*) FROM session_refresh_history")
                        ).scalar_one()
                        == 0
                    )
        # Later revisions may follow 0399; `alembic check` compares the head.
        _alembic("upgrade", "head")
        _alembic("check")
    finally:
        engine.dispose()


def test_every_key_keeps_the_addresses_it_was_already_sent_to() -> None:
    _alembic("upgrade", _BEFORE)
    keys = _write_pairings()
    _write_preserved_state(keys)
    _write_other_organization_references(keys)
    before = _preserved_state()
    assert {name: len(rows) for name, rows in before.items()} == {
        "drafts": 4,
        "versions": 4,
        "grants": 1,
        "mfa": 1,
    }

    _alembic("upgrade", _REVISION)
    assert _preserved_state() == before
    _assert_stored_approval_semantics()

    assert _stored(keys) == {
        "gateway": ["https://gateway.example.com/v1/acct-1"],
        "sandbox": ["http://sandbox.example.com:8080"],
        "embedding": ["https://embeddings.example.com/api/v1"],
        "agent": ["https://partner.example.com/a2a"],
        "coding": [
            "https://draft-15.example.com/api",
            "https://draft-16.example.com/api",
            "https://gw.example.com/api",
            "https://published-15.example.com/api",
            "https://published-16.example.com/api",
        ],
        "browser": ["wss://browser.example.com"],
        "desktop": ["http://desk.example:7000"],
        "e2b": [],
        "connection": ["https://embed.example.com/v1"],
        "unpaired": [],
    }

    _alembic("downgrade", _BEFORE)

    assert "endpoints" not in _columns()
    assert _preserved_state() == before
    _assert_stored_approval_semantics()

    _alembic("upgrade", _REVISION)
    assert _preserved_state() == before
    _assert_stored_approval_semantics()
    assert _stored(keys)["coding"] == [
        "https://draft-15.example.com/api",
        "https://draft-16.example.com/api",
        "https://gw.example.com/api",
        "https://published-15.example.com/api",
        "https://published-16.example.com/api",
    ]

    _account_package_round_trip(keys)
