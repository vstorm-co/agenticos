"""The tenant boundary under /rag, one predicate and one resolver at a time.

`tests/integration/test_platform_flows.py` proves the boundary holds through
the real routes against a real database - that is the test which would have
caught the bug, and it asserts refusals. This file covers the same module from
underneath: the rows a request in that suite never produces (an app-scoped
collection, an id that is not a UUID) and the success paths a refusal test
cannot reach.

The repositories are replaced with an in-memory set of rows that filters the way
the real query does, so `list_by_collection_name` returning two candidates for
one name - the case that makes `get_by_collection_name` unsafe - is expressible
here rather than only against Postgres.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.rag_document import RAGDocument
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.vector_tables import MAX_COLLECTION_NAME_LENGTH
from app.repositories import collection_teardown_repo, rag_document_repo
from app.repositories.knowledge_base import choose_for_collection
from app.repositories.rag_document import CollectionScope
from app.repositories.sync_log import SyncLogScope
from app.services.authz import PrincipalService
from app.services.authz.types import Credential, Execution, Principal
from app.services.collection_access import (
    _CLAIM_WAIT_MS,
    CollectionAccessService,
    personal_owner_is_member,
    readable_kb,
    writable_kb,
)

pytestmark = pytest.mark.anyio
HOME_ORG = uuid.uuid4()
OTHER_ORG = uuid.uuid4()
CALLER = uuid.uuid4()
STRANGER = uuid.uuid4()


def _ctx(
    *,
    organization_id: uuid.UUID = HOME_ORG,
    user_id: uuid.UUID = CALLER,
    role: str = OrgRoleName.OWNER.value,
    app_admin: bool = False,
) -> Principal:
    return Principal(
        user_id=user_id,
        organization_id=organization_id,
        active_member_role=role,
        account_is_app_admin=app_admin,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _kb(
    collection_name: str,
    *,
    scope: KBScope = KBScope.ORG,
    organization_id: uuid.UUID | None = HOME_ORG,
    owner_user_id: uuid.UUID | None = None,
    visibility: str = Visibility.PRIVATE.value,
) -> KnowledgeBase:
    return KnowledgeBase(
        id=uuid.uuid4(),
        name=collection_name,
        collection_name=collection_name,
        scope=scope.value,
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        visibility=visibility,
        ingestion_config={},
        embedding_model="text-embedding-3-large",
        embedding_dim=3072,
        created_at=datetime.now(UTC),
    )


def _source(
    *,
    organization_id: uuid.UUID,
    knowledge_base: KnowledgeBase | None = None,
    collection_name: str = "handbook",
) -> SyncSource:
    """A source recording `knowledge_base` - the base it was created on (#2551)."""
    return SyncSource(
        id=uuid.uuid4(),
        organization_id=organization_id,
        name="Drive",
        connector_type="gdrive",
        collection_name=collection_name
        if knowledge_base is None
        else knowledge_base.collection_name,
        knowledge_base_id=None if knowledge_base is None else knowledge_base.id,
        config={},
        is_active=True,
    )


@dataclass
class Rows:
    """Everything the fake repositories know about."""

    collections: list[KnowledgeBase] = field(default_factory=list)
    accessible: list[KnowledgeBase] = field(default_factory=list)
    documents: list[RAGDocument] = field(default_factory=list)
    sources: list[SyncSource] = field(default_factory=list)
    logs: list[SyncLog] = field(default_factory=list)
    grants: dict[tuple[uuid.UUID, uuid.UUID], GrantLevel] = field(default_factory=dict)


@pytest.fixture
def rows() -> Rows:
    return Rows()


@pytest.fixture(autouse=True)
def _grant_repo(rows: Rows, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the shared row policy the grants in this fixture.

    Autouse because the predicate functions consult it without going through
    the service fixture - a bare `readable_kb` call on an org row already can.
    """
    from app.repositories import resource_grant_repo

    async def get_level(
        _db: object,
        *,
        organization_id: uuid.UUID,
        subject_user_id: uuid.UUID,
        resource_type: str,
        resource_id: uuid.UUID,
    ) -> GrantLevel | None:
        del organization_id, resource_type
        return rows.grants.get((subject_user_id, resource_id))

    async def list_shared_ids(
        _db: object,
        *,
        organization_id: uuid.UUID,
        subject_user_id: uuid.UUID,
        resource_type: str,
        minimum_level: GrantLevel,
    ) -> list[uuid.UUID]:
        del organization_id, resource_type, minimum_level
        return [rid for uid, rid in rows.grants if uid == subject_user_id]

    monkeypatch.setattr(resource_grant_repo, "get_level", get_level)
    monkeypatch.setattr(resource_grant_repo, "list_shared_ids", list_shared_ids)


@pytest.fixture
def service(rows: Rows, monkeypatch: pytest.MonkeyPatch) -> CollectionAccessService:
    from app.repositories import (
        collection_teardown_repo,
        knowledge_base_repo,
        rag_document_repo,
        sync_log_repo,
        sync_source_repo,
    )

    async def list_by_collection_name(_db: object, collection_name: str) -> list[KnowledgeBase]:
        return [kb for kb in rows.collections if kb.collection_name == collection_name]

    async def not_reserved(_db: object, _name: str) -> bool:
        return False

    monkeypatch.setattr(collection_teardown_repo, "is_reserved", not_reserved)
    monkeypatch.setattr(
        "app.services.authz.collection_policy.member_repo.get_active",
        AsyncMock(return_value=MagicMock()),
    )
    monkeypatch.setattr(rag_document_repo, "holds_unfiled_outside", AsyncMock(return_value=False))
    monkeypatch.setattr(
        rag_document_repo, "table_holds_chunks_outside", AsyncMock(return_value=False)
    )

    def by_id[T: RAGDocument | SyncSource | SyncLog | KnowledgeBase](
        table: str,
    ) -> Callable[[object, uuid.UUID], Awaitable[T | None]]:
        """A `get_by_id` that reads the list at call time.

        Closing over `getattr(rows, table)` instead of the list itself: a test
        that assigns `rows.documents = [...]` rebinds the attribute, and a
        closure over the original list would never see the row.
        """

        async def get(_db: object, row_id: uuid.UUID) -> T | None:
            return next((row for row in getattr(rows, table) if row.id == row_id), None)

        return get

    async def sources_by(
        _db: object,
        *,
        organization_id: uuid.UUID | None = None,
        knowledge_base_id: uuid.UUID | None = None,
        collection_name: str | None = None,
        for_update: bool = False,
    ) -> list[SyncSource]:
        del for_update
        return [
            source
            for source in rows.sources
            if (knowledge_base_id is None or source.knowledge_base_id == knowledge_base_id)
            and (collection_name is None or source.collection_name == collection_name)
            and (organization_id is None or source.organization_id == organization_id)
        ]

    async def list_for_knowledge_bases(
        _db: object, knowledge_base_ids: list[uuid.UUID]
    ) -> list[SyncSource]:
        return [source for source in rows.sources if source.knowledge_base_id in knowledge_base_ids]

    async def update_source(_db: object, source_id: uuid.UUID, **updates: object) -> SyncSource:
        source = next(row for row in rows.sources if row.id == source_id)
        for key, value in updates.items():
            setattr(source, key, value)
        return source

    async def is_in_collection_scope(
        _db: object, doc_id: uuid.UUID, *, scope: CollectionScope
    ) -> bool:
        """`in_collection_scope`, over these rows: filed under the base, or unfiled
        and tagged with its tenant when the base takes unfiled rows."""
        doc = next(row for row in rows.documents if row.id == doc_id)
        owned = doc.knowledge_base_id == scope.knowledge_base_id or (
            scope.takes_unfiled
            and doc.knowledge_base_id is None
            and (doc.organization_id == scope.tenant)
        )
        return doc.collection_name == scope.collection_name and owned

    monkeypatch.setattr(knowledge_base_repo, "list_by_collection_name", list_by_collection_name)
    monkeypatch.setattr(sync_source_repo, "get_all", sources_by)
    monkeypatch.setattr(sync_source_repo, "list_for_knowledge_bases", list_for_knowledge_bases)
    monkeypatch.setattr(sync_source_repo, "update", update_source)
    monkeypatch.setattr(rag_document_repo, "is_in_collection_scope", is_in_collection_scope)
    monkeypatch.setattr(knowledge_base_repo, "get_by_id", by_id("collections"))
    monkeypatch.setattr(rag_document_repo, "get_by_id", by_id("documents"))
    monkeypatch.setattr(sync_source_repo, "get_by_id", by_id("sources"))
    monkeypatch.setattr(sync_source_repo, "lock", by_id("sources"))
    monkeypatch.setattr(sync_log_repo, "get_by_id", by_id("logs"))
    monkeypatch.setattr(
        "app.services.collection_access.hold_name_within", AsyncMock(return_value=True)
    )
    result = MagicMock()
    result.scalars.return_value.all.side_effect = lambda: rows.accessible
    return CollectionAccessService(db=MagicMock(execute=AsyncMock(return_value=result)))


class TestWhoMayReadACollection:
    """`readable_kb`: the rule `/rag` and `/kb` share, scope and grants included."""

    async def test_an_org_collection_is_readable_by_a_role_that_sees_the_whole_org(
        self, mock_db_session: AsyncSession
    ) -> None:
        assert await readable_kb(mock_db_session, _ctx(), _kb("handbook"))

    async def test_a_private_org_collection_is_hidden_from_a_member_who_does_not_own_it(
        self,
        mock_db_session: AsyncSession,
    ) -> None:
        """The matrix says Member holds `collections:view: shared` - a private
        row someone else owns is exactly what that scope does not reach. This
        was the hole: any member could read any org collection.
        """
        kb = _kb("handbook", owner_user_id=STRANGER)

        assert not await readable_kb(mock_db_session, _ctx(role=OrgRoleName.MEMBER.value), kb)

    async def test_a_member_reads_their_own_and_the_org_visible_collections(
        self, mock_db_session: AsyncSession
    ) -> None:
        member = _ctx(role=OrgRoleName.MEMBER.value)

        assert await readable_kb(mock_db_session, member, _kb("mine", owner_user_id=CALLER))
        assert await readable_kb(
            mock_db_session,
            member,
            _kb("shared", owner_user_id=STRANGER, visibility=Visibility.ORG.value),
        )

    async def test_a_grant_lifts_one_collection_into_reach_without_a_promotion(
        self, mock_db_session: AsyncSession, rows: Rows
    ) -> None:
        kb = _kb("handbook", owner_user_id=STRANGER)
        viewer = _ctx(role=OrgRoleName.VIEWER.value)

        assert not await readable_kb(mock_db_session, viewer, kb)
        rows.grants[(CALLER, kb.id)] = GrantLevel.READ
        assert await readable_kb(mock_db_session, viewer, kb)

    async def test_an_organizations_collection_is_not_readable_from_another_organization(
        self,
        mock_db_session: AsyncSession,
    ) -> None:
        """Even by the user who owns the row - the organization is checked, not the owner."""
        kb = _kb("handbook", organization_id=OTHER_ORG, owner_user_id=CALLER)

        assert not await readable_kb(mock_db_session, _ctx(), kb)

    async def test_an_org_collection_with_no_organization_matches_no_caller(
        self, mock_db_session: AsyncSession
    ) -> None:
        assert not await readable_kb(mock_db_session, _ctx(), _kb("orphan", organization_id=None))

    async def test_a_personal_collection_is_readable_only_by_its_owner(
        self, mock_db_session: AsyncSession
    ) -> None:
        kb = _kb("notes", scope=KBScope.PERSONAL, owner_user_id=CALLER)

        assert await readable_kb(mock_db_session, _ctx(), kb)
        assert not await readable_kb(mock_db_session, _ctx(user_id=STRANGER), kb)

    async def test_a_personal_collection_follows_its_owner_but_an_org_base_does_not(
        self, mock_db_session: AsyncSession
    ) -> None:
        personal = _kb(
            "notes", scope=KBScope.PERSONAL, organization_id=OTHER_ORG, owner_user_id=CALLER
        )
        assert await readable_kb(mock_db_session, _ctx(), personal)
        assert not await readable_kb(mock_db_session, _ctx(user_id=STRANGER), personal)
        organization_base = _kb("handbook", organization_id=OTHER_ORG, owner_user_id=CALLER)
        assert not await readable_kb(mock_db_session, _ctx(), organization_base)

    async def test_a_key_reaches_its_issuers_personal_collection_only_within_its_scopes(
        self, mock_db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Codex on #2062: an `agents:view` key read and deleted personal documents."""
        monkeypatch.setattr(
            "app.services.authz.collection_policy.member_repo.get_active",
            AsyncMock(return_value=MagicMock()),
        )
        kb = _kb("notes", scope=KBScope.PERSONAL, owner_user_id=CALLER)

        def key(*perms: Perm) -> Principal:
            return Principal(
                user_id=CALLER,
                organization_id=HOME_ORG,
                active_member_role=OrgRoleName.OWNER.value,
                api_key_id=uuid.uuid4(),
                key_scopes=frozenset(perms),
                credential=Credential.API_KEY,
                execution=Execution.REQUEST,
                impersonator_id=None,
                deployment_admin_granted=False,
                account_is_app_admin=False,
            )

        assert not await readable_kb(mock_db_session, key(Perm.AGENTS_VIEW), kb)
        assert not await writable_kb(mock_db_session, key(Perm.AGENTS_VIEW), kb)
        assert await readable_kb(mock_db_session, key(Perm.COLLECTIONS_VIEW), kb)
        assert not await writable_kb(mock_db_session, key(Perm.COLLECTIONS_VIEW), kb)
        assert await writable_kb(mock_db_session, key(Perm.COLLECTIONS_EDIT), kb)

    async def test_an_app_collection_is_readable_by_everyone(
        self, mock_db_session: AsyncSession
    ) -> None:
        """Deployment-wide by design: created only by a platform admin, for everyone."""
        kb = _kb("templates", scope=KBScope.APP, organization_id=None)

        assert await readable_kb(
            mock_db_session, _ctx(user_id=STRANGER, organization_id=OTHER_ORG), kb
        )


class TestWhoMayWriteToACollection:
    @pytest.mark.security
    async def test_an_owner_who_left_its_organization_reads_their_personal_base_but_not_writes(
        self, mock_db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """It embeds on that organization's key, which a leaver no longer spends (F-941)."""
        active = AsyncMock(return_value=None)
        monkeypatch.setattr("app.services.authz.collection_policy.member_repo.get_active", active)
        kb = _kb("notes", scope=KBScope.PERSONAL, owner_user_id=CALLER, organization_id=OTHER_ORG)
        elsewhere = _ctx(organization_id=HOME_ORG)

        assert await readable_kb(mock_db_session, elsewhere, kb)
        assert not await writable_kb(mock_db_session, elsewhere, kb)
        assert active.await_args.kwargs == {"organization_id": OTHER_ORG, "user_id": CALLER}

        active.return_value = MagicMock()
        assert await writable_kb(mock_db_session, elsewhere, kb)

    async def test_a_personal_base_whose_owner_was_deleted_has_no_member_behind_it(
        self, mock_db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Deleting the user sets owner_user_id to NULL; nobody's membership spends the key."""
        active = AsyncMock(return_value=MagicMock())
        monkeypatch.setattr("app.services.authz.collection_policy.member_repo.get_active", active)
        kb = _kb("notes", scope=KBScope.PERSONAL, owner_user_id=None, organization_id=HOME_ORG)

        assert not await personal_owner_is_member(mock_db_session, kb)
        active.assert_not_awaited()

    async def test_a_personal_base_outside_any_organization_needs_no_membership(
        self, mock_db_session: AsyncSession
    ) -> None:
        kb = _kb("notes", scope=KBScope.PERSONAL, owner_user_id=CALLER, organization_id=None)
        assert await writable_kb(mock_db_session, _ctx(), kb)

    async def test_an_owner_role_writes_any_org_collection(
        self, mock_db_session: AsyncSession
    ) -> None:
        assert await writable_kb(mock_db_session, _ctx(), _kb("handbook"))

    async def test_a_member_writes_their_own_collection_and_not_a_strangers(
        self, mock_db_session: AsyncSession
    ) -> None:
        """`collections:edit: own` - and org-wide visibility only shares *reading*."""
        member = _ctx(role=OrgRoleName.MEMBER.value)

        assert await writable_kb(mock_db_session, member, _kb("mine", owner_user_id=CALLER))
        assert not await writable_kb(
            mock_db_session,
            member,
            _kb("shared", owner_user_id=STRANGER, visibility=Visibility.ORG.value),
        )

    async def test_an_edit_grant_admits_a_caller_whose_role_does_not(
        self, mock_db_session: AsyncSession, rows: Rows
    ) -> None:
        kb = _kb("handbook", owner_user_id=STRANGER)
        member = _ctx(role=OrgRoleName.MEMBER.value)

        assert not await writable_kb(mock_db_session, member, kb)
        rows.grants[(CALLER, kb.id)] = GrantLevel.EDIT
        assert await writable_kb(mock_db_session, member, kb)

    async def test_a_read_grant_does_not_admit_a_write(
        self, mock_db_session: AsyncSession, rows: Rows
    ) -> None:
        kb = _kb("handbook", owner_user_id=STRANGER)
        rows.grants[(CALLER, kb.id)] = GrantLevel.READ

        assert not await writable_kb(mock_db_session, _ctx(role=OrgRoleName.MEMBER.value), kb)

    async def test_an_app_collection_is_writable_only_by_a_platform_admin(
        self, mock_db_session: AsyncSession
    ) -> None:
        """Everyone reads it, so a single tenant editing it would edit everyone's."""
        kb = _kb("templates", scope=KBScope.APP, organization_id=None)

        assert not await writable_kb(mock_db_session, _ctx(), kb)
        assert await writable_kb(mock_db_session, _ctx(app_admin=True), kb)


class TestResolvingACollectionName:
    async def test_the_callers_own_row_decides_when_two_organizations_share_a_name(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """The reason this scans candidates instead of taking the first row.

        `collection_name` is not unique. Order the other tenant's row first,
        which is exactly what `get_by_collection_name` would have returned.
        """
        theirs = _kb("handbook", organization_id=OTHER_ORG)
        mine = _kb("handbook")
        rows.collections = [theirs, mine]
        assert (await service.readable(_ctx(), "handbook")).id == mine.id
        assert (await service.writable(_ctx(), "handbook")).id == mine.id

    async def test_a_name_nobody_reachable_owns_is_not_found(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        rows.collections = [_kb("handbook", organization_id=OTHER_ORG)]
        with pytest.raises(NotFoundError) as reading:
            await service.readable(_ctx(), "handbook")
        with pytest.raises(NotFoundError) as writing:
            await service.writable(_ctx(), "handbook")
        assert reading.value.message == "Collection not found"
        assert writing.value.message == reading.value.message

    async def test_every_name_in_a_search_must_resolve_or_none_of_them_do(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        rows.collections = [_kb("mine"), _kb("theirs", organization_id=OTHER_ORG)]
        assert [kb.collection_name for kb in await service.readable_all(_ctx(), ["mine"])] == [
            "mine"
        ]
        with pytest.raises(NotFoundError):
            await service.readable_all(_ctx(), ["mine", "theirs"])

    async def test_a_collection_named_twice_is_listed_once(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Two knowledge bases can point at one collection; a listing names it once."""
        rows.accessible = [_kb("handbook"), _kb("handbook"), _kb("notes")]
        assert await service.readable_names(_ctx()) == ["handbook", "notes"]

    async def test_a_run_listing_filtered_to_one_collection_still_has_to_resolve_it(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        handbook, notes = (_kb("handbook"), _kb("notes"))
        rows.collections = [handbook, notes]
        rows.accessible = [handbook, notes]
        assert await service.readable_sync_log_scope(_ctx(), "handbook") == SyncLogScope(
            collections=["handbook"],
            sync_source_ids=[],
            organization_id=HOME_ORG,
            knowledge_base_ids=(handbook.id,),
        )
        assert await service.readable_sync_log_scope(_ctx(), None) == SyncLogScope(
            collections=["handbook", "notes"],
            sync_source_ids=[],
            organization_id=HOME_ORG,
            knowledge_base_ids=(handbook.id, notes.id),
        )
        with pytest.raises(NotFoundError):
            await service.readable_sync_log_scope(_ctx(), "someone_elses")

    @pytest.mark.security
    async def test_a_run_listing_takes_only_the_sources_feeding_a_base_the_caller_reads(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486: a member reading only the app base must not list the runs of a
        private base of their organization sharing its name."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        private = _kb("handbook", owner_user_id=STRANGER)
        rows.collections = [app_kb, private]
        ours = _source(organization_id=HOME_ORG, knowledge_base=private)
        apps = _source(organization_id=OTHER_ORG, knowledge_base=app_kb)
        rows.sources = [ours, apps]
        member = _ctx(role=OrgRoleName.MEMBER.value)
        scope = await service.readable_sync_log_scope(member, "handbook")
        assert scope == SyncLogScope(
            collections=["handbook"],
            sync_source_ids=[],
            organization_id=HOME_ORG,
            knowledge_base_ids=(app_kb.id,),
        )

    @pytest.mark.security
    async def test_a_run_listing_through_an_app_base_takes_only_the_callers_sources(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2745: an app base is read by every organization, so a source feeding it
        lists its runs only for its own organization - and for a platform admin."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        rows.collections = [app_kb]
        ours = _source(organization_id=HOME_ORG, knowledge_base=app_kb)
        theirs = _source(organization_id=OTHER_ORG, knowledge_base=app_kb)
        rows.sources = [ours, theirs]
        member = _ctx(role=OrgRoleName.MEMBER.value)
        admin = _ctx(role=OrgRoleName.MEMBER.value, app_admin=True)
        assert await service.readable_sync_log_scope(member, "handbook") == SyncLogScope(
            collections=["handbook"],
            sync_source_ids=[ours.id],
            organization_id=HOME_ORG,
            knowledge_base_ids=(app_kb.id,),
        )
        assert await service.readable_sync_log_scope(admin, "handbook") == SyncLogScope(
            collections=["handbook"],
            sync_source_ids=[ours.id, theirs.id],
            organization_id=HOME_ORG,
            knowledge_base_ids=(app_kb.id,),
            all_organizations=True,
        )

    async def test_a_document_listing_carries_each_collection_s_knowledge_base(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """The name alone is not a tenant; the listing filters on the base."""
        handbook = _kb("handbook")
        shared = _kb("shared", scope=KBScope.APP, organization_id=None)
        rows.collections = [handbook]
        rows.accessible = [handbook, shared]
        assert await service.readable_scopes_for(_ctx(), "handbook") == [
            CollectionScope.of(handbook)
        ]
        assert await service.readable_scopes_for(_ctx(), None) == [
            CollectionScope.of(handbook),
            CollectionScope.of(shared),
        ]

    @pytest.mark.security
    async def test_a_name_resolves_to_every_base_claiming_it_that_the_caller_reads(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """An app base and an organization's can share a name; each holds its own rows,
        so a caller reading both lists both, and one reading neither is refused."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        mine = _kb("handbook")
        rows.collections = [app_kb, mine, _kb("handbook", organization_id=OTHER_ORG)]
        assert await service.readable_scopes_for(_ctx(), "handbook") == [
            CollectionScope.of(app_kb),
            CollectionScope.of(mine),
        ]
        with pytest.raises(NotFoundError):
            await service.readable_scopes_for(_ctx(), "someone_elses")


class TestClaimingACollectionName:
    async def test_a_free_name_can_be_claimed(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        rows.collections = []
        await service.claim(_ctx(), "handbook")

    async def test_a_name_the_caller_already_owns_stays_claimable(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Creating the same collection twice is idempotent, not a collision."""
        rows.collections = [_kb("handbook")]
        await service.claim(_ctx(), "handbook")

    async def test_claiming_a_valid_name_takes_the_teardown_lock(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The claim and a concurrent teardown of the same name serialize on one lock,
        so a base created between the drop's re-check and its DROP keeps its table
        (#1355). Taken after the identifier rule, which needs no database."""
        from app.db.locks import LockScope

        rows.collections = []
        lock = AsyncMock(return_value=True)
        monkeypatch.setattr("app.services.collection_access.hold_name_within", lock)
        await service.claim(_ctx(), "handbook")
        lock.assert_awaited_once_with(
            service.db, LockScope.COLLECTION_TEARDOWN, "handbook", wait_ms=_CLAIM_WAIT_MS
        )

    async def test_a_name_held_past_the_wait_is_refused_before_anything_is_read(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A write holding the name for a whole document must not hold this request's
        connection with it (#2747). Nothing is known about the name yet, so the
        refusal says to try again and not that the name is taken."""
        monkeypatch.setattr(
            "app.services.collection_access.hold_name_within", AsyncMock(return_value=False)
        )
        is_reserved = AsyncMock()
        monkeypatch.setattr(collection_teardown_repo, "is_reserved", is_reserved)
        with pytest.raises(AlreadyExistsError, match="try again") as refused:
            await service.claim(_ctx(), "handbook")
        assert refused.value.details == {"collection": "handbook"}
        is_reserved.assert_not_awaited()

    def test_the_wait_is_well_under_the_wait_for_a_connection(self) -> None:
        """Fifteen claims at a held name exhaust the pool for this long. At or past
        `DB_POOL_TIMEOUT`, every other request of the API is refused meanwhile."""
        assert _CLAIM_WAIT_MS * 3 <= settings.DB_POOL_TIMEOUT * 1000

    async def test_a_name_another_organization_owns_is_refused(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """They would share one vector table, which is the whole problem."""
        rows.collections = [_kb("handbook", organization_id=OTHER_ORG)]
        with pytest.raises(AlreadyExistsError):
            await service.claim(_ctx(), "handbook")

    async def test_a_reserved_name_is_refused_until_its_teardown_finishes(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A name whose last row is gone but whose table has not been dropped yet
        carries a teardown reservation; claiming it would adopt that lingering,
        populated table, so it is refused until the cleanup releases it (#1362)."""
        rows.collections = []
        monkeypatch.setattr(collection_teardown_repo, "is_reserved", AsyncMock(return_value=True))
        with pytest.raises(AlreadyExistsError):
            await service.claim(_ctx(), "handbook")

    @pytest.mark.security
    async def test_a_name_holding_another_tenants_unfiled_documents_is_refused(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`rag-ingest` files its rows under no base and no organization. A member
        claiming the name could delete their base and drop the operator's table
        with it, so the name is not theirs to take (#2747)."""
        rows.collections = []
        unfiled = AsyncMock(return_value=True)
        monkeypatch.setattr(rag_document_repo, "holds_unfiled_outside", unfiled)
        with pytest.raises(AlreadyExistsError):
            await service.claim(_ctx(), "manuals")
        unfiled.assert_awaited_once_with(service.db, collection_name="manuals", tenant=HOME_ORG)

    @pytest.mark.security
    async def test_a_table_no_base_holds_with_foreign_chunks_is_refused(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Chunks with no tracking row - written before rows existed - are as unowned
        as the rows are, and go with the table just the same."""
        rows.collections = []
        chunks = AsyncMock(return_value=True)
        monkeypatch.setattr(rag_document_repo, "table_holds_chunks_outside", chunks)
        with pytest.raises(AlreadyExistsError):
            await service.claim(_ctx(), "manuals")
        chunks.assert_awaited_once_with(service.db, collection_name="manuals", tenant=HOME_ORG)

    async def test_a_name_the_caller_holds_is_not_refused_for_unowned_content(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The caller may write every base holding the name, so may delete them all
        and drop the table anyway: refusing a repeat claim protects nothing, and
        `POST /rag/collections/{name}` is idempotent."""
        rows.collections = [_kb("handbook")]
        unfiled = AsyncMock(return_value=True)
        chunks = AsyncMock(return_value=True)
        monkeypatch.setattr(rag_document_repo, "holds_unfiled_outside", unfiled)
        monkeypatch.setattr(rag_document_repo, "table_holds_chunks_outside", chunks)
        await service.claim(_ctx(), "handbook")
        unfiled.assert_not_awaited()
        chunks.assert_not_awaited()

    async def test_an_app_admin_may_adopt_unowned_content(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """They administer the deployment and can already drop any collection."""
        rows.collections = []
        monkeypatch.setattr(
            rag_document_repo, "holds_unfiled_outside", AsyncMock(return_value=True)
        )
        monkeypatch.setattr(
            rag_document_repo, "table_holds_chunks_outside", AsyncMock(return_value=True)
        )
        await service.claim(_ctx(app_admin=True), "manuals")

    @pytest.mark.parametrize(
        "name", ["foo-bar", "all", "documents", "a" * (MAX_COLLECTION_NAME_LENGTH + 1)]
    )
    async def test_a_name_that_could_not_be_an_identifier_is_refused_before_the_rows(
        self, service: CollectionAccessService, rows: Rows, name: str
    ) -> None:
        """Claiming is two questions, and this is the one needing no database.

        Asserted here rather than only against the pure function because this is
        the method both write paths call, and it is the reason neither of them
        needs a rule of its own. The rules themselves are
        `tests/test_collection_name_rules.py`.
        """
        rows.collections = []
        with pytest.raises(BadRequestError):
            await service.claim(_ctx(), name)


def _document(
    collection_name: str,
    organization_id: uuid.UUID | None = HOME_ORG,
    *,
    kb: KnowledgeBase | None = None,
) -> RAGDocument:
    return RAGDocument(
        id=uuid.uuid4(),
        organization_id=organization_id,
        knowledge_base_id=None if kb is None else kb.id,
        collection_name=collection_name,
        filename="handbook.pdf",
        filesize=1,
        filetype="pdf",
        status="done",
    )


class TestResolvingADocument:
    async def test_a_document_in_a_reachable_collection_is_returned(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        doc = _document("handbook")
        rows.collections = [_kb("handbook")]
        rows.documents = [doc]
        assert (await service.readable_document(_ctx(), str(doc.id))).id == doc.id
        assert (await service.writable_document(_ctx(), str(doc.id))).id == doc.id

    @pytest.mark.security
    async def test_a_document_in_another_tenants_collection_is_reported_as_a_missing_document(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Not as a missing *collection* - that would confirm the id exists."""
        doc = _document("handbook")
        rows.collections = [_kb("handbook", organization_id=OTHER_ORG)]
        rows.documents = [doc]
        with pytest.raises(NotFoundError) as reading:
            await service.readable_document(_ctx(), str(doc.id))
        with pytest.raises(NotFoundError) as writing:
            await service.writable_document(_ctx(), str(doc.id))
        assert reading.value.message == "Document not found"
        assert writing.value.message == "Document not found"

    @pytest.mark.security
    async def test_another_tenants_document_by_the_same_name_is_a_missing_document(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Codex on #2062: the caller's own `handbook` admitted every `handbook` document."""
        doc = _document("handbook", organization_id=OTHER_ORG)
        rows.collections = [_kb("handbook")]
        rows.documents = [doc]
        with pytest.raises(NotFoundError):
            await service.readable_document(_ctx(), str(doc.id))
        with pytest.raises(NotFoundError):
            await service.writable_document(_ctx(), str(doc.id))

    async def test_a_document_with_no_knowledge_base_left_is_unreachable(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """An orphan - its collection was dropped - belongs to nobody, so nobody gets it."""
        doc = _document("handbook")
        rows.documents = [doc]
        with pytest.raises(NotFoundError):
            await service.readable_document(_ctx(), str(doc.id))

    async def test_an_id_that_is_not_a_uuid_is_a_missing_document_not_a_crash(
        self, service: CollectionAccessService
    ) -> None:
        """`UUID("../etc/passwd")` used to raise ValueError and answer 500."""
        with pytest.raises(NotFoundError):
            await service.readable_document(_ctx(), "not-an-id")

    @pytest.mark.security
    async def test_an_app_base_reaches_its_own_rows_and_not_a_same_named_tenants(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486: an app base is readable by everyone, and used to match every row by
        its name - another organization's document, opened by any member of any."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        theirs = _kb("handbook", organization_id=OTHER_ORG)
        tenants = _document("handbook", OTHER_ORG, kb=theirs)
        uploaded_to_app = _document("handbook", OTHER_ORG, kb=app_kb)
        rows.collections = [app_kb, theirs]
        rows.documents = [tenants, uploaded_to_app]
        with pytest.raises(NotFoundError):
            await service.readable_document(_ctx(), str(tenants.id))
        assert (
            await service.readable_document(_ctx(), str(uploaded_to_app.id))
        ).id == uploaded_to_app.id


class TestResolvingADocumentInAKnowledgeBase:
    """`kb_document`: the base is authorized already; is the document in it?"""

    async def test_a_document_in_the_base_is_returned(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        kb = _kb("handbook")
        doc = _document("handbook", kb=kb)
        rows.collections = [kb]
        rows.documents = [doc]
        assert (await service.kb_document(kb, str(doc.id))).id == doc.id

    @pytest.mark.security
    async def test_a_row_filed_under_a_same_named_app_base_is_not_the_tenants(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Uploaded by one of the tenant's members, but into the app base."""
        kb = _kb("handbook")
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        doc = _document("handbook", kb=app_kb)
        rows.collections = [kb, app_kb]
        rows.documents = [doc]
        with pytest.raises(NotFoundError) as refusal:
            await service.kb_document(kb, str(doc.id))
        assert refusal.value.message == "Document not found in this knowledge base"
        assert (await service.kb_document(app_kb, str(doc.id))).id == doc.id

    @pytest.mark.security
    async def test_an_app_base_and_a_personal_base_outside_any_organization_keep_apart(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486: neither has an organization, so only the base a row is filed under
        tells them apart; an unfiled row with no organization is the app's."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        mine = _kb("handbook", scope=KBScope.PERSONAL, organization_id=None, owner_user_id=CALLER)
        personal = _document("handbook", None, kb=mine)
        apps = _document("handbook", None, kb=app_kb)
        unfiled = _document("handbook", None)
        rows.collections = [app_kb, mine]
        rows.documents = [personal, apps, unfiled]
        with pytest.raises(NotFoundError):
            await service.kb_document(app_kb, str(personal.id))
        for doc in (apps, unfiled):
            with pytest.raises(NotFoundError):
                await service.kb_document(mine, str(doc.id))
            assert (await service.kb_document(app_kb, str(doc.id))).id == doc.id
        assert (await service.kb_document(mine, str(personal.id))).id == personal.id

    async def test_a_missing_document_is_reported_as_one(
        self, service: CollectionAccessService
    ) -> None:
        with pytest.raises(NotFoundError) as refusal:
            await service.kb_document(_kb("handbook"), str(uuid.uuid4()))
        assert refusal.value.message == "Document not found"


class TestResolvingASyncSource:
    def _source(self, *, organization_id: uuid.UUID) -> SyncSource:
        return SyncSource(
            id=uuid.uuid4(),
            organization_id=organization_id,
            name="Drive",
            connector_type="gdrive",
            collection_name="handbook",
            config={},
        )

    async def test_a_source_in_the_callers_organization_is_returned(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        source = _source(organization_id=HOME_ORG)
        rows.sources = [source]
        assert (await service.sync_source(_ctx(), str(source.id))).id == source.id

    async def test_a_source_in_another_organization_is_not_found(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        source = _source(organization_id=OTHER_ORG)
        rows.sources = [source]
        with pytest.raises(NotFoundError) as refusal:
            await service.sync_source(_ctx(), str(source.id))
        assert refusal.value.message == "Sync source not found"

    async def test_an_id_that_is_not_a_uuid_is_not_found(
        self, service: CollectionAccessService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.sync_source(_ctx(), "not-an-id")


class TestResolvingASyncSourceInAKnowledgeBase:
    """`kb_sync_source`: a source feeds the base it records (#2551)."""

    async def test_a_source_feeding_the_base_is_returned(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        kb = _kb("handbook")
        source = _source(organization_id=HOME_ORG, knowledge_base=kb)
        rows.collections = [kb]
        rows.sources = [source]
        assert (await service.kb_sync_source(_ctx(), kb, str(source.id))).id == source.id

    @pytest.mark.security
    async def test_an_org_base_newer_than_a_same_named_personal_base_keeps_its_source(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2551: resolved by name, the organization's sources went to the member's
        older personal base, which listed and ran them while the org base lost them."""
        personal = _kb("handbook", scope=KBScope.PERSONAL, owner_user_id=CALLER)
        org_kb = _kb("handbook")
        rows.collections = [personal, org_kb]
        source = _source(organization_id=HOME_ORG, knowledge_base=org_kb)
        rows.sources = [source]
        assert (await service.kb_sync_source(_ctx(), org_kb, str(source.id))).id == source.id
        with pytest.raises(NotFoundError):
            await service.kb_sync_source(_ctx(), personal, str(source.id))

    @pytest.mark.security
    async def test_an_app_base_reaches_no_source_of_a_tenant_with_its_own_base(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486: by name and organization alone, an app base - readable by everyone -
        reached every organization's source by its name."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        theirs = _kb("handbook", organization_id=OTHER_ORG)
        tenants = _source(organization_id=OTHER_ORG, knowledge_base=theirs)
        apps = _source(organization_id=HOME_ORG, knowledge_base=app_kb)
        rows.collections = [app_kb, theirs]
        rows.sources = [tenants, apps]
        their_member = _ctx(organization_id=OTHER_ORG)
        with pytest.raises(NotFoundError) as refusal:
            await service.kb_sync_source(their_member, app_kb, str(tenants.id))
        with pytest.raises(NotFoundError):
            await service.kb_sync_source(_ctx(), theirs, str(apps.id))
        assert refusal.value.message == "Sync source not found"
        assert (
            await service.kb_sync_source(their_member, theirs, str(tenants.id))
        ).id == tenants.id
        assert (await service.kb_sync_source(_ctx(), app_kb, str(apps.id))).id == apps.id

    @pytest.mark.security
    async def test_a_source_with_no_base_feeds_none_of_the_bases_holding_its_name(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """A source detached from a deleted base, or one the upgrade could not
        attribute, keeps its name - and no base of that name inherits it (#2551)."""
        kb = _kb("handbook")
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        orphan = _source(organization_id=HOME_ORG)
        rows.collections = [kb, app_kb]
        rows.sources = [orphan]
        for base in (kb, app_kb):
            with pytest.raises(NotFoundError):
                await service.kb_sync_source(_ctx(), base, str(orphan.id))

    @pytest.mark.security
    async def test_a_source_of_another_base_is_refused(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        kb, manuals = (_kb("handbook"), _kb("manuals"))
        theirs = _kb("handbook", organization_id=OTHER_ORG)
        elsewhere = _source(organization_id=HOME_ORG, knowledge_base=manuals)
        foreign = _source(organization_id=OTHER_ORG, knowledge_base=theirs)
        rows.collections = [kb, manuals, theirs]
        rows.sources = [elsewhere, foreign]
        for source in (elsewhere, foreign):
            with pytest.raises(NotFoundError):
                await service.kb_sync_source(_ctx(), kb, str(source.id))

    @pytest.mark.security
    async def test_an_app_base_reaches_only_the_callers_organizations_sources(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2745: every member of every organization reads an app base, so feeding it
        is not enough - another organization's source is theirs, run log included.
        A platform admin, who writes the app base, still reaches every source."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        foreign = _source(organization_id=OTHER_ORG, knowledge_base=app_kb)
        rows.collections = [app_kb]
        rows.sources = [foreign]
        member = _ctx(role=OrgRoleName.MEMBER.value)
        with pytest.raises(NotFoundError) as refusal:
            await service.kb_sync_source(member, app_kb, str(foreign.id))
        assert refusal.value.message == "Sync source not found"
        admin = _ctx(role=OrgRoleName.MEMBER.value, app_admin=True)
        assert (await service.kb_sync_source(admin, app_kb, str(foreign.id))).id == foreign.id

    @pytest.mark.security
    async def test_a_refused_change_takes_no_lock_on_another_organizations_rows(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """A guessed id ends in the 404 either way, and must not get there by
        holding the other organization's row and its source (#2745)."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        foreign = _source(organization_id=OTHER_ORG, knowledge_base=app_kb)
        rows.collections = [app_kb]
        rows.sources = [foreign]
        execute = service.db.execute
        assert isinstance(execute, AsyncMock)
        with pytest.raises(NotFoundError):
            await service.kb_sync_source(
                _ctx(role=OrgRoleName.MEMBER.value), app_kb, str(foreign.id), for_update=True
            )
        execute.assert_not_awaited()

    async def test_a_change_on_a_source_gone_during_the_wait_is_not_found(
        self, service: CollectionAccessService, rows: Rows, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.repositories import sync_source_repo

        kb = _kb("handbook")
        source = _source(organization_id=HOME_ORG, knowledge_base=kb)
        rows.collections = [kb]
        rows.sources = [source]

        async def gone(_db: object, _source_id: uuid.UUID) -> None:
            return None

        monkeypatch.setattr(sync_source_repo, "lock", gone)
        with pytest.raises(NotFoundError):
            await service.kb_sync_source(_ctx(), kb, str(source.id), for_update=True)
        with pytest.raises(NotFoundError):
            await service.writable_sync_source(_ctx(), str(source.id))

    async def test_a_missing_source_is_reported_as_one(
        self, service: CollectionAccessService
    ) -> None:
        with pytest.raises(NotFoundError) as refusal:
            await service.kb_sync_source(_ctx(), _kb("handbook"), "not-an-id")
        assert refusal.value.message == "Sync source not found"


class TestResolvingASyncSourceToChange:
    """`writable_sync_source`: changing a source takes write on the base it feeds (#2745).

    `/rag/sync/sources/{id}` checked the organization and, on a move, the target
    base - so a member could detach, reconfigure, delete or run the source of a
    base they cannot write.
    """

    @pytest.mark.security
    async def test_the_source_of_a_base_the_caller_cannot_write_is_not_found(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        kb = _kb("handbook")
        source = _source(organization_id=HOME_ORG, knowledge_base=kb)
        rows.collections = [kb]
        rows.sources = [source]
        member = _ctx(role=OrgRoleName.MEMBER.value)
        with pytest.raises(NotFoundError) as refusal:
            await service.writable_sync_source(member, str(source.id))
        assert refusal.value.message == "Sync source not found"
        assert refusal.value.details == {"source_id": str(source.id)}

    @pytest.mark.security
    async def test_an_edit_grant_on_the_base_reaches_its_source(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """A grant widens the role: the member who may write this base changes its source."""
        kb = _kb("handbook")
        source = _source(organization_id=HOME_ORG, knowledge_base=kb)
        rows.collections = [kb]
        rows.sources = [source]
        rows.grants[CALLER, kb.id] = GrantLevel.EDIT
        member = _ctx(role=OrgRoleName.MEMBER.value)
        assert (await service.writable_sync_source(member, str(source.id))).id == source.id

    @pytest.mark.security
    async def test_the_base_checked_is_the_one_the_source_feeds(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Owning a newer same-named personal base does not reach the org base's source."""
        org_kb = _kb("handbook")
        mine = _kb("handbook", scope=KBScope.PERSONAL, owner_user_id=CALLER)
        source = _source(organization_id=HOME_ORG, knowledge_base=org_kb)
        rows.collections = [org_kb, mine]
        rows.sources = [source]
        with pytest.raises(NotFoundError):
            await service.writable_sync_source(_ctx(role=OrgRoleName.MEMBER.value), str(source.id))
        assert (await service.writable_sync_source(_ctx(), str(source.id))).id == source.id

    @pytest.mark.security
    async def test_an_app_base_source_takes_a_platform_admin(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        source = _source(organization_id=HOME_ORG, knowledge_base=app_kb)
        rows.collections = [app_kb]
        rows.sources = [source]
        with pytest.raises(NotFoundError):
            await service.writable_sync_source(_ctx(), str(source.id))
        assert (
            await service.writable_sync_source(_ctx(app_admin=True), str(source.id))
        ).id == source.id

    @pytest.mark.security
    async def test_another_organizations_source_is_not_found(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        source = _source(organization_id=OTHER_ORG)
        rows.collections = [_kb("handbook", organization_id=OTHER_ORG)]
        rows.sources = [source]
        with pytest.raises(NotFoundError):
            await service.writable_sync_source(_ctx(app_admin=True), str(source.id))

    async def test_a_source_feeding_no_base_requires_connections_management(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """An unassigned template, or a name no base holds, has no base to ask."""
        template = _source(organization_id=HOME_ORG)
        template.collection_name = None
        orphan = _source(organization_id=HOME_ORG, collection_name="gone")
        rows.sources = [template, orphan]
        member = _ctx(role=OrgRoleName.MEMBER.value)
        for source in (template, orphan):
            with pytest.raises(NotFoundError):
                await service.writable_sync_source(member, str(source.id))
            assert (await service.writable_sync_source(_ctx(), str(source.id))).id == source.id


class TestPointingASyncSourceAtACollectionByName:
    """`source_target`: the base checked is the one the sync writes into (#2537)."""

    async def test_the_base_its_sync_writes_into_is_returned(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        kb = _kb("handbook")
        rows.collections = [kb]
        assert (await service.source_target(_ctx(), "handbook")).id == kb.id

    @pytest.mark.security
    async def test_owning_a_newer_same_named_base_does_not_reach_the_target(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """The member can write their own personal base but not the organization's
        older base, which is where a source naming the collection syncs into."""
        theirs = _kb("handbook", owner_user_id=uuid.uuid4())
        mine = _kb("handbook", scope=KBScope.PERSONAL, owner_user_id=CALLER)
        rows.collections = [theirs, mine]
        with pytest.raises(NotFoundError):
            await service.source_target(_ctx(role=OrgRoleName.MEMBER.value), "handbook")

    async def test_a_name_no_base_holds_is_not_found(
        self, service: CollectionAccessService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.source_target(_ctx(), "handbook")

    @pytest.mark.parametrize("reverse", [False, True])
    async def test_a_tied_name_is_refused_without_choosing_a_write_target(
        self, service: CollectionAccessService, rows: Rows, reverse: bool
    ) -> None:
        first = _kb("handbook")
        second = _kb("handbook", scope=KBScope.PERSONAL, owner_user_id=CALLER)
        second.created_at = first.created_at
        rows.collections = [second, first] if reverse else [first, second]
        with pytest.raises(BadRequestError, match="unique collection name"):
            await service.source_target(_ctx(), "handbook")

    async def test_a_foreign_base_with_the_same_timestamp_does_not_make_a_name_ambiguous(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        own = _kb("handbook")
        foreign = _kb("handbook", organization_id=OTHER_ORG)
        foreign.created_at = own.created_at
        rows.collections = [foreign, own]
        assert await service.source_target(_ctx(), "handbook") is own

    @pytest.mark.parametrize("scope", [KBScope.APP, KBScope.PERSONAL])
    async def test_an_app_fallback_only_considers_other_app_bases_for_ambiguity(
        self, service: CollectionAccessService, rows: Rows, scope: KBScope
    ) -> None:
        app = _kb("handbook", scope=KBScope.APP, organization_id=None)
        other = _kb("handbook", scope=scope, organization_id=None)
        other.created_at = app.created_at
        rows.collections = [other, app]
        if scope == KBScope.APP:
            with pytest.raises(BadRequestError, match="unique collection name"):
                await service.source_target(_ctx(app_admin=True), "handbook")
        else:
            assert await service.source_target(_ctx(app_admin=True), "handbook") is app


@pytest.mark.parametrize("reverse", [False, True])
def test_a_timestamp_tie_resolves_to_the_same_base_in_either_order(reverse: bool) -> None:
    first = _kb("handbook")
    first.id = uuid.UUID(int=1)
    second = _kb("handbook")
    second.id = uuid.UUID(int=2)
    second.created_at = first.created_at
    candidates = [second, first] if reverse else [first, second]
    assert choose_for_collection(candidates, HOME_ORG) is first


class TestRepointingASyncSourceByName:
    """`repoint_target`: a PATCH naming a collection moves a source only when the
    name changes, or when the source has no base to keep (#2551)."""

    async def test_a_detach_resolves_nothing(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        rows.collections = [_kb("handbook")]
        source = _source(organization_id=HOME_ORG, knowledge_base=rows.collections[0])
        assert await service.repoint_target(_ctx(), source, None) is None

    @pytest.mark.security
    async def test_the_name_it_has_keeps_the_base_it_records(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """Resolved again, the name would go to the member's older personal base."""
        personal = _kb("handbook", scope=KBScope.PERSONAL, owner_user_id=CALLER)
        org_kb = _kb("handbook")
        rows.collections = [personal, org_kb]
        source = _source(organization_id=HOME_ORG, knowledge_base=org_kb)
        assert await service.repoint_target(_ctx(), source, "handbook") is None

    async def test_a_new_name_or_a_source_with_no_base_is_resolved(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        handbook, manuals = (_kb("handbook"), _kb("manuals"))
        rows.collections = [handbook, manuals]
        attached = _source(organization_id=HOME_ORG, knowledge_base=handbook)
        orphan = _source(organization_id=HOME_ORG)
        moved = await service.repoint_target(_ctx(), attached, "manuals")
        reattached = await service.repoint_target(_ctx(), orphan, "handbook")
        assert moved is not None and moved.id == manuals.id
        assert reattached is not None and reattached.id == handbook.id


class TestDetachingADeletedBasesSources:
    """`detach_sources_targeting`: exactly the base's own sources, whoever else
    holds the name (#2551)."""

    @pytest.mark.security
    async def test_only_the_bases_own_sources_are_detached_and_deactivated(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        deleted = _kb("handbook")
        sibling = _kb("handbook")
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        theirs = _kb("handbook", organization_id=OTHER_ORG)
        rows.collections = [deleted, sibling, app_kb, theirs]
        own = _source(organization_id=HOME_ORG, knowledge_base=deleted)
        others = [
            _source(organization_id=HOME_ORG, knowledge_base=sibling),
            _source(organization_id=OTHER_ORG, knowledge_base=app_kb),
            _source(organization_id=OTHER_ORG, knowledge_base=theirs),
        ]
        rows.sources = [own, *others]
        await service.detach_sources_targeting(deleted)
        assert (own.collection_name, own.knowledge_base_id, own.is_active) == (None, None, False)
        for source in others:
            assert source.collection_name == "handbook" and source.is_active
            assert source.knowledge_base_id is not None


class TestListingAKnowledgeBasesSyncSources:
    """`kb_sync_sources`: the listing applies the rule `kb_sync_source` does."""

    @pytest.mark.security
    async def test_the_app_base_lists_no_source_of_a_private_same_named_base(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486: listed on the name and the caller's organization, a member who
        reads only the app base saw the private base's sources."""
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        private = _kb("handbook", owner_user_id=STRANGER)
        ours = _source(organization_id=HOME_ORG, knowledge_base=private)
        rows.collections = [app_kb, private]
        rows.sources = [ours, _source(organization_id=OTHER_ORG, knowledge_base=private)]
        assert await service.kb_sync_sources(_ctx(), app_kb) == []
        assert await service.kb_sync_sources(_ctx(), private) == [ours]

    @pytest.mark.security
    async def test_an_org_base_newer_than_a_personal_base_lists_its_own_sources(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2551: the older personal base of the name took the org base's sources."""
        personal = _kb("handbook", scope=KBScope.PERSONAL, owner_user_id=CALLER)
        org_kb = _kb("handbook")
        source = _source(organization_id=HOME_ORG, knowledge_base=org_kb)
        rows.collections = [personal, org_kb]
        rows.sources = [source]
        assert await service.kb_sync_sources(_ctx(), org_kb) == [source]
        assert await service.kb_sync_sources(_ctx(), personal) == []

    async def test_a_caller_with_no_organization_still_gets_only_the_bases_own(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """No organization filters nothing in the query; the base still does."""
        mine = _kb("handbook", scope=KBScope.PERSONAL, organization_id=None, owner_user_id=CALLER)
        theirs = _kb("handbook", organization_id=OTHER_ORG)
        rows.collections = [mine, theirs]
        rows.sources = [_source(organization_id=OTHER_ORG, knowledge_base=theirs)]
        ctx = Principal(
            user_id=CALLER,
            organization_id=None,
            active_member_role=None,
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        )
        assert await service.kb_sync_sources(ctx, mine) == []


class TestListingTheOrganizationsSyncSources:
    """`readable_sync_sources`: `GET /rag/sync/sources`, the dashboard's count (#2745).

    The organization's whole list - every base's sources, templates included -
    is `connections:manage`'s, as on `/org/integrations`. Anybody else gets the
    sources feeding a base they read, which is what each base's page shows them.
    """

    def _rows(self, rows: Rows) -> tuple[SyncSource, SyncSource, SyncSource]:
        ours = _kb("handbook", visibility=Visibility.ORG.value)
        private = _kb("private", owner_user_id=STRANGER)
        rows.collections = [ours, private]
        rows.accessible = [ours]
        feeding = _source(organization_id=HOME_ORG, knowledge_base=ours)
        hidden = _source(organization_id=HOME_ORG, knowledge_base=private)
        template = _source(organization_id=HOME_ORG)
        template.collection_name = None
        rows.sources = [feeding, hidden, template, _source(organization_id=OTHER_ORG)]
        return (feeding, hidden, template)

    @pytest.mark.security
    async def test_a_member_gets_only_the_sources_of_bases_they_read(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        feeding, _hidden, _template = self._rows(rows)
        member = _ctx(role=OrgRoleName.MEMBER.value)
        assert await service.readable_sync_sources(member, None) == [feeding]
        assert await service.readable_sync_sources(member, "handbook") == [feeding]
        with pytest.raises(NotFoundError):
            await service.readable_sync_sources(member, "private")

    @pytest.mark.security
    async def test_a_connections_manager_gets_the_organizations_whole_list(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        feeding, hidden, template = self._rows(rows)
        builder = _ctx(role=OrgRoleName.BUILDER.value)
        assert await service.readable_sync_sources(builder, None) == [feeding, hidden, template]
        assert await service.readable_sync_sources(builder, "private") == [hidden]

    @pytest.mark.security
    async def test_a_key_without_the_permission_lists_as_a_reader_whoever_issued_it(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """A key holds what it was issued for, so an owner's reading key is not a manager."""
        feeding, _hidden, _template = self._rows(rows)
        key = Principal(
            user_id=CALLER,
            organization_id=HOME_ORG,
            active_member_role=OrgRoleName.OWNER.value,
            key_scopes=frozenset({Perm.COLLECTIONS_VIEW}),
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        )
        assert await service.readable_sync_sources(key, None) == [feeding]

    @pytest.mark.security
    async def test_reading_a_same_named_base_does_not_list_the_source_of_another(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486's rule: the name is not the base. The source feeds the private base,
        and the member reads only the app base beside it."""
        private = _kb("handbook", owner_user_id=STRANGER)
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        rows.collections = [private, app_kb]
        rows.accessible = [app_kb]
        rows.sources = [_source(organization_id=HOME_ORG, knowledge_base=private)]
        member = _ctx(role=OrgRoleName.MEMBER.value)
        assert await service.readable_sync_sources(member, None) == []
        assert await service.readable_sync_sources(member, "handbook") == []

    @pytest.mark.security
    async def test_an_app_base_lists_only_the_callers_organizations_source(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        rows.collections = [app_kb]
        rows.accessible = [app_kb]
        ours = _source(organization_id=HOME_ORG, knowledge_base=app_kb)
        rows.sources = [ours, _source(organization_id=OTHER_ORG, knowledge_base=app_kb)]
        assert await service.readable_sync_sources(_ctx(role=OrgRoleName.MEMBER.value), None) == [
            ours
        ]


class TestResolvingASyncRun:
    def _log(self, collection_name: str) -> SyncLog:
        return SyncLog(
            id=uuid.uuid4(),
            source="gdrive",
            collection_name=collection_name,
            mode="full",
            status="running",
        )

    async def test_a_run_against_the_callers_collection_is_returned(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        log = self._log("handbook")
        rows.collections = [_kb("handbook")]
        log.organization_id = HOME_ORG
        log.knowledge_base_id = rows.collections[0].id
        rows.logs = [log]
        assert (await service.sync_log(_ctx(), str(log.id))).id == log.id

    @pytest.mark.security
    async def test_a_run_against_another_tenants_collection_is_not_found(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """A run carries no organization, so its collection is what says whose it is."""
        log = self._log("handbook")
        rows.collections = [_kb("handbook", organization_id=OTHER_ORG)]
        rows.logs = [log]
        with pytest.raises(NotFoundError) as refusal:
            await service.sync_log(_ctx(), str(log.id))
        assert refusal.value.message == "Sync log not found"

    async def test_an_id_that_is_not_a_uuid_is_not_found(
        self, service: CollectionAccessService
    ) -> None:
        with pytest.raises(NotFoundError):
            await service.sync_log(_ctx(), "not-an-id")

    @pytest.mark.security
    async def test_a_sources_run_is_the_writer_of_the_base_the_source_feeds(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        """#2486: a writer of one base must not cancel the run of a source feeding a
        same-named base of another tenant - here the app base's."""
        mine = _kb("handbook")
        app_kb = _kb("handbook", scope=KBScope.APP, organization_id=None)
        rows.collections = [app_kb, mine]
        ours = _source(organization_id=HOME_ORG, knowledge_base=mine)
        apps = _source(organization_id=OTHER_ORG, knowledge_base=app_kb)
        rows.sources = [ours, apps]
        our_run, app_run = (self._log("handbook"), self._log("handbook"))
        our_run.sync_source_id, app_run.sync_source_id = (ours.id, apps.id)
        rows.logs = [our_run, app_run]
        assert (await service.sync_log(_ctx(), str(our_run.id))).id == our_run.id
        with pytest.raises(NotFoundError):
            await service.sync_log(_ctx(), str(app_run.id))
        with pytest.raises(NotFoundError):
            await service.sync_log(_ctx(app_admin=True), str(app_run.id))

    async def test_a_run_whose_source_is_gone_is_decided_by_its_collection(
        self, service: CollectionAccessService, rows: Rows
    ) -> None:
        log = self._log("handbook")
        log.sync_source_id = None
        rows.collections = [_kb("handbook")]
        log.organization_id = HOME_ORG
        log.knowledge_base_id = rows.collections[0].id
        rows.logs = [log]
        assert (await service.sync_log(_ctx(), str(log.id))).id == log.id


@pytest.mark.security
@pytest.mark.parametrize("action", ["delete", "trigger"])
async def test_org_integration_mutations_do_not_bypass_personal_base_access(
    service: CollectionAccessService, rows: Rows, mock_redis: MagicMock, action: str
) -> None:
    from httpx import ASGITransport, AsyncClient

    from app.api import deps
    from app.main import app

    ctx = _ctx(role=OrgRoleName.BUILDER.value)
    assert PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE)
    base = _kb("private-source", scope=KBScope.PERSONAL, owner_user_id=STRANGER)
    source = _source(organization_id=HOME_ORG, knowledge_base=base)
    rows.collections, rows.sources = ([base], [source])
    operations = MagicMock(delete_source=AsyncMock(), trigger_sync=AsyncMock())
    previous = dict(app.dependency_overrides)
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_collection_access_service] = lambda: service
    app.dependency_overrides[deps.get_sync_source_service] = lambda: operations
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            path = f"/api/v1/org/integrations/{source.id}"
            response = (
                await client.delete(path)
                if action == "delete"
                else await client.post(path + "/trigger")
            )
            assert response.status_code == 404
        operations.delete_source.assert_not_awaited()
        operations.trigger_sync.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.security
async def test_a_source_less_log_with_an_exact_owned_base_can_be_cancelled_but_a_same_named_one_cannot(
    service, rows
):
    kb = _kb("handbook")
    log = SyncLog(
        id=uuid.uuid4(),
        organization_id=HOME_ORG,
        knowledge_base_id=kb.id,
        source="gdrive",
        collection_name="handbook",
        mode="full",
        status="running",
    )
    rows.collections, rows.logs = ([kb], [log])
    assert (await service.sync_log(_ctx(), str(log.id))).id == log.id
    log.knowledge_base_id = uuid.uuid4()
    with pytest.raises(NotFoundError):
        await service.sync_log(_ctx(), str(log.id))
