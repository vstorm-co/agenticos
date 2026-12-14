"""Outcomes reported after a run, on a real database (#3959).

One row per run and label, and a `bad` one read as a down-rating: Improve sees
the run, with the outcome as its comment, and erasing the reporter finds the
words they left.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.repositories import authoring_repo, personal_data_repo, run_outcome_repo
from tests.integration.test_knowledge_gap_signals import _asked
from tests.integration.test_knowledge_gaps import _agent, _owner

pytestmark = pytest.mark.anyio


async def _report(db, ctx, run, *, label: str, verdict: str, note: str | None = None):
    return await run_outcome_repo.put(
        db,
        organization_id=ctx.organization_id,
        run_id=run.id,
        agent_id=run.agent_id,
        label=label,
        verdict=verdict,
        value=None,
        note=note,
        source="api",
        reported_by_user_id=ctx.user_id,
        observed_at=datetime.now(UTC),
    )


async def test_reporting_a_label_again_replaces_it(db) -> None:
    ctx = await _owner(db)
    agent = await _agent(db, ctx)
    run, _ = await _asked(db, ctx, agent, question="Quote?", answer="1000 EUR.")

    first = await _report(db, ctx, run, label="deal_won", verdict="good")
    second = await _report(db, ctx, run, label="deal_won", verdict="bad", note="Cancelled")

    rows = await run_outcome_repo.for_run(db, run.id, organization_id=ctx.organization_id)
    assert [row.id for row in rows] == [first.id] == [second.id]
    assert (rows[0].verdict, rows[0].note) == ("bad", "Cancelled")
    await _report(db, ctx, run, label="renewed", verdict="good")
    labels = await run_outcome_repo.labels(db, run.id, organization_id=ctx.organization_id)
    assert labels == {"deal_won", "renewed"}


async def test_a_bad_outcome_is_evidence_with_its_note_and_a_good_one_is_contrast(db) -> None:
    ctx = await _owner(db)
    agent = await _agent(db, ctx)
    lost, _ = await _asked(db, ctx, agent, question="Offer?", answer="10% off.")
    won, _ = await _asked(db, ctx, agent, question="Offer again?", answer="5% off.")
    quiet, _ = await _asked(db, ctx, agent, question="Hello?", answer="Hi.")
    await _report(db, ctx, lost, label="deal_lost", verdict="bad", note="Too expensive")
    await _report(db, ctx, won, label="deal_won", verdict="good")
    await _report(db, ctx, quiet, label="seen", verdict="neutral")

    rows = await authoring_repo.evidence_runs(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        since=datetime.now(UTC) - timedelta(days=1),
        limit=10,
    )

    assert [(row.run.id, row.rating) for row in rows] == [(lost.id, -1), (won.id, 1)]
    assert rows[0].comments == ["Outcome deal_lost: Too expensive"]
    assert rows[0].commenters == [ctx.user_id]


async def test_the_reporters_words_are_found_for_erasure_and_a_bare_label_is_not(db) -> None:
    ctx = await _owner(db)
    agent = await _agent(db, ctx)
    noted, _ = await _asked(db, ctx, agent, question="Ship?", answer="Tomorrow.")
    bare, _ = await _asked(db, ctx, agent, question="Ship again?", answer="Today.")
    await _report(db, ctx, noted, label="late", verdict="bad", note="Arrived a week late")
    await _report(db, ctx, bare, label="late", verdict="bad")

    comments = await personal_data_repo.comments_of(db, ctx.user_id)
    notes = await run_outcome_repo.bad_notes_for_runs(
        db, [noted.id, bare.id], organization_id=ctx.organization_id
    )

    assert comments.get(noted.id) == ["Outcome late: Arrived a week late"]
    assert bare.id not in comments
    assert notes == {
        noted.id: ("Outcome late: Arrived a week late", ctx.user_id),
        bare.id: ("Outcome late", None),
    }


async def test_an_export_lists_what_the_person_reported(db) -> None:
    ctx = await _owner(db)
    agent = await _agent(db, ctx)
    run, _ = await _asked(db, ctx, agent, question="Book?", answer="Booked.")
    reported = await _report(db, ctx, run, label="booking_kept", verdict="good")

    assert [row.id for row in await run_outcome_repo.reported_by(db, ctx.user_id)] == [reported.id]
    assert (
        await run_outcome_repo.bad_notes_for_runs(db, [], organization_id=ctx.organization_id) == {}
    )
