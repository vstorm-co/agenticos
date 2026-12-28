"""Knowledge Base routes - CRUD + per-KB document upload + sync sources.

Document upload and sync-source management are wired here (rather than under
`/rag`) so non-admin owners can manage their own KB without needing the
app-admin role required by the bulk `/rag` endpoints.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile, status

from app.api.deps import (
    Auth,
    CollectionAccessSvc,
    DocumentGroupSvc,
    EmbeddingProbeSvc,
    IngestionSvc,
    KnowledgeBaseSvc,
    ProjectSvc,
    RAGDocumentSvc,
    SyncSourceSvc,
    VectorStoreSvc,
    require,
)
from app.api.public_api import PUBLIC
from app.api.routes.v1._stored_bytes import picture_response, stored_file_response
from app.core.exceptions import NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.schemas.document_group import (
    EditionOverview,
    EditionQuery,
    GroupingChange,
    GroupingPreview,
    GroupingSave,
)
from app.schemas.embedding_probe import (
    EmbeddingProbeEstimate,
    EmbeddingProbeResult,
    KbEmbeddingProbeRequest,
    NewEmbeddingProbeRequest,
)
from app.schemas.knowledge_base import (
    KnowledgeBaseArchiveImpact,
    KnowledgeBaseCreate,
    KnowledgeBaseDetailRead,
    KnowledgeBaseList,
    KnowledgeBaseUpdate,
    ProjectDocumentImport,
)
from app.schemas.rag import (
    KBDocumentQuery,
    RAGDocumentPages,
    RAGIngestionStatus,
    RAGIngestResponse,
    RAGParsedContent,
    RAGSyncLogList,
    RAGSyncResponse,
    RAGTrackedDocumentItem,
    RAGTrackedDocumentList,
)
from app.schemas.sync_source import (
    ConnectorList,
    SyncSourceCheck,
    SyncSourceCheckResult,
    SyncSourceClone,
    SyncSourceCreate,
    SyncSourceList,
    SyncSourceRead,
    SyncSourceUpdate,
)
from app.services.ingestion_config import parse_override
from app.services.project import project_path

router = APIRouter(dependencies=[PUBLIC])


@router.get(
    "", response_model=KnowledgeBaseList, dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))]
)
async def list_knowledge_bases(
    service: KnowledgeBaseSvc,
    ctx: Auth,
    shared_with_me: bool = Query(
        False, description="Only what was shared with the caller - never their own rows"
    ),
    group_id: UUID | None = Query(None, description="Only what is shared with this group"),
    include_archived: bool = Query(
        False, description="Include archived bases; a picker leaves them out"
    ),
) -> Any:
    """List the Knowledge Bases this caller may read in the active organization.

    Carries each collection's document and chunk counts, as its detail does.
    A picker choosing what an agent may search is choosing
    between collections, and a name alone does not distinguish the one with four
    hundred documents in it from the one somebody made and never filled.
    """
    return await service.list_readable(
        ctx, shared_with_me=shared_with_me, group_id=group_id, include_archived=include_archived
    )


@router.post(
    "",
    response_model=KnowledgeBaseDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.COLLECTIONS_CREATE))],
)
async def create_knowledge_base(
    data: KnowledgeBaseCreate,
    service: KnowledgeBaseSvc,
    ctx: Auth,
) -> Any:
    """Create a new Knowledge Base.

    - `personal` scope: visible only to you
    - `org` scope: owned by you, private until shared or made org-visible
    - `app` scope: visible to all users (app admin only)

    `ingestion_config` decides how this collection's documents will be parsed,
    chunked and described; omit it for this deployment's defaults. The embedding
    model is recorded from the deployment and is not settable - a collection's
    vectors are only comparable with themselves.
    """
    kb = await service.create(data, ctx=ctx)
    return await service.describe(kb, ctx=ctx)


@router.post(
    "/embedding-probe",
    response_model=EmbeddingProbeResult,
    dependencies=[Depends(require(Perm.COLLECTIONS_CREATE))],
)
async def probe_new_embedding(
    data: NewEmbeddingProbeRequest, service: EmbeddingProbeSvc, ctx: Auth
) -> Any:
    """Test a custom model through a connection, before a collection is made on it.

    Makes one request and reports the width the endpoint answered at. A pass
    returns a `probe_token`, good for ten minutes, that `POST /kb` takes as
    `probe_token`; the collection is created at the measured width. A failed test
    is a 200 with `passed: false` and the reason in `outcome`.
    """
    return await service.measure_new(ctx, data)


@router.get("/{kb_id}", response_model=KnowledgeBaseDetailRead)
async def get_knowledge_base(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    ctx: Auth,
) -> Any:
    """Get a Knowledge Base with counts, usage and effective write access for this caller.

    `can_edit` follows the same scope, ownership and grant rules as mutations.
    """
    kb = await service.get(kb_id, ctx=ctx)
    return await service.describe(kb, ctx=ctx)


@router.patch("/{kb_id}", response_model=KnowledgeBaseDetailRead)
async def update_knowledge_base(
    kb_id: UUID,
    data: KnowledgeBaseUpdate,
    service: KnowledgeBaseSvc,
    ctx: Auth,
) -> Any:
    """Update a Knowledge Base: its name, description, ingestion configuration or embeddings.

    A new `ingestion_config` applies to documents ingested from now on.
    Nothing already indexed is re-parsed.

    A change to where or how the base embeds - provider, connection, key, endpoint
    or model - could move its vector space, so it needs proof: the `probe_token`
    a passing `POST /kb/{id}/embedding-probe` returned for exactly these
    settings, or `unverified: true`, which saves without a test and is audited.
    """
    kb = await service.update(kb_id, data, ctx=ctx)
    return await service.describe(kb, ctx=ctx)


@router.get("/{kb_id}/archive-impact", response_model=KnowledgeBaseArchiveImpact)
async def knowledge_base_archive_impact(kb_id: UUID, service: KnowledgeBaseSvc, ctx: Auth) -> Any:
    """The live agents binding this base, for the archive confirmation to list.

    Agents the caller may not inspect are counted in `hidden_agents`, never named.
    Needs write access to the base; without it the answer is "not found".
    """
    return await service.archive_impact(kb_id, ctx=ctx)


@router.post("/{kb_id}/archive", response_model=KnowledgeBaseDetailRead)
async def archive_knowledge_base(kb_id: UUID, service: KnowledgeBaseSvc, ctx: Auth) -> Any:
    """Archive a Knowledge Base without deleting anything.

    Its documents, files, vectors and sync sources are kept. While archived it
    is read-only, its scheduled syncs and knowledge-gap grouping do not run,
    and agents that bind it skip it at run time; their specs are not changed.
    The default base cannot be archived.
    """
    kb = await service.archive(kb_id, ctx=ctx)
    return await service.describe(kb, ctx=ctx)


@router.post("/{kb_id}/unarchive", response_model=KnowledgeBaseDetailRead)
async def unarchive_knowledge_base(kb_id: UUID, service: KnowledgeBaseSvc, ctx: Auth) -> Any:
    """Restore an archived Knowledge Base as it was.

    Agents that bind it search it again on their next run, with no publish in
    between. Its sync sources resume on their schedule.
    """
    kb = await service.unarchive(kb_id, ctx=ctx)
    return await service.describe(kb, ctx=ctx)


@router.get("/{kb_id}/embedding-probe/estimate", response_model=EmbeddingProbeEstimate)
async def estimate_embedding_probe(kb_id: UUID, service: EmbeddingProbeSvc, ctx: Auth) -> Any:
    """What testing a change to this base's embeddings would cost, before running it.

    Reads the base's stored chunks and sends nothing: `calls` is the number of
    requests a passing test makes, `max_calls` the most it makes with its retry.
    """
    return await service.estimate_kb_change(ctx, kb_id)


@router.post("/{kb_id}/embedding-probe", response_model=EmbeddingProbeResult)
async def probe_embedding_change(
    kb_id: UUID, data: KbEmbeddingProbeRequest, service: EmbeddingProbeSvc, ctx: Auth
) -> Any:
    """Test an embedding change against this base's own stored chunks.

    Re-embeds up to three stored chunks through the settings in the body - what is
    omitted stays as the base has it - and compares them with the vectors stored.
    A pass returns a `probe_token`, good for ten minutes, that `PATCH /kb/{id}` takes
    with the same settings. A failed test is a 200 with `passed: false`.
    """
    return await service.probe_kb_change(ctx, kb_id, data)


@router.delete(
    "/{kb_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_knowledge_base(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    ctx: Auth,
) -> None:
    """Delete a Knowledge Base - its documents, files and vector table too.

    Default KBs cannot be deleted. The physical `rag_<collection>` table is dropped
    by the durable cleanup the service dispatches after the commit, which builds its
    own vector engine - so the route no longer wires a store in (#1266, #1349). It
    stays, with this base's chunks purged, while another base holds the name or it
    holds chunks this base does not take, such as an operator's `rag-ingest` (#2747).
    """
    await service.delete(kb_id, ctx=ctx)


@router.get("/{kb_id}/documents", response_model=RAGTrackedDocumentList)
async def list_kb_documents(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_service: RAGDocumentSvc,
    ctx: Auth,
    query: Annotated[KBDocumentQuery, Query()],
) -> Any:
    """List documents ingested into a Knowledge Base.

    `filename` returns only the documents with exactly that name: a search
    result or an agent's citation names its file, and this is how the console
    opens the original from one. Use `name_contains` for a literal substring,
    `parser=unrecorded` for legacy files and `status=missing_pictures` for partial
    results. Sorting defaults to newest first and applies before pagination.
    """
    await service.get(kb_id, ctx=ctx)
    return await rag_doc_service.list_for_kb(kb_id=kb_id, query=query)


@router.get("/{kb_id}/ingestion", response_model=RAGIngestionStatus)
async def get_kb_ingestion(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_service: RAGDocumentSvc,
    ctx: Auth,
) -> Any:
    """Whether a Knowledge Base's documents are still indexing.

    Counted over the documents `GET /kb/{kb_id}/documents` lists - all of them,
    not one page - so it agrees with that list even when another base shares the
    collection name. `indexing` while any is queued or being ingested and
    `complete` once none is; a failed document shows in `failed_count` and does
    not hold it at `indexing`.
    """
    await service.get(kb_id, ctx=ctx)
    return await rag_doc_service.ingestion_for_kb(kb_id)


@router.get("/{kb_id}/editions", response_model=EditionOverview)
async def list_kb_editions(
    kb_id: UUID,
    service: DocumentGroupSvc,
    ctx: Auth,
    query: Annotated[EditionQuery, Query()],
) -> Any:
    """The documents of a Knowledge Base that are kept in several editions.

    Each with its files in order, oldest first; `searched_now` is false for an
    older edition, which a normal search leaves out. `waiting` lists the indexed
    files that are in no document and that nobody has decided about - they are
    searched like any other file.
    """
    return await service.overview(ctx, kb_id, query)


@router.post("/{kb_id}/editions/preview", response_model=GroupingPreview)
async def preview_kb_editions(
    kb_id: UUID, data: GroupingChange, service: DocumentGroupSvc, ctx: Auth
) -> Any:
    """What a change to which files are editions of one document would do.

    Changes nothing. Shows each document of the change with every file it would
    hold, which files a normal search reads before and after, and what deserves a
    look. The `token` is what `POST /kb/{id}/editions` takes with the same change.
    """
    return await service.preview(ctx, kb_id, data)


@router.post("/{kb_id}/editions", response_model=EditionOverview)
async def save_kb_editions(
    kb_id: UUID, data: GroupingSave, service: DocumentGroupSvc, ctx: Auth
) -> Any:
    """Save a previewed change, all of it or nothing.

    Send the documents as the preview answered them, with its `token`. A file or
    document that has changed since is a 409 with the code `GROUPING_CHANGED`:
    preview it again. Agents and workflows that search this base answer from the
    current editions as soon as this returns.
    """
    return await service.save(ctx, kb_id, data)


@router.post(
    "/{kb_id}/documents/from-project",
    response_model=RAGIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def import_project_document(
    kb_id: UUID,
    data: ProjectDocumentImport,
    service: KnowledgeBaseSvc,
    projects: ProjectSvc,
    rag_doc_service: RAGDocumentSvc,
    vector_store: VectorStoreSvc,
    ctx: Auth,
) -> Any:
    """Copy one original into the base and queue normal parsing and indexing.

    Requires write access to this base and read access to the shared project.
    The original remains in place. The copy has the knowledge base's audience
    and lifecycle. The response identifies the queued document, not its contents.
    """
    kb = await service.get_for_write(kb_id, ctx=ctx)
    path = project_path(data.path)
    content = await projects.file_bytes(ctx, data.project_id, path=path)
    return await rag_doc_service.dispatch_upload(
        ctx=ctx,
        collection=kb,
        file_data=content,
        filename=path.rsplit("/", 1)[-1],
        replace=False,
        vector_store=vector_store,
        organization_id=ctx.organization_id,
        knowledge_base_id=kb.id,
        index=True,
    )


@router.post(
    "/{kb_id}/documents",
    response_model=RAGIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_kb_document(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_service: RAGDocumentSvc,
    vector_store: VectorStoreSvc,
    ctx: Auth,
    file: UploadFile = File(...),
    replace: bool = Query(False),
    index: bool = Query(
        True,
        description=(
            "False keeps the file as a stored original without indexing it: parse it "
            "with `POST /rag/documents/{doc_id}/parse` to preview, and index it with "
            "`POST /rag/documents/{doc_id}/retry`."
        ),
    ),
    ingestion: str | None = Form(
        default=None,
        description=(
            "JSON object departing from the collection's ingestion configuration "
            'for this file only, e.g. {"pdf_parser": "llamaparse"}. Omitted '
            "keys keep the collection's setting. Recorded on the document."
        ),
    ),
    organizational_unit: str | None = Form(
        default=None,
        max_length=255,
        description=(
            "Which part of the organization this document belongs to. Stamped on "
            "every chunk and narrowable on at retrieval; blank means none."
        ),
    ),
) -> Any:
    """Upload a file into the KB's underlying vector collection.

    Auth is per-KB rather than the app-admin role the bulk
    `/rag/{collection}/documents` endpoint demands, so a workspace user can
    manage their own KB without elevation - but it is *write* access the
    service resolves, not read: `collections:edit` reaching this base, or an
    explicit edit grant on it. Overriding how this one file is parsed needs no
    permission beyond that: it changes nothing outside the document being
    added.
    """
    kb = await service.get_for_write(kb_id, ctx=ctx)
    return await rag_doc_service.dispatch_upload(
        ctx=ctx,
        collection=kb,
        file_data=file.file,
        filename=file.filename or "unknown",
        replace=replace,
        vector_store=vector_store,
        override=parse_override(ingestion),
        organizational_unit=organizational_unit,
        organization_id=ctx.organization_id,
        knowledge_base_id=kb.id,
        index=index,
    )


@router.get("/{kb_id}/documents/{doc_id}", response_model=RAGTrackedDocumentItem)
async def get_kb_document(
    kb_id: UUID,
    doc_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """One KB document, as the listing shows it.

    What the console polls while a stored upload is parsed for its preview:
    the document may sit on any page of the listing, and only its own row
    says whether the parse is still running, finished or failed.
    """
    kb = await service.get(kb_id, ctx=ctx)
    doc = await access.kb_document(kb, str(doc_id))
    return rag_doc_svc.tracked(doc)


@router.get("/{kb_id}/documents/{doc_id}/download", response_model=None)
async def download_kb_document(
    kb_id: UUID,
    doc_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Response:
    """Download (or open inline) the original file for a KB document."""
    kb = await service.get(kb_id, ctx=ctx)
    await access.kb_document(kb, str(doc_id))
    stored, filename, mime_type = await rag_doc_svc.get_download_info(str(doc_id))
    response = await stored_file_response(
        stored,
        media_type=mime_type,
        attachment_name=filename,
        # The BFF forwards this rather than inventing one, which is why it is here:
        # a stored document does not change, and re-downloading it every time the
        # viewer is opened is a round trip for bytes the browser already has.
        headers={"Cache-Control": "private, max-age=3600"},
    )
    if response is None:
        raise NotFoundError(message="File not found on disk")
    return response


@router.get("/{kb_id}/documents/{doc_id}/pages", response_model=RAGDocumentPages)
async def list_kb_document_pages(
    kb_id: UUID,
    doc_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """The pages of a KB document's PDF original, in points; empty for any other file.

    What the upload preview lays out before it draws each page, so the original
    and its chunks can scroll together page by page.
    """
    kb = await service.get(kb_id, ctx=ctx)
    await access.kb_document(kb, str(doc_id))
    return await rag_doc_svc.original_pages(str(doc_id))


@router.get("/{kb_id}/documents/{doc_id}/pages/{page_num}", response_model=None)
async def render_kb_document_page(
    kb_id: UUID,
    doc_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    page_num: int = Path(ge=1),
    width: int = Query(default=1000, ge=200, le=2000),
) -> Response:
    """One page of a KB document's PDF original, drawn as a JPEG `width` pixels wide."""
    kb = await service.get(kb_id, ctx=ctx)
    await access.kb_document(kb, str(doc_id))
    image = await rag_doc_svc.render_original_page(str(doc_id), page_num, width)
    # A stored original does not change, so neither does a drawing of its page.
    return Response(
        content=image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get("/{kb_id}/documents/{doc_id}/pictures/{picture_id}", response_model=None)
async def get_kb_document_picture(
    kb_id: UUID,
    doc_id: UUID,
    picture_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Response:
    """A picture of a KB document whose description was indexed, as it was found in the file.

    The id is the one the indexed text names it by, `<image_description id="...">`.
    """
    kb = await service.get(kb_id, ctx=ctx)
    await access.kb_document(kb, str(doc_id))
    storage_path, mime_type = await rag_doc_svc.document_picture(str(doc_id), picture_id)
    return await picture_response(storage_path, mime_type)


@router.get("/{kb_id}/documents/{doc_id}/parsed", response_model=RAGParsedContent)
async def get_kb_document_parsed(
    kb_id: UUID,
    doc_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_svc: RAGDocumentSvc,
    vector_store: VectorStoreSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """How a KB document parsed: the indexed chunks, grouped back into pages.

    The counterpart of `download` above - original bytes there, what the
    parser made of them here - so the two can be compared side by side. A
    document still processing, or one whose ingestion failed, is a 404: there
    is no parse to show yet.
    """
    kb = await service.get(kb_id, ctx=ctx)
    await access.kb_document(kb, str(doc_id))
    return await rag_doc_svc.get_parsed_content(str(doc_id), vector_store)


@router.delete(
    "/{kb_id}/documents/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_kb_document(
    kb_id: UUID,
    doc_id: UUID,
    service: KnowledgeBaseSvc,
    rag_doc_service: RAGDocumentSvc,
    ingestion_service: IngestionSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Remove a document from the KB (cascades to vectors + file storage).

    Verifies the doc actually belongs to this KB's collection - without that
    check a KB owner could pass any doc_id and remove docs from KBs they
    don't own.

    The ingestion service is what removes the *vectors*, and this route did not
    take one: it deleted the tracking row and left the content searchable, so a
    collection held a document nobody could see, delete or re-ingest - the next
    `new_only` sync matched its unchanged hash and skipped it (#992). The
    argument has no default on the service any more, which is what stops a third
    route repeating it.
    """
    kb = await service.get_for_write(kb_id, ctx=ctx)
    await access.kb_document(kb, str(doc_id))
    await rag_doc_service.delete_document(str(doc_id), ingestion_service)


@router.get("/{kb_id}/sync-sources", response_model=SyncSourceList)
async def list_kb_sync_sources(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """List the caller organization's sync sources feeding this KB.

    A source feeds the base its sync writes under, so a base sharing its
    collection name with another lists only its own sources. Each carries
    `last_run_status`, the status of its newest run in the history its logs
    listing shows: `running` while a run is in progress, where
    `last_sync_status` still holds the previous run's result.
    """
    kb = await service.get(kb_id, ctx=ctx)
    sources = await access.kb_sync_sources(ctx, kb)
    return await sync_source_svc.as_kb_list(sources, scope=await access.kb_sync_log_scope(ctx, kb))


@router.get(
    "/{kb_id}/sync-sources/org-integrations",
    response_model=SyncSourceList,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def list_org_integrations_for_kb(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
) -> Any:
    """List org integrations that are NOT yet assigned to this KB.

    Used by the wizard's 'pick existing' step so the user can clone an
    existing integration's credentials into this knowledge base.

    Gated on `connections:manage`, as `GET /org/integrations` is: the rows are
    the organization's integrations - every other base's and the unassigned
    ones, with their config, the vault secret each uses and their last error -
    not this base's, so reading this base is not what grants them (#2745). A
    grant on a base cannot widen it for the same reason.
    """
    kb = await service.get(kb_id, ctx=ctx)
    all_org = await sync_source_svc.list_sources(organization_id=ctx.organization_id)
    others = [s for s in all_org.items if s.knowledge_base_id != str(kb.id)]
    return SyncSourceList(items=others, total=len(others))


@router.get("/{kb_id}/sync-sources/connectors", response_model=ConnectorList)
async def list_kb_connectors(
    kb_id: UUID,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
) -> Any:
    """List available connector types (Google Drive, S3, …) for this KB."""
    await service.get(kb_id, ctx=ctx)
    return sync_source_svc.list_connectors()


@router.post(
    "/{kb_id}/sync-sources",
    response_model=SyncSourceRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_kb_sync_source(
    kb_id: UUID,
    data: SyncSourceCreate,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
) -> Any:
    """Wire up a sync source (Google Drive, S3, …) feeding this KB.

    The `collection_name` field on the request body is overridden with the
    KB's own collection - clients should not need to know that detail. The
    source records this KB, so it syncs into this one even when another base
    shares its collection name (#2551).
    """
    kb = await service.get_for_write(kb_id, ctx=ctx)
    payload = data.model_copy(update={"collection_name": kb.collection_name})
    return await sync_source_svc.create_source(payload, ctx=ctx, knowledge_base=kb)


@router.post("/{kb_id}/sync-sources/check", response_model=SyncSourceCheckResult)
async def check_kb_sync_source(
    kb_id: UUID,
    data: SyncSourceCheck,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
) -> Any:
    """Test a sync source's connection before saving it. Stores nothing.

    Gated like creating the source: the caller must be able to write this base.
    """
    await service.get_for_write(kb_id, ctx=ctx)
    return await sync_source_svc.check_connection(data, ctx=ctx)


@router.post(
    "/{kb_id}/sync-sources/{source_id}/clone",
    response_model=SyncSourceRead,
    status_code=status.HTTP_201_CREATED,
)
async def clone_kb_sync_source(
    kb_id: UUID,
    source_id: UUID,
    data: SyncSourceClone,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Clone an existing org integration into this KB.

    Decrypts credentials from the source and re-encrypts them for the clone,
    pinning it to this KB's collection_name. The clone is independent.

    The source is resolved inside the caller's organization first. Without that
    the destination was checked and the *origin* was not: any id would do, and
    cloning re-encrypts the credentials it finds - so a caller could point
    another tenant's Google Drive at their own collection and sync it.
    """
    kb = await service.get_for_write(kb_id, ctx=ctx)
    await access.hold_source_target(kb)
    source = await access.writable_sync_source(ctx, str(source_id))
    clone_data = data.model_copy(update={"collection_name": kb.collection_name})
    return await sync_source_svc.clone_source(
        str(source.id), clone_data, ctx=ctx, knowledge_base=kb
    )


@router.post(
    "/{kb_id}/sync-sources/{source_id}/trigger",
    response_model=RAGSyncResponse,
)
async def trigger_kb_sync_source(
    kb_id: UUID,
    source_id: UUID,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Manually trigger a sync run for one of this KB's sources."""
    kb = await service.get_for_write(kb_id, ctx=ctx)
    source = await access.kb_sync_source(ctx, kb, str(source_id), for_update=True)
    sync_source_svc.refuse_paused(source)
    sync_log = await sync_source_svc.trigger_sync(str(source_id), user_id=ctx.user_id)
    return RAGSyncResponse(
        id=str(sync_log.id),
        status="running",
        message=f"Sync triggered for source '{source_id}'",
    )


@router.get("/{kb_id}/sync-sources/{source_id}/logs", response_model=RAGSyncLogList)
async def list_kb_sync_source_logs(
    kb_id: UUID,
    source_id: UUID,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: int = Query(20, ge=1, le=100),
) -> Any:
    """List sync run history for a specific KB sync source.

    The source is resolved against this KB before its logs are read, rather than
    the rows being filtered afterwards. Filtering afterwards leaked nothing, but
    `limit` was applied in SQL to logs of *every* source with that id and then
    thinned in Python - so a page came back short whenever another collection's
    history interleaved with this one's, `total` described the survivors rather
    than the source, and there was no way to page past the gap. A source that is
    not this KB's is now missing rather than empty, which is what every other
    per-resource read on this surface answers.
    """
    kb = await service.get(kb_id, ctx=ctx)
    source = await access.kb_sync_source(ctx, kb, str(source_id))
    scope = await access.kb_sync_log_scope(ctx, kb)
    return await sync_source_svc.list_logs(source.id, scope=scope, limit=limit, skip=skip)


@router.patch("/{kb_id}/sync-sources/{source_id}", response_model=SyncSourceRead)
async def update_kb_sync_source(
    kb_id: UUID,
    source_id: UUID,
    data: SyncSourceUpdate,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Change one of this KB's sync sources - its name, config, credential or schedule.

    Send only the fields that change. Resending an unchanged `secret_id` checks
    it again, as the caller's own choice, and a credential private to whoever
    set the source up is then refused.

    The source stays filed under this KB: a `collection_name` naming another one,
    or `null`, is refused rather than followed, because moving a source changes
    who can read what it syncs and that is not a decision made from inside one
    base.

    A key set to `null` in `config` removes it from the stored config.
    """
    kb = await service.get_for_write(kb_id, ctx=ctx)
    await access.kb_sync_source(ctx, kb, str(source_id), for_update=False)
    if "collection_name" in data.model_fields_set and data.collection_name != kb.collection_name:
        raise refused_field(
            "collection_name", "A source cannot be moved to another knowledge base from here"
        )
    prepared = await sync_source_svc.prepare_update(str(source_id), data, ctx=ctx)
    await access.kb_sync_source(ctx, kb, str(source_id), for_update=True)
    return await sync_source_svc.update_source(
        str(source_id), data, ctx=ctx, prepared=prepared, knowledge_base=kb
    )


@router.delete(
    "/{kb_id}/sync-sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_kb_sync_source(
    kb_id: UUID,
    source_id: UUID,
    service: KnowledgeBaseSvc,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Remove a sync source from this KB."""
    kb = await service.get_for_write(kb_id, ctx=ctx)
    await access.kb_sync_source(ctx, kb, str(source_id), for_update=True)
    await sync_source_svc.delete_source(str(source_id), ctx=ctx)
