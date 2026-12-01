"""A Dropbox account, synced into a real collection, searched, changed and synced again (#3301).

The acceptance criteria are claims about the whole path: a configured source populates a
collection existing retrieval can search; a second sync stops after one request per
folder, skips what is unchanged without downloading it, updates what changed and removes
what was deleted; and a listing that could not see everything, or a folder that moved,
removes nothing. This runs the real `_run_source_sync` against real Postgres and
pgvector, with the fake account from `tests/dropbox_fake.py` below the HTTP client and
the bag-of-words embedder from the website test.
"""

import uuid
from collections.abc import AsyncGenerator, Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.secret_kinds import DropboxAppSecret
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization
from app.db.models.rag_document import RAGDocument
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.user import User
from app.repositories import sync_log as sync_log_repo
from app.repositories import sync_source as sync_source_repo
from app.services.rag.connectors.dropbox import DropboxConnector
from app.services.rag.filters import RetrievalQuery, UnscopedScope
from app.services.rag.vectorstore import PgVectorStore
from app.worker.tasks import rag_tasks
from tests.dropbox_fake import (
    APP_KEY,
    APP_SECRET,
    REFRESH_TOKEN,
    DropboxAccount,
    reset,
)
from tests.integration.test_web_source_sync import _store

pytestmark = pytest.mark.anyio

COLLECTION = "dropboxsync"
CREDENTIAL = DropboxAppSecret(app_key=APP_KEY, app_secret=APP_SECRET, refresh_token=REFRESH_TOKEN)
CONFIG: dict[str, Any] = {"folders": ["/Handbook"]}


class _Fast(DropboxConnector):
    RETRY_BACKOFF = 0.0


@pytest.fixture(autouse=True)
async def _clean_runtime_table(engine: AsyncEngine) -> AsyncGenerator[None]:
    """The runtime table is not a model, so the suite's reset does not reach it."""
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{COLLECTION}"))
    yield
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{COLLECTION}"))


@pytest.fixture
def account() -> Iterator[DropboxAccount]:
    dropbox = DropboxAccount()
    dropbox.add("handbook", "Handbook")
    dropbox.add("hr", "HR", parent="handbook")
    dropbox.add(
        "welcome", "Welcome.md", parent="handbook", content=b"Welcome to the company handbook."
    )
    dropbox.add("leave", "leave.md", parent="hr", content=b"Annual leave is twenty days a year.")
    dropbox.add(
        "laptops",
        "laptops.txt",
        parent="handbook",
        content=b"Laptops are replaced every three years.",
    )
    dropbox.add_paper(
        "intro", "Intro.paper", "Paper pages describe onboarding steps.\n", parent="handbook"
    )
    dropbox.add("photo", "team.png", parent="handbook", content=b"\x89PNG")

    def store_on(**kwargs: Any) -> PgVectorStore:
        return _store(kwargs["engine"])

    with (
        patch.object(rag_tasks, "VectorStore", side_effect=store_on),
        patch.object(
            rag_tasks, "_connector_credential", new=AsyncMock(return_value=(CREDENTIAL, None))
        ),
        patch.dict(
            rag_tasks.CONNECTOR_REGISTRY,
            {"dropbox": lambda: _Fast(transport=httpx.MockTransport(dropbox.handler))},
        ),
    ):
        yield dropbox


def _base(organization_id: uuid.UUID) -> KnowledgeBase:
    return KnowledgeBase(
        id=uuid.uuid4(),
        name=COLLECTION,
        scope=KBScope.ORG.value,
        collection_name=COLLECTION,
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        organization_id=organization_id,
        visibility="org",
    )


async def _source(engine: AsyncEngine, config: dict[str, Any] = CONFIG) -> str:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Ada")
        db.add(user)
        await db.flush()
        organization = Organization(
            name="Contoso", slug=f"contoso-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id
        )
        db.add(organization)
        await db.flush()
        base = _base(organization.id)
        db.add(base)
        await db.flush()
        source = await sync_source_repo.create(
            db,
            name="Handbook",
            connector_type="dropbox",
            config=config,
            organization_id=organization.id,
            collection_name=COLLECTION,
            knowledge_base_id=base.id,
        )
        await db.commit()
        return str(source.id)


