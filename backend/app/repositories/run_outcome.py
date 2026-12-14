"""Outcomes reported for runs after they ended (#3959)."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.run_outcome import RunOutcomeReport


def bad_comment() -> ColumnElement[str]:
    """How a `bad` outcome reads where a down-rating's comment would: in Improve's
    evidence, as a case's note and in what an erasure looks for. One expression, so
    every reader matches the text the others wrote."""
    return func.concat(
        "Outcome ",
        RunOutcomeReport.label,
        case(
            (
                func.coalesce(RunOutcomeReport.note, "") != "",
                func.concat(": ", RunOutcomeReport.note),
            ),
            else_="",
        ),
    )


async def bad_notes_for_runs(
    db: AsyncSession, run_ids: Sequence[UUID], *, organization_id: UUID
) -> dict[UUID, tuple[str, UUID | None]]:
    """Each run's latest `bad` outcome as a note, with whose words its note is."""
    if not run_ids:
        return {}
    result = await db.execute(
        select(
            RunOutcomeReport.run_id,
            bad_comment(),
            case(
                (
                    func.coalesce(RunOutcomeReport.note, "") != "",
                    RunOutcomeReport.reported_by_user_id,
                ),
                else_=None,
            ),
        )
        .where(
            RunOutcomeReport.organization_id == organization_id,
            RunOutcomeReport.run_id.in_(list(run_ids)),
            RunOutcomeReport.verdict == "bad",
        )
        .order_by(RunOutcomeReport.observed_at.desc())
    )
    notes: dict[UUID, tuple[str, UUID | None]] = {}
    for run_id, comment, reporter in result.tuples():
        notes.setdefault(run_id, (comment, reporter))
    return notes


async def reported_by(db: AsyncSession, user_id: UUID) -> list[RunOutcomeReport]:
    """The outcomes this person reported, newest first."""
    result = await db.scalars(
        select(RunOutcomeReport)
        .where(RunOutcomeReport.reported_by_user_id == user_id)
        .order_by(RunOutcomeReport.created_at.desc())
    )
    return list(result.all())


async def put(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_id: UUID,
    agent_id: UUID,
    label: str,
    verdict: str,
    value: Decimal | None,
    note: str | None,
    source: str,
    reported_by_user_id: UUID | None,
    observed_at: datetime,
) -> RunOutcomeReport:
    """Record one outcome of a run, or replace the one already reported under `label`.

    Atomic, so two reporters of the same outcome leave one row - the later one.
    """
    statement = pg_insert(RunOutcomeReport).values(
        organization_id=organization_id,
        run_id=run_id,
        agent_id=agent_id,
        label=label,
        verdict=verdict,
        value=value,
        note=note,
        source=source,
        reported_by_user_id=reported_by_user_id,
        observed_at=observed_at,
    )
    statement = statement.on_conflict_do_update(
        constraint="run_outcome_reports_run_id_key",
        set_={
            "verdict": statement.excluded.verdict,
            "value": statement.excluded.value,
            "note": statement.excluded.note,
            "source": statement.excluded.source,
            "reported_by_user_id": statement.excluded.reported_by_user_id,
            "observed_at": statement.excluded.observed_at,
            "updated_at": func.now(),
        },
    ).returning(RunOutcomeReport)
    result = await db.execute(statement.execution_options(populate_existing=True))
    return result.scalar_one()


async def labels(db: AsyncSession, run_id: UUID, *, organization_id: UUID) -> set[str]:
    """The labels a run's outcomes are reported under."""
    result = await db.scalars(
        select(RunOutcomeReport.label).where(
            RunOutcomeReport.run_id == run_id,
            RunOutcomeReport.organization_id == organization_id,
        )
    )
    return set(result.all())


async def for_run(
    db: AsyncSession, run_id: UUID, *, organization_id: UUID
) -> Sequence[RunOutcomeReport]:
    """A run's outcomes, the latest observed first."""
    result = await db.scalars(
        select(RunOutcomeReport)
        .where(
            RunOutcomeReport.run_id == run_id,
            RunOutcomeReport.organization_id == organization_id,
        )
        .order_by(RunOutcomeReport.observed_at.desc(), RunOutcomeReport.label)
    )
    return result.all()
