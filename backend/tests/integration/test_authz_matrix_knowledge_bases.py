"""The knowledge bases characterization matrix, `docs/plans/authz/m0/matrices/knowledge_bases.yaml`.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the knowledge
base rows a case needs on top of the shared world and asks one public entry
point, and `authz_matrix.check` compares what happened with the YAML.
A case pinned `suspicious` asserts today's behaviour as well: the finding it
names is what is expected to change it, in a separate PR, together with the case.

No case reaches an embedding provider or ingests anything. A write is asked as
far as `KnowledgeBaseService.get_for_write`, which every route that renames,
deletes, uploads into or wires a source to a base resolves through, or
`CollectionAccessService.writable` for the `/rag` routes by name. The HTTP
writes are a rename (`PATCH /kb/{id}` with a name only), which embeds nothing,
or a `/rag` route the role gate refuses before its handler runs.
"""

import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Literal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.service_connection import ServiceConnection, ServiceConnectionKind
from app.schemas.embedding_probe import NewEmbeddingProbeRequest
from app.schemas.knowledge_base import KnowledgeBaseCreate, KnowledgeBaseUpdate
from app.schemas.project import ProjectCreate
from app.schemas.sync_source import SyncSourceCreate
from app.services import embedding_probe
from app.services import embedding_probe_call as probe_call
from app.services.collection_access import CollectionAccessService, readable_kb
from app.services.embedding_probe import EmbeddingProbeService
from app.services.ingestion_config import IngestionConfig, PdfParserName
from app.services.knowledge_base import KnowledgeBaseService
from app.services.project import ProjectService
from app.services.rag import embedding_providers
from app.services.rag.vectorstore import BaseVectorStore
from app.services.service_connection import DOCLING_PROVIDER
from app.services.sync_source import SyncSourceService
from tests.integration import authz_matrix
from tests.integration._keys import provider_key
from tests.integration.authz_world import SEATS, Outcome, World, listed, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

COLLECTION = "collection"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG

MATRIX = authz_matrix.load("knowledge_bases")
SETUPS, case = authz_matrix.registry()


async def _base(
    w: World,
    scope: KBScope,
    *,
    owner: str | None = None,
    visibility: Visibility | None = None,
    org: Literal["A", "B"] | None = None,
) -> KnowledgeBase:
    """A knowledge base row as `KnowledgeBaseService.create` leaves one.

    The owner and organization follow `create`: a personal or org base belongs to
    its creator in the organization they created it in (the owner's own unless
    `org` names another), an app base to nobody and no organization. Visibility
    is an org base's alone.
    """
    organization_id = None
    if scope is not KBScope.APP:
        assert owner is not None
        seat_org = org or SEATS[owner].org
        assert seat_org is not None
        organization_id = w.org(seat_org).id
    row = KnowledgeBase(
        id=uuid.uuid4(),
        name=f"Docs {uuid.uuid4().hex[:6]}",
        scope=scope.value,
        collection_name=f"kb_{uuid.uuid4().hex[:12]}",
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        visibility=(visibility or PRIVATE).value if scope is KBScope.ORG else None,
        owner_user_id=w.users[owner].id if owner is not None else None,
        organization_id=organization_id,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _personal(w: World, owner: str, *, org: Literal["A", "B"] | None = None) -> KnowledgeBase:
    return await _base(w, KBScope.PERSONAL, owner=owner, org=org)


async def _org(w: World, owner: str, visibility: Visibility) -> KnowledgeBase:
    return await _base(w, KBScope.ORG, owner=owner, visibility=visibility)


async def _app(w: World) -> KnowledgeBase:
    return await _base(w, KBScope.APP)


async def _read(w: World, principal: str, kb_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: KnowledgeBaseService(w.db).get(kb_id, ctx=ctx))


async def _write(w: World, principal: str, kb_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: KnowledgeBaseService(w.db).get_for_write(kb_id, ctx=ctx))


async def _write_by_name(w: World, principal: str, name: str) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: CollectionAccessService(w.db).writable(ctx, name))