async def _sync(engine: AsyncEngine, source_id: str) -> SyncLog:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        source = await db.get(SyncSource, uuid.UUID(source_id))
        assert source is not None
        log = await sync_log_repo.create(
            db,
            source="dropbox",
            collection_name=COLLECTION,
            mode="new_only",
            sync_source_id=uuid.UUID(source_id),
            knowledge_base_id=source.knowledge_base_id,
            organization_id=source.organization_id,
        )
        await db.commit()
        log_id = log.id
    await rag_tasks._run_source_sync(source_id, sync_log_id=str(log_id))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        finished = await db.get(SyncLog, log_id)
        assert finished is not None
        return finished


async def _tracked(db: AsyncSession) -> set[str]:
    rows = await db.execute(
        select(RAGDocument.source_path).where(RAGDocument.collection_name == COLLECTION)
    )
    return {path for (path,) in rows.all() if path}


async def _names(db: AsyncSession) -> dict[str, str]:
    rows = await db.execute(
        select(RAGDocument.source_path, RAGDocument.filename).where(
            RAGDocument.collection_name == COLLECTION
        )
    )
    return {path: name for path, name in rows.all() if path}


async def _found(engine: AsyncEngine, query: str, *, limit: int = 1) -> list[str]:
    results = await _store(engine).search(
        COLLECTION, query, RetrievalQuery(scope=UnscopedScope()), limit=limit
    )
    return [r.metadata.get("source_path", "") for r in results]


def _address(item_id: str) -> str:
    return f"dropbox://id:{item_id}"


ALL = {_address(i) for i in ("welcome", "leave", "laptops", "intro")}


def _downloads(account: DropboxAccount) -> int:
    return sum(1 for p in account.paths("content.dropboxapi.com") if p == "files/download")


def _listings(account: DropboxAccount) -> int:
    return account.paths("api.dropboxapi.com").count("files/list_folder")


async def test_a_folder_is_searchable_and_a_second_sync_stops_after_one_request(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)

    first = await _sync(engine, source_id)

    assert (first.status, first.ingested, first.failed, first.removed) == ("done", 4, 0, 0)
    assert await _tracked(db) == ALL
    assert await _found(engine, "annual leave days") == [_address("leave")]
    assert await _found(engine, "paper onboarding steps") == [_address("intro")]
    listed = _listings(account)
    account.requests.clear()

    again = await _sync(engine, source_id)

    assert (again.status, again.total_files, again.ingested, again.removed) == ("done", 0, 0, 0)
    assert _listings(account) == 0 and listed > 0, "a quiet cursor still listed the folder"
    assert account.paths("api.dropboxapi.com") == ["oauth2/token", "files/list_folder/continue"]
    assert _downloads(account) == 0
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.sync_state is not None
    assert source.sync_state["version"].startswith("dropbox/1 ")


