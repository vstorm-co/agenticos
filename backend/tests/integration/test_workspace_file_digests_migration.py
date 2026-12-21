"""The digest backfill computes, in SQL, exactly what a run reading the file hashes.

A digest that differs from Python's for the same stored file reports that file
as changed on every check, though nobody touched it.
"""

import importlib.util
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic_ai_backends import FileData, StateBackend
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.db.base import Base
from app.repositories import agent_workspace as repository
from tests.integration.test_agent_publish_concurrency import _setup

pytestmark = pytest.mark.anyio

_STAMP = "2026-01-01T00:00:00+00:00"


def _stored(content: list[str], encoding: str | None = None) -> FileData:
    entry: FileData = {"content": content, "created_at": _STAMP, "modified_at": _STAMP}
    if encoding is not None:
        entry["encoding"] = "base64"
    return entry


def _files() -> dict[str, FileData]:
    document = StateBackend()
    for path, data in {
        "/trailing-newline": b"a\nb\n",
        "/no-trailing-newline": b"a\nb",
        "/empty-last-line": b"a\n\n",
        "/only-newline": b"\n",
        "/crlf": b"a\r\nb",
        "/unicode": "żółć 😀 — ü\n日本語".encode(),
        "/empty": b"",
        "/binary": bytes(range(256)),
    }.items():
        document.write_bytes(path, data)
    encoded = document.files["/binary"]["content"][0]
    return {
        **document.files,
        "/chunked": _stored([encoded[:4], encoded[4:9], encoded[9:]], "base64"),
        "/empty-base64": _stored([""], "base64"),
        "/no-lines": _stored([]),
        "/excess-padding": _stored(["YQ==YQ=="], "base64"),
        "/whitespace": _stored(["YW Jj"], "base64"),
        "/short-padding": _stored(["YQ"], "base64"),
        "/not-base64": _stored(["!!!!"], "base64"),
        "/padding-in-a-chunk": _stored(["YQ==", "YQ=="], "base64"),
        "/trailing-bits": _stored(["YR=="], "base64"),
    }


def _expected(files: dict[str, FileData]) -> dict[str, str | None]:
    expected: dict[str, str | None] = {}
    for path, data in files.items():
        try:
            expected[path] = sha256(StateBackend(files={path: data}).read_bytes(path)).hexdigest()
        except ValueError:
            expected[path] = None
    return expected


async def test_the_backfill_matches_the_bytes_a_run_reads_and_the_downgrade_drops_it(
    db: AsyncSession,
) -> None:
    path = Path(__file__).resolve().parents[2] / "alembic/versions/0500_workspace_file_digests.py"
    spec = importlib.util.spec_from_file_location("workspace_file_digests_migration", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0499_artifact_files"

    ctx, agent = await _setup(db)
    files = _files()
    expected = _expected(files)
    assert {key for key, value in expected.items() if value is None} == {
        "/excess-padding",
        "/whitespace",
        "/short-padding",
        "/not-base64",
        "/padding-in-a-chunk",
    }
    assert repository.file_digests(files) == expected
    stored = await repository.create(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        scope="agent",
        scope_key=f"stored-{uuid4().hex}",
        backend="state",
        files=files,
    )
    remote = await repository.create(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        scope="agent",
        scope_key=f"remote-{uuid4().hex}",
        backend="service",
    )
    await db.flush()

    def cycle(session: Session) -> None:
        connection = session.connection()
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
            columns = {item["name"] for item in inspect(connection).get_columns("agent_workspaces")}
            assert "file_digests" not in columns
            migration.upgrade()
        digests = dict(
            connection.execute(
                text("SELECT id, file_digests FROM agent_workspaces WHERE id IN (:a, :b)"),
                {"a": stored.id, "b": remote.id},
            ).all()
        )
        assert digests == {stored.id: expected, remote.id: None}

        def included(obj, _name, kind, _reflected, _compare_to) -> bool:
            table = obj if kind == "table" else obj.table
            return table.name == "agent_workspaces"

        context = MigrationContext.configure(connection, opts={"include_object": included})
        assert compare_metadata(context, Base.metadata) == []

    await db.run_sync(cycle)
