"""Tests for the agent's runtime memory store (`_native`).

Each function opens its own session, because a run must not touch memory on the
session it runs on; here that session is faked and the repository mocked, so what
is under test is the orchestration.

Every function takes exactly one `owner_key`. Which store that is, is decided in
`app.agents.memory_scope` from who is listening, and this layer neither knows nor
asks - which is the point of the reshape, and why there is no longer a scope
argument to get wrong (#1470).
"""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.services.memory import _native

pytestmark = pytest.mark.anyio

NATIVE = "app.services.memory._native"
REPO = "app.repositories.memory"
ORG, AGENT = uuid4(), uuid4()
OWNER = f"person:{uuid4()}"


@asynccontextmanager
async def _fake_session():
    session = MagicMock()
    session.rollback = AsyncMock()
    # `execute` is the advisory lock a write takes before it asks whether the
    # person still exists; `scalar` is that question, answered yes by default so
    # a test about writing is not also a test about erasure (#1421).
    session.execute = AsyncMock()
    session.scalar = AsyncMock(return_value=True)
    # A replaced note's earlier body is flushed before older ones are pruned.
    session.flush = AsyncMock()
    yield session


@pytest.fixture(autouse=True)
def _own_session(monkeypatch):
    """Every `_native` call opens its own session; fake it for all of them."""
    monkeypatch.setattr(f"{NATIVE}.get_db_context", _fake_session)


def _row(*, content="body", name="prefs", deactivated_at=None):
    row = MagicMock()
    row.content = content
    row.name = name
    row.description = "d"
    row.kind = "note"
    row.owner_key = OWNER
    row.deactivated_at = deactivated_at
    row.auto_update = False
    return row


class TestListFiles:
    async def test_it_returns_detached_index_entries(self):
        """Detached, because the session they were read on is closed by the time
        the caller has them - an ORM row would raise on its first attribute."""
        with patch(f"{REPO}.list_for_owner", new=AsyncMock(return_value=[_row()])):
            entries = await _native.list_files(organization_id=ORG, agent_id=AGENT, owner_key=OWNER)

        assert [(entry.name, entry.kind, entry.description) for entry in entries] == [
            ("prefs", "note", "d")
        ]

    async def test_an_empty_store_lists_nothing(self):
        with patch(f"{REPO}.list_for_owner", new=AsyncMock(return_value=[])):
            assert (
                await _native.list_files(organization_id=ORG, agent_id=AGENT, owner_key=OWNER) == []
            )

    async def test_it_asks_for_one_store_and_only_one(self):
        """A run reads exactly the store it writes. The union this replaced is what
        let a note taken alone with somebody be read back in a channel (#788)."""
        with patch(f"{REPO}.list_for_owner", new=AsyncMock(return_value=[])) as listed:
            await _native.list_files(organization_id=ORG, agent_id=AGENT, owner_key=OWNER)

        assert listed.await_args.kwargs["owner_key"] == OWNER


class TestReadFile:
    async def test_it_returns_the_body(self):
        with patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=_row(content="hello"))):
            body = await _native.read_file(
                organization_id=ORG, agent_id=AGENT, owner_key=OWNER, name="prefs"
            )

        assert body == "hello"

    async def test_a_name_this_store_does_not_hold_is_none(self):
        with patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=None)):
            assert (
                await _native.read_file(
                    organization_id=ORG, agent_id=AGENT, owner_key=OWNER, name="prefs"
                )
                is None
            )


class TestWriteFile:
    async def test_it_refuses_to_write_about_an_account_that_is_gone(self, monkeypatch):
        """The purge and this write take the same lock, so one of them runs
        second - and if that is the write, there is nobody to write about."""

        @asynccontextmanager
        async def _deleted_person():
            session = MagicMock()
            session.rollback = AsyncMock()
            session.execute = AsyncMock()
            session.scalar = AsyncMock(return_value=False)
            yield session

        monkeypatch.setattr(f"{NATIVE}.get_db_context", _deleted_person)
        with patch(f"{REPO}.create", new=AsyncMock()) as create:
            assert await self._write() is False

        create.assert_not_awaited()

    async def test_a_room_is_not_a_person_and_needs_no_such_check(self):
        """A room outlives every member of it, so the question does not apply -
        and a key of a shape `memory_keys` does not produce is left alone rather
        than refused by a second answer invented here."""
        assert await _native.person_still_exists(MagicMock(), "room:slack:C1") is True
        assert await _native.person_still_exists(MagicMock(), "person:not-a-uuid") is True

    async def _write(self, **overrides):
        return await _native.write_file(
            **{
                "organization_id": ORG,
                "agent_id": AGENT,
                "owner_key": OWNER,
                "name": "prefs",
                "content": "body",
                "description": "d",
                "kind": "note",
                "run_id": None,
                **overrides,
            }
        )

    async def test_a_new_name_is_created(self):
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{REPO}.create", new=AsyncMock()) as create,
        ):
            assert await self._write() is True

        assert create.await_args.kwargs["owner_key"] == OWNER
        assert create.await_args.kwargs["content_format"] == "md"

    async def test_a_taken_name_is_reported_rather_than_overwritten(self):
        """Overwriting is `edit_file`, a deliberately separate act, so the model
        cannot lose a note by reaching for the wrong verb."""
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=_row())),
            patch(f"{REPO}.create", new=AsyncMock()) as create,
        ):
            assert await self._write() is False

        assert not create.await_count

    async def test_a_suppressed_name_is_revived_with_the_new_content(self):
        """The person suppressed what *was* there. Writing the name again is the
        agent having learned something since, and the alternative - a name
        permanently unusable - is a store that refuses to work and never says why
        (#1594)."""
        suppressed = _row(deactivated_at=datetime(2026, 9, 1, tzinfo=UTC))
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=suppressed)),
            patch(f"{REPO}.revive_if_suppressed", new=AsyncMock(return_value=True)) as revive,
            patch(f"{REPO}.create", new=AsyncMock()) as create,
        ):
            assert await self._write() is True

        assert not create.await_count
        assert revive.await_args.kwargs["file_id"] == suppressed.id

    async def test_two_writers_racing_a_suppressed_name_do_not_both_win(self):
        """Both can read the row as suppressed; Postgres serializes the updates
        and would tell both they had won, losing the note the first wrote. The
        loser is told the name is taken, which is this function's answer for a
        live one."""
        suppressed = _row(deactivated_at=datetime(2026, 9, 1, tzinfo=UTC))
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=suppressed)),
            patch(f"{REPO}.revive_if_suppressed", new=AsyncMock(return_value=False)),
        ):
            assert await self._write() is False

    async def test_a_name_taken_between_the_check_and_the_insert_is_the_same_answer(self):
        """The unique index is the real guard, and a concurrent write is not a
        different outcome to the caller - two turns of one run racing is exactly
        how this happens."""
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                f"{REPO}.create",
                new=AsyncMock(side_effect=IntegrityError("insert", {}, Exception())),
            ),
        ):
            assert await self._write() is False