async def _listed(w: World, principal: str, kb_id: UUID) -> Outcome:
    """Whether the listing shows `kb_id`, against a control it must show.

    The control is a personal base of `principal`'s own, so a listing that
    answered with nothing at all cannot pass as having filtered the row out.
    """
    control = await _personal(w, principal)
    ctx = await w.ctx(principal)

    async def fetch() -> tuple[object, list[UUID]]:
        items = await KnowledgeBaseService(w.db).list_accessible(ctx)
        return items, [item.id for item in items]

    return await listed(fetch, kb_id, control.id)


async def _rename(w: World, principal: str, kb_id: UUID) -> Outcome:
    return await outcome(
        lambda: w.call(principal, "PATCH", f"/kb/{kb_id}", json={"name": "Renamed"})
    )


async def _get(w: World, principal: str, kb_id: UUID) -> Outcome:
    return await outcome(lambda: w.call(principal, "GET", f"/kb/{kb_id}"))


@case("M-KB-001")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-002")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-003")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _read(w, "P-OWNER", kb.id)


@case("M-KB-004")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _write(w, "P-OWNER", kb.id)


@case("M-KB-005")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _listed(w, "P-OWNER", kb.id)


@case("M-KB-006")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _write(w, "P-APP-ADMIN-MEMBER", kb.id)


@case("M-KB-007")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-OWNER")
    await w.grant(COLLECTION, kb.id, "P-MEMBER", GrantLevel.EDIT)
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-008")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _get(w, "P-KEY-READONLY", kb.id)


@case("M-KB-009")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _rename(w, "P-KEY-READONLY", kb.id)


@case("M-KB-010")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _rename(w, "P-KEY-FULL", kb.id)


@case("M-KB-011")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER", org="B")
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-012")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER", org="B")
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-013")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-014")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-015")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _listed(w, "P-MEMBER", kb.id)


@case("M-KB-016")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-017")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-MEMBER", PRIVATE)
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-018")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _write(w, "P-BUILDER", kb.id)


@case("M-KB-019")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _write(w, "P-BUILDER", kb.id)


@case("M-KB-020")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _write(w, "P-OPERATOR", kb.id)


@case("M-KB-021")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-MEMBER", PRIVATE)
    return await _write(w, "P-ADMIN", kb.id)


@case("M-KB-022")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.READ)
    return await _listed(w, "P-VIEWER", kb.id)


@case("M-KB-023")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.READ)
    return await _write(w, "P-VIEWER", kb.id)


@case("M-KB-024")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.EDIT)
    return await _write(w, "P-VIEWER", kb.id)


@case("M-KB-025")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.group_grant(COLLECTION, kb.id, ["P-VIEWER"], GrantLevel.EDIT)
    return await _write(w, "P-VIEWER", kb.id)


@case("M-KB-026")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.EDIT)
    return await _write_by_name(w, "P-VIEWER", kb.collection_name)


@case("M-KB-027")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.EDIT)
    path = f"/rag/collections/{kb.collection_name}/documents/{uuid.uuid4()}"
    return await outcome(lambda: w.call("P-VIEWER", "DELETE", path))


@case("M-KB-028")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _write(w, "P-APP-ADMIN-MEMBER", kb.id)


@case("M-KB-029")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-MEMBER", PRIVATE)
    return await _rename(w, "P-KEY-READONLY", kb.id)


@case("M-KB-030")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-KEY-READONLY", GrantLevel.EDIT)
    return await _rename(w, "P-KEY-READONLY", kb.id)


@case("M-KB-031")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _read(w, "P-OTHER-ORG-OWNER", kb.id)


@case("M-KB-032")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _get(w, "P-OTHER-ORG-OWNER", kb.id)


@case("M-KB-033")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _get(w, "P-NON-MEMBER", kb.id)


@case("M-KB-034")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _get(w, "P-APP-ADMIN-NON-MEMBER", kb.id)


@case("M-KB-035")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-DEACTIVATED")
    return await _get(w, "P-DEACTIVATED", kb.id)


@case("M-KB-036")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _read(w, "P-OTHER-ORG-OWNER", kb.id)


@case("M-KB-037")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _write(w, "P-OWNER", kb.id)


@case("M-KB-038")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _write_by_name(w, "P-OWNER", kb.collection_name)


