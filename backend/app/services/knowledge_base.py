import logging
import re
import secrets
import zlib
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import hold_housekeeping_then_audit, record_audit
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm, Scope
from app.core.secret_kinds import NOT_STORED_FOR_ADDRESS, SecretKind, may_send
from app.db.locks import LockScope, hold_name
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.rag_model_call import RagOperation
from app.db.models.resource_grant import Visibility
from app.db.models.service_connection import ServiceConnectionKind
from app.db.vector_tables import MAX_COLLECTION_NAME_LENGTH
from app.repositories import (
    collection_teardown_repo,
    knowledge_base_repo,
    organization_secret_repo,
    rag_document_repo,
    resource_grant_repo,
    service_connection_repo,
    sync_log_repo,
)
from app.repositories import rag_model_call as rag_call_repo
from app.repositories.rag_document import CollectionCounts, CollectionScope
from app.schemas.knowledge_base import (
    KnowledgeBaseArchiveImpact,
    KnowledgeBaseCreate,
    KnowledgeBaseDetailRead,
    KnowledgeBaseList,
    KnowledgeBaseRead,
    KnowledgeBaseUpdate,
)
from app.schemas.rag_activity import RagCallDetail, RagCallList, RagCallRead, RagExchange
from app.services.access import COLLECTION, SECRET, resolve_access
from app.services.authz import PrincipalService
from app.services.authz.engine import AuthorizationService
from app.services.collection_access import (
    CollectionAccessService,
    readable_kb,
    refuse_archived,
    writable_kb,
)
from app.services.embedding_probe_token import ProbeBinding, ProbePurpose, read_probe_token
from app.services.embedding_resolution import EmbeddingSettings, TargetIdentity, identify_target
from app.services.exporting import (
    MAX_EXPORT_ROWS,
    ExportResult,
    cell,
    csv_document,
    guard_cap,
    require_range,
    stamp,
)
from app.services.ingestion_config import (
    IngestionConfig,
    IngestionConfigService,
    chosen_embedding,
    deployment_defaults,
)
from app.services.model_profile import validate_endpoint_url
from app.services.rag import embedding_providers
from app.services.resource_usage import (
    agents_binding,
    agents_using,
    groups_sharing,
    shared_with_group,
)
from app.services.service_connection import DOCUMENT_PARSER_PROVIDERS, ServiceConnectionService
from app.services.sharing import SharingService
from app.worker.jobs import BasePurge

logger = logging.getLogger(__name__)


_DERIVED_SUFFIX_BYTES = 3
"""How much randomness a derived name carries, as bytes of `secrets.token_hex`."""

_DERIVED_SLUG_LENGTH = MAX_COLLECTION_NAME_LENGTH - 1 - 2 * _DERIVED_SUFFIX_BYTES
"""What is left for the slug: the bound, less the separator and the hex suffix."""


def _derive_collection_name(name: str) -> str:
    """Slugify the KB name and append a short random suffix to avoid collisions.

    The result has to satisfy
    :func:`app.db.vector_tables.validate_collection_name` like any other name,
    and two of its rules are why this is not one line. A slug is a leading digit
    away from an identifier the store cannot use unquoted - `2024 Reports`
    becomes `2024_reports` - so a slug that does not start with a letter is
    given one. And the slug is trimmed to what leaves room for the suffix,
    rather than to whatever fit under the old absent length bound.
    """
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "kb"
    if not slug[0].isalpha():
        slug = f"kb_{slug}"
    return f"{slug[:_DERIVED_SLUG_LENGTH]}_{secrets.token_hex(_DERIVED_SUFFIX_BYTES)}"


def _check_provider_fits_scope(
    provider: embedding_providers.EmbeddingProviderEntry, *, organization_id: UUID | None
) -> None:
    """Refuse a keyed provider for a collection that has no vault to pay it from.

    An app-scoped collection belongs to no organization, so there is no vault
    it could name a key from and no deployment-wide key either; the one way it
    can embed is through a service connection the deployment registered: a
    keyless endpoint on its own network (#1631), or a custom one that holds no
    key. Refused here, on the control that chose the provider, rather than
    discovered on the first document that fails to index.
    """
    if organization_id is None and not provider.via_connection:
        raise refused_field(
            "embedding_provider",
            f"An app-scoped collection belongs to no organization and has no vault to hold a "
            f"key for {provider.name}. Choose a keyless provider on the deployment's own "
            "network, or a custom one at a deployment-wide connection, or create the "
            "collection inside an organization.",
        )


def _refuse_endpoint_for_keyed(
    provider: embedding_providers.EmbeddingProviderEntry, *, endpoint_id: UUID | None
) -> None:
    """A vendor's address is the catalog's; a service connection named for one is a mistake to record."""
    if endpoint_id is not None:
        raise refused_field(
            "embedding_endpoint_id",
            f"{provider.name} is reached at its own address; a service connection applies only to "
            "a provider reached through one.",
        )


def _refuse_key_for_connection_provider(
    provider: embedding_providers.EmbeddingProviderEntry, *, secret_id: UUID | None
) -> None:
    """A provider reached through a service connection takes no key from the collection.

    A keyless endpoint takes none at all; a custom one takes the key its connection
    carries, so a key chosen on the collection is a second one nothing would use.
    """
    if secret_id is None:
        return
    if provider.any_model:
        raise refused_field(
            "embedding_secret_id",
            f"{provider.name} is reached through a service connection, which holds the key "
            "if it needs one; a collection names none.",
        )
    raise refused_field(
        "embedding_secret_id",
        f"{provider.name} takes no key: it is a keyless endpoint on the deployment's own "
        "network, and nothing is billed for its embeddings.",
    )


def _serves_any_model(provider: str | None) -> bool:
    entry = None if provider is None else embedding_providers.get(provider)
    return entry is not None and entry.any_model


_EMBEDDING_FIELDS = (
    ("embedding_provider", "provider"),
    ("embedding_endpoint_id", "endpoint_id"),
    ("embedding_secret_id", "secret_id"),
    ("embedding_base_url", "base_url"),
    ("embedding_model", "model"),
)
"""A collection's five embedding settings: the schema field, and the name on `EmbeddingSettings`."""


def _no_knowledge_base(kb_id: UUID) -> NotFoundError:
    """The one refusal for a base that is absent, and for one out of reach.

    Built in a single place so the two cannot drift apart: a caller must not be
    able to tell "there is no such id" from "that id is not yours", and two
    matching string literals in different methods is not a guarantee of that.
    """
    return NotFoundError(message="Knowledge base not found", details={"kb_id": str(kb_id)})


def _with_counts(kb: KnowledgeBase, counts: CollectionCounts | None) -> KnowledgeBaseRead:
    """A collection as the listing shows it, contents included.

    `counts` is `None` for a collection nothing has been written to - the group
    query has no row to return for it - and the zeros that stands for are the
    schema's own defaults.
    """
    read = KnowledgeBaseRead.model_validate(kb)
    if counts is None:
        return read
    return read.model_copy(
        update={
            "document_count": counts.documents,
            "indexed_count": counts.indexed,
            "chunk_count": counts.chunks,
        }
    )


# The deleted documents one `BasePurge` of a kept base names.
_PURGE_IDS_PER_ENTRY = 500