class TestEditFile:
    async def test_an_existing_note_is_replaced_whole(self):
        row = _row()
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=row)),
            patch(f"{REPO}.update", new=AsyncMock()) as update,
        ):
            assert (
                await _native.edit_file(
                    organization_id=ORG,
                    agent_id=AGENT,
                    owner_key=OWNER,
                    name="prefs",
                    content="new",
                    run_id=None,
                )
                is True
            )

        # And the agent's own write is stamped, which is what provenance and
        # ordering read - `updated_at` moves for a suppression too.
        assert update.await_args.kwargs["file"] is row
        assert update.await_args.kwargs["update_data"]["content"] == "new"
        assert update.await_args.kwargs["update_data"]["written_at"] is not None

    async def test_nothing_of_that_name_edits_nothing(self):
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{REPO}.update", new=AsyncMock()) as update,
        ):
            assert (
                await _native.edit_file(
                    organization_id=ORG,
                    agent_id=AGENT,
                    owner_key=OWNER,
                    name="prefs",
                    content="new",
                    run_id=None,
                )
                is False
            )

        assert not update.await_count

    async def test_it_refuses_to_edit_a_note_about_an_account_that_is_gone(self, monkeypatch):
        @asynccontextmanager
        async def _deleted_person():
            session = MagicMock()
            session.execute = AsyncMock()
            session.scalar = AsyncMock(return_value=False)
            yield session

        monkeypatch.setattr(f"{NATIVE}.get_db_context", _deleted_person)
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=_row())),
            patch(f"{REPO}.update", new=AsyncMock()) as update,
        ):
            assert (
                await _native.edit_file(
                    organization_id=ORG,
                    agent_id=AGENT,
                    owner_key=OWNER,
                    name="prefs",
                    content="new",
                    run_id=None,
                )
                is False
            )

        update.assert_not_awaited()


class TestDeleteFile:
    async def test_an_existing_note_is_removed(self):
        row = _row()
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=row)),
            patch(f"{REPO}.delete", new=AsyncMock()) as delete,
        ):
            assert (
                await _native.delete_file(
                    organization_id=ORG, agent_id=AGENT, owner_key=OWNER, name="prefs", run_id=None
                )
                is True
            )

        assert delete.await_args.args[1] is row

    async def test_it_deletes_nothing_about_an_account_that_is_gone(self, monkeypatch):
        @asynccontextmanager
        async def _deleted_person():
            session = MagicMock()
            session.execute = AsyncMock()
            session.scalar = AsyncMock(return_value=False)
            yield session

        monkeypatch.setattr(f"{NATIVE}.get_db_context", _deleted_person)
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=_row())) as found,
            patch(f"{REPO}.delete", new=AsyncMock()) as delete,
            patch(f"{NATIVE}.refuse_if_erased_during_run", new=AsyncMock()) as refuse,
        ):
            assert (
                await _native.delete_file(
                    organization_id=ORG, agent_id=AGENT, owner_key=OWNER, name="prefs", run_id=None
                )
                is False
            )

        refuse.assert_not_awaited()
        found.assert_not_awaited()
        delete.assert_not_awaited()

    async def test_nothing_of_that_name_deletes_nothing(self):
        with (
            patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{REPO}.delete", new=AsyncMock()) as delete,
        ):
            assert (
                await _native.delete_file(
                    organization_id=ORG, agent_id=AGENT, owner_key=OWNER, name="prefs", run_id=None
                )
                is False
            )

        assert not delete.await_count


async def test_editing_with_a_stale_revision_keeps_the_new_note_body() -> None:
    row = _row(content="current")
    row.updated_at = datetime(2026, 11, 27, tzinfo=UTC)
    with (
        patch(f"{REPO}.get_by_name", new=AsyncMock(return_value=row)) as get_note,
        patch(f"{REPO}.replace_content", new=AsyncMock()) as replace,
        pytest.raises(_native.NoteChangedDuringRead),
    ):
        await _native.edit_file(
            organization_id=ORG,
            agent_id=AGENT,
            owner_key=OWNER,
            name="prefs",
            content="stale replacement",
            run_id=None,
            expected_revision=datetime(2026, 11, 26, tzinfo=UTC),
        )
    assert get_note.await_args.kwargs["for_update"] is True
    replace.assert_not_awaited()