@case("M-KB-039")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _write(w, "P-APP-ADMIN-MEMBER", kb.id)


@case("M-KB-040")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-OWNER")
    data = KnowledgeBaseCreate(name="Deployment handbook", scope="app")
    return await outcome(lambda: KnowledgeBaseService(w.db).create(data, ctx=ctx))


async def _connection(
    w: World, *, keyed: bool, kind: ServiceConnectionKind = ServiceConnectionKind.EMBEDDING
) -> ServiceConnection:
    """An organization A service connection, carrying a Vault key or not."""
    secret_id = await provider_key(w.db, w.org_a.id, purpose="openai_compatible") if keyed else None
    row = ServiceConnection(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        kind=kind.value,
        provider="openai_compatible",
        name=f"Endpoint {uuid.uuid4().hex[:6]}",
        base_url="https://embeddings.example/v1",
        is_active=True,
        requires_key=keyed,
        secret_id=secret_id,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _import_snapshot(
    w: World,
    principal: str,
    *,
    endpoint: ServiceConnection | None = None,
    ingestion_config: IngestionConfig | None = None,
) -> Outcome:
    """The portability import's clone, naming `endpoint` as its embedding connection."""
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: KnowledgeBaseService(w.db).create_portable_snapshot(
            ctx=ctx,
            name="Imported handbook",
            description=None,
            ingestion_config=ingestion_config or IngestionConfig(),
            embedding_model="historical-model",
            embedding_provider="openai_compatible",
            embedding_dim=1536,
            embedding_secret_id=None,
            embedding_endpoint_id=None if endpoint is None else endpoint.id,
        ),
        refused_by="connections:view",
    )


@case("M-KB-041")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-MEMBER")


@case("M-KB-042")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-VIEWER")


@case("M-KB-043")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-MEMBER", endpoint=await _connection(w, keyed=True))


@case("M-KB-044")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-BUILDER", endpoint=await _connection(w, keyed=True))


@case("M-KB-045")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-MEMBER", endpoint=await _connection(w, keyed=False))


async def _docling_config(w: World) -> IngestionConfig:
    """A Docling ingestion config naming a new organization A parser that holds a key."""
    secret_id = await provider_key(w.db, w.org_a.id, purpose="docling")
    parser = ServiceConnection(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        kind=ServiceConnectionKind.DOCUMENT_PARSER.value,
        provider=DOCLING_PROVIDER,
        name=f"Docling {uuid.uuid4().hex[:6]}",
        base_url="https://docling.example",
        is_active=True,
        requires_key=True,
        secret_id=secret_id,
    )
    w.db.add(parser)
    await w.db.flush()
    return IngestionConfig(pdf_parser=PdfParserName.DOCLING, parser_connection_id=parser.id)


@case("M-KB-060")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-MEMBER", ingestion_config=await _docling_config(w))


@case("M-KB-061")
async def _(w: World) -> Outcome:
    return await _import_snapshot(w, "P-BUILDER", ingestion_config=await _docling_config(w))


async def _create_with_parser(w: World, principal: str) -> Outcome:
    """Create a personal base that parses with a keyed Docling connection."""
    data = KnowledgeBaseCreate(
        name="Parsed handbook",
        embedding_provider="openai",
        embedding_model="text-embedding-3-small",
        embedding_secret_id=await provider_key(w.db, w.org_a.id, purpose="openai"),
        ingestion_config=await _docling_config(w),
    )
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: KnowledgeBaseService(w.db).create(data, ctx=ctx),
        refused_by="connections:view",
    )


@case("M-KB-062")
async def _(w: World) -> Outcome:
    return await _create_with_parser(w, "P-MEMBER")


@case("M-KB-063")
async def _(w: World) -> Outcome:
    return await _create_with_parser(w, "P-BUILDER")


ROUTER_URL = "https://router.example/api/v1"


async def _router_key(w: World) -> UUID:
    """An organization A OpenRouter key stored with the custom address `ROUTER_URL`."""
    secret_id = await provider_key(w.db, w.org_a.id, purpose="openrouter")
    secret = await w.db.get(OrganizationSecret, secret_id)
    assert secret is not None
    secret.endpoints = [ROUTER_URL]
    await w.db.flush()
    return secret_id


