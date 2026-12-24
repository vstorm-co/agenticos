"""Every write of a stored workspace's files keeps `file_digests` equal to their content.

The stale file check trusts these digests instead of reading the files, so a
digest that lags its file would report an edit that never happened, or miss one.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.capabilities.sandbox._capped import CappedStateBackend
from app.db.models.agent_workspace import AgentWorkspace
from app.repositories import agent_workspace as repository
from app.repositories import project_filesystem
from app.services import sandbox_workspace as service
from tests.integration.test_agent_publish_concurrency import _setup
from tests.workspaces import document_workspace

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _assert_digests_follow_files(db: AsyncSession, *ids: UUID) -> None:
    rows = (
        await db.execute(
            select(AgentWorkspace.files, AgentWorkspace.file_digests).where(
                AgentWorkspace.id.in_(ids)
            )
        )
    ).all()
    assert len(rows) == len(ids)
    for files, digests in rows:
        assert files is not None
        assert digests == repository.file_digests(files)


async def test_flushes_merges_recovery_copies_and_timestamps_keep_digests_current(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, agent = await _setup(db)
    row = await repository.create(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        scope="agent",
        scope_key=f"test-{uuid4().hex}",
        backend="state",
    )
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def context() -> AsyncIterator[AsyncSession]:
        async with factory() as session, session.begin():
            yield session

    monkeypatch.setattr(service, "get_worker_db_context", context)

    async def close(
        version: int, writes: dict[str, bytes], *, loaded: bool = True
    ) -> service.WorkspaceFlushFailure | None:
        async with factory() as session:
            current = await session.get(AgentWorkspace, row.id)
            assert current is not None
            document = CappedStateBackend(
                files=dict(current.files or {}) if loaded else None,
                max_bytes=service.settings.SANDBOX_STATE_MAX_BYTES,
            )
            for path, data in writes.items():
                document.write_bytes(path, data)
            opened = service.OpenWorkspace(
                workspace=document_workspace(document),
                kind="state",
                scope="agent",
                scope_key=row.scope_key,
                row_id=row.id,
                opened_version=version,
                document=document,
            )
            result = await service.SandboxWorkspaceService(session).close(opened)
            await session.commit()
            return result

    merged = await close(0, {"/a.txt": b"first", "/b.bin": b"\xff\x00"})
    assert merged is None
    await _assert_digests_follow_files(db, row.id)
    # Opened at version 0 after another run stored version 1: merged path by path.
    merged = await close(0, {"/a.txt": "żółć\n".encode(), "/c.txt": b""})
    assert merged is None
    await _assert_digests_follow_files(db, row.id)

    # Fits alone, not merged onto the stored files: kept as a recovery copy.
    monkeypatch.setattr(service.settings, "SANDBOX_STATE_MAX_BYTES", 1800)
    failure = await close(0, {"/large.txt": b"x" * 1500}, loaded=False)
    assert failure is not None and failure.error.details is not None
    recovery_id = UUID(failure.error.details["recovery_workspace_id"])
    await _assert_digests_follow_files(db, row.id, recovery_id)

    async with factory() as session:
        stored = await session.get(AgentWorkspace, row.id, with_for_update=True)
        assert stored is not None
        await project_filesystem.save_file_timestamp(
            session, stored, "/a.txt", datetime(2026, 12, 21, tzinfo=UTC)
        )
        await session.commit()
    await _assert_digests_follow_files(db, row.id)


async def test_a_workspace_created_with_files_has_their_digests(db: AsyncSession) -> None:
    ctx, agent = await _setup(db)
    document = CappedStateBackend(max_bytes=1 << 20)
    document.write_bytes("/text", b"a\nb\n")
    document.write_bytes("/binary", bytes(range(256)))
    row = await repository.create(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        scope="agent",
        scope_key=f"test-{uuid4().hex}",
        backend="state",
        files=dict(document.files),
    )
    await db.commit()

    await _assert_digests_follow_files(db, row.id)
