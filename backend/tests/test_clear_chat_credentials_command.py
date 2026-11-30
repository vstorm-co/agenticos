"""`clear-chat-credentials`: what it asks before it writes, where it starts, and what it reports.

The sweep itself is exercised against Postgres in
`tests/integration/test_clear_stored_credentials.py`; here it is replaced at the
service boundary so the command's own decisions can be read.
"""

from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest
from click.testing import CliRunner

from app.commands import clear_chat_credentials as command
from app.repositories.stored_credentials import Window
from app.services.stored_credentials import BatchResult, Store

ORG = uuid4()
LAST = uuid4()


class _Sweep:
    """Hands each store one batch that cleared `cleared` rows, then an empty one."""

    calls: list[tuple[Store, Window, bool]]
    cleared: Counter[UUID | None]

    def __init__(self, _db: object) -> None:
        pass

    async def clear_batch(self, store: Store, window: Window, *, dry_run: bool) -> BatchResult:
        type(self).calls.append((store, window, dry_run))
        if window.after is not None:
            return BatchResult(last_id=None)
        return BatchResult(last_id=LAST, read=3, cleared=Counter(type(self).cleared))


@asynccontextmanager
async def _session() -> AsyncIterator[MagicMock]:
    yield MagicMock()


def _invoke(*args: str, cleared: Counter[UUID | None] | None = None, answer: str = ""):
    _Sweep.calls = []
    _Sweep.cleared = Counter({ORG: 1}) if cleared is None else cleared
    with (
        patch.object(command, "StoredCredentialSweep", _Sweep),
        patch.object(command, "get_db_context", _session),
    ):
        return CliRunner().invoke(command.clear_chat_credentials, list(args), input=answer)


def test_it_asks_before_it_writes_and_stops_on_no() -> None:
    result = _invoke(answer="n\n")

    assert result.exit_code == 1
    assert "cannot be undone" in result.output
    assert _Sweep.calls == []


def test_a_yes_clears_every_store_and_says_where_to_carry_on() -> None:
    result = _invoke("--yes")

    assert result.exit_code == 0, result.output
    assert [store for store, _, _ in _Sweep.calls] == [store for store in Store for _ in (1, 2)]
    assert all(window.lock and not dry for _, window, dry in _Sweep.calls)
    assert f"--resume messages:{LAST}" in result.output
    assert f"organization {ORG}: messages 1, question_answers 1" in result.output
    assert f"{len(Store)} of {3 * len(Store)} rows read cleared" in result.output


def test_a_dry_run_asks_nothing_locks_nothing_and_says_so() -> None:
    result = _invoke("--dry-run", cleared=Counter({None: 2}))

    assert result.exit_code == 0, result.output
    assert all(not window.lock and dry for _, window, dry in _Sweep.calls)
    assert "no organization: messages 2" in result.output
    assert "would be cleared (dry run)" in result.output
    assert "--resume" not in result.output


def test_the_filters_reach_every_batch() -> None:
    result = _invoke(
        "--yes",
        "--org",
        str(ORG),
        "--since",
        "2026-01-01",
        "--until",
        "2026-02-01",
        "--batch-size",
        "7",
    )

    assert result.exit_code == 0, result.output
    _, window, _ = _Sweep.calls[0]
    assert window.organization_id == ORG and window.limit == 7
    assert window.since == datetime(2026, 1, 1, tzinfo=UTC)
    assert window.until == datetime(2026, 2, 1, tzinfo=UTC)


def test_a_resume_starts_at_the_store_and_the_id_it_names() -> None:
    after = uuid4()

    result = _invoke("--yes", "--resume", f"jobs:{after}")

    assert result.exit_code == 0, result.output
    assert [(store, window.after) for store, window, _ in _Sweep.calls] == [(Store.JOBS, after)]


@pytest.mark.parametrize("resume", ["nowhere:" + str(uuid4()), "messages:not-an-id", "messages"])
def test_a_resume_point_it_did_not_print_is_refused(resume: str) -> None:
    result = _invoke("--yes", "--resume", resume)

    assert result.exit_code == 2
    assert "<store>:<id>" in result.output
    assert _Sweep.calls == []


def test_nothing_to_clear_is_said_plainly() -> None:
    result = _invoke("--yes", cleared=Counter())

    assert result.exit_code == 0, result.output
    assert f"Nothing to clear in {3 * len(Store)} rows read" in result.output
