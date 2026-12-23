"""0500 against rows it has to carry: an older release reads an imported version as an edit."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.schemas.skill_github import GitHubSkillsLink
from app.services.skill_github import SkillGitHubService
from app.services.skills import SkillService
from tests.github_fake import FakeGitHub, skill_md
from tests.integration.test_authoring import _owner

pytestmark = pytest.mark.anyio

MIGRATION = Path(__file__).parents[2] / "alembic/versions/0500_skill_github_sources.py"


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("skill_github_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _step(session: Session, operation: str) -> None:
    with Operations.context(MigrationContext.configure(session.connection())):
        getattr(_migration(), operation)()


async def test_versions_survive_both_ways_and_only_the_link_is_lost(db: AsyncSession) -> None:
    ctx = await _owner(db)
    await SkillService(db).create(ctx, name="own", description="Ours.", content="Ours.")
    with FakeGitHub().installed() as github:
        sha = github.repository("octo/skills").push({"a/SKILL.md": skill_md("theirs")})
        await SkillGitHubService(db).link(
            ctx,
            GitHubSkillsLink(repository="octo/skills", branch="main", commit_sha=sha, paths=["a"]),
        )

    await db.run_sync(_step, "downgrade")

    tables = await db.run_sync(lambda session: inspect(session.connection()).get_table_names())
    assert "skill_github_sources" not in tables
    versions = text(
        "SELECT s.name, v.source, v.content = s.content FROM skill_versions v"
        " JOIN skills s ON s.id = v.skill_id ORDER BY s.name"
    )
    kept = [tuple(row) for row in await db.execute(versions)]
    assert kept == [("own", "created", True), ("theirs", "edit", True)]

    await db.run_sync(_step, "upgrade")

    assert [tuple(row) for row in await db.execute(versions)] == kept
    origins = await db.execute(text("SELECT count(origin) FROM skill_versions"))
    assert origins.scalar_one() == 0
