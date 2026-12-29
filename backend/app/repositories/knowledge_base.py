"""Knowledge Base repository (PostgreSQL async)."""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Scope
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.repositories import organization as organization_repo
from app.repositories import service_connection as service_connection_repo
from app.repositories._visibility import reached_by_scope, shared_with_caller


async def get_by_id(db: AsyncSession, kb_id: UUID) -> KnowledgeBase | None:
    return await db.get(KnowledgeBase, kb_id)


async def lock(db: AsyncSession, kb_id: UUID) -> KnowledgeBase | None:
    """The knowledge base row, locked `FOR UPDATE`.

    A teardown enumerates a base's documents and then deletes the base. A
    concurrent upload or sync inserting a `rag_documents` row takes `FOR KEY
    SHARE` on this parent for its foreign-key check, and `FOR UPDATE` conflicts
    with that - so locking the base first makes such an insert wait until the
    deletion commits and then fail its check, rather than surviving detached
    under the base's `ON DELETE SET NULL` (#1266).
    """
    result = await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.id == kb_id).with_for_update()
    )
    return result.scalars().first()


async def hold_for_editions(db: AsyncSession, kb_id: UUID) -> bool:
    """Whether the base exists, holding its row `FOR NO KEY UPDATE` until the tx ends.

    Held by everything that changes which files are editions of one document, and
    taken before the groups and the document rows, the order a teardown uses. Two
    files that finish indexing at once, or a save beside one, decide in turn. The
    `FOR KEY SHARE` that a document row's insert and a chunk write take does not
    conflict with it, so neither waits.
    """
    result = await db.execute(
        select(KnowledgeBase.id).where(KnowledgeBase.id == kb_id).with_for_update(key_share=True)
    )
    return result.first() is not None


async def editions_enabled(db: AsyncSession, kb_id: UUID) -> bool:
    """Whether the base has editions, as it is committed, read past the identity map."""
    return bool(
        await db.scalar(select(KnowledgeBase.editions_enabled).where(KnowledgeBase.id == kb_id))
    )


async def edition_patterns(db: AsyncSession, kb_id: UUID) -> list[dict[str, object]]:
    """The base's name patterns as they are committed, read past the session's identity map."""
    stored = await db.scalar(
        select(KnowledgeBase.edition_patterns).where(KnowledgeBase.id == kb_id)
    )
    return stored or []


async def hold_key_share(db: AsyncSession, kb_id: UUID) -> bool:
    """Whether the base exists, holding its row `FOR KEY SHARE` until the tx ends.

    The lock a `rag_documents` insert takes for its foreign key, which :func:`lock`
    and a `DELETE` of the row conflict with. A vector write takes it in the
    transaction that inserts its chunks: a delete in flight makes it wait and then
    find no row, and a write holding it makes the delete - and the purge job the
    delete queues - wait for its chunks to commit. Otherwise a base deleted beside a
    sibling that keeps the collection name could be purged between an ingest's
    `still_wanted` gate and its insert, leaving chunks filed under a base nothing
    reads or removes (#2561).
    """
    result = await db.execute(
        select(KnowledgeBase.id)
        .where(KnowledgeBase.id == kb_id)
        .with_for_update(read=True, key_share=True)
    )
    return result.first() is not None


async def get_by_ids(db: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, KnowledgeBase]:
    """The collections for a set of ids, keyed by id, in one query.

    An id with no row is simply absent from the map, the same way `get_by_id`
    answers `None`: the caller decides what a reference to a collection that is
    gone means, and here it degrades an agent's reach rather than failing a run.
    """
    if not ids:
        return {}
    result = await db.execute(select(KnowledgeBase).where(KnowledgeBase.id.in_(ids)))
    return {kb.id: kb for kb in result.scalars()}


async def get_in_organization(
    db: AsyncSession, ids: Sequence[UUID], *, organization_id: UUID
) -> list[KnowledgeBase]:
    """The collections among `ids` that belong to this organization, in the order given."""
    if not ids:
        return []
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id.in_(ids), KnowledgeBase.organization_id == organization_id
        )
    )
    found = {kb.id: kb for kb in result.scalars()}
    return [found[kb_id] for kb_id in ids if kb_id in found]