class KnowledgeBaseService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_readable(
        self,
        ctx: AuthContext,
        *,
        shared_with_me: bool = False,
        group_id: UUID | None = None,
        include_archived: bool = False,
    ) -> KnowledgeBaseList:
        """The listing: the bases this caller may read, each with its contents.

        The two halves below answer separate questions - which rows are in reach,
        and what each one holds - and joining them is this method's whole job, so
        the route never has to know that a listing takes two queries.
        `group_id` narrows to the bases shared with one group. Archived bases are
        left out unless `include_archived`.
        """
        items = await self.list_accessible(
            ctx, shared_with_me=shared_with_me, include_archived=include_archived
        )
        in_group = await shared_with_group(
            self.db, ctx, resource_type=COLLECTION, group_id=group_id
        )
        if in_group is not None:
            items = [kb for kb in items if kb.id in set(in_group)]
        described = await self._with_contents(items, ctx=ctx)
        return KnowledgeBaseList(items=described, total=len(described))

    async def _with_contents(
        self, bases: list[KnowledgeBase], *, ctx: AuthContext
    ) -> list[KnowledgeBaseRead]:
        """Each base with what it holds, the agents using it and the groups it is shared with.

        The listing and a single base's detail both read through here, so the two
        cannot report different counts or users for the same base.
        """
        counts = await self.counts_for(bases)
        ids = [kb.id for kb in bases]
        used = await agents_using(self.db, ctx, field="collection_ids", resource_ids=ids)
        groups = await groups_sharing(self.db, ctx, resource_type=COLLECTION, resource_ids=ids)
        return [
            _with_counts(kb, counts.get(kb.id)).model_copy(
                update={"used_by": used[kb.id], "shared_groups": groups[kb.id]}
            )
            for kb in bases
        ]

    async def list_accessible(
        self, ctx: AuthContext, *, shared_with_me: bool = False, include_archived: bool = True
    ) -> list[KnowledgeBase]:
        """The knowledge bases this caller may read: personal + reachable org + app.

        Which org rows are reachable is the caller's `collections:view` scope -
        own plus org-visible for a Member, everything for a Builder - widened
        by explicit grants, exactly as :func:`collection_access.readable_kb`
        answers per row. `shared_with_me` narrows to org rows deliberately
        shared with the caller - org-visible or explicitly granted, and not
        their own; personal and app-scope rows were never shared with anybody.
        """
        org_scope, grant_ids = await AuthorizationService(self.db).listing_view_reach(ctx)
        if shared_with_me and org_scope is Scope.ALL:
            # A role that reaches everything never looks its grants up - but
            # "shared with me" is a question about grants and visibility, not
            # reach, and without them the answer would degenerate into "the
            # whole organization minus mine".
            grant_ids = await resource_grant_repo.list_shared_ids(
                self.db,
                organization_id=ctx.organization_id,
                subject_user_id=ctx.subject_id,
                resource_type=COLLECTION.key,
            )
        return await knowledge_base_repo.get_accessible(
            self.db,
            user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            org_scope=org_scope,
            shared_org_ids=grant_ids,
            shared_with_me=shared_with_me,
            include_archived=include_archived,
            include_personal=PrincipalService.key_allows(ctx, Perm.COLLECTIONS_VIEW),
        )

    async def list_model_calls(
        self,
        ctx: AuthContext,
        *,
        since: datetime | None,
        until: datetime | None,
        operation: RagOperation | None,
        skip: int,
        limit: int,
    ) -> RagCallList:
        """Scope both counts and rows to the caller's current collection grants."""
        items, total = await rag_call_repo.list_calls(
            self.db,
            organization_id=ctx.organization_id,
            bases=[kb.id for kb in await self.list_accessible(ctx)],
            own_run_user_id=None
            if PrincipalService.scope_for(ctx, Perm.RUNS_VIEW) >= Scope.ALL
            else ctx.subject_id,
            since=since,
            until=until,
            operation=operation,
            skip=skip,
            limit=limit,
        )
        return RagCallList(items=[RagCallRead.model_validate(item) for item in items], total=total)

    async def export_model_calls(
        self,
        ctx: AuthContext,
        *,
        since: datetime | None,
        until: datetime | None,
        operation: RagOperation | None,
    ) -> ExportResult:
        """Export the visible metadata across all pages, excluding exchange payloads."""
        start, end = require_range(since, until)
        result = await self.list_model_calls(
            ctx,
            since=start,
            until=end,
            operation=operation,
            skip=0,
            limit=MAX_EXPORT_ROWS,
        )
        guard_cap(result.total, remedy="Narrow the date range or choose an operation.")
        header = list(RagCallRead.model_fields)
        rows = [list(row.model_dump().values()) for row in result.items]
        content = csv_document(header, rows)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="runs.model_calls.export",
            target_type="rag_model_call",
            details={
                "started_from": cell(start),
                "started_to": cell(end),
                "operation": operation,
                "row_count": len(rows),
            },
        )
        return ExportResult(
            content=content,
            filename=stamp("model_calls", datetime.now(UTC), "csv"),
            row_count=len(rows),
        )

    async def model_call(self, ctx: AuthContext, call_id: UUID) -> RagCallDetail:
        """Recheck visibility even when the caller already knows the request id."""
        row = await rag_call_repo.get_call(
            self.db,
            organization_id=ctx.organization_id,
            call_id=call_id,
            bases=[kb.id for kb in await self.list_accessible(ctx)],
            own_run_user_id=None
            if PrincipalService.scope_for(ctx, Perm.RUNS_VIEW) >= Scope.ALL
            else ctx.subject_id,
        )
        if row is None:
            raise NotFoundError(message="RAG call not found", details={"call_id": str(call_id)})
        exchange = RagExchange.model_validate_json(zlib.decompress(row.payload))
        return RagCallDetail(
            **RagCallRead.model_validate(row).model_dump(),
            request=exchange.request,
            response=exchange.response,
        )

    async def counts_for(self, bases: list[KnowledgeBase]) -> dict[UUID, CollectionCounts]:
        """What each of these knowledge bases holds, keyed by base id.

        Takes the rows the caller already resolved rather than re-deriving them:
        this is the second half of a listing whose first half already answered
        "which of these may they see", and asking that question twice is how the
        two answers drift. Keyed by base rather than by collection name, because
        bases share a name and each holds its own rows (#2486).
        """
        return await rag_document_repo.counts_by_scope(
            self.db, scopes=[CollectionScope.of(kb) for kb in bases]
        )

    async def create_for_rag_collection(
        self,
        collection_name: str,
        *,
        user_id: UUID,
        organization_id: UUID | None = None,
    ) -> KnowledgeBase:
        """Create a KB backed by an explicit `collection_name` (idempotent).

        Used by `POST /rag/collections/{name}` so a collection created on the
        /rag page also appears on /kb. The collection name is used verbatim
        (the /rag endpoint already validates it) rather than slug-derived, and
        the KB is org-scoped so it is visible to the workspace. Returns the
        existing KB unchanged if one already maps to this collection.

        The row names no vault key, because that route takes none: the
        collection exists and can be read, and refuses to index or search until
        `PATCH /kb/{id}` gives it a provider and a key. There is no
        deployment-wide key it could embed on instead. The model is the first
        the first catalogued provider serves, for the same reason the provider
        is: the route offers no choice, and a row has to record something its
        vector column can be created at.
        """
        existing = await knowledge_base_repo.get_by_collection_name(self.db, collection_name)
        if existing:
            return existing
        scope = KBScope.ORG.value if organization_id else KBScope.PERSONAL.value
        provider = embedding_providers.first()
        built_with = provider.models[0]
        return await knowledge_base_repo.create(
            self.db,
            name=collection_name,
            collection_name=collection_name,
            scope=scope,
            owner_user_id=user_id if scope == KBScope.PERSONAL.value else None,
            organization_id=organization_id,
            # Org-visible on purpose: the /rag page creates workspace-wide
            # collections, and an ownerless private row would be reachable
            # only by roles whose `collections:view` spans the organization.
            visibility=Visibility.ORG.value if scope == KBScope.ORG.value else None,
            ingestion_config=deployment_defaults().model_dump(mode="json"),
            embedding_model=built_with.model,
            embedding_dim=built_with.dim,
            embedding_provider=provider.provider,
        )

    async def delete_for_rag_collection(
        self, kb: KnowledgeBase, *, force_drop: bool = False
    ) -> None:
        """Clear a dropped collection: its documents, its KB row and its vectors.

        Serves `DELETE /rag/collections/{name}` and `rag-drop`. A default KB keeps
        its **row** so the org keeps a usable knowledge base, but its documents
        and vectors go all the same - so a cleared default stops returning the
        documents deleted with it, the stale-searchable-chunks bug a kept table
        left behind (#1361, #1364). A search reads an absent table as empty and
        the next upload recreates it (`_ensure_collection`); a non-default KB's
        row goes too. Either way the sync sources recording the base are
        detached and deactivated (#2551).

        Takes the row rather than the name: the caller has already resolved
        which knowledge base it is allowed to act on, and looking the name up
        again would find whichever row the database returned first - possibly
        another organization's, where two of them share a collection name.

        The teardown is `_tear_down`, the one `delete` runs too (#2568).
        `force_drop` is its override, for `rag-drop` alone.
        """
        await self._tear_down(kb, force_drop=force_drop)

    async def purge(self, kb: KnowledgeBase, *, cleanup_vectors: bool = True) -> None:
        """Remove a base during its owner account/organization purge, including defaults.

        Callers hold every collection name before locking the parent account or
        organization. The ordinary teardown then keeps the same ownership rules.
        """
        await self._tear_down(kb, remove_default=True, cleanup_vectors=cleanup_vectors)

    async def _tear_down(
        self,
        kb: KnowledgeBase,
        *,
        force_drop: bool = False,
        remove_default: bool = False,
        cleanup_vectors: bool = True,
    ) -> None:
        """Remove a base's documents, its vectors and - unless it is a default - its row.

        The one teardown `DELETE /kb/{id}` (`delete`), `DELETE
        /rag/collections/{name}` (`delete_for_rag_collection`) and `rag-drop`
        (`drop_collection_by_name`, through the latter) all run, so each rule
        below exists once; the two copies had drifted (#2568). The caller has
        resolved access, and refused or allowed a default. Every path detaches
        and deactivates exactly the sync sources recording this base, a kept
        default's included (`detach_sources_targeting`, #2551).

        The name is not tenant-unique (#913), so what goes depends on whether a
        base *other than this one* still holds it. If one does, the table backs
        its chunks too and stays; only this base's document rows are deleted, by
        its id, and the chunks filed under it are purged from the kept table by
        the cleanup job (#2537) - for a kept default, only the deleted documents'
        chunks, since it takes uploads again under the same id. Deleting by name
        reached every base's rows under it, another organization's included, and
        queued their files for unlinking (#2560). The unfiled rows the base takes
        - its tenant's - go with it unless another base of that tenant on the
        name takes them too, and their chunks with the purge: a kept default
        would otherwise go on listing and serving them, and a deleted base would
        hand them to its tenant's next base on the name.

        If no other base holds the name, the same rows go, and so does the table
        unless it holds an unfiled chunk the base does not take: an operator's
        `rag-ingest` or CLI sync into the held name, or another tenant's. A claim
        cannot refuse content that arrives after it, and the caller holds no
        authority over it, so the table stays with every chunk the base takes
        purged (#2747). Unless the base is a kept default, that leaves the name as
        such a writer left it: no base on it, a claim refused except to an app admin
        or the organization the chunks left all belong to, and `rag-drop` to remove
        it. `force_drop` is that operator's override, so a `rag-drop` of a held name
        still drops the table. An unfiled write holds the name through its commit
        (`insert_document`), so the table is asked after any such write in flight,
        and one that reaches the name while it is reserved is refused.

        When the table does go, another tenant's unfiled rows under the name stay
        with their files - the caller holds no authority over them, so what happens
        to them is their tenant's call - but anything they describe goes with the
        table, so they are marked as failed (`mark_unindexed`): an upload has to be
        made again, and a sync indexes a synced one again. The two routes had
        drifted here: `delete` left the tenant's unfiled rows behind the dropped
        table, still listed as indexed, and the collection drop deleted every row
        under the name, whichever tenant it belonged to (#2568).

        The stored files, the purge and the drop are a cleanup job queued in this
        transaction (`queue_external_state_cleanup`), not run in the request, so
        they happen only once the delete has committed: an in-request drop
        stranded a rolled-back delete on a dropped table, lost it to a worker
        restart, and raced a concurrent claim (#1293, #1347, #1349, #1355). The
        job drops only while the name is reserved. The
        name is held against a claim while the reference check and the
        reservation are made, and reserved in `collection_teardowns` until the
        drop runs, so neither a create (`claim`) nor an upload
        (`dispatch_upload`) can slip onto the name and have this drop destroy its
        table (#1362, #1364).
        """
        collection = kb.collection_name
        # The *name* before the base, because the drop below is decided by counting
        # the bases that still claim it: two teardowns of two bases sharing one name
        # each saw the other's not-yet-committed row under READ COMMITTED, both
        # kept the table, and nobody dropped it (#1273). Held for the transaction,
        # and taken before the row lock so every path holds teardown then rows, one
        # order, and a concurrent purge cannot invert it into a deadlock (#1387).
        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection)
        # Lock the base before enumerating its documents, so a concurrent upload or
        # sync inserting a row cannot slip in between the delete and the commit and
        # survive detached under `ON DELETE SET NULL` (#1266).
        await knowledge_base_repo.lock(self.db, kb.id)
        # This base's own row is still present here (a default's is kept, any
        # other's is deleted below), so it is excluded by id.
        others = [
            ref
            for ref in await knowledge_base_repo.list_by_collection_name(self.db, collection)
            if ref.id != kb.id
        ]
        collections_to_drop: list[str] = []
        base_purges: list[BasePurge] = []
        # The documents go before the KB row: `ON DELETE SET NULL` would unfile
        # them first, and a delete by the base's id would then find nothing.
        keeps_table = (
            not cleanup_vectors
            or bool(others)
            or (
                not force_drop
                and await rag_document_repo.table_holds_unfiled_outside(
                    self.db, CollectionScope.of(kb)
                )
            )
        )
        if keeps_table:
            storage_paths, base_purges = await self._delete_documents_from_kept_table(
                kb, others, remove_default=remove_default
            )
        else:
            _, unfiled = await self._delete_unfiled_taken(kb, [])
            storage_paths = (
                await rag_document_repo.delete_by_knowledge_base(self.db, kb.id)
                + unfiled.storage_paths
            )
            # Another tenant's unfiled rows stay, but not as indexed: nothing stands
            # behind them once the table is gone.
            await rag_document_repo.mark_unindexed(self.db, collection)
            collections_to_drop = [collection]
            # Reserve the name against reuse until the deferred drop runs, so a
            # concurrent claim cannot adopt the still-populated table (#1362).
            await collection_teardown_repo.reserve(self.db, collection)
        # A kept default must not be refilled by its previous sources.
        await CollectionAccessService(self.db).detach_sources_targeting(kb)
        if remove_default or not kb.is_default:
            await sync_log_repo.detach_sources_from_base_history(self.db, kb.id)
            await knowledge_base_repo.delete(self.db, kb.id)
        # Always a job: a kept table has the base's chunks to purge, and an
        # unreferenced one is dropped.
        from app.worker.tasks.teardown_tasks import queue_external_state_cleanup

        await queue_external_state_cleanup(
            self.db,
            storage_paths,
            collections_to_drop,
            base_purges=base_purges if cleanup_vectors else [],
        )

    async def drop_collection_by_name(
        self, collection: str, *, knowledge_base_id: UUID | None = None
    ) -> KnowledgeBase | None:
        """Drop a collection by its name, for `rag-drop`, which has no caller to scope by.

        Goes through the same teardown as `DELETE /rag/collections/{name}`: the
        base holding the name is cleared by `delete_for_rag_collection`, so its
        documents go, a table another base still holds stays, and the drop is a
        cleanup job queued in this transaction under the teardown lock and a
        reservation (#1359, #1362). The command used to drop the vector table
        straight away, with no reference check, and left the document rows behind
        - destroying a table another base, possibly another organization's, still
        used (#2560).

        The name is not tenant-unique (#913), so when several bases hold it the
        operator names one by `knowledge_base_id`; without one this refuses rather
        than pick. A name no base holds - a collection `rag-ingest` filled from
        the command line - is dropped whole, its document rows with it. So is a
        table the last holder leaves when it holds what the base does not take: the
        operator asked for this drop, and owns that content (#2747).

        Returns the base cleared, or `None` for a name no base holds.
        """
        # The teardown lock before the lookup, so the holders read here are the
        # ones the drop decides on; `delete_for_rag_collection` takes it again,
        # which a transaction-level advisory lock allows.
        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection)
        holders = await knowledge_base_repo.list_by_collection_name(self.db, collection)
        if knowledge_base_id is not None:
            kb = next((holder for holder in holders if holder.id == knowledge_base_id), None)
            if kb is None:
                raise NotFoundError(
                    message="No knowledge base with this id holds the collection",
                    details={"collection": collection, "knowledge_base_id": knowledge_base_id},
                )
        elif len(holders) > 1:
            raise BadRequestError(
                message="Several knowledge bases hold this collection name; name one by its id",
                details={
                    "collection": collection,
                    "knowledge_base_ids": [holder.id for holder in holders],
                },
            )
        elif holders:
            kb = holders[0]
        else:
            storage_paths = await rag_document_repo.delete_by_collection(self.db, collection)
            await collection_teardown_repo.reserve(self.db, collection)
            from app.worker.tasks.teardown_tasks import queue_external_state_cleanup

            await queue_external_state_cleanup(self.db, storage_paths, [collection])
            return None
        await self.delete_for_rag_collection(kb, force_drop=True)
        return kb

    async def _delete_documents_from_kept_table(
        self, kb: KnowledgeBase, others: list[KnowledgeBase], *, remove_default: bool = False
    ) -> tuple[list[str], list[BasePurge]]:
        """Delete a base's document rows from a table that stays.

        It stays for `others`, or, with none, for what no base holds (`_tear_down`).
        Returns the stored files to unlink and the purges of the base's chunks
        from the kept table. Its own rows go by its id; a kept default's purge
        snapshots committed vector ids while holding the base lock, including
        inserts not yet settled onto tracking rows, since it takes uploads again
        under the same id. A last holder's does too: the drop it stands in for took
        every chunk the base takes, the ones no row names included, and a chunk its
        own document names even when the base takes no unfiled ones
        (`delete_document`, #2537). The unfiled rows the base takes - its tenant's -
        go with it, unless another base of that tenant on the name takes them too
        and still reads them: a kept default would otherwise go on listing them, and
        a deleted base would hand them to its tenant's next base on the name (#2560).
        Their chunks are purged by document id within the tenant.

        Runs before the KB row is deleted: `ON DELETE SET NULL` would unfile the
        base's rows first, and a delete by its id would then find nothing.
        """
        collection = kb.collection_name
        scope = CollectionScope.of(kb)
        takes_unfiled, unfiled = await self._delete_unfiled_taken(kb, others)
        keeps_default = kb.is_default and not remove_default
        if keeps_default or not others or takes_unfiled:
            stored = await rag_document_repo.stored_vector_ids_at_clear(
                self.db, kb, takes_unfiled=takes_unfiled
            )
            deleted = await rag_document_repo.delete_by_knowledge_base_with_vectors(self.db, kb.id)
            storage_paths = deleted.storage_paths + unfiled.storage_paths
            named = list(
                dict.fromkeys([*deleted.vector_document_ids, *stored, *unfiled.vector_document_ids])
            )
        else:
            storage_paths = (
                await rag_document_repo.delete_by_knowledge_base(self.db, kb.id)
                + unfiled.storage_paths
            )
            named = unfiled.vector_document_ids
        base_purges = (
            [] if keeps_default else [BasePurge(collection=collection, knowledge_base_id=kb.id)]
        )
        # With no other base on the name, every id here is this base's own document.
        unfiled_too = takes_unfiled or not others
        # Split, so a large purge spreads across entries and jobs rather than
        # one payload and one array holding every document.
        base_purges += [
            BasePurge(
                collection=collection,
                knowledge_base_id=kb.id,
                vector_document_ids=named[i : i + _PURGE_IDS_PER_ENTRY],
                takes_unfiled=unfiled_too,
                tenant=scope.tenant if unfiled_too else None,
            )
            for i in range(0, len(named), _PURGE_IDS_PER_ENTRY)
        ]
        return storage_paths, base_purges

    async def _delete_unfiled_taken(
        self, kb: KnowledgeBase, others: list[KnowledgeBase]
    ) -> tuple[bool, rag_document_repo.DeletedDocuments]:
        """Delete the unfiled rows `kb` takes under its name, unless another base does.

        A base takes its tenant's unfiled rows (`VectorScope.takes_unfiled`). When
        another base of that tenant on the name takes them too, they stay for it.
        Returns whether the rows were taken, and what the deleted rows leave
        behind outside the database.
        """
        scope = CollectionScope.of(kb)
        takes_unfiled = scope.takes_unfiled and not any(
            other.vector_scope.takes_unfiled and other.vector_scope.tenant == scope.tenant
            for other in others
        )
        if not takes_unfiled:
            return False, rag_document_repo.DeletedDocuments(
                storage_paths=[], vector_document_ids=[]
            )
        return True, await rag_document_repo.delete_unfiled_with_vectors(self.db, scope)

    async def get(self, kb_id: UUID, *, ctx: AuthContext) -> KnowledgeBase:
        """The knowledge base, or "not found" - for absent and out-of-reach alike."""
        kb = await knowledge_base_repo.get_by_id(self.db, kb_id)
        if not kb or not await readable_kb(self.db, ctx, kb):
            raise _no_knowledge_base(kb_id)
        return kb

    async def describe(self, kb: KnowledgeBase, *, ctx: AuthContext) -> KnowledgeBaseDetailRead:
        """Serialize an authorized row as the listing does, with the write decision used by mutations."""
        (read,) = await self._with_contents([kb], ctx=ctx)
        return KnowledgeBaseDetailRead(
            **read.model_dump(), can_edit=await writable_kb(self.db, ctx, kb)
        )

    async def get_for_write(self, kb_id: UUID, *, ctx: AuthContext) -> KnowledgeBase:
        """The knowledge base, resolved for a caller about to change it.

        :meth:`get` answers for reading; every route that renames or deletes a
        base, ingests a document, removes one, or wires a sync source resolves
        through here instead. The read rule alone let anyone who could *see* a
        base write into it - a Viewer holds `collections:view` and nothing
        else, and could still upload, delete documents and point sync sources
        at the collection.

        The decision is :func:`app.services.collection_access.writable_kb`:
        `collections:edit` reaching this row - the role's scope against the
        row's owner and visibility, or an explicit `edit` grant lifting this
        one base into reach. A grant widens what a role allows, it never
        narrows it, so a Viewer shared into one base can feed it without being
        promoted.

        A base the caller cannot read stays "not found", exactly as :meth:`get`
        answers, so the write path is not an oracle for ids. A refusal on a base
        they can read is a 403 - concealing a row the caller can already open
        would cost the sentence that explains the refusal and protect nothing.
        """
        kb = await knowledge_base_repo.get_by_id(self.db, kb_id)
        if not kb or not await readable_kb(self.db, ctx, kb):
            raise _no_knowledge_base(kb_id)
        if await writable_kb(self.db, ctx, kb):
            return kb
        if kb.scope == KBScope.APP.value:
            raise AuthorizationError(
                message="App admin required to modify app-scoped knowledge base"
            )
        raise AuthorizationError(
            message="Changing this knowledge base requires 'collections:edit' on it or an edit grant"
        )

    async def create_portable_snapshot(
        self,
        *,
        ctx: AuthContext,
        name: str,
        description: str | None,
        ingestion_config: IngestionConfig,
        embedding_model: str,
        embedding_provider: str,
        embedding_dim: int,
        embedding_secret_id: UUID | None,
        embedding_endpoint_id: UUID | None,
    ) -> KnowledgeBase:
        """Create a private, unindexed clone without requiring or invoking providers.

        Historical provider/model identifiers describe the source. Credentials
        and endpoints are destination mappings, never source addresses. Normal
        configuration validation still applies before any later reindex.
        """
        if ctx.subject_id is None:
            raise AuthorizationError(message="Importing knowledge needs a signed-in owner")
        if not PrincipalService.holds(ctx, Perm.COLLECTIONS_CREATE):
            raise AuthorizationError(message="Importing knowledge requires collections:create")
        self._check_create_permission(scope=KBScope.PERSONAL.value, ctx=ctx)
        if embedding_secret_id is not None and embedding_endpoint_id is not None:
            raise BadRequestError(message="Choose either a vault key or a local embedding endpoint")
        if embedding_secret_id is not None:
            await self._check_embedding_secret(
                embedding_secret_id,
                ctx=ctx,
                organization_id=ctx.organization_id,
                provider=embedding_providers.require(
                    embedding_provider, model=embedding_model, dim=embedding_dim
                ),
                url=None,
            )
        if embedding_endpoint_id is not None:
            endpoint = await ServiceConnectionService(self.db).get_visible(
                ctx, embedding_endpoint_id
            )
            if (
                endpoint.kind != ServiceConnectionKind.EMBEDDING
                or endpoint.provider != embedding_provider
            ):
                raise BadRequestError(message="Choose an embedding endpoint for this provider")
            if endpoint.secret_id is not None and not PrincipalService.holds(
                ctx, Perm.CONNECTIONS_VIEW
            ):
                raise BadRequestError(
                    message="Naming a keyed embedding connection requires connections:view"
                )
        if ingestion_config.parser_connection_id is not None:
            parser = await ServiceConnectionService(self.db).get_visible(
                ctx, ingestion_config.parser_connection_id
            )
            # A connection left from a parser the collection has since switched away
            # from is still a document parser's; only the one in use must match it.
            if (
                parser.kind != ServiceConnectionKind.DOCUMENT_PARSER
                or parser.provider not in DOCUMENT_PARSER_PROVIDERS
                or (
                    ingestion_config.pdf_parser.connected
                    and parser.provider != ingestion_config.pdf_parser.value
                )
            ):
                raise BadRequestError(message="Choose a document parser connection for this parser")
            if parser.secret_id is not None and not PrincipalService.holds(
                ctx, Perm.CONNECTIONS_VIEW
            ):
                raise refused_field(
                    "parser_connection_id",
                    "Naming a keyed document parser connection requires connections:view",
                )
        collection = f"portable_{uuid4().hex}"
        await CollectionAccessService(self.db).claim(ctx, collection)
        return await knowledge_base_repo.create(
            self.db,
            name=name,
            description=description,
            collection_name=collection,
            scope=KBScope.PERSONAL.value,
            owner_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            ingestion_config=ingestion_config.model_dump(mode="json"),
            embedding_model=embedding_model,
            embedding_provider=embedding_provider,
            embedding_dim=embedding_dim,
            embedding_secret_id=embedding_secret_id,
            embedding_endpoint_id=embedding_endpoint_id,
        )

    async def create(
        self,
        data: KnowledgeBaseCreate,
        *,
        ctx: AuthContext,
    ) -> KnowledgeBase:
        """Create a knowledge base, with the configuration its documents get.

        The embedding model is the caller's choice, frozen at creation: the
        vector column is created at the chosen model's width, so there is no
        endpoint that changes it afterwards. Omitted, it is the deployment's
        default - see :func:`app.services.ingestion_config.deployment_embedding`.
        The credential can be one of the organization's own vault keys, so a
        tenant's embeddings are billed to the tenant rather than the operator.

        Unless the collection already exists, in which case the choice was made
        by whoever created it: see :meth:`_shared_embedding`.

        The collection name is claimed through
        :meth:`app.services.collection_access.CollectionAccessService.claim`,
        which is the same call `POST /rag/collections/{name}` makes and which
        this route made no version of: an explicit `collection_name` was written
        to the row unexamined, so a member with `collections:edit` could aim a
        knowledge base at another organization's vector table and read and write
        it through every gate that came afterwards (#367).

        The derived name is claimed too, rather than trusted for having six hex
        characters on the end. It costs one indexed lookup, it is the only way
        the invariant "the name on this row was validated" is true of every row,
        and the alternative to a 409 once in sixteen million is silently sharing
        a table with a stranger.

        Raises:
            BadRequestError: If the named model has no known vector width, the
                named key is not an API key this organization holds, the
                collection name could not safely become an identifier, or the
                named embedding configuration disagrees with the one the
                collection already indexes with.
            AlreadyExistsError: If the collection name is already held outside
                this caller's reach, or is busy and worth asking for again.
        """
        self._check_create_permission(scope=data.scope, ctx=ctx)
        await self._check_system_agents(
            ctx,
            data.gap_drafter_agent_id,
            data.gap_classifier_agent_id,
            app_scoped=data.scope == "app",
        )
        collection_name = data.collection_name or _derive_collection_name(data.name)
        await CollectionAccessService(self.db).claim(ctx, collection_name)
        shared = await self._shared_embedding(collection_name, data)
        config = await self._usable_config(
            ctx, data.ingestion_config, app_scoped=data.scope == KBScope.APP.value
        )
        # The creator owns what they create, org scope included: `own` in the
        # permission matrix is meaningless for a row nobody owns, and sharing
        # starts from an owner. App-scoped bases stay ownerless - they belong
        # to the deployment.
        owner_user_id = None if data.scope == KBScope.APP.value else ctx.subject_id
        org_id = (
            ctx.organization_id
            if data.scope in (KBScope.ORG.value, KBScope.PERSONAL.value)
            else None
        )
        if shared is not None:
            embedding_model, embedding_dim = shared.embedding_model, shared.embedding_dim
            provider = embedding_providers.require(
                shared.embedding_provider, model=embedding_model, dim=embedding_dim
            )
            embedding_secret_id = shared.embedding_secret_id
            embedding_endpoint_id = shared.embedding_endpoint_id
            embedding_base_url = shared.embedding_base_url
        else:
            # A provider that serves any model has no catalog width: the test the
            # token comes from measured it, and the collection is created at that.
            measured = None
            if data.embedding_model is not None and _serves_any_model(data.embedding_provider):
                claims = read_probe_token(data.probe_token, ctx=ctx, purpose=ProbePurpose.KB_CREATE)
                measured = claims.dim
            embedding_model, embedding_dim = chosen_embedding(
                data.embedding_model, measured_dim=measured
            )
            if data.embedding_provider is None:
                raise refused_field(
                    "embedding_provider",
                    "Choose the provider this collection embeds through; there is no "
                    "deployment-wide default.",
                )
            provider = embedding_providers.require(
                data.embedding_provider, model=embedding_model, dim=embedding_dim
            )
            _check_provider_fits_scope(provider, organization_id=org_id)
            embedding_secret_id = data.embedding_secret_id
            embedding_endpoint_id = data.embedding_endpoint_id
            embedding_base_url = await self._embedding_url(
                ctx, provider.provider, data.embedding_base_url
            )
            if embedding_base_url is not None:
                await embedding_providers.require_served_at(
                    provider, embedding_base_url, model=embedding_model, field="embedding_model"
                )
            if provider.via_connection:
                _refuse_key_for_connection_provider(provider, secret_id=embedding_secret_id)
                if embedding_endpoint_id is None:
                    raise refused_field(
                        "embedding_endpoint_id",
                        f"Choose the service connection {provider.name} answers at; the catalog "
                        "holds no address for a server the deployment runs itself.",
                    )
                await self._check_embedding_endpoint(
                    embedding_endpoint_id, organization_id=org_id, provider=provider, ctx=ctx
                )
                if provider.any_model:
                    await self._require_tested(
                        ctx,
                        purpose=ProbePurpose.KB_CREATE,
                        token=data.probe_token,
                        identity=await identify_target(
                            self.db,
                            EmbeddingSettings(
                                provider=provider.provider,
                                endpoint_id=embedding_endpoint_id,
                                secret_id=None,
                                base_url=None,
                                model=embedding_model,
                            ),
                            organization_id=org_id,
                        ),
                        model=embedding_model,
                        dim=embedding_dim,
                        bases=(),
                    )
            else:
                _refuse_endpoint_for_keyed(provider, endpoint_id=embedding_endpoint_id)
                if embedding_secret_id is None:
                    raise refused_field(
                        "embedding_secret_id",
                        f"Choose the vault key that pays for this collection's embeddings on "
                        f"{provider.name}; there is no deployment-wide key to fall back to.",
                    )
                await self._check_embedding_secret(
                    embedding_secret_id,
                    ctx=ctx,
                    organization_id=org_id,
                    provider=provider,
                    url=embedding_base_url,
                )
        kb = await knowledge_base_repo.create(
            self.db,
            name=data.name,
            collection_name=collection_name,
            scope=data.scope,
            description=data.description,
            owner_user_id=owner_user_id,
            organization_id=org_id,
            # Who in the organization reaches it is a question only an org-scoped
            # collection asks; a personal one is its owner's and an app one everyone's.
            visibility=data.visibility.value if data.scope == KBScope.ORG.value else None,
            ingestion_config=config.model_dump(mode="json"),
            gap_drafter_agent_id=data.gap_drafter_agent_id,
            gap_classifier_agent_id=data.gap_classifier_agent_id,
            embedding_model=embedding_model,
            embedding_dim=embedding_dim,
            embedding_provider=provider.provider,
            embedding_secret_id=embedding_secret_id,
            embedding_endpoint_id=embedding_endpoint_id,
            embedding_base_url=embedding_base_url,
        )
        if (data.group_ids or data.user_ids) and data.scope == KBScope.ORG.value:
            await SharingService(self.db).restrict_to(
                ctx,
                kb,
                resource_type=COLLECTION,
                group_ids=data.group_ids,
                user_ids=data.user_ids,
            )
        return kb

    async def _shared_embedding(
        self, collection_name: str, data: KnowledgeBaseCreate
    ) -> KnowledgeBase | None:
        """The row this one shares a vector table with, if there is one.

        `collection_name` is not unique and one name is one physical table, so
        several knowledge bases can index into the same vectors. They must then
        embed the same way: the column's width was fixed by whichever row was
        created first, and a second row indexing at another width makes pgvector
        refuse the comparison outright - or, where the widths happen to agree,
        rank one embedding space's vectors against another's and answer with
        plausible nonsense. Which row a per-collection lookup happens to pick
        stops mattering once they all say the same thing, which is what makes
        resolving one by organization safe (#913).

        So a row joining an occupied name adopts that name's configuration - the
        credential included, so the key that pays cannot depend on which sibling
        was read either. An explicit and *different* choice is refused rather
        than silently overridden: a caller who asked for `text-embedding-3-large`
        and got the sibling's `-small` has been given something they did not ask
        for and no way to see it.

        Raises:
            BadRequestError: If the caller named a model, provider or key the
                collection's existing rows do not use.
        """
        siblings = await knowledge_base_repo.list_by_collection_name(self.db, collection_name)
        if not siblings:
            return None
        held = siblings[0]
        asked = {
            "embedding_model": (data.embedding_model, held.embedding_model),
            "embedding_provider": (data.embedding_provider, held.embedding_provider),
            "embedding_secret_id": (data.embedding_secret_id, held.embedding_secret_id),
            "embedding_endpoint_id": (data.embedding_endpoint_id, held.embedding_endpoint_id),
            "embedding_base_url": (data.embedding_base_url, held.embedding_base_url),
        }
        for field, (wanted, existing) in asked.items():
            if wanted is not None and wanted != existing:
                raise refused_field(
                    field,
                    f"Collection '{collection_name}' already indexes with "
                    f"{held.embedding_model!r}; every knowledge base on one collection "
                    f"shares its embedding configuration.",
                )
        return held

    async def _embedding_url(self, ctx: AuthContext, provider: str, url: str | None) -> str | None:
        if url is not None and not PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE):
            raise AuthorizationError(
                message="Managing connections is required for a custom embedding endpoint"
            )
        if url is None:
            return None
        if provider != "openrouter":
            raise refused_field(
                "embedding_base_url", "A custom embedding endpoint is supported only for OpenRouter"
            )
        try:
            return (await validate_endpoint_url(url.strip())).rstrip("/")
        except BadRequestError as error:
            raise refused_field("embedding_base_url", error.message) from error

    async def _check_embedding_secret(
        self,
        secret_id: UUID,
        *,
        ctx: AuthContext,
        organization_id: UUID | None,
        provider: embedding_providers.EmbeddingProviderEntry,
        url: str | None,
    ) -> None:
        """Refuse a key the organization does not hold, or one of the wrong kind.

        Checked at creation, where the person choosing can fix it - the
        resolver deliberately degrades to no key at embed time rather than
        raising, so this is the moment a wrong choice is visible as a refusal
        on the field.

        Binding a key is lending it: the collection's embeddings bill it for
        everyone who can write the collection. So the chooser has to be able to
        reach the key themselves - the picker only offers what they can see, but
        the API takes an id and an id is guessable. A key they cannot view is
        phrased as one the vault does not hold, so a refusal cannot enumerate
        another member's private secrets.

        Seeing a key is not reading it, so a custom endpoint `url` must be one
        stored with the key's value; the provider's own API needs none.
        """
        if organization_id is None:
            raise BadRequestError(
                message="Only an organization collection can carry a vault key",
                details={"embedding_secret_id": str(secret_id)},
            )
        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=organization_id
        )
        if row is None or not await resolve_access(
            self.db, ctx, row, Perm.SECRETS_VIEW, resource_type=SECRET
        ):
            raise BadRequestError(
                message="That key is not in this organization's vault",
                details={"embedding_secret_id": str(secret_id)},
            )
        if row.purpose != provider.provider:
            raise refused_field(
                "embedding_secret_id",
                f"That key is for {row.purpose}, and this collection embeds through "
                f"{provider.name}. A key sent to the wrong provider is refused by it, "
                "and is somebody else's credential in somebody else's logs.",
                purpose=row.purpose,
            )
        if provider.secret_kind == SecretKind.AWS_CREDENTIALS and row.kind != provider.secret_kind:
            raise refused_field(
                "embedding_secret_id",
                "Choose AWS credentials for Amazon Bedrock.",
            )
        if url is not None and not may_send(row.endpoints, url):
            raise refused_field("embedding_base_url", NOT_STORED_FOR_ADDRESS)

    async def update(
        self,
        kb_id: UUID,
        data: KnowledgeBaseUpdate,
        *,
        ctx: AuthContext,
    ) -> KnowledgeBase:
        """Change a knowledge base: its name, description, ingestion or embeddings.

        A change to where or how it embeds could strand the vectors already stored,
        so it is proven before it is saved: by the `probe_token` a passing test of
        exactly these settings returned, or by `unverified`, which skips the proof
        and is audited with the settings before and after. A rename or an ingestion
        change needs neither.

        Raises:
            BadRequestError: On `probe_token` when a change comes with no valid
                proof; on the field whose value is wrong for any other refusal.
        """
        kb = await self.get_for_write(kb_id, ctx=ctx)
        refuse_archived(kb)
        await self._check_system_agents(
            ctx,
            data.gap_drafter_agent_id,
            data.gap_classifier_agent_id,
            app_scoped=kb.scope == "app",
        )
        config = (
            None
            if data.ingestion_config is None
            else await self._usable_config(
                ctx,
                data.ingestion_config,
                app_scoped=kb.scope == KBScope.APP.value,
                previous_parser_connection_id=str(
                    (kb.ingestion_config or {}).get("parser_connection_id", "")
                ),
            )
        )
        before = EmbeddingSettings.of(kb)
        # A rename still needs to work after the stored model leaves the catalog.
        fields = data.model_fields_set
        target = (
            before
            if fields and fields <= {"name", "description", "editions_enabled"}
            else await self.plan_embedding(kb, data, ctx=ctx)
        )
        moved = target != before
        if moved and data.unverified:
            await self._check_siblings_agree(kb, target)
        elif moved:
            await self._require_tested(
                ctx,
                purpose=ProbePurpose.KB_CHANGE,
                token=data.probe_token,
                identity=await identify_target(self.db, target, organization_id=kb.organization_id),
                model=target.model,
                dim=kb.embedding_dim,
                bases=[kb],
            )
        helpers: dict[Literal["gap_drafter_agent_id", "gap_classifier_agent_id"], UUID | None] = {}
        if "gap_drafter_agent_id" in data.model_fields_set:
            helpers["gap_drafter_agent_id"] = data.gap_drafter_agent_id
        if "gap_classifier_agent_id" in data.model_fields_set:
            helpers["gap_classifier_agent_id"] = data.gap_classifier_agent_id
        switched = data.editions_enabled not in (None, kb.editions_enabled)
        updated = await knowledge_base_repo.update(
            self.db,
            db_kb=kb,
            system_agents=helpers,
            editions_enabled=data.editions_enabled,
            name=data.name,
            description=data.description,
            ingestion_config=None if config is None else config.model_dump(mode="json"),
            embedding_provider=data.embedding_provider,
            embedding_model=data.embedding_model,
            embedding_secret_id=data.embedding_secret_id,
            embedding_endpoint_id=target.endpoint_id,
            clear_embedding_endpoint=target.endpoint_id is None,
            embedding_base_url=target.base_url,
            set_embedding_base_url=target.base_url != kb.embedding_base_url,
            clear_embedding_secret=target.secret_id is None and kb.embedding_secret_id is not None,
        )
        if switched:
            await self._record_editions_switch(ctx, updated)
        if moved:
            await self._record_embedding_change(
                ctx, kb, before, target, verified=not data.unverified
            )
        return updated

    async def plan_embedding(
        self, kb: KnowledgeBase, data: KnowledgeBaseUpdate, *, ctx: AuthContext
    ) -> EmbeddingSettings:
        """The embedding settings a base would have after `data`, every refusal applied.

        What the save and a test of it both ask first, so a test never runs for
        settings the save would refuse. Reads and checks; changes nothing.
        """
        # The provider the collection will be on when this update lands, which is
        # what the key has to match: moving to OpenAI and choosing an OpenAI key
        # in one request must be accepted, and either half alone must be checked
        # against the other half as it already stands. The model and the width are
        # the collection's own - `require` refuses a provider that cannot serve
        # them, because the vectors already stored are in that model's space.
        model = data.embedding_model or kb.embedding_model
        provider = embedding_providers.require(
            data.embedding_provider or kb.embedding_provider,
            model=model,
            dim=kb.embedding_dim,
        )
        url_named = "embedding_base_url" in data.model_fields_set
        wanted_url = data.embedding_base_url if url_named else kb.embedding_base_url
        if wanted_url is not None and provider.provider != "openrouter":
            if url_named:
                raise refused_field(
                    "embedding_base_url",
                    "A custom embedding endpoint is supported only for OpenRouter",
                )
            wanted_url = None
            url_named = True
        if url_named and wanted_url != kb.embedding_base_url:
            if not PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE):
                raise AuthorizationError(
                    message="Managing connections is required to change an embedding endpoint"
                )
            # Changing the destination lends the retained key to that host just
            # as choosing a new key does. Managing connections alone is not
            # authority to send a colleague's private credential elsewhere.
            # Through the normalised view, like the kept-key check: a key a
            # connection-served row still holds from before is never lent anywhere.
            kept = EmbeddingSettings.of(kb).secret_id
            if (
                kept is not None
                and data.embedding_secret_id is None
                and not provider.via_connection
            ):
                await self._check_embedding_secret(
                    kept,
                    ctx=ctx,
                    organization_id=kb.organization_id,
                    provider=provider,
                    url=wanted_url,
                )
            wanted_url = await self._embedding_url(ctx, provider.provider, wanted_url)
            if wanted_url is not None:
                # The model cannot follow the move, so an endpoint that does not
                # serve it is the wrong endpoint.
                await embedding_providers.require_served_at(
                    provider, wanted_url, model=model, field="embedding_base_url"
                )
            shared = await knowledge_base_repo.list_by_collection_name(self.db, kb.collection_name)
            if any(row.id != kb.id and row.embedding_base_url != wanted_url for row in shared):
                raise refused_field(
                    "embedding_base_url",
                    "This collection shares its embedding configuration with another knowledge base",
                )
        if data.embedding_provider is not None:
            _check_provider_fits_scope(provider, organization_id=kb.organization_id)
        if provider.via_connection:
            # A key a row still holds from the provider it left is not refused, and
            # is never carried over: the connection holds the key, the save clears
            # this one, and a move back to a keyed provider has to name a key.
            _refuse_key_for_connection_provider(provider, secret_id=data.embedding_secret_id)
            if data.embedding_endpoint_id is not None:
                await self._check_embedding_endpoint(
                    data.embedding_endpoint_id,
                    organization_id=kb.organization_id,
                    provider=provider,
                    ctx=ctx,
                )
            elif data.embedding_provider is not None or data.embedding_model is not None:
                await self._check_kept_endpoint(kb, provider=provider, ctx=ctx)
        else:
            _refuse_endpoint_for_keyed(provider, endpoint_id=data.embedding_endpoint_id)
            if data.embedding_secret_id is not None:
                await self._check_embedding_secret(
                    data.embedding_secret_id,
                    ctx=ctx,
                    organization_id=kb.organization_id,
                    provider=provider,
                    url=wanted_url,
                )
            elif data.embedding_provider is not None:
                await self._check_kept_secret(kb, provider=provider)
        return EmbeddingSettings(
            provider=provider.provider,
            endpoint_id=(data.embedding_endpoint_id or kb.embedding_endpoint_id)
            if provider.via_connection
            else None,
            secret_id=None
            if provider.via_connection
            else data.embedding_secret_id or EmbeddingSettings.of(kb).secret_id,
            base_url=wanted_url,
            model=model,
            collection=kb.collection_name,
        )

    async def _require_tested(
        self,
        ctx: AuthContext,
        *,
        purpose: ProbePurpose,
        token: str | None,
        identity: TargetIdentity,
        model: str | None,
        dim: int | None,
        bases: Sequence[KnowledgeBase],
    ) -> int | None:
        """Refuse a save without a valid proof of a test of exactly these settings.

        Returns the width the test measured, which only a creation uses.

        Raises:
            BadRequestError: On `probe_token`.
        """
        claims = read_probe_token(token, ctx=ctx, purpose=purpose)
        claims.require_match(
            ProbeBinding.of(purpose, identity, model=model, dim=dim, knowledge_bases=bases)
        )
        return claims.dim

    async def _check_siblings_agree(self, kb: KnowledgeBase, target: EmbeddingSettings) -> None:
        """Refuse an untested move of a collection another knowledge base shares.

        The vectors are one table's, and the siblings embed their queries with what
        their own rows say; moving one without a test could leave the others
        searching a space nothing proves they still match. A tested move skips this:
        the test proved the stored vectors are where they were.
        """
        shared = await knowledge_base_repo.list_by_collection_name(self.db, kb.collection_name)
        for sibling in shared:
            if sibling.id == kb.id:
                continue
            kept = EmbeddingSettings.of(sibling)
            for field, name in _EMBEDDING_FIELDS:
                if getattr(kept, name) != getattr(target, name):
                    raise refused_field(
                        field,
                        "This collection shares its embedding configuration with another "
                        "knowledge base",
                    )

    async def _record_editions_switch(self, ctx: AuthContext, kb: KnowledgeBase) -> None:
        """Every search of the base answers from other files now: tell the eval suites that
        check its agents, and leave a trail."""
        from app.services.eval_suite import EvalSuiteService

        if kb.organization_id is not None:
            await EvalSuiteService(self.db).dependency_changed(
                organization_id=kb.organization_id, kind="knowledge_base", resource_id=kb.id
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=kb.organization_id,
            action="knowledge_base.editions_switched",
            target_type="knowledge_base",
            target_id=str(kb.id),
            details={"enabled": kb.editions_enabled},
        )

    async def _record_embedding_change(
        self,
        ctx: AuthContext,
        kb: KnowledgeBase,
        before: EmbeddingSettings,
        after: EmbeddingSettings,
        *,
        verified: bool,
    ) -> None:
        """Audit a change to how a base embeds: what changed if it was tested, both
        sides in full if it was not. Never a key and never an address's query."""
        if verified:
            action = "knowledge_base.embedding_changed"
            details: dict[str, object] = {
                "fields": [
                    field
                    for field, name in _EMBEDDING_FIELDS
                    if getattr(before, name) != getattr(after, name)
                ],
                "verified": True,
            }
        else:
            action = "knowledge_base.embedding_changed_unverified"
            details = {"previous": before.for_audit(), "new": after.for_audit()}
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=kb.organization_id,
            action=action,
            target_type="knowledge_base",
            target_id=str(kb.id),
            details=details,
        )

    async def _check_system_agents(
        self, ctx: AuthContext, drafter: UUID | None, classifier: UUID | None, *, app_scoped: bool
    ) -> None:
        from app.agents.system_agents import KNOWLEDGE_GAP_CLASSIFIER, KNOWLEDGE_GAP_DRAFTER
        from app.services.system_agent_runner import SystemAgentRunner

        if app_scoped and (drafter is not None or classifier is not None):
            raise refused_field(
                "gap_drafter_agent_id" if drafter is not None else "gap_classifier_agent_id",
                "A deployment-wide knowledge base uses each organization's default helpers; choose custom helpers on an organization knowledge base",
            )
        runner = SystemAgentRunner(self.db)
        for key, selected in (
            (KNOWLEDGE_GAP_DRAFTER.key, drafter),
            (KNOWLEDGE_GAP_CLASSIFIER.key, classifier),
        ):
            if selected is not None:
                await runner.require_runnable(ctx, key=key, agent_id=selected)

    async def _check_embedding_endpoint(
        self,
        endpoint_id: UUID,
        *,
        organization_id: UUID | None,
        provider: embedding_providers.EmbeddingProviderEntry,
        ctx: AuthContext,
    ) -> None:
        """Refuse a service connection this collection may not name, or one of the wrong shape.

        Visible means the organization's own or the deployment's; an app-scoped
        collection, with no organization, sees the deployment's alone. A service
        another organization registered is phrased as one that does not exist,
        so a refusal cannot enumerate another tenant's hosts.

        A connection that carries a Vault key spends that key on every call, so
        naming one - for a new base, a move, or a Test - needs `connections:view`,
        the permission that lists connections at all. Without it a Member who can
        read a base could reuse the id it exposes and send requests on a key that
        was never shared with them.
        """
        row = await service_connection_repo.get_visible(
            self.db, endpoint_id, organization_id=organization_id
        )
        if row is None:
            raise refused_field(
                "embedding_endpoint_id",
                "That service connection is not one this collection may name.",
            )
        if row.kind != ServiceConnectionKind.EMBEDDING.value or row.provider != provider.provider:
            raise refused_field(
                "embedding_endpoint_id",
                f"'{row.name}' is a {row.provider} {row.kind} service, and this collection "
                f"embeds through {provider.name}.",
            )
        if not row.is_active:
            raise refused_field(
                "embedding_endpoint_id",
                f"'{row.name}' is turned off. Turn it on under Knowledge, or choose another.",
            )
        if row.secret_id is not None and not PrincipalService.holds(ctx, Perm.CONNECTIONS_VIEW):
            raise refused_field(
                "embedding_endpoint_id",
                f"'{row.name}' uses a Vault key, and naming it needs the connections permission. "
                "Ask an administrator.",
            )

    async def _check_kept_endpoint(
        self,
        kb: KnowledgeBase,
        *,
        provider: embedding_providers.EmbeddingProviderEntry,
        ctx: AuthContext,
    ) -> None:
        """Moving onto a keyless provider needs its address, in the same request or already on the row."""
        if kb.embedding_endpoint_id is None:
            raise refused_field(
                "embedding_endpoint_id",
                f"Moving to {provider.name} needs the service connection it answers at, in the "
                "same request.",
            )
        await self._check_embedding_endpoint(
            kb.embedding_endpoint_id, organization_id=kb.organization_id, provider=provider, ctx=ctx
        )

    async def _check_kept_secret(
        self,
        kb: KnowledgeBase,
        *,
        provider: embedding_providers.EmbeddingProviderEntry,
    ) -> None:
        """Refuse a keyed provider that would be paid with no key, or with the wrong one.

        The key stays where it is unless the caller says otherwise. With none kept -
        a base reached through a connection holds none of its own, and any key such
        a row still carries from before is ignored - the request must name one, and
        the refusal is on `embedding_secret_id`. With one kept, a provider change
        would leave an OpenRouter key pointed at an OpenAI address, which is
        refused on `embedding_provider`, the control that moved.
        """
        # Read through the normalised view: a row on a connection provider may still
        # hold the key of the provider it left, and that one is never reused.
        kept = EmbeddingSettings.of(kb).secret_id
        if kept is None:
            moving = kb.embedding_provider != provider.provider
            raise refused_field(
                "embedding_secret_id",
                (
                    f"Moving to {provider.name} needs the vault key that pays for it, in the "
                    "same request: a base reached through a connection holds none of its own."
                    if moving
                    else f"Choose the vault key that pays for this collection's embeddings on "
                    f"{provider.name}; it names none."
                ),
            )
        if kb.organization_id is None:
            return
        row = await organization_secret_repo.get(self.db, kept, organization_id=kb.organization_id)
        if row is None or row.purpose == provider.provider:
            return
        raise refused_field(
            "embedding_provider",
            f"This collection pays with a {row.purpose} key, which {provider.name} will "
            "not accept. Choose a key for the new provider in the same request.",
            purpose=row.purpose,
        )

    async def _usable_config(
        self,
        ctx: AuthContext,
        config: IngestionConfig | None,
        *,
        app_scoped: bool,
        previous_parser_connection_id: UUID | str | None = None,
    ) -> IngestionConfig:
        """The configuration to store, proven to work before it is stored.

        A collection that asks for image description needs a model profile the
        organization can actually run. Checking it while the form is open turns
        what would be an ingestion failure an hour later - on a document the
        uploader had nothing to do with - into a message on the field that
        caused it. This is the same trade
        :func:`app.services.model_profile._validate_model_id` makes.

        What the parser reaches is checked as the collection itself, not as its
        creator: an app-scoped base belongs to no organization, and its syncs resolve
        its parser connection, OCR server and LlamaParse key with none
        (`app.worker.tasks.rag_tasks`). So it may only name deployment-wide
        connections, and a LlamaParse key, which is always an organization's, is
        refused for it. The image model stays the caller's: its syncs skip image
        description, and an upload resolves it for the uploader's organization.
        """
        chosen = config or deployment_defaults()
        owner = None if app_scoped else ctx.organization_id
        service = IngestionConfigService(self.db)
        await service.resolved_image_model(ctx.organization_id, chosen)
        await service.check_llamaparse_secret(owner, chosen, ctx=ctx)
        await service.check_ocr_endpoint(owner, chosen)
        await service.check_parser_connection(owner, chosen)
        if chosen.parser_connection_id is not None and str(chosen.parser_connection_id) != str(
            previous_parser_connection_id
        ):
            parser = await ServiceConnectionService(self.db).get_visible(
                ctx, chosen.parser_connection_id
            )
            if parser.secret_id is not None and not PrincipalService.holds(
                ctx, Perm.CONNECTIONS_VIEW
            ):
                raise refused_field(
                    "parser_connection_id",
                    "Naming a keyed document parser connection requires connections:view",
                )
        return chosen

    async def delete(self, kb_id: UUID, *, ctx: AuthContext) -> None:
        """Delete a knowledge base and everything it owns.

        The row is not the whole of it: deleting only the `knowledge_bases` row
        left the `rag_documents` rows (their FK is `SET NULL`, so they survived
        detached and readable by a later same-named collection), the uploaded
        files, and the physical `rag_<collection>` vector table all behind, with
        the collection name still blocking reuse (#1266). So the documents go,
        then the row, then the table - dropped only when no other base still
        references the name, which is not tenant-unique (#913). The teardown is
        `_tear_down`, the one `DELETE /rag/collections/{name}` runs too (#2568),
        which also keeps a table holding content the base does not take (#2747).
        """
        # Access first, then the rule about default bases: "cannot delete the
        # default knowledge base" is a statement about a row, so answering it for
        # another organization's id confirms both that the id exists and that it
        # is their default.
        kb = await self.get_for_write(kb_id, ctx=ctx)
        if kb.is_default:
            raise BadRequestError(message="Cannot delete the default knowledge base")
        await self._audit_archive(kb, ctx=ctx, action="knowledge_base.deleted")
        await self._tear_down(kb)

    async def archive_impact(self, kb_id: UUID, *, ctx: AuthContext) -> KnowledgeBaseArchiveImpact:
        """The live agents that bind this base, read before somebody archives it.

        Names only the agents the caller may inspect and counts the rest. Needs
        what archiving needs, write access to the base.
        """
        await self.get_for_write(kb_id, ctx=ctx)
        agents, hidden = await agents_binding(
            self.db, ctx, kind="knowledge_base", resource_id=kb_id
        )
        return KnowledgeBaseArchiveImpact(agents=agents, hidden_agents=hidden)

    async def archive(self, kb_id: UUID, *, ctx: AuthContext) -> KnowledgeBase:
        """Archive a base: kept whole and read-only, skipped by runs and syncs until restored.

        Agents binding it keep the binding; their runs skip it. Archiving an
        archived base changes nothing.

        Raises:
            BadRequestError: It is the default knowledge base.
        """
        kb = await self.get_for_write(kb_id, ctx=ctx)
        if kb.is_default:
            raise BadRequestError(
                message="Cannot archive the default knowledge base",
                details={"knowledge_base_id": kb.id},
            )
        if kb.archived_at is None:
            kb = await knowledge_base_repo.set_archived(
                self.db, db_kb=kb, archived_at=datetime.now(UTC)
            )
            organizations = [] if kb.organization_id is None else [kb.organization_id]
            await hold_housekeeping_then_audit(
                self.db, organizations=organizations, audit_organization_id=kb.organization_id
            )
            if kb.organization_id is not None:
                from app.services.housekeeping import HousekeepingService

                await HousekeepingService(self.db).reconsider(
                    kb.organization_id,
                    resource_type="knowledge_base",
                    resource_id=kb.id,
                    actor_user_id=ctx.subject_id,
                    change=None,
                )
            await self._audit_archive(kb, ctx=ctx, action="knowledge_base.archived")
        return kb

    async def unarchive(self, kb_id: UUID, *, ctx: AuthContext) -> KnowledgeBase:
        """Restore an archived base as it was; agents binding it search it on their next run."""
        kb = await self.get_for_write(kb_id, ctx=ctx)
        if kb.archived_at is not None:
            kb = await knowledge_base_repo.set_archived(self.db, db_kb=kb, archived_at=None)
            await self._audit_archive(kb, ctx=ctx, action="knowledge_base.unarchived")
        return kb

    async def _audit_archive(self, kb: KnowledgeBase, *, ctx: AuthContext, action: str) -> None:
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=kb.organization_id,
            action=action,
            target_type="knowledge_base",
            target_id=str(kb.id),
            details={"name": kb.name},
        )

    def _check_create_permission(self, *, scope: str, ctx: AuthContext) -> None:
        if scope == KBScope.APP.value and not PrincipalService.app_admin_bypass_for(ctx):
            raise AuthorizationError(
                message="App admin required to create app-scoped knowledge base"
            )
