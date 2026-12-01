"""Rotation must lock ciphertext rows without locking nullable joined owners."""

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.commands.vault_rotate import SEALED_TABLES, Report, _rotate_table, _run
from app.core.config import settings
from app.core.vault import VaultScope, seal, unseal
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.user import User
from app.services.mcp_connection import connection_scope

pytestmark = [pytest.mark.anyio, pytest.mark.security]

KEY_A = "synthetic-rotation-key-a-" + "a" * 32
KEY_B = "synthetic-rotation-key-b-" + "b" * 32
PAYLOADS = {
    "auth_token": "synthetic-bearer-token",
    "oauth_payload": '{"refresh_token":"synthetic-refresh-token"}',
    "oauth_pending_payload": '{"code_verifier":"synthetic-pkce-verifier"}',
}


async def _owner(db: AsyncSession) -> tuple[Organization, User]:
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.com", hashed_password="x")
    db.add(user)
    await db.flush()
    org = Organization(
        id=uuid4(), name="Rotation", slug=f"rotation-{uuid4().hex}", created_by_user_id=user.id
    )
    db.add(org)
    await db.flush()
    return org, user


def _connection(org: Organization, user: User, *, personal: bool) -> McpConnection:
    scope = VaultScope.user(user.id) if personal else VaultScope.organization(org.id)
    return McpConnection(
        id=uuid4(),
        organization_id=None if personal else org.id,
        user_id=user.id if personal else None,
        scope="user" if personal else "org",
        name="personal" if personal else "organization",
        url="https://mcp.example.com/mcp",
        auth_token=seal(PAYLOADS["auth_token"], scope=scope).ciphertext,
        oauth_payload=seal(PAYLOADS["oauth_payload"], scope=scope).ciphertext,
        oauth_pending_payload=seal(PAYLOADS["oauth_pending_payload"], scope=scope).ciphertext,
        secret_key_version=1,
    )


@pytest.mark.parametrize("include_connections", [False, True], ids=["empty-mcp", "both-mcp-scopes"])
async def test_the_complete_sweep_commits_credentials_that_open_without_the_old_key(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, include_connections: bool
) -> None:
    """An empty MCP table still executes its nullable-owner join during the sweep."""
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    org, user = await _owner(db)
    scope = VaultScope.organization(org.id)
    secret = OrganizationSecret(
        id=uuid4(),
        organization_id=org.id,
        name="Provider",
        kind="api_key",
        sealed_secret=seal("synthetic-provider-key", scope=scope).ciphertext,
        key_version=1,
    )
    connections = (
        [_connection(org, user, personal=False), _connection(org, user, personal=True)]
        if include_connections
        else []
    )
    db.add_all([secret, *connections])
    await db.commit()
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})

    preflight = await _run(dry_run=True)
    assert preflight.rotated == 1 + len(connections) and not preflight.failures
    await db.refresh(secret)
    assert secret.key_version == 1
    for connection in connections:
        await db.refresh(connection)
        assert connection.secret_key_version == 1
    await db.rollback()

    written = await _run(dry_run=False)
    assert written.rotated == 1 + len(connections) and not written.failures
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
    await db.refresh(secret)
    assert secret.key_version == 2
    assert unseal(secret.sealed_secret, scope=scope, key_version=2) == "synthetic-provider-key"
    persisted = (await db.execute(select(McpConnection))).scalars().all()
    assert len(persisted) == len(connections)
    for connection in persisted:
        assert connection.secret_key_version == 2
        owner = connection_scope(connection)
        for column, expected in PAYLOADS.items():
            assert unseal(getattr(connection, column), scope=owner, key_version=2) == expected


async def test_rotation_locks_the_connection_until_commit_without_locking_its_joined_user(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    org, user = await _owner(db)
    connection = _connection(org, user, personal=True)
    db.add(connection)
    await db.commit()
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    spec = next(item for item in SEALED_TABLES if item.model is McpConnection)

    async with AsyncSession(engine) as writer, AsyncSession(engine) as contender:
        report = Report()
        await _rotate_table(writer, spec, target=2, dry_run=False, report=report)
        assert report.rotated == 1 and not report.failures
        user_row = await contender.scalar(
            select(User.id).where(User.id == user.id).with_for_update(nowait=True)
        )
        assert user_row == user.id
        await contender.rollback()
        with pytest.raises(DBAPIError, match="could not obtain lock"):
            await contender.execute(
                select(McpConnection.id)
                .where(McpConnection.id == connection.id)
                .with_for_update(nowait=True)
            )
        await contender.rollback()
        await writer.commit()
        moved = await contender.scalar(
            select(McpConnection)
            .where(McpConnection.id == connection.id)
            .with_for_update(of=McpConnection, nowait=True)
        )
        assert moved is not None and moved.secret_key_version == 2
        assert moved.auth_token is not None
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
        assert (
            unseal(moved.auth_token, scope=VaultScope.user(user.id), key_version=2)
            == PAYLOADS["auth_token"]
        )