async def get_accessible(
    db: AsyncSession,
    *,
    user_id: UUID,
    organization_id: UUID | None = None,
    org_scope: Scope,
    shared_org_ids: Sequence[UUID],
    shared_with_me: bool = False,
    include_personal: bool = True,
) -> list[KnowledgeBase]:
    """All KBs visible to this user: personal + reachable org rows + app.

    Args:
        org_scope: Effective collections:view scope after applying the credential ceiling.
        shared_org_ids: Org knowledge bases explicitly granted to this caller.
        shared_with_me: Narrow to org rows deliberately shared with the
            caller - org-visible or explicitly granted, and not their own -
            within the caller's reach. Personal rows are the caller's by
            construction and app rows are the deployment's, so both are
            excluded: neither was shared *with* anybody.
        include_personal: False when an API key lacks `collections:view` —
            personal ownership alone must not list names `allows_kb` would
            refuse (same ceiling as the row check).

    The predicate form of :func:`app.services.collection_access.readable_kb`;
    the two must keep agreeing, or a listing hides a base its detail route
    serves - or the reverse, which is worse.
    """
    org_reach = reached_by_scope(
        KnowledgeBase.owner_user_id,
        KnowledgeBase.visibility,
        KnowledgeBase.id,
        scope=org_scope,
        user_id=user_id,
        granted_ids=shared_org_ids,
    )
    if shared_with_me:
        if organization_id is None:
            return []
        shared_cond = (
            (KnowledgeBase.scope == KBScope.ORG.value)
            & (KnowledgeBase.organization_id == organization_id)
            & org_reach
            & shared_with_caller(
                KnowledgeBase.owner_user_id,
                KnowledgeBase.visibility,
                KnowledgeBase.id,
                user_id=user_id,
                shared_ids=shared_org_ids,
            )
        )
        result = await db.execute(
            select(KnowledgeBase).where(shared_cond).order_by(KnowledgeBase.created_at)
        )
        return list(result.scalars().all())

    conditions = [KnowledgeBase.scope == KBScope.APP.value]
    if include_personal:
        conditions.insert(
            0,
            (KnowledgeBase.scope == KBScope.PERSONAL.value)
            & (KnowledgeBase.owner_user_id == user_id),
        )
    if organization_id is not None:
        org_cond = (KnowledgeBase.scope == KBScope.ORG.value) & (
            KnowledgeBase.organization_id == organization_id
        )
        conditions.append(org_cond & org_reach)
    result = await db.execute(
        select(KnowledgeBase).where(or_(*conditions)).order_by(KnowledgeBase.created_at)
    )
    return list(result.scalars().all())


async def create(
    db: AsyncSession,
    *,
    name: str,
    collection_name: str,
    scope: str,
    ingestion_config: dict[str, object],
    gap_drafter_agent_id: UUID | None = None,
    gap_classifier_agent_id: UUID | None = None,
    embedding_model: str,
    embedding_dim: int,
    embedding_provider: str,
    description: str | None = None,
    owner_user_id: UUID | None = None,
    organization_id: UUID | None = None,
    is_default: bool = False,
    embedding_secret_id: UUID | None = None,
    embedding_endpoint_id: UUID | None = None,
    embedding_base_url: str | None = None,
    visibility: str | None = None,
) -> KnowledgeBase:
    """Create a knowledge base.

    `embedding_model`, `embedding_dim` and `embedding_provider` take no default
    on purpose. The first two are what the collection's vector column was
    created at, there is no interpretable value for "unknown", and a caller that
    forgets to record them would produce a row nobody can later decide whether
    it is safe to index into. The third is where those vectors were produced,
    and a row defaulting to whichever provider this module happened to name
    would be a claim about somebody else's data.

    A row naming an embedding connection holds it `FOR KEY SHARE` and then its
    organization, before the insert's own foreign keys take both in the order
    of their triggers' names - which differs between a schema built from the
    models and a migrated one. The connection first is the order an
    organization's deletion locks them in: that deletion then refuses, rather
    than deleting the organization under a row about to name it.
    """
    if embedding_endpoint_id is not None:
        await service_connection_repo.hold_key_share(db, embedding_endpoint_id)
        if organization_id is not None:
            await organization_repo.hold_key_share(db, organization_id)
    kb = KnowledgeBase(
        name=name,
        collection_name=collection_name,
        scope=scope,
        description=description,
        owner_user_id=owner_user_id,
        organization_id=organization_id,
        is_default=is_default,
        ingestion_config=ingestion_config,
        gap_drafter_agent_id=gap_drafter_agent_id,
        gap_classifier_agent_id=gap_classifier_agent_id,
        embedding_model=embedding_model,
        embedding_dim=embedding_dim,
        embedding_provider=embedding_provider,
        embedding_secret_id=embedding_secret_id,
        embedding_endpoint_id=embedding_endpoint_id,
        embedding_base_url=embedding_base_url,
        **({"visibility": visibility} if visibility is not None else {}),
    )
    db.add(kb)
    await db.flush()
    await db.refresh(kb)
    return kb