async def _create_on_custom_endpoint(w: World, principal: str) -> Outcome:
    """Create a base that embeds through OpenRouter at a custom address.

    The key is one the organization holds, stored with that address, so only the
    permission to name an address stands between the caller and a row. The
    endpoint's model listing is the one network call the create makes on this path;
    it is replaced, and a case that reached the provider's own would fail on it.
    """
    secret_id = await _router_key(w)
    data = KnowledgeBaseCreate(
        name="Router handbook",
        embedding_provider="openrouter",
        embedding_model="text-embedding-3-small",
        embedding_secret_id=secret_id,
        embedding_base_url=ROUTER_URL,
    )
    ctx = await w.ctx(principal)
    with patch.object(embedding_providers, "require_served_at", AsyncMock()):
        return await outcome(lambda: KnowledgeBaseService(w.db).create(data, ctx=ctx))


@case("M-KB-046")
async def _(w: World) -> Outcome:
    return await _create_on_custom_endpoint(w, "P-MEMBER")


@case("M-KB-047")
async def _(w: World) -> Outcome:
    return await _create_on_custom_endpoint(w, "P-BUILDER")


async def _plan_update(
    w: World, principal: str, kb: KnowledgeBase, data: KnowledgeBaseUpdate
) -> Outcome:
    """The settings an update would save, which refuses what the save would refuse.

    `plan_embedding` is the part of `update` that holds the connection rules; asking
    it stops short of the probe proof a real move needs and of the write.
    """
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: KnowledgeBaseService(w.db).plan_embedding(kb, data, ctx=ctx),
        refused_by="connections permission",
    )


@case("M-KB-056")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    kb.embedding_secret_id = await _router_key(w)
    return await _plan_update(w, "P-MEMBER", kb, KnowledgeBaseUpdate(embedding_base_url=ROUTER_URL))


@case("M-KB-057")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-BUILDER")
    kb.embedding_secret_id = await _router_key(w)
    with patch.object(embedding_providers, "require_served_at", AsyncMock()):
        return await _plan_update(
            w, "P-BUILDER", kb, KnowledgeBaseUpdate(embedding_base_url=ROUTER_URL)
        )


async def _move_to_connection(w: World, principal: str) -> Outcome:
    """Move the principal's own base onto a keyed embedding connection."""
    kb = await _personal(w, principal)
    endpoint = await _connection(w, keyed=True)
    data = KnowledgeBaseUpdate(
        embedding_provider="openai_compatible", embedding_endpoint_id=endpoint.id
    )
    return await _plan_update(w, principal, kb, data)


@case("M-KB-058")
async def _(w: World) -> Outcome:
    return await _move_to_connection(w, "P-MEMBER")


@case("M-KB-059")
async def _(w: World) -> Outcome:
    return await _move_to_connection(w, "P-BUILDER")


async def _test_new_collection(w: World, *, demoted: bool) -> Outcome:
    """P-MEMBER starts the Test of a custom endpoint for a new collection.

    The Test refreshes the member at the moment of the paid call, on a session of
    its own that the rolled-back world cannot reach, so that session is the
    world's. A call that got past the refresh would reach the provider; it is
    replaced with a failure, and the vector it would return with a width.
    """
    endpoint = await _connection(w, keyed=False)
    ctx = await w.ctx("P-MEMBER")
    if demoted:
        await w.set_role("P-MEMBER", OrgRoleName.VIEWER)

    @asynccontextmanager
    async def world_session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    request = NewEmbeddingProbeRequest(
        embedding_endpoint_id=endpoint.id, embedding_model="custom-embed"
    )
    probe = EmbeddingProbeService(w.db, store=MagicMock(spec=BaseVectorStore))
    answer = AsyncMock(return_value=[0.1, 0.2, 0.3])
    with (
        patch.object(probe_call, "get_independent_db_context", world_session),
        patch.object(embedding_probe, "embed_for_probe", answer),
    ):
        result = await outcome(lambda: probe.measure_new(ctx, request))
    assert result == "authorization_error" or answer.await_count == 1
    assert result != "authorization_error" or answer.await_count == 0
    return result


