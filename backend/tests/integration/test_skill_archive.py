"""Archiving a skill keeps it whole, read-only and unloaded until it is restored.

Real Postgres: the listing predicate, the agents binding a skill, the work an
archive cancels and its audit entry are all queries a mocked session would
agree with whatever they said.
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.skill_check import CheckSource, CheckStatus, SkillCheck
from app.db.models.skill_improvement import SkillImprovementRun
from app.repositories import skill_check_repo
from app.schemas.skill import SkillUpdate
from app.schemas.skill_improvement import SkillImprovementStart
from app.services.skill_improvement import SkillImprovementService
from app.services.skill_versions import SkillVersionService
from app.services.skills import SkillService
from tests.integration.test_authoring import _member, _owner
from tests.integration.test_skill_bindings import _skill
from tests.integration.test_skill_improvement import (
    _at_understand,
    _narrowed,
    _skill_on_main,
    _with_result,
    fixed_evidence,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def evidence(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    return fixed_evidence(monkeypatch)


async def _audit(db: AsyncSession, skill_id: uuid.UUID) -> list[AppAdminAuditLog]:
    rows = await db.scalars(
        select(AppAdminAuditLog)
        .where(
            AppAdminAuditLog.target_id == str(skill_id),
            AppAdminAuditLog.action.in_(["skill.archived", "skill.unarchived"]),
        )
        .order_by(AppAdminAuditLog.created_at)
    )
    return list(rows)


async def _running_check(db: AsyncSession, ctx: Any, skill: Any) -> SkillCheck:
    return await skill_check_repo.create(
        db,
        organization_id=ctx.organization_id,
        check=SkillCheck(
            skill_id=skill.id,
            fork_id=None,
            base_version_id=skill.latest_version_id,
            candidate_description=skill.description,
            candidate_content="v4 text",
            candidate_hash="c" * 64,
            description_changed=False,
            mode="quick",
            source=CheckSource.MANUAL.value,
            status=CheckStatus.RUNNING.value,
            expected_usd=Decimal("0.01"),
            at_most_usd=Decimal("0.03"),
        ),
    )


class TestArchiving:
    async def test_archive_and_restore_keep_the_skill_and_are_audited(self, db: AsyncSession):
        ctx = await _owner(db)
        skill = await _skill(db, ctx)
        service = SkillService(db)

        untouched = await service.unarchive(ctx, skill.id)
        archived = await service.archive(ctx, skill.id)
        stamped = archived.archived_at
        again = (await service.archive(ctx, skill.id)).archived_at
        restored = await service.unarchive(ctx, skill.id)

        assert untouched.archived_at is None
        assert stamped is not None and again == stamped
        assert restored.archived_at is None and restored.content == "v3 text"
        entries = await _audit(db, skill.id)
        assert [entry.action for entry in entries] == ["skill.archived", "skill.unarchived"]
        assert entries[0].details == {
            "name": skill.name,
            "sessions_cancelled": 0,
            "checks_cancelled": 0,
        }

    @pytest.mark.security
    async def test_another_organization_and_a_viewer_get_not_found(self, db: AsyncSession):
        ctx = await _owner(db)
        stranger = await _owner(db)
        viewer = await _member(db, ctx, OrgRoleName.VIEWER)
        skill = await _skill(db, ctx)

        for caller in (stranger, viewer):
            with pytest.raises(NotFoundError):
                await SkillService(db).archive(caller, skill.id)
            with pytest.raises(NotFoundError):
                await SkillService(db).archive_impact(caller, skill.id)

    async def test_an_archived_skill_is_read_only_and_can_still_be_deleted(self, db: AsyncSession):
        ctx = await _owner(db)
        skill = await _skill(db, ctx)
        await SkillService(db).archive(ctx, skill.id)

        with pytest.raises(BadRequestError) as edited:
            await SkillService(db).update(ctx, skill.id, SkillUpdate(content="v4 text"))
        with pytest.raises(BadRequestError) as forked:
            await SkillVersionService(db).skill_for(ctx, skill.id, Perm.SKILLS_EDIT)
        await SkillService(db).delete(ctx, skill.id)

        assert edited.value.message == forked.value.message
        assert "archived" in edited.value.message
        assert await SkillService(db).list_skills(ctx, archived=True) == ([], 0)


class TestWhatItReaches:
    async def test_the_impact_names_agents_and_the_work_it_cancels(self, db, evidence):
        ctx = await _owner(db)
        skill = await _skill_on_main(db, ctx)
        run = await _at_understand(db, ctx, skill)
        check = await _running_check(db, ctx, skill)

        impact = await SkillService(db).archive_impact(ctx, skill.id)
        await SkillService(db).archive(ctx, skill.id)

        assert [agent.name for agent in impact.agents] == ["Clerk"]
        assert (impact.sessions_cancelled, impact.checks_cancelled) == (1, 1)
        await db.refresh(run)
        await db.refresh(check)
        assert run.status == "cancelled"
        assert check.status != CheckStatus.RUNNING.value
        (entry,) = (row for row in await _audit(db, skill.id) if row.action == "skill.archived")
        assert entry.details is not None
        assert (entry.details["sessions_cancelled"], entry.details["checks_cancelled"]) == (1, 1)

    async def test_an_editor_who_may_not_read_runs_archives_past_a_finished_check(
        self, db, evidence, monkeypatch
    ):
        ctx = await _owner(db)
        real_checks = SkillImprovementService.__init__
        _, run = await _with_result(db, ctx, monkeypatch)
        monkeypatch.setattr(SkillImprovementService, "__init__", real_checks)
        check = await db.scalar(select(SkillCheck).where(SkillCheck.skill_id == run.skill_id))
        assert check is not None and check.status == CheckStatus.DONE.value

        await SkillService(db).archive(
            _narrowed(ctx, Perm.SKILLS_VIEW, Perm.SKILLS_EDIT), run.skill_id
        )

        await db.refresh(run)
        await db.refresh(check)
        assert run.status == "cancelled"
        assert check.status == CheckStatus.DISCARDED.value

    async def test_no_new_session_starts_on_an_archived_skill(self, db, evidence):
        ctx = await _owner(db)
        skill = await _skill_on_main(db, ctx)
        await SkillService(db).archive(ctx, skill.id)

        with pytest.raises(BadRequestError):
            await SkillImprovementService(db).start(
                ctx, skill.id, SkillImprovementStart(budget_usd=Decimal("1"))
            )
        open_runs = await db.scalars(
            select(SkillImprovementRun).where(SkillImprovementRun.skill_id == skill.id)
        )
        assert list(open_runs) == []


class TestRunsAndListings:
    async def test_an_archived_skill_is_not_loaded_and_is_again_after_restore(
        self, db: AsyncSession
    ):
        ctx = await _owner(db)
        kept = await _skill(db, ctx, "kept")
        archived = await _skill(db, ctx, "old")
        await SkillService(db).update(ctx, kept.id, SkillUpdate(category="live-shelf"))
        await SkillService(db).update(ctx, archived.id, SkillUpdate(category="old-shelf"))
        spec = AgentSpec.model_validate(
            {"name": "Clerk", "skill_ids": [str(kept.id), str(archived.id)]}
        )
        service = SkillService(db)

        await service.archive(ctx, archived.id)
        skipped = await service.resolve_for_agent(ctx, spec.skill_ids, bindings=spec.skill_bindings)
        await service.unarchive(ctx, archived.id)
        loaded = await service.resolve_for_agent(ctx, spec.skill_ids, bindings=spec.skill_bindings)

        assert [skill.name for skill in skipped] == ["kept"]
        assert [skill.name for skill in loaded] == ["kept", "old"]

    @pytest.mark.security
    async def test_the_listing_shows_archived_skills_only_when_asked(self, db: AsyncSession):
        ctx = await _owner(db)
        other = await _owner(db)
        kept = await _skill(db, ctx, "kept")
        archived = await _skill(db, ctx, "old")
        await SkillService(db).update(ctx, kept.id, SkillUpdate(category="live-shelf"))
        await SkillService(db).update(ctx, archived.id, SkillUpdate(category="old-shelf"))
        theirs = await _skill(db, other, "theirs")
        await SkillService(db).archive(ctx, archived.id)
        await SkillService(db).archive(other, theirs.id)

        default = await SkillService(db).list_readable(ctx)
        only_archived = await SkillService(db).list_readable(ctx, archived=True)

        assert {item.id for item in default.items} >= {kept.id}
        assert archived.id not in {item.id for item in default.items}
        assert [item.id for item in only_archived.items] == [archived.id]
        assert only_archived.items[0].archived_at is not None
        assert "old-shelf" in only_archived.categories
        assert "live-shelf" not in only_archived.categories
        assert "old-shelf" not in default.categories
