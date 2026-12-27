"""Every collection an organization purge drops is reserved before it commits.

A reservation is what stops another organization claiming the name in the
commit-to-drop window and adopting a table that still holds the deleted
organization's vectors - which the deferred cleanup would then *preserve*, on
seeing the new reference. The names the purge's snapshot saw are locked before
the organization row is, so they reserve without ceremony; one created between
that snapshot and the row lock is found only by the authoritative scan, and is
the case these tests are about (#1389).
"""

import contextlib
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.exceptions import ConcurrentChangeError
from app.db.locks import LockScope, try_hold_name
from app.services.organization import OrganizationService
from app.worker.jobs import Restamp

pytestmark = pytest.mark.anyio

SERVICE = "app.services.organization"
# `queue_external_state_cleanup` is imported inside `purge`, so it is patched
# where it is defined rather than on the service module.
SERVICE_TEARDOWN = "app.worker.tasks.teardown_tasks.queue_external_state_cleanup"


class _PostgresError(Exception):
    """The driver error a `DBAPIError` wraps; asyncpg's carries the SQLSTATE."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _kb(collection_name: str) -> MagicMock:
    return MagicMock(id=uuid4(), collection_name=collection_name)


def _purge(*, snapshot: list[str], authoritative: list[str], lock_free: bool = True):
    """Run a purge over two readings of the organization's collections.

    `snapshot` is what the first read - the one taken before the organization row
    is locked - returns, and `authoritative` what the read under that lock finds.
    A name in the second and not the first is one created in between.

    The mocks are handed back as a dict rather than read off `patch.multiple`,
    which returns one only for the attributes it was asked to fill in itself.
    """
    org = MagicMock(id=uuid4())
    db = MagicMock()
    db.flush = AsyncMock()
    reads = [[_kb(name) for name in snapshot], [_kb(name) for name in authoritative]]
    mocks = {
        "knowledge_base_repo": MagicMock(
            list_org_scoped=AsyncMock(side_effect=reads),
            list_by_collection_name=AsyncMock(return_value=[]),
            list_personal_carrying_org=AsyncMock(return_value=[]),
            delete=AsyncMock(),
        ),
        "rag_document_repo": MagicMock(delete_by_knowledge_base=AsyncMock(return_value=[])),
        "organization_repo": MagicMock(get_by_id_for_update=AsyncMock(), delete=AsyncMock()),
        "service_connection_repo": MagicMock(hold_owned=AsyncMock(), lock_owned_nowait=AsyncMock()),
        "collection_teardown_repo": MagicMock(reserve=AsyncMock()),
        "hold_name": AsyncMock(),
        "try_hold_name": AsyncMock(return_value=lock_free),
    }
    return org, db, mocks


@contextlib.contextmanager
def _patched(mocks: dict):
    # The media prefix removal is still handed off after the commit (#55); the
    # collection cleanup this file is about is a job queued on the purge's session.
    with (
        patch.multiple(
            SERVICE,
            **{
                key: value
                for key, value in mocks.items()
                if key not in {"rag_document_repo", "collection_teardown_repo"}
            },
        ),
        patch("app.services.knowledge_base.KnowledgeBaseService.purge", new=AsyncMock()) as purge,
        patch(
            "app.repositories.telephony.organization_has_unfinished_calls",
            AsyncMock(return_value=False),
        ),
        patch("app.core.background.spawn_after_commit"),
        patch(
            "app.services.sandbox_workspace.SandboxWorkspaceService.purge_personal_coding",
            new=AsyncMock(return_value=0),
        ) as coding_purge,
        patch(SERVICE_TEARDOWN, new=AsyncMock()) as queued,
    ):
        mocks["dispatch"] = queued
        mocks["purge"] = purge
        mocks["coding_purge"] = coding_purge
        yield mocks


async def _run(org, db, mocks) -> dict:
    with _patched(mocks):
        await OrganizationService(db, vector_store=MagicMock()).purge(org)
    return mocks


class TestACollectionCreatedWhileThePurgeRuns:
    async def test_it_is_locked_without_waiting_and_reserved(self):
        """Locked with `try_hold_name` rather than `hold_name`: the organization
        row is already held, and a claim takes the name's lock *then* the row -
        so waiting here is the ABBA deadlock the order exists to avoid."""
        org, db, mocks = _purge(snapshot=["seen"], authoritative=["seen", "late"])

        await _run(org, db, mocks)

        mocks["try_hold_name"].assert_awaited_once_with(db, LockScope.COLLECTION_TEARDOWN, "late")
        assert {call.args[0].collection_name for call in mocks["purge"].await_args_list} == {
            "seen",
            "late",
        }

    async def test_a_name_the_snapshot_saw_is_not_locked_twice(self):
        org, db, mocks = _purge(snapshot=["seen"], authoritative=["seen"])

        await _run(org, db, mocks)

        mocks["try_hold_name"].assert_not_awaited()
        mocks["hold_name"].assert_awaited_once_with(db, LockScope.COLLECTION_TEARDOWN, "seen")

    async def test_a_name_something_else_holds_refuses_rather_than_dropping_it(self):
        """The claim holding that lock is about to adopt the name. Dropping the
        table unreserved hands it the deleted organization's vectors; nothing
        this transaction can still do makes that safe, so it does not commit."""
        org, db, mocks = _purge(snapshot=[], authoritative=["late"], lock_free=False)

        with pytest.raises(ConcurrentChangeError) as refused:
            await _run(org, db, mocks)

        assert refused.value.details == {"collection_name": "late"}

    async def test_nothing_is_dispatched_when_it_refuses(self):
        org, db, mocks = _purge(snapshot=[], authoritative=["late"], lock_free=False)

        with _patched(mocks), pytest.raises(ConcurrentChangeError):
            await OrganizationService(db, vector_store=MagicMock()).purge(org)

        mocks["dispatch"].assert_not_awaited()
        mocks["collection_teardown_repo"].reserve.assert_not_awaited()


class TestACollectionAnotherOrganizationStillReferences:
    async def test_it_is_neither_dropped_nor_reserved(self):
        """The name is not tenant-unique (#913), so a table somebody else still
        points at is not this purge's to take away."""
        org, db, mocks = _purge(snapshot=["shared"], authoritative=["shared"])

        mocks["knowledge_base_repo"].list_by_collection_name = AsyncMock(return_value=[MagicMock()])

        await _run(org, db, mocks)

        mocks["collection_teardown_repo"].reserve.assert_not_awaited()
        _db, _paths, to_drop, _restamps = mocks["dispatch"].call_args.args
        assert to_drop == []

    async def test_its_chunks_are_purged_by_the_deleted_bases_id(self):
        """The table stays, so the deleted base's chunks would stay in it under an
        id no scope reads; the job deletes them by that id (#2537)."""
        org, db, mocks = _purge(snapshot=["shared"], authoritative=["shared"])
        mocks["knowledge_base_repo"].list_by_collection_name = AsyncMock(return_value=[MagicMock()])

        await _run(org, db, mocks)

        assert mocks["purge"].await_args.args[0].collection_name == "shared"
        assert mocks["purge"].await_args.kwargs == {"cleanup_vectors": True}

    async def test_a_dropped_collection_needs_no_purge(self):
        org, db, mocks = _purge(snapshot=["mine"], authoritative=["mine"])

        await _run(org, db, mocks)

        _db, _paths, to_drop, _restamps = mocks["dispatch"].call_args.args
        assert to_drop == []
        assert mocks["purge"].await_args.args[0].collection_name == "mine"
        assert mocks["dispatch"].call_args.kwargs["base_purges"] == []


class TestWithNoVectorStoreWired:
    async def test_no_name_is_locked_or_reserved(self):
        """Ordinary organization work does not pay for a teardown it is not doing."""
        org, db, mocks = _purge(snapshot=["seen"], authoritative=["seen"])

        with _patched(mocks):
            await OrganizationService(db).purge(org)

        mocks["hold_name"].assert_awaited_once_with(db, LockScope.COLLECTION_TEARDOWN, "seen")
        assert mocks["purge"].await_args.kwargs == {"cleanup_vectors": False}
        mocks["try_hold_name"].assert_not_awaited()
        mocks["collection_teardown_repo"].reserve.assert_not_awaited()
        assert mocks["dispatch"].call_args.kwargs["base_purges"] == []


class TestReStampingOrphanedPersonalBases:
    """A personal base carrying the deleted org's id is left standing by the
    `SET NULL`, which flips its `vector_tenant` to `None` while its rows stay stamped
    with the org - so the purge hands the deferred cleanup a re-stamp to untag them,
    matching the `None` read scope again rather than stranding them (#1684)."""

    @staticmethod
    def _dispatched(mocks: dict) -> tuple:
        _db, *queued = mocks["dispatch"].call_args.args
        return tuple(queued)

    async def test_it_dispatches_a_restamp_carrying_each_bases_name_org_and_id(self):
        """Each orphaned base rides as a `Restamp` - the kb id is what lets the
        cleanup job resolve that base's own documents to untag."""
        book, notes = _kb("mybook"), _kb("notes")
        org, db, mocks = _purge(snapshot=[], authoritative=[])
        mocks["knowledge_base_repo"].list_personal_carrying_org = AsyncMock(
            return_value=[book, notes]
        )
        with _patched(mocks):
            await OrganizationService(db, vector_store=MagicMock()).purge(org)

        _paths, to_drop, restamps = self._dispatched(mocks)
        assert to_drop == []
        assert sorted(restamps, key=lambda r: r.collection) == [
            Restamp(collection="mybook", organization_id=org.id, knowledge_base_id=book.id),
            Restamp(collection="notes", organization_id=org.id, knowledge_base_id=notes.id),
        ]

    async def test_a_personal_base_sharing_an_org_name_is_still_restamped(self):
        """The cleanup untags by the base's own documents, so a personal base sharing
        a name with an org-scoped one is re-stamped like any other rather than left
        stranded - its rows are distinguished from the org's residual rows by id,
        not by excluding the whole name (#1684)."""
        shared, private = _kb("shared"), _kb("private")
        org, db, mocks = _purge(snapshot=["shared"], authoritative=["shared"])
        mocks["knowledge_base_repo"].list_personal_carrying_org = AsyncMock(
            return_value=[shared, private]
        )
        with _patched(mocks):
            await OrganizationService(db, vector_store=MagicMock()).purge(org)

        _paths, _to_drop, restamps = self._dispatched(mocks)
        assert sorted(r.collection for r in restamps) == ["private", "shared"]

    async def test_no_restamp_is_queued_when_nothing_is_orphaned(self):
        org, db, mocks = _purge(snapshot=[], authoritative=[])
        with _patched(mocks):
            await OrganizationService(db, vector_store=MagicMock()).purge(org)

        _paths, _to_drop, restamps = self._dispatched(mocks)
        assert restamps == []

    async def test_without_a_vector_store_no_orphan_lookup_runs(self):
        """Ordinary organization work does not pay for a teardown it is not doing, so
        it never reads the personal bases a purge would have re-stamped."""
        org, db, mocks = _purge(snapshot=[], authoritative=[])
        with _patched(mocks):
            await OrganizationService(db).purge(org)

        mocks["knowledge_base_repo"].list_personal_carrying_org.assert_not_awaited()


class TestTakingTheLockWithoutWaiting:
    """`try_hold_name` is the half of `hold_name` a caller reaches for when it
    already holds the lock the other side takes second."""

    @staticmethod
    def _db(taken: bool) -> MagicMock:
        db = MagicMock()
        db.execute = AsyncMock(return_value=MagicMock(scalar_one=MagicMock(return_value=taken)))
        return db

    async def test_it_answers_that_it_took_a_free_lock(self):
        db = self._db(taken=True)

        assert await try_hold_name(db, LockScope.COLLECTION_TEARDOWN, "handbook") is True

    async def test_it_answers_no_for_one_somebody_holds(self):
        db = self._db(taken=False)

        assert await try_hold_name(db, LockScope.COLLECTION_TEARDOWN, "handbook") is False

    async def test_it_asks_postgres_for_the_variant_that_does_not_block(self):
        """The whole point: `pg_advisory_xact_lock` here would be the deadlock
        this function exists to avoid, and the two read almost the same."""
        db = self._db(taken=True)

        await try_hold_name(db, LockScope.COLLECTION_TEARDOWN, "handbook")

        assert "pg_try_advisory_xact_lock" in str(db.execute.await_args.args[0])


class TestGeneratedMedia:
    """The organization's generated media rows cascade with it, so the job queued
    in the purge's transaction is the only record of the bytes left (#2310)."""

    async def test_its_prefix_rides_the_queued_cleanup_rather_than_a_spawned_task(self):
        org, db, mocks = _purge(snapshot=[], authoritative=[])
        with _patched(mocks), patch("app.core.background.spawn_after_commit") as spawned:
            await OrganizationService(db).purge(org)

        assert mocks["dispatch"].call_args.kwargs["prefixes"] == [f"generated_{org.id}"]
        assert mocks["dispatch"].call_args.kwargs["organization_id"] == org.id
        assert [call.kwargs["name"] for call in spawned.call_args_list] == ["org_purge_media"]
        for call in spawned.call_args_list:
            call.args[1].close()


async def test_organization_purge_includes_its_personal_coding_sessions() -> None:
    org, db, mocks = _purge(snapshot=[], authoritative=[])
    await _run(org, db, mocks)
    mocks["coding_purge"].assert_awaited_once_with(organization_id=org.id)


@pytest.fixture(autouse=True)
def no_subscription_memberships(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.subscription_accounts.member_repo.list_user_ids", AsyncMock(return_value=[])
    )


class TestAConnectionAnotherChangeHolds:
    """Once it holds the organization's row, the purge takes the organization's
    connections without waiting: a change holding one may be waiting for that row."""

    @staticmethod
    def _locked(sqlstate: str) -> tuple:
        org, db, mocks = _purge(snapshot=[], authoritative=[])
        mocks["service_connection_repo"].lock_owned_nowait = AsyncMock(
            side_effect=DBAPIError("SELECT", {}, _PostgresError(sqlstate))
        )
        return org, db, mocks

    async def test_it_refuses_and_deletes_nothing(self):
        org, db, mocks = self._locked("55P03")

        with pytest.raises(ConcurrentChangeError) as refused:
            await _run(org, db, mocks)

        assert refused.value.details == {"org_id": org.id}
        mocks["organization_repo"].delete.assert_not_awaited()

    async def test_any_other_failure_is_not_taken_for_a_busy_connection(self):
        org, db, mocks = self._locked("40P01")

        with pytest.raises(DBAPIError):
            await _run(org, db, mocks)
