"""Whose words a drafted case's note repeats: a comment on the answer, or a `bad` outcome."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services import dataset
from app.services.authz.types import Credential, Execution, Principal
from app.services.dataset import DatasetService

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    ("rater", "outcome", "note", "expected"),
    [
        ("rater", None, "Wrong floor", "rater"),
        (None, ("Too expensive", "reporter"), " Too expensive ", "reporter"),
        (None, ("Too expensive", "reporter"), "Something else", None),
        (None, None, "Wrong floor", None),
    ],
)
async def test_a_note_is_its_rater_s_or_its_reporter_s_when_it_repeats_their_words(
    monkeypatch: pytest.MonkeyPatch, rater, outcome, note, expected
) -> None:
    people = {"rater": uuid4(), "reporter": uuid4()}
    run_id = uuid4()
    monkeypatch.setattr(
        dataset.message_rating_repo,
        "noter_of",
        AsyncMock(return_value=None if rater is None else people[rater]),
    )
    notes = {} if outcome is None else {run_id: (outcome[0], people[outcome[1]])}
    monkeypatch.setattr(
        dataset.run_outcome_repo, "bad_notes_for_runs", AsyncMock(return_value=notes)
    )
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    found = await DatasetService(MagicMock())._noter_of(ctx, run_id, note)

    assert found == (None if expected is None else people[expected])