async def update(
    db: AsyncSession,
    *,
    db_kb: KnowledgeBase,
    name: str | None = None,
    system_agents: dict[Literal["gap_drafter_agent_id", "gap_classifier_agent_id"], UUID | None]
    | None = None,
    description: str | None = None,
    ingestion_config: dict[str, object] | None = None,
    embedding_provider: str | None = None,
    embedding_model: str | None = None,
    embedding_secret_id: UUID | None = None,
    embedding_endpoint_id: UUID | None = None,
    embedding_base_url: str | None = None,
    set_embedding_base_url: bool = False,
    clear_embedding_secret: bool = False,
    clear_embedding_endpoint: bool = False,
    editions_enabled: bool | None = None,
) -> KnowledgeBase:
    """Apply what an update named, leaving what it did not alone.

    A null `embedding_secret_id` or `embedding_endpoint_id` means "leave it
    alone": a collection is never left without the one its provider needs,
    because there is nothing deployment-wide to fall back to.
    """
    for field, selected in (system_agents or {}).items():
        setattr(db_kb, field, selected)
    if editions_enabled is not None:
        db_kb.editions_enabled = editions_enabled
    if name is not None:
        db_kb.name = name
    if description is not None:
        db_kb.description = description
    if ingestion_config is not None:
        db_kb.ingestion_config = ingestion_config
    if embedding_provider is not None:
        db_kb.embedding_provider = embedding_provider
    if embedding_model is not None:
        db_kb.embedding_model = embedding_model
    if clear_embedding_secret:
        db_kb.embedding_secret_id = None
    if embedding_secret_id is not None:
        db_kb.embedding_secret_id = embedding_secret_id
    if clear_embedding_endpoint:
        db_kb.embedding_endpoint_id = None
    if embedding_endpoint_id is not None:
        db_kb.embedding_endpoint_id = embedding_endpoint_id
    if set_embedding_base_url:
        db_kb.embedding_base_url = embedding_base_url
    await db.flush()
    await db.refresh(db_kb)
    return db_kb


async def list_by_endpoint(
    db: AsyncSession, endpoint_id: UUID, *, provider: str
) -> list[KnowledgeBase]:
    """Every knowledge base, of any organization, that embeds through one service connection."""
    result = await db.execute(
        select(KnowledgeBase)
        .where(
            KnowledgeBase.embedding_endpoint_id == endpoint_id,
            KnowledgeBase.embedding_provider == provider,
        )
        .order_by(KnowledgeBase.created_at, KnowledgeBase.id)
    )
    return list(result.scalars().all())


async def delete(db: AsyncSession, kb_id: UUID) -> bool:
    kb = await db.get(KnowledgeBase, kb_id)
    if not kb:
        return False
    await db.delete(kb)
    await db.flush()
    return True


async def get_by_collection_name(db: AsyncSession, collection_name: str) -> KnowledgeBase | None:
    result = await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.collection_name == collection_name)
    )
    return result.scalars().first()


async def list_org_scoped(db: AsyncSession, organization_id: UUID) -> list[KnowledgeBase]:
    """The org-scoped collections a tenant owns - the ones a deletion must remove.

    `knowledge_bases.organization_id` is `ON DELETE SET NULL`, but
    `ck_knowledge_bases_org_scope_has_org` forbids an org-scoped row with no org,
    so nulling one on organization delete violates the check (#9). These rows are
    deleted explicitly before the org row goes. Personal collections that merely
    carry this org's id are left to the `SET NULL`, which their scope permits.
    """
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.organization_id == organization_id,
            KnowledgeBase.scope == KBScope.ORG.value,
        )
    )
    return list(result.scalars().all())