@case("M-KB-048")
async def _(w: World) -> Outcome:
    return await _test_new_collection(w, demoted=True)


@case("M-KB-049")
async def _(w: World) -> Outcome:
    return await _test_new_collection(w, demoted=False)


async def _project(w: World, owner: str) -> UUID:
    ctx = await w.setup_ctx(owner)
    project = await ProjectService(w.db).create(ctx, ProjectCreate(name="Tracked", backend="state"))
    return project.id


async def _tracking(w: World, principal: str, *, console: bool) -> Outcome:
    """Ask for the project's tracker; a refusal must be the console-session one.

    The project is P-MEMBER's own, so a credential that is refused is refused for
    how it arrived and not for what it may see of the project.
    """
    project_id = await _project(w, "P-MEMBER")
    path = f"/projects/{project_id}/tracking"

    async def ask() -> object:
        if principal == "P-IMPERSONATED":
            response = await w.present(principal, await w.impersonate(), "GET", path)
        else:
            response = await w.call(principal, "GET", path)
        assert console == ("own console session" not in response.text), response.text
        return response

    return await outcome(ask)


@case("M-KB-050")
async def _(w: World) -> Outcome:
    return await _tracking(w, "P-MEMBER", console=True)


@case("M-KB-051")
async def _(w: World) -> Outcome:
    return await _tracking(w, "P-KEY-FULL", console=False)


@case("M-KB-052")
async def _(w: World) -> Outcome:
    return await _tracking(w, "P-IMPERSONATED", console=False)


async def _unassigned_source(w: World, principal: str, *, base: KnowledgeBase | None) -> Outcome:
    """Create a Google Drive source, with no collection unless `base` is given."""
    ctx = await w.ctx(principal)
    data = SyncSourceCreate(
        name="Shared drive",
        connector_type="gdrive",
        collection_name=None if base is None else base.collection_name,
        config={"folder_id": "1AbC_-def"},
    )
    return await outcome(
        lambda: SyncSourceService(w.db).create_source(data, ctx=ctx, knowledge_base=base)
    )


@case("M-KB-053")
async def _(w: World) -> Outcome:
    return await _unassigned_source(w, "P-MEMBER", base=None)


@case("M-KB-054")
async def _(w: World) -> Outcome:
    return await _unassigned_source(w, "P-BUILDER", base=None)


@case("M-KB-055")
async def _(w: World) -> Outcome:
    return await _unassigned_source(w, "P-MEMBER", base=await _personal(w, "P-MEMBER"))


@pytest.mark.parametrize("scope", [Scope.NONE, Scope.OWN, Scope.SHARED, Scope.TEAM, Scope.ALL])
async def test_custom_role_knowledge_listing_matches_row_access(
    authz_world: World, scope: Scope
) -> None:
    w = authz_world
    ctx = replace(
        await w.ctx("P-MEMBER"),
        active_member_role=CUSTOM_ROLE,
        role_perms=((Perm.COLLECTIONS_VIEW, scope),) if scope is not Scope.NONE else (),
        custom_role_id=uuid.uuid4(),
    )
    own = await _org(w, "P-MEMBER", PRIVATE)
    visible = await _org(w, "P-BUILDER", ORG)
    granted = await _org(w, "P-BUILDER", PRIVATE)
    hidden = await _org(w, "P-BUILDER", PRIVATE)
    await w.grant(COLLECTION, granted.id, "P-MEMBER", GrantLevel.READ)
    bases = KnowledgeBaseService(w.db)
    names = await CollectionAccessService(w.db).readable_names(ctx)
    listing = {kb.id for kb in await bases.list_accessible(ctx)}
    shared = {kb.id for kb in await bases.list_accessible(ctx, shared_with_me=True)}
    for kb in (own, visible, granted, hidden):
        readable = await readable_kb(w.db, ctx, kb)
        assert (kb.id in listing) == readable
        assert (kb.collection_name in names) == readable
        assert (kb.id in shared) == (readable and kb.id in {visible.id, granted.id})
    assert granted.id in shared
    if scope is Scope.OWN:
        assert own.id in listing and visible.id not in listing


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_knowledge_bases_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in knowledge_bases.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
