"""MCP signing keys and dispatch deduplication use committed PostgreSQL state."""

from datetime import UTC, datetime
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.mcp_connection import McpConnection
from app.repositories import mcp_identity as repo
from app.services.mcp_identity import (
    IdentitySurface,
    McpIdentityDispatch,
    McpIdentityKeys,
    McpIdentitySubject,
)
from tests.integration.authz_world import World

pytestmark = pytest.mark.anyio


async def test_first_dispatch_persists_its_key_and_deduplicates_the_run(
    db: AsyncSession, authz_world: World
) -> None:
    member = authz_world.user("P-OWNER")
    member.email_verified_at = datetime.now(UTC)
    org_id = authz_world.org_a.id
    connection = McpConnection(
        name="identity-server",
        url="https://identity.example/mcp",
        scope="org",
        organization_id=org_id,
        send_identity=True,
    )
    db.add(connection)
    await db.commit()
    keys = McpIdentityKeys(db)
    assert await keys.public_keys() == []

    run_id, agent_id = uuid4(), uuid4()
    audience = {"organization_id": org_id, "run_id": run_id, "connection_id": connection.id}
    surfaces: tuple[IdentitySurface, ...] = ("page", "api", "api")
    for surface in surfaces:
        dispatch = McpIdentityDispatch.bind(
            connection,
            McpIdentitySubject(member.id, org_id, run_id, surface),
            agent_id=agent_id,
            agent_name="Test agent",
        )
        assert dispatch is not None
        token = await dispatch.issue()
        assert token is not None
        (published,) = await keys.public_keys()
        assert jwt.get_unverified_header(token)["kid"] == published["kid"]
        assert await repo.dispatched(db, **audience) is (surface == "api")

    audits = await db.scalars(
        select(AppAdminAuditLog.details["surface"].astext)
        .where(AppAdminAuditLog.action == repo.DISPATCH_ACTION)
        .order_by(AppAdminAuditLog.seq)
    )
    assert list(audits) == ["page", "api"]


async def test_rotation_preserves_the_active_key_until_its_replacement_activates(
    db: AsyncSession,
) -> None:
    keys = McpIdentityKeys(db)
    first = await keys.signing_key()
    replacement = await keys.rotate()

    assert (await keys.signing_key()).id == first.id
    assert await keys.public_keys() == [first.public_jwk, replacement.public_jwk]
    assert first.publish_until is not None and first.publish_until > replacement.active_from

    await repo.prune(db, first.publish_until)
    assert await keys.public_keys() == [replacement.public_jwk]
