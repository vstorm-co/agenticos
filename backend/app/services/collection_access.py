"""Who may reach a RAG collection, and a refusal that gives nothing away.

A collection has two names in this system. One is the vector table the chunks
live in - a string any caller can type into a URL. The other is the
`knowledge_bases` row that owns it, and it is the only one of the two that
knows an organization. The row is therefore the authority: every `/rag` route
resolves the name through it before touching a vector, a document or a sync
source.

Refusals are reported as "not found", with the same message and details an
absent collection produces. Anything else turns the API into an oracle, and
these names are worth guessing: they are derived from what people call their
knowledge bases, so confirming that `acme_handbook_d1fac1` exists somewhere is
already information.

The read rule lives here rather than in :mod:`app.services.knowledge_base` on
purpose. Both surfaces answer the same question about the same rows, and it was
two copies of that question - `/rag/collections` filtering by organization
while `/rag/collections/{name}/info` did not - that let one tenant read
another's collection while the listing looked perfectly scoped.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

# Registers every model table on `Base.metadata`, which `claim` judges a
# caller-chosen name against. Named here rather than left to whichever import
# happens to reach the models first: on an empty metadata the collision check
# answers "nothing collides" with no error to say so.
import app.db.models  # noqa: F401
from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.db.base import Base
from app.db.locks import LockScope, hold_name, hold_name_within
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.rag_document import RAGDocument
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.vector_tables import validate_collection_name
from app.repositories import (
    collection_teardown_repo,
    knowledge_base_repo,
    organization_repo,
    rag_document_repo,
    sync_log_repo,
    sync_source_repo,
    user_repo,
)
from app.repositories.rag_document import CollectionScope
from app.repositories.sync_log import SyncLogScope
from app.services.access import COLLECTION, resolve_access, visible_resource_ids

# How long a claim waits for its name, holding a pooled connection (#2747). An unfiled
# write holds the name through its commit, about 2ms a chunk, so this outlasts a
# document of a few hundred chunks; a longer hold is answered with a 409 to retry. It
# stays well under `DB_POOL_TIMEOUT`, five seconds: a pool's worth of claims gives its
# connections back in one of these, so a request queued behind them is served late
# and not refused, and it takes five such rounds queued at once to refuse one.
_CLAIM_WAIT_MS = 1000


async def readable_kb(db: AsyncSession, ctx: AuthContext, kb: KnowledgeBase) -> bool:
    """Whether this caller may read the collection behind a knowledge base.

    Three ways in, and no fourth: an app-scoped base is deployment-wide by
    design, a personal one belongs to its owner, and an org one is decided the
    way every other shareable resource is - the caller's `collections:view`
    scope against the row's owner and visibility, widened by any explicit
    grant (:func:`app.services.access.resolve_access`). The query form of this
    predicate is :func:`app.repositories.knowledge_base.get_accessible`; the
    two must keep agreeing, because a name a listing shows and a per-resource
    route refuses is as much a bug as the reverse.
    """
    if kb.scope == KBScope.APP.value:
        return True
    if kb.scope == KBScope.PERSONAL.value:
        # The owner's, and through a key only one issued to read collections.
        return _owns(ctx, kb) and ctx.key_allows(Perm.COLLECTIONS_VIEW)
    return await resolve_access(db, ctx, kb, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)


async def writable_kb(db: AsyncSession, ctx: AuthContext, kb: KnowledgeBase) -> bool:
    """Whether this caller may ingest into, or destroy, that collection.

    An app-scoped base is shared by every tenant in the deployment, so only a
    platform admin may write to one; a personal base belongs to its owner. An
    org base takes `collections:edit` reaching the row - the role's scope, or
    an explicit `edit` grant lifting a single base into reach without a
    promotion.
    """
    if kb.scope == KBScope.APP.value:
        return ctx.is_app_admin
    if kb.scope == KBScope.PERSONAL.value:
        return _owns(ctx, kb) and ctx.key_allows(Perm.COLLECTIONS_EDIT)
    return await resolve_access(db, ctx, kb, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)


def refuse_archived(kb: KnowledgeBase) -> None:
    """Refuse adding to or changing an archived base; reading and deleting it stay open.

    Raises:
        BadRequestError: The base is archived.
    """
    if kb.archived_at is not None:
        raise BadRequestError(
            message="This knowledge base is archived. Restore it first",
            details={"knowledge_base_id": kb.id},
        )


def _owns(ctx: AuthContext, kb: KnowledgeBase) -> bool:
    return ctx.user_id is not None and kb.owner_user_id == ctx.user_id


def _as_uuid(value: str) -> UUID | None:
    """The id, or `None` when the caller sent something that cannot be one.

    A malformed id is not a bad request, it is an id that matches nothing - and
    saying so keeps the 500 that `UUID(value)` used to raise out of the
    refusal path.
    """
    try:
        return UUID(value)
    except ValueError:
        return None


def _feeds(source: SyncSource, kb: KnowledgeBase) -> bool:
    """Whether a sync source feeds this knowledge base - the one rule for sources.

    A source feeds the base it records, the one it was created on or pointed at,
    and the one its sync writes into. It used to record only a collection name
    and be resolved to a base again by that name, which is not unique: an
    organization's base lost its sources to an older personal base of the same
    name, and a deleted base's sources passed to whichever base kept it (#2551).
    """
    return source.knowledge_base_id is not None and source.knowledge_base_id == kb.id


def _reaches_source(ctx: AuthContext, source: SyncSource) -> bool:
    """Whether this caller may see a sync source that feeds a base they read.

    Feeding a readable base is not enough on its own: every member of every
    organization reads an app-scoped base, and a source of any organization
    with no base of the name feeds it (:func:`_feeds`). Its settings and run
    history - error text naming files and endpoints - are still that
    organization's, so a source is the caller organization's or, for a
    platform admin, anyone's (#2745).
    """
    return ctx.is_app_admin or source.organization_id == ctx.organization_id


def _taken(name: str) -> AlreadyExistsError:
    return AlreadyExistsError(
        message=f"A collection named '{name}' already exists",
        details={"collection": name},
    )


def _no_collection(name: str) -> NotFoundError:
    return NotFoundError(message="Collection not found", details={"collection": name})


def _no_document(doc_id: str) -> NotFoundError:
    return NotFoundError(message="Document not found", details={"doc_id": doc_id})


class CollectionAccessService:
    """Resolves what a caller named into a row they are allowed to have.

    Every method either returns the row or raises `NotFoundError`. Nothing
    here returns a boolean to a route, so a route cannot forget to check one.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _first_readable(self, ctx: AuthContext, name: str) -> KnowledgeBase | None:
        """The first knowledge base claiming this name that the caller may read.

        Plural candidates because `collection_name` is not unique: two
        organizations can pick the same name, and they then share one vector
        table. Scanning the candidates means the caller's own row decides,
        rather than whichever row the database happened to return first.
        """
        for kb in await knowledge_base_repo.list_by_collection_name(self.db, name):
            if await readable_kb(self.db, ctx, kb):
                return kb
        return None

    async def _first_writable(self, ctx: AuthContext, name: str) -> KnowledgeBase | None:
        """A live base under that name before an archived one.

        An archived base is still returned when it is the only one, so deleting
        it works and adding to it is refused with "Restore it first".
        """
        archived: KnowledgeBase | None = None
        for kb in await knowledge_base_repo.list_by_collection_name(self.db, name):
            if not await writable_kb(self.db, ctx, kb):
                continue
            if kb.archived_at is None:
                return kb
            archived = archived or kb
        return archived

    async def readable(self, ctx: AuthContext, name: str) -> KnowledgeBase:
        """The collection this caller may read under that name, or 404."""
        kb = await self._first_readable(ctx, name)
        if kb is None:
            raise _no_collection(name)
        return kb

    async def writable(self, ctx: AuthContext, name: str) -> KnowledgeBase:
        """The collection this caller may ingest into or destroy, or 404."""
        kb = await self._first_writable(ctx, name)
        if kb is None:
            raise _no_collection(name)
        return kb

    async def readable_all(self, ctx: AuthContext, names: list[str]) -> list[KnowledgeBase]:
        """All of them, or none - one unreachable name refuses the request.

        A multi-collection search that quietly dropped the name it could not
        reach would answer with fewer results than were asked for and no sign
        that anything was missing. A partial answer that looks complete is worse
        than an error.
        """
        return [await self.readable(ctx, name) for name in names]

    async def readable_names(self, ctx: AuthContext) -> list[str]:
        """Every collection name this caller may read, in creation order.

        Deduplicated because several knowledge bases may point at one
        collection, and a listing should name it once.
        """
        return list(dict.fromkeys(kb.collection_name for kb in await self._readable_kbs(ctx)))

    async def _readable_kbs(self, ctx: AuthContext) -> list[KnowledgeBase]:
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW
        )
        return await knowledge_base_repo.get_accessible(
            self.db,
            user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            see_all_org=shared is None,
            shared_org_ids=shared or [],
        )

    async def readable_scopes_for(
        self, ctx: AuthContext, name: str | None
    ) -> list[CollectionScope]:
        """The knowledge bases whose documents a listing may include.

        A base rather than a collection name, because the name is not unique: a
        document is listed when it is in the scope of a base this caller reads,
        by `rag_document_repo.in_collection_scope`. A name is resolved to every
        base claiming it that the caller reads - an organization's, an
        app-scoped and a personal one can share it, and each holds its own rows.
        """
        kbs = await self._readable_kbs_for(ctx, name)
        return list(dict.fromkeys(CollectionScope.of(kb) for kb in kbs))

    async def readable_sync_log_scope(self, ctx: AuthContext, name: str | None) -> SyncLogScope:
        """The sync runs a listing may include: the collection asked for, or all of theirs.

        Recorded runs are constrained by their immutable base and organization,
        even after their source is reassigned. Only legacy runs without a base
        use the source's current target and tenant. A shared collection name
        must expose neither a private base's history (#2486) nor another
        organization's runs into an app-scoped base (#2745).
        The unfiltered case means "mine", never "everything".
        """
        return await self._sync_log_scope(ctx, await self._readable_kbs_for(ctx, name))

    async def kb_sync_log_scope(self, ctx: AuthContext, kb: KnowledgeBase) -> SyncLogScope:
        """Run history for one already resolved base, including moved-source history."""
        if not await readable_kb(self.db, ctx, kb):
            raise _no_collection(kb.collection_name)
        return await self._sync_log_scope(ctx, [kb])

    async def _sync_log_scope(self, ctx: AuthContext, kbs: list[KnowledgeBase]) -> SyncLogScope:
        visible = [kb for kb in kbs if await readable_kb(self.db, ctx, kb)]
        sources = await sync_source_repo.list_for_knowledge_bases(
            self.db, [kb.id for kb in visible]
        )
        return SyncLogScope(
            collections=list(dict.fromkeys(kb.collection_name for kb in visible)),
            organization_id=ctx.organization_id,
            knowledge_base_ids=tuple(kb.id for kb in visible),
            sync_source_ids=[source.id for source in sources if _reaches_source(ctx, source)],
            all_organizations=ctx.is_app_admin,
        )

    async def readable_sync_sources(self, ctx: AuthContext, name: str | None) -> list[SyncSource]:
        """The caller organization's sync sources this caller may list, newest first.

        The whole list - every base's sources, with their config, credential id
        and last error, and the unassigned templates - is the organization's
        integrations, and `connections:manage` is what reads those, as on
        `/org/integrations`. Anybody else gets the sources feeding a base they
        read (:func:`_feeds`), which is what each base's own page lists: under
        `collections:view` alone this answered every reader of one base with
        everything (#2745). A `name` narrows either answer to that collection,
        and for a caller listing by base it must be one they read, or 404.
        """
        sources = await sync_source_repo.get_all(
            self.db, organization_id=ctx.organization_id, collection_name=name
        )
        if ctx.has(Perm.CONNECTIONS_MANAGE):
            return sources
        kbs = await self._readable_kbs_for(ctx, name)
        return [source for source in sources if any(_feeds(source, kb) for kb in kbs)]

    async def _readable_kbs_for(self, ctx: AuthContext, name: str | None) -> list[KnowledgeBase]:
        """Every base claiming `name` that this caller reads, or all of theirs; 404 for none."""
        if name is None:
            return await self._readable_kbs(ctx)
        kbs = [
            kb
            for kb in await knowledge_base_repo.list_by_collection_name(self.db, name)
            if await readable_kb(self.db, ctx, kb)
        ]
        if not kbs:
            raise _no_collection(name)
        return kbs

    async def claim(self, ctx: AuthContext, name: str) -> None:
        """Refuse a collection name this caller may not have.

        Everything that writes a `collection_name` a caller chose comes through
        here - `POST /rag/collections/{name}` and `POST /kb` alike. The second
        one did not, and called nothing at all: a member with `collections:edit`
        could point a knowledge base at a name another organization holds, and
        every gate afterwards passed, because :meth:`_first_readable` stops at
        the row the caller *can* read - their own (#367). One call site is what
        made that possible, so this method now has the two it needs rather than
        the KB service growing a second opinion.

        Two refusals, and they are different questions. Whether the string can
        be an identifier at all is
        :func:`app.db.vector_tables.validate_collection_name`, which needs no
        database and is asked in the store as well. Whether it is *taken* needs
        the rows, and only this can ask it.

        The vector namespace is deployment-global: two knowledge bases with one
        collection name share one table, so granting a name that is taken
        elsewhere would wire this organization straight into another's chunks.
        The collision is reported, which does reveal that the name is in use
        somewhere - that is a property of every global namespace and the price
        of letting callers choose the name. It says nothing about who holds it or
        what is in it.

        The taken-check and the row this request goes on to write are serialized
        against a concurrent teardown of the same name: the teardown reads the same
        reference check to decide the drop, and without the lock a claim that
        reads "free" and a teardown that reads "unreferenced" both act, leaving this
        base's committed row pointing at a table the drop removed (#1355, #913). The
        lock is transaction-scoped, so it is held until this request commits the
        row - past `create_collection`, which builds the table this protects.

        The wait for that lock is bounded (`_CLAIM_WAIT_MS`), since a request waiting
        holds a connection and the holder can be a document's whole insert (#2747).
        Past it the claim is refused with a "try again", and the session stays usable.
        Nothing has been read or decided by then, so the refusal cannot weaken what
        the lock protects: a teardown still waits for whoever holds the name.

        Content no base owns is the third refusal (#2747). A name can hold rows
        and chunks with no knowledge base behind them - `rag-ingest` writes both,
        tagged with no organization. A claim adopting such a name let a member with
        ordinary `collections:edit` create a base on it and, in deleting that base,
        drop the operator's chunks. The last holder's teardown now keeps a table
        holding such chunks; this keeps the name from being adopted at all, an
        ingest still running included. So a name no base holds is refused while it
        holds unfiled rows describing chunks of any tenant but the caller's
        organization, or a vector table with such chunks. A name a base holds is
        not checked: the caller passed `writable_kb` on every holder, and may
        delete or clear them all anyway. Only an app admin passes: they administer the
        deployment and can already drop any collection with `rag-drop`. The
        refusal is the same "already exists", saying nothing about whose content
        it is; that the name holds content at all is the global namespace's
        price, as for a held name.

        Raises:
            BadRequestError: If the name could not safely become an identifier.
            AlreadyExistsError: If a knowledge base outside the caller's reach
                already owns the name, no base holds it, it holds content of another
                tenant and the caller is not an app admin, or something else held
                the name throughout the wait.
        """
        validate_collection_name(name, metadata=Base.metadata)
        if not await hold_name_within(
            self.db, LockScope.COLLECTION_TEARDOWN, name, wait_ms=_CLAIM_WAIT_MS
        ):
            raise AlreadyExistsError(
                message=f"The collection '{name}' is busy right now; try again shortly",
                details={"collection": name},
            )
        if await collection_teardown_repo.is_reserved(self.db, name):
            # The name's last row is gone but its vector table has not been dropped
            # yet, so claiming it now would adopt that lingering, populated table
            # (#1362). The reservation lifts when the durable cleanup drops the table.
            raise AlreadyExistsError(
                message=f"A collection named '{name}' is being torn down; try again shortly",
                details={"collection": name},
            )
        holders = await knowledge_base_repo.list_by_collection_name(self.db, name)
        for kb in holders:
            if not await writable_kb(self.db, ctx, kb):
                raise _taken(name)
        # A caller who may write every holder may already delete or clear them all,
        # so a held name has nothing more to refuse: the teardown spares what is not
        # theirs.
        if ctx.is_app_admin or holders:
            return
        if await rag_document_repo.holds_unfiled_outside(
            self.db, collection_name=name, tenant=ctx.organization_id
        ):
            raise _taken(name)
        if await rag_document_repo.table_holds_chunks_outside(
            self.db, collection_name=name, tenant=ctx.organization_id
        ):
            raise _taken(name)

    async def _document(self, doc_id: str) -> RAGDocument:
        parsed = _as_uuid(doc_id)
        doc = None if parsed is None else await rag_document_repo.get_by_id(self.db, parsed)
        if doc is None:
            raise _no_document(doc_id)
        return doc

    async def readable_document(self, ctx: AuthContext, doc_id: str) -> RAGDocument:
        """A tracked document whose collection this caller may read.

        The refusal is the document's own "not found", not the collection's:
        reporting a collection problem for a document id would confirm that the
        id exists.
        """
        doc = await self._document(doc_id)
        for kb in await knowledge_base_repo.list_by_collection_name(self.db, doc.collection_name):
            # The knowledge base the document is in, not merely one by the same
            # name: a collection's name is not unique across tenants.
            if await self._holds(kb, doc) and await readable_kb(self.db, ctx, kb):
                return doc
        raise _no_document(doc_id)

    async def writable_document(
        self, ctx: AuthContext, doc_id: str, *, reingest: bool = False
    ) -> RAGDocument:
        """A tracked document this caller may delete or, with `reingest`, ingest again.

        Deleting stays open on an archived base, which is for cleaning up;
        ingesting again changes its content and is refused.

        Raises:
            BadRequestError: `reingest`, and its base is archived.
        """
        doc = await self._document(doc_id)
        for kb in await knowledge_base_repo.list_by_collection_name(self.db, doc.collection_name):
            if await self._holds(kb, doc) and await writable_kb(self.db, ctx, kb):
                if reingest:
                    refuse_archived(kb)
                return doc
        raise _no_document(doc_id)

    async def kb_document(self, kb: KnowledgeBase, doc_id: str) -> RAGDocument:
        """A document loaded by id, if it is this knowledge base's, or 404.

        For a route that has already authorized the base: what remains is
        whether the document is in it, which the collection's name alone cannot
        say (see :meth:`_holds`). Without it a caller could pass any id through a
        base they reach and download, read or delete another tenant's document.
        """
        doc = await self._document(doc_id)
        if not await self._holds(kb, doc):
            raise NotFoundError(
                message="Document not found in this knowledge base",
                details={"kb_id": kb.id, "doc_id": doc_id},
            )
        return doc

    async def _hold_source(self, ctx: AuthContext, source: SyncSource) -> SyncSource | None:
        """The source as committed, locked until this transaction ends, or `None` if gone.

        A source records its target in `knowledge_base_id`, so an answer about
        that base is only good while the target cannot change: a move committing
        between an unlocked read and the write it authorized left a caller
        changing a source that now feeds a base they cannot write (#2745). Decide
        on the row this returns and hold it through the change.

        Locks are taken in the order the teardowns take them: a collection name a
        move targets (:meth:`source_target`) before this, as a base's deletion
        takes the name and then its sources; then the organization and the
        caller, as their foreign keys would take them, before the row, as a purge
        or an account deletion locks them and then deletes the source (#2682).
        The source's organization rather than the caller's: a platform admin
        reaches another organization's.
        """
        await organization_repo.hold_key_share(self.db, source.organization_id)
        await user_repo.hold_key_share(self.db, [] if ctx.user_id is None else [ctx.user_id])
        return await sync_source_repo.lock(self.db, source.id)

    async def kb_sync_source(
        self, ctx: AuthContext, kb: KnowledgeBase, source_id: str, *, for_update: bool = False
    ) -> SyncSource:
        """A sync source loaded by id, if it feeds this knowledge base, or 404.

        Which base a source feeds is :func:`_feeds`. On the name and organization
        alone, an app-scoped base would reach every organization's source by its
        name - its run history and settings shown to any member of any
        organization, since such a base is readable by all. On the base alone it
        still did, for every organization with no base of the name, which is why
        the source must also be the caller's (:func:`_reaches_source`, #2745).

        `for_update` is for a route that goes on to change or run the source: the
        source then stays where it was checked until that lands
        (:meth:`_hold_source`). A read leaves it off, and does not wait behind a
        change.
        """
        parsed = _as_uuid(source_id)
        source = None if parsed is None else await sync_source_repo.get_by_id(self.db, parsed)
        if for_update and source is not None and _reaches_source(ctx, source):
            source = await self._hold_source(ctx, source)
        if source is None:
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        if not _reaches_source(ctx, source) or not _feeds(source, kb):
            raise NotFoundError(
                message="Sync source not found",
                details={"source_id": source_id},
            )
        return source

    async def detach_sources_targeting(self, kb: KnowledgeBase) -> None:
        """Detach and deactivate exactly this base's sync sources, before it is deleted or cleared.

        `KnowledgeBaseService._tear_down` (`DELETE /kb/{id}`, `DELETE
        /rag/collections/{name}` and `rag-drop`, a cleared default base included,
        whose row stays) and a member's personal purge call this, whoever else
        holds the name: a source left pointing at the name would sync into the
        base that keeps it, or unfiled into none, and one left on a cleared
        default would refill it (#2551). An organization's purge does not: its
        sources go with it. The configuration is kept for an explicit
        reassignment; the previous target's sync state and status are cleared.

        Under the name's teardown lock, which a queued sync takes and then
        re-reads its source under, so a run cannot start on a base being deleted.
        """
        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, kb.collection_name)
        sources = await sync_source_repo.get_all(self.db, knowledge_base_id=kb.id, for_update=True)
        for source in sources:
            await sync_source_repo.update(
                self.db,
                source.id,
                collection_name=None,
                knowledge_base_id=None,
                is_active=False,
                sync_state=None,
                last_sync_at=None,
                last_sync_status=None,
                last_error=None,
            )

    async def hold_source_target(self, kb: KnowledgeBase) -> None:
        """Lock an already authorized target before locking a source to clone.

        Use the base already resolved by id, rather than choosing a same-named sibling.
        The target-name lock precedes source-row locks, as in base teardown.
        """
        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, kb.collection_name)

    async def source_target(self, ctx: AuthContext, name: str) -> KnowledgeBase:
        """The base a source pointed at this collection by name syncs into, if writable, or 404.

        For the routes that point a source at a collection by name rather than
        from a base. The name is resolved the way a collection name is for the
        caller's organization (`knowledge_base_repo.choose_for_collection`: its
        oldest base by the name, else an app-scoped one), and the source records
        the base answered here. Authorizing any writable base of the name instead
        let a member who owns a newer same-named personal base point a source at
        the organization's base they cannot edit (#2537). To attach a source to
        one particular base of a shared name, add it from that base.
        """
        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, name)
        candidates = await knowledge_base_repo.list_by_collection_name(self.db, name)
        target = knowledge_base_repo.choose_for_collection(candidates, ctx.organization_id)
        if target is None or not await writable_kb(self.db, ctx, target):
            raise _no_collection(name)
        if any(
            kb.id != target.id
            and kb.organization_id == target.organization_id
            and (target.organization_id is not None or kb.scope == target.scope)
            and kb.created_at == target.created_at
            for kb in candidates
        ):
            raise refused_field(
                "collection_name",
                (
                    "This collection name has more than one knowledge base with the same "
                    "creation time. Use a knowledge base with a unique collection name."
                ),
            )
        return target

    async def repoint_target(
        self, ctx: AuthContext, source: SyncSource, name: str | None
    ) -> KnowledgeBase | None:
        """The base a source patched by name moves to, or `None` when it does not move.

        A new name is resolved and authorized as :meth:`source_target` does one.
        `None` for a detach (`name` is `None`), and for the name the source
        already has while it records a base: resolving that again would move the
        source to whichever base of the name the caller's organization resolves
        to first, away from the one it was added to - or refuse a caller who may
        not write that other base (#2551). A source with the name but no base -
        detached, or one the upgrade could not attribute - is resolved, which is
        how it is pointed at a base again.
        """
        if name is None or (
            name == source.collection_name and source.knowledge_base_id is not None
        ):
            return None
        return await self.source_target(ctx, name)

    async def kb_sync_sources(self, ctx: AuthContext, kb: KnowledgeBase) -> list[SyncSource]:
        """The caller organization's sync sources feeding this knowledge base, newest first.

        For a route that has already authorized the base. The sources recording
        this base (:func:`_feeds`, asked in the query), as :meth:`kb_sync_source`
        decides one. Deciding by the collection name and the caller's
        organization alone let a member who reads only an app-scoped base list
        the sources - configuration, credential id, last error - of a private
        base of their organization sharing its name (#2486).
        """
        return await sync_source_repo.get_all(
            self.db, organization_id=ctx.organization_id, knowledge_base_id=kb.id
        )

    async def _holds(self, kb: KnowledgeBase, doc: RAGDocument) -> bool:
        """Whether a document is in this knowledge base's scope.

        Asked of the database, by `rag_document_repo.in_collection_scope` - the
        rule the listing and the ingestion counts use, so the three cannot
        disagree.
        """
        return await rag_document_repo.is_in_collection_scope(
            self.db, doc.id, scope=CollectionScope.of(kb)
        )

    async def sync_source(self, ctx: AuthContext, source_id: str) -> SyncSource:
        """The integration with this id inside the caller's organization.

        The organization column is the whole rule here: a sync source has no
        owner and nothing to share, and it holds encrypted credentials - which
        is what made the unscoped version worth exploiting. Cloning one copies
        those credentials, so reading somebody else's row was enough to sync
        their Drive into your collection.
        """
        parsed = _as_uuid(source_id)
        source = None if parsed is None else await sync_source_repo.get_by_id(self.db, parsed)
        if source is None or source.organization_id != ctx.organization_id:
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        return source

    async def writable_sync_source(
        self, ctx: AuthContext, source_id: str, *, for_update: bool = True
    ) -> SyncSource:
        """A sync source of the caller's organization they may change, run or delete.

        :meth:`sync_source`, and when the source feeds a base, write access to
        that base (:func:`writable_kb`) - the check the knowledge-base routes make
        through the base in their path. A source writes into its base, so
        detaching it, changing its config or credential, deleting it or running it
        changes that base; `/rag/sync/sources/{id}` checked the organization and,
        on a move, only the base the source was moved to (#2745). A source that
        feeds no base - an unassigned template, or a name no base holds - has only
        its organization to decide it. The refusal is the absent source's, so it
        does not confirm that the id exists.

        The decision is made on the locked row, which stays where it was checked
        until this transaction ends (:meth:`_hold_source`), so a route moving the
        source calls :meth:`source_target` first.
        """
        source = await self.sync_source(ctx, source_id)
        if for_update:
            source = await self._hold_source(ctx, source)
        if source is None:
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        if source.collection_name is None:
            if not ctx.has(Perm.CONNECTIONS_MANAGE):
                raise NotFoundError(
                    message="Sync source not found", details={"source_id": source_id}
                )
            return source
        target = (
            None
            if source.knowledge_base_id is None
            else await knowledge_base_repo.get_by_id(self.db, source.knowledge_base_id)
        )
        if target is None and not ctx.has(Perm.CONNECTIONS_MANAGE):
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        if target is not None and not await writable_kb(self.db, ctx, target):
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        return source

    async def sync_log(self, ctx: AuthContext, sync_id: str) -> SyncLog:
        """A sync run in a collection this caller may write.

        A run carries no organization of its own. One a sync source started is
        that source's, so it is the caller's when the source feeds a base they
        write (:func:`_feeds`) - not merely one by the same name (#2486). One with
        no source has only the collection it wrote into to say whose it is.
        """
        parsed = _as_uuid(sync_id)
        log = None if parsed is None else await sync_log_repo.get_by_id(self.db, parsed)
        if log is not None and log.sync_source_id is not None and log.knowledge_base_id is None:
            try:
                await self.writable_sync_source(ctx, str(log.sync_source_id))
            except NotFoundError as exc:
                raise NotFoundError(
                    message="Sync log not found", details={"sync_id": sync_id}
                ) from exc
        if log is None or not await self._writes_run(ctx, log):
            raise NotFoundError(message="Sync log not found", details={"sync_id": sync_id})
        return log

    async def _writes_run(self, ctx: AuthContext, log: SyncLog) -> bool:
        source = (
            None
            if log.sync_source_id is None
            else await sync_source_repo.get_by_id(self.db, log.sync_source_id)
        )
        if log.knowledge_base_id is not None:
            if log.organization_id is None and not ctx.is_app_admin:
                if source is None or not _reaches_source(ctx, source):
                    return False
            elif log.organization_id != ctx.organization_id and not ctx.is_app_admin:
                return False
            kb = await knowledge_base_repo.get_by_id(self.db, log.knowledge_base_id)
            return (
                kb is not None
                and kb.collection_name == log.collection_name
                and await writable_kb(self.db, ctx, kb)
            )
        if source is None or not _reaches_source(ctx, source):
            return False
        candidates = await knowledge_base_repo.list_by_collection_name(self.db, log.collection_name)
        for kb in candidates:
            if _feeds(source, kb) and await writable_kb(self.db, ctx, kb):
                return True
        return False