async def list_personal_carrying_org(
    db: AsyncSession, organization_id: UUID
) -> list[KnowledgeBase]:
    """Personal-scoped bases that carry this org's id - the ones a purge orphans.

    A personal base created while its owner was in an organization records that
    organization, so its vector rows are stamped with it
    (`KnowledgeBase.vector_tenant` is the organization for any non-app scope).
    `list_org_scoped` deletes only the org-scoped bases; these personal ones are
    left to the `organization_id` `ON DELETE SET NULL`, which flips their
    `vector_tenant` to `None` while their rows stay stamped with the now-deleted
    organization - stranding them behind the read side's `IS NULL` scope (#1684).
    The purge re-stamps their rows to untagged, filed under the base, so they match
    again (#2537); this is how it finds them, read before the org row (and the
    `SET NULL`) goes.
    """
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.organization_id == organization_id,
            KnowledgeBase.scope == KBScope.PERSONAL.value,
        )
    )
    return list(result.scalars().all())


async def list_personal_by_owner(db: AsyncSession, owner_user_id: UUID) -> list[KnowledgeBase]:
    """The personal-scoped knowledge bases a user owns - the ones their deletion
    must remove.

    `list_org_scoped` covers only the org-scoped rows an org teardown handles; a
    personal collection's `owner_user_id` and `organization_id` are both
    `ON DELETE SET NULL`, so deleting the user (and purging their personal org)
    would otherwise leave the row, its documents, its files and its vector table
    orphaned and unreachable, with the collection name still blocking reuse
    (#1131). These are removed explicitly before the user row goes.
    """
    result = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.owner_user_id == owner_user_id,
            KnowledgeBase.scope == KBScope.PERSONAL.value,
        )
    )
    return list(result.scalars().all())


async def list_by_collection_name(db: AsyncSession, collection_name: str) -> list[KnowledgeBase]:
    """Every knowledge base claiming this collection name, ordered by creation time and id.

    Bases created together share a `created_at` (`now()` is the transaction's
    start), so `id` breaks the tie: without it the order, and with it the base a
    name resolves to, is whatever the database returns that time.

    Plural because the column is not unique: two organizations can name a
    collection the same thing, and `get_by_collection_name` then answers with
    whichever row the database returns first. An authorization check built on
    that is right in every single-tenant test and wrong in production, so
    anything deciding access asks for all the candidates and picks its own.
    """
    result = await db.execute(
        select(KnowledgeBase)
        .where(KnowledgeBase.collection_name == collection_name)
        .order_by(KnowledgeBase.created_at, KnowledgeBase.id)
    )
    return list(result.scalars().all())


async def get_for_collection(
    db: AsyncSession, collection_name: str, organization_id: UUID | None
) -> KnowledgeBase | None:
    """The knowledge base behind a collection name, resolved within one organization.

    The org-scoped counterpart to :func:`get_by_collection_name`, and the one any
    per-collection resolution reaches for: the column is not unique, so picking
    whichever row the database orders first resolves another tenant's embedding
    config and unseals their vault key when two organizations share a name (#913).
    This narrows to the caller's own organization first, then to an `app`-scoped
    row (owned by no organization, deployment-wide by design), and never to a third
    organization's row, nor to a personal base outside any organization (#2537).

    `organization_id=None` is a caller with no organization in hand - a
    deployment-level operation, a local-directory sync - and keeps the first-match
    behaviour it always had; a name shared across tenants stays ambiguous for it.

    Within one organization the choice among siblings is immaterial to how the
    collection embeds: a row joining an occupied collection name adopts that
    name's embedding configuration and credential, so every row on one vector
    table answers the same way (`KnowledgeBaseService._shared_embedding` holds
    that true). It is not immaterial to which rows are read: the chosen base's
    `vector_scope` decides whose chunks a name-resolved search reads and which
    base a sync writes into (#2537), so the oldest of the organization's bases
    wins, as it always has.
    """
    return choose_for_collection(
        await list_by_collection_name(db, collection_name), organization_id
    )


def choose_for_collection(
    candidates: Sequence[KnowledgeBase], organization_id: UUID | None
) -> KnowledgeBase | None:
    """:func:`get_for_collection`'s choice among the bases claiming one name.

    Choose the oldest base, breaking timestamp ties by id, regardless of input
    order. A caller resolving many sources can load the candidates once and
    decide each source the way the sync does.

    The fallback is an app-scoped base only. "No organization" is not enough: a
    personal base outside any organization has none either, and resolving to it
    would sync into and embed through one person's base for every organization
    without a base of its own (#2537).
    """
    own = [
        kb for kb in candidates if organization_id is None or kb.organization_id == organization_id
    ]
    eligible = own or [kb for kb in candidates if kb.scope == KBScope.APP.value]
    if not eligible:
        return None
    return min(eligible, key=lambda kb: (kb.created_at, kb.id))