async def test_a_rename_a_delete_and_an_edit_download_one_file_and_show_the_new_name(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.requests.clear()

    account.rename("welcome", "Start here.md")
    account.edit("leave", b"Annual leave is now thirty days, carried over once.")
    account.delete("laptops")

    second = await _sync(engine, source_id)

    assert (second.status, second.updated, second.removed, second.skipped) == ("done", 1, 1, 2)
    assert _downloads(account) == 1, "only the edited file crossed the wire"
    assert await _tracked(db) == ALL - {_address("laptops")}
    await db.rollback()
    assert (await _names(db))[_address("welcome")] == "Start here.md"
    assert await _found(engine, "thirty carried") == [_address("leave")]


async def test_a_reset_cursor_relists_and_downloads_nothing(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.requests.clear()
    account.queue("files/list_folder/continue", reset())

    again = await _sync(engine, source_id)

    assert (again.status, again.removed, again.failed, again.skipped) == ("done", 0, 0, 4)
    assert _listings(account) > 0
    assert _downloads(account) == 0
    assert await _tracked(db) == ALL


async def test_a_renamed_configured_folder_fails_and_removes_nothing_then_the_edited_config_keeps_every_document(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.requests.clear()

    account.rename("handbook", "Manual")
    failed = await _sync(engine, source_id)

    assert failed.status == "error"
    assert failed.error_message is not None
    assert "There is no folder /Handbook in this Dropbox" in failed.error_message
    assert await _tracked(db) == ALL

    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        source = await session.get(SyncSource, uuid.UUID(source_id))
        assert source is not None
        source.config = {"folders": ["/Manual"]}
        await session.commit()
    account.requests.clear()

    moved = await _sync(engine, source_id)

    assert (moved.status, moved.removed, moved.failed, moved.skipped) == ("done", 0, 0, 4)
    assert _downloads(account) == 0
    assert await _tracked(db) == ALL


async def test_a_subfolder_dropbox_refused_removes_nothing_and_says_which(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)

    account.delete("laptops")
    account.edit("welcome", b"The handbook is now longer.")
    account.queue(
        "files/list_folder",
        httpx.Response(
            200,
            json={
                "entries": [
                    {".tag": "folder", "name": "HR", "id": "id:hr"},
                    {
                        ".tag": "file",
                        "name": "Welcome.md",
                        "id": "id:welcome",
                        "is_downloadable": True,
                        "size": 5,
                        "content_hash": "a" * 64,
                    },
                ],
                "cursor": "c",
                "has_more": False,
            },
        ),
        httpx.Response(403, json={"error": {".tag": "no_permission"}}),
    )
    partial = await _sync(engine, source_id)

    assert (partial.status, partial.removed, partial.failed) == ("error", 0, 1)
    assert partial.error_message is not None
    assert "The folder HR could not be listed" in partial.error_message
    assert "no_permission" in partial.error_message
    assert await _tracked(db) == ALL


@pytest.mark.security
async def test_a_revoked_token_flags_the_source_and_the_next_good_run_clears_it(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.refresh_token = "someone-elses-token"

    refused = await _sync(engine, source_id)

    assert refused.status == "error"
    assert refused.error_message is not None
    assert "invalid_grant" in refused.error_message
    assert REFRESH_TOKEN not in refused.error_message and APP_SECRET not in refused.error_message
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.credential_refused_at is not None
    assert REFRESH_TOKEN not in (source.last_error or "")
    assert await _tracked(db) == ALL

    account.refresh_token = REFRESH_TOKEN
    healed = await _sync(engine, source_id)

    assert healed.status == "done"
    await db.rollback()
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.credential_refused_at is None


async def test_a_cloud_only_file_fails_with_its_name_and_keeps_its_earlier_document(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    # The file stops being downloadable: Dropbox now holds it only as a cloud document.
    account.node("welcome").cloud_only = True
    account.node("welcome").export_options = ["docx"]
    account.requests.clear()
    account.edit("welcome", b"Welcome to the company handbook.")

    failed = await _sync(engine, source_id)

    assert (failed.status, failed.failed, failed.removed) == ("error", 1, 0)
    assert failed.error_message is not None
    assert "Welcome.md: Welcome.md is a Dropbox cloud document" in failed.error_message
    assert await _tracked(db) == ALL
    assert _downloads(account) == 0


async def test_a_paper_edit_is_picked_up_by_the_first_run_after_dropbox_saves_the_file(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.edit_paper("intro", "Paper pages now describe payroll instead.\n")

    before_save = await _sync(engine, source_id)

    assert (before_save.status, before_save.total_files, before_save.updated) == ("done", 0, 0)
    assert await _found(engine, "payroll") != [_address("intro")]

    account.save_paper("intro")
    after_save = await _sync(engine, source_id)

    assert (after_save.status, after_save.updated, after_save.skipped) == ("done", 1, 3)
    assert await _found(engine, "payroll instead") == [_address("intro")]

    quiet = await _sync(engine, source_id)

    assert (quiet.status, quiet.total_files) == ("done", 0)


TEAM_CONFIG: dict[str, Any] = {"folders": ["/"], "space": "team"}
TEAM = {f"dropbox://id:{i}" for i in ("plan", "rules")}


def _team(account: DropboxAccount) -> None:
    """The member's home (holding /Handbook) becomes `Dawid W` in a team root (factbase 6.12)."""
    account.team_space()
    account.add_team_folder("teamdir", "Team dir")
    account.add("plan", "plan.md", parent="teamdir", content=b"The roadmap plan ships quarterly.")
    account.add("rules", "rules.md", parent="team-root", content=b"Team rules: reply in a day.")


def _rooted(account: DropboxAccount) -> bool:
    return any("dropbox-api-path-root" in r.headers for r in account.requests)


async def _set_config(engine: AsyncEngine, source_id: str, config: dict[str, Any]) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        source = await session.get(SyncSource, uuid.UUID(source_id))
        assert source is not None
        source.config = config
        await session.commit()


async def test_a_personal_source_on_a_team_account_still_stops_after_one_request_per_folder(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    """A source stored before Space existed reads and stops exactly as it did."""
    _team(account)
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.requests.clear()

    again = await _sync(engine, source_id)

    assert (again.status, again.total_files) == ("done", 0)
    assert account.paths("api.dropboxapi.com") == ["oauth2/token", "files/list_folder/continue"]
    assert not _rooted(account)
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.sync_state is not None
    assert source.sync_state["version"].startswith("dropbox/1 ")
    assert await _tracked(db) == ALL


async def test_writing_personal_explicitly_relists_once_and_downloads_nothing(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    source_id = await _source(engine)
    await _sync(engine, source_id)
    await _set_config(engine, source_id, {**CONFIG, "space": "personal"})
    account.requests.clear()

    again = await _sync(engine, source_id)

    assert (again.status, again.removed, again.skipped) == ("done", 0, 4)
    assert _listings(account) > 0 and _downloads(account) == 0
    assert not any(p.startswith("users/") for p in account.paths())
    assert await _tracked(db) == ALL


async def test_a_team_source_reads_the_team_top_without_the_own_folder_and_then_stops_early(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    _team(account)
    source_id = await _source(engine, TEAM_CONFIG)

    first = await _sync(engine, source_id)

    assert (first.status, first.ingested, first.failed) == ("done", 2, 0)
    assert await _tracked(db) == TEAM, "the member's own folder was read by Team space"
    assert await _found(engine, "roadmap quarterly") == [_address("plan")]
    account.requests.clear()

    again = await _sync(engine, source_id)

    assert (again.status, again.total_files) == ("done", 0)
    assert account.paths("api.dropboxapi.com") == [
        "oauth2/token",
        "users/get_current_account",
        "files/list_folder/continue",
    ]
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.sync_state is not None
    assert source.sync_state["version"].startswith("dropbox-team/1 ")

    account.add("new", "new.md", parent="teamdir", content=b"A new team note about budgets.")
    changed = await _sync(engine, source_id)

    assert (changed.status, changed.ingested, changed.skipped) == ("done", 1, 2)


async def test_switching_a_source_to_the_team_space_drops_the_own_folder_after_a_full_listing(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    """The own folder's documents go because Team space no longer lists them.

    They are removed by the ordinary pass after a complete listing - nothing failed,
    and nothing a listing still names is touched - and the team's files come in.
    """
    _team(account)
    source_id = await _source(engine)
    await _sync(engine, source_id)
    await _set_config(engine, source_id, TEAM_CONFIG)
    account.requests.clear()

    switched = await _sync(engine, source_id)

    assert (switched.status, switched.failed, switched.ingested, switched.removed) == (
        "done",
        0,
        2,
        len(ALL),
    )
    assert "files/list_folder/continue" not in account.paths(), "a personal cursor was continued"
    assert await _tracked(db) == TEAM


@pytest.mark.security
async def test_a_team_source_without_account_info_is_flagged_and_removes_nothing(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    _team(account)
    source_id = await _source(engine, TEAM_CONFIG)
    await _sync(engine, source_id)
    account.granted_scopes = ("files.metadata.read", "files.content.read")
    account.requests.clear()

    refused = await _sync(engine, source_id)

    assert refused.status == "error"
    assert refused.error_message is not None
    assert "account_info.read" in refused.error_message
    assert not any(p.startswith("files/") for p in account.paths())
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.credential_refused_at is not None
    assert await _tracked(db) == TEAM


async def test_a_team_source_naming_the_own_folder_fails_and_removes_nothing(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    _team(account)
    source_id = await _source(engine, TEAM_CONFIG)
    await _sync(engine, source_id)
    await _set_config(engine, source_id, {"folders": ["/", "/Dawid W"], "space": "team"})

    refused = await _sync(engine, source_id)

    assert refused.status == "error"
    assert refused.error_message is not None
    assert "/Dawid W is your own Dropbox folder" in refused.error_message
    assert await _tracked(db) == TEAM


@pytest.mark.security
async def test_a_new_file_with_the_same_bytes_as_another_never_replaces_it(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    """Two files, one content: each keeps its own document and row.

    The ingest's last-resort match by content hash used to take the tracked file's
    document for the new file's earlier copy, delete its vectors and retire its row,
    so a file still listed vanished from the collection with nothing removed.
    """
    source_id = await _source(engine)
    await _sync(engine, source_id)
    account.add("copy", "copy.md", parent="hr", content=b"Welcome to the company handbook.")

    second = await _sync(engine, source_id)

    assert (second.status, second.ingested, second.updated, second.removed) == ("done", 1, 0, 0)
    assert await _tracked(db) == ALL | {_address("copy")}
    found = await _found(engine, "welcome company handbook", limit=5)
    assert {_address("welcome"), _address("copy")} <= set(found)


async def test_a_personal_source_typed_with_the_own_folders_name_syncs_and_stops_early(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    """On a team account the own folder shows as /Dawid W; Personal reads it as /."""
    _team(account)
    source_id = await _source(engine, {"folders": ["/Dawid W/Handbook"]})

    first = await _sync(engine, source_id)

    assert (first.status, first.ingested, first.failed) == ("done", 4, 0)
    assert await _tracked(db) == ALL
    assert not _rooted(account)
    account.requests.clear()

    again = await _sync(engine, source_id)

    assert (again.status, again.total_files) == ("done", 0)
    assert account.paths("api.dropboxapi.com") == ["oauth2/token", "files/list_folder/continue"]
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.sync_state is not None
    assert source.sync_state["version"].startswith("dropbox/1 ")


@pytest.mark.security
async def test_a_real_path_whose_lookup_is_refused_fails_flags_nothing_and_then_keeps_every_document(
    engine: AsyncEngine, db: AsyncSession, account: DropboxAccount
) -> None:
    _team(account)
    source_id = await _source(engine)
    await _sync(engine, source_id)
    await _set_config(engine, source_id, {"folders": ["/Dawid W/Handbook"]})
    account.granted_scopes = ("files.metadata.read", "files.content.read")

    refused = await _sync(engine, source_id)

    assert refused.status == "error"
    assert refused.error_message is not None
    assert "There is no folder /Dawid W/Handbook in this Dropbox" in refused.error_message
    source = await db.get(SyncSource, uuid.UUID(source_id))
    assert source is not None and source.credential_refused_at is None
    assert await _tracked(db) == ALL

    account.granted_scopes = ("files.metadata.read", "files.content.read", "account_info.read")
    account.requests.clear()
    healed = await _sync(engine, source_id)

    assert (healed.status, healed.removed, healed.skipped) == ("done", 0, 4)
    assert _downloads(account) == 0, "the same files under the other spelling were downloaded"
    assert await _tracked(db) == ALL
