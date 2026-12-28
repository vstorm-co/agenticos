"""RAG API routes - collection management, search, document upload, sync.

Routes are HTTP plumbing only. Business logic, file I/O and task dispatch all
live in their respective services. Domain exceptions raised by services are
mapped to HTTP responses by the global exception handlers in
`app.api.exception_handlers`; routes do not catch and re-wrap them.

Two things every route here does before it touches anything:

*The gate.* Reading requires `collections:view`, writing `collections:edit`
- the same permissions `/kb` is gated on, because it is the same resource at a
different address. These routes used to require the *platform admin* role, which
looked strict and was not: it kept ordinary members out of RAG entirely while
letting any platform admin read every tenant's collections, because the role says
nothing about which organization is being asked about.

*The resolution.* A collection name in a URL is a string; the
`knowledge_bases` row behind it is the thing that has an owner. Every route
resolves the name through :class:`app.services.collection_access.CollectionAccessService`
and works with what came back, so a name belonging to another organization is
indistinguishable from one that was never created.

`GET /supported-formats` and `GET /sync/connectors` are the exceptions, and
deliberately: they describe how this deployment is configured - which parsers and
connectors exist - and have no tenant dimension to scope to.

There used to be a third, `GET /status/stream`: an SSE feed of every ingestion
event in the deployment, with no authentication and no organization in its
payload. It is gone rather than fixed, and anything replacing it needs all three
of the pieces it never had - a tenant on each event (published by
`app.worker.tasks.rag_tasks`, which does not put one there), an authentication
scheme a browser `EventSource` can actually use, since it cannot send an
`Authorization` header, and a subscription filtered by that tenant. The /kb
page already reports ingestion status by polling the org-scoped document
listing, which is why the stream was not worth rebuilding.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status

from app.api.deps import (
    Auth,
    CollectionAccessSvc,
    CurrentAppAdmin,
    IngestionSvc,
    KnowledgeBaseSvc,
    RAGDocumentSvc,
    RAGSyncSvc,
    RetrievalSvc,
    SyncSourceSvc,
    UsageSvc,
    VectorStoreSvc,
    require,
)
from app.api.public_api import INTERNAL, PUBLIC
from app.api.routes.v1._stored_bytes import picture_response, stored_file_response
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.schemas.rag import (
    EmbeddingModelsResponse,
    EndpointEmbeddingModels,
    OlderEditions,
    RAGCollectionInfo,
    RAGCollectionList,
    RAGDocumentList,
    RAGFilterValues,
    RAGIngestResponse,
    RAGMessageResponse,
    RAGRetryRequest,
    RAGRetryResponse,
    RAGSearchRequest,
    RAGSearchResponse,
    RAGSearchResult,
    RAGSyncLogList,
    RAGSyncRequest,
    RAGSyncResponse,
    RAGTrackedDocumentList,
    ResultOlderEditions,
    SupportedFormatsResponse,
)
from app.schemas.sync_source import (
    ConnectorList,
    SyncSourceClone,
    SyncSourceCreate,
    SyncSourceList,
    SyncSourceRead,
    SyncSourceUpdate,
)
from app.services.collection_access import refuse_archived
from app.services.ingestion_config import IngestionOverride, PdfParserName, parse_override
from app.services.model_profile import validate_endpoint_url
from app.services.rag import embedding_providers
from app.services.rag.config import get_supported_formats
from app.services.rag.filters import resolve_legacy_filter, scope_for

router = APIRouter(dependencies=[PUBLIC])


@router.get("/embedding-models", response_model=EmbeddingModelsResponse)
async def list_embedding_models() -> Any:
    """Which providers this build can embed through, and the models each serves.

    Deployment description, like `/supported-formats`: the list feeds the
    create-collection form and the one that moves an existing collection to
    another provider, and hardcoding it in the client is how the form and the
    build drift apart. There is no deployment default in it: the model, the
    provider and what pays - a vault key, or a service connection for a keyless
    provider - are the collection's own choice, every time. `secret_kind` gives
    the Vault credential type for each provider that takes one directly.
    """
    return {
        "providers": [
            {
                "provider": entry.provider,
                "name": entry.name,
                "models": [{"model": model.model, "dim": model.dim} for model in entry.models],
                "keyless": entry.keyless,
                "any_model": entry.any_model,
                "secret_kind": None if entry.via_connection else entry.secret_kind,
            }
            for entry in embedding_providers.providers()
        ],
    }


@router.get(
    "/embedding-models/{provider}",
    response_model=EndpointEmbeddingModels,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def list_embedding_models_at(provider: str, base_url: str) -> Any:
    """The embedding models a custom endpoint serves, for the create form's picker.

    A regional endpoint serves a subset of its provider's models - OpenRouter's
    EU endpoint has none of OpenAI's - so the form asks the endpoint rather than
    offering the whole catalog and letting the first upload fail. It needs the
    authority that setting a custom endpoint needs, because it makes a request
    to an address the caller chose; no credential is sent with it.
    """
    entry = embedding_providers.get(provider)
    if entry is None or provider != "openrouter":
        raise refused_field(
            "embedding_base_url", "A custom embedding endpoint is supported only for OpenRouter"
        )
    try:
        url = await validate_endpoint_url(base_url.strip())
    except BadRequestError as error:
        raise refused_field("embedding_base_url", error.message) from error
    served = await embedding_providers.models_at(entry, url)
    models = entry.models if served is None else served
    return {
        "provider": entry.provider,
        "models": [{"model": model.model, "dim": model.dim} for model in models],
        "source": "curated" if served is None else "live",
    }


@router.get("/supported-formats", response_model=SupportedFormatsResponse)
async def get_supported_formats_endpoint(
    parser: PdfParserName = Query(
        default=PdfParserName.PYMUPDF,
        description="Parser to answer for.",
    ),
) -> Any:
    """Return the file formats a parser reads.

    Which formats an upload form may offer follows the *collection's*
    `ingestion_config.pdf_parser`, so the caller names the parser. This used
    to answer for a single installation-wide `PDF_PARSER`, which meant a
    collection set to LlamaParse advertised only what PyMuPDF reads.
    """
    return {"parser": parser.value, "formats": sorted(get_supported_formats(parser.value))}


@router.get("/pictures/{picture_id}", response_model=None)
async def get_document_picture(
    picture_id: UUID, rag_doc_svc: RAGDocumentSvc, ctx: Auth
) -> Response:
    """A picture from a knowledge base document, by the id its description tag names.

    The id is the one the indexed text names it by, `<image_description id="...">`,
    and the one an answer shows it with, `![caption](picture:<id>)`. The caller
    must be able to read the knowledge base the document is in; a picture out of
    reach is not found.
    """
    storage_path, mime_type = await rag_doc_svc.readable_picture_file(ctx, picture_id)
    return await picture_response(storage_path, mime_type)


@router.get(
    "/collections",
    response_model=RAGCollectionList,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_collections(access: CollectionAccessSvc, ctx: Auth) -> Any:
    """List collections derived from Knowledge Base records.

    Single source of truth = KnowledgeBase rows, so /rag and /kb stay
    consistent: a freshly-created KB (whose vector table only materializes
    after the first document is ingested) still appears here, and dropping a
    collection here removes the KB too.
    """
    names = await access.readable_names(ctx)
    return RAGCollectionList(items=names, total=len(names))


@router.post(
    "/collections/{name}",
    status_code=status.HTTP_201_CREATED,
    response_model=RAGMessageResponse,
    dependencies=[Depends(require(Perm.COLLECTIONS_CREATE))],
)
async def create_collection(
    name: str,
    vector_store: VectorStoreSvc,
    kb_svc: KnowledgeBaseSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Create and initialize a new collection.

    Also creates a matching KnowledgeBase row (idempotent) so the collection
    shows up on /kb as well as /rag. A name another organization already holds
    is refused rather than quietly aliased onto their vector table.
    """
    await access.claim(ctx, name)
    await vector_store.create_collection(name)
    await kb_svc.create_for_rag_collection(
        name, user_id=ctx.subject_id, organization_id=ctx.organization_id
    )
    return RAGMessageResponse(message=f"Collection '{name}' created successfully.")


@router.delete(
    "/collections/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def drop_collection(
    name: str,
    kb_svc: KnowledgeBaseSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Drop a collection - its vectors, SQL document records, and the KB row.

    A name no knowledge base in the caller's reach owns is a 404. It used to be
    204 for absolutely anything, which is two problems in one answer: a
    destructive endpoint that reports success for a name it never found cannot
    be used to confirm a deletion, and that 204 was also what another tenant's
    collection returned.

    The resolved base's document rows, the unfiled rows of its tenant, and its
    KB row go in the request; the
    stored files and the vector table are torn down by the durable cleanup the
    service hands over after the commit, which takes the collection-teardown lock
    and drops only a name the delete reserved
    (#1347, #1349, #1355, #913). The name is not tenant-unique, so while
    another base - possibly another organization's - still holds it, only this
    base's documents go and its chunks are purged from the kept table (#2560).
    When it is the last holder the table goes too, and another tenant's unfiled
    rows under the name stay, marked as failed (#2568), unless the table holds
    unfiled chunks the base does not take - an operator's `rag-ingest`, another
    tenant's: then it stays for them, the same purge applies, and those rows are
    left as they are (#2747). So the route no longer wires a store in.
    """
    collection = await access.writable(ctx, name)
    await kb_svc.delete_for_rag_collection(collection)


@router.get(
    "/collections/{name}/info",
    response_model=RAGCollectionInfo,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def get_collection_info(
    name: str,
    vector_store: VectorStoreSvc,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Retrieve stats for a specific collection, and whether it is still indexing.

    `indexing_status` is `indexing` while any of the collection's documents is
    queued or being ingested and `complete` once none is; `processing_count`,
    `indexed_count` and `failed_count` say how many documents are in each state.
    A failed document does not keep the collection `indexing` - it shows in
    `failed_count`. Wait for `complete` before relying on search results:
    `total_vectors` grows while the worker is still working through an upload.
    """
    collection = await access.readable(ctx, name)
    info = await vector_store.get_collection_info(
        collection.collection_name, collection.vector_scope, ctx.organization_id
    )
    return await rag_doc_svc.collection_info(info, kb=collection)


@router.get(
    "/collections/{name}/documents",
    response_model=RAGDocumentList,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_documents(
    name: str,
    vector_store: VectorStoreSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """List all documents in a specific collection."""
    collection = await access.readable(ctx, name)
    return await vector_store.get_document_list(collection.collection_name, collection.vector_scope)


@router.post(
    "/search",
    response_model=RAGSearchResponse,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def search_documents(
    request: RAGSearchRequest,
    retrieval_service: RetrievalSvc,
    access: CollectionAccessSvc,
    usage: UsageSvc,
    ctx: Auth,
) -> Any:
    """Search for relevant document chunks. Supports multi-collection search.

    Every collection named is resolved before the first vector is read, and one
    the caller cannot reach refuses the whole search rather than being dropped
    from it - see `CollectionAccessService.readable_all`. A search that answers
    counts as a use of each base it read.

    A document kept in several editions is read in its current one, and
    `older_editions` says which others there are. `document` searches one document
    and `edition` another edition of it. `filters.parent_doc_id` reads the stored
    document it names, whichever edition that is.
    """
    names = request.collection_names or [request.collection_name]
    # The authorized knowledge base for each name carries the scope its rows are
    # read under; threading it through means the search reads the base the caller
    # was authorized for, not a same-named base the store would otherwise resolve
    # without checking resource access (#1684, #2537).
    kbs = await access.readable_all(ctx, names)
    # One scope per base, built from *its own* vector scope - `AppScope` for a
    # base with no tenant, `TenantScope` for an org one, each naming the base -
    # never from `ctx.organization_id` directly, which cannot match an app-scoped
    # base's untagged rows (#1684, FA-039), nor tell two same-named bases of one
    # tenant apart (#2537). The request body carries business filters only, so a
    # supplied filter can only narrow, never widen, access (FA-039 §2.2).
    scopes = {kb.collection_name: scope_for(kb.vector_scope) for kb in kbs}
    filters = resolve_legacy_filter(request.filter, request.filters)
    reading = await retrieval_service.reading(
        scopes, document=request.document, edition=request.edition, filters=filters
    )
    searched = list(reading.selections)
    if len(searched) > 1:
        results = await retrieval_service.retrieve_multi(
            query=request.query,
            collection_names=searched,
            scopes=scopes,
            filters=filters,
            limit=request.limit,
            min_score=request.min_score,
            selections=reading.selections,
        )
    else:
        results = await retrieval_service.retrieve(
            query=request.query,
            collection_name=searched[0],
            scope=scopes[searched[0]],
            filters=filters,
            limit=request.limit,
            min_score=request.min_score,
            selection=reading.selections[searched[0]],
        )
    await usage.record_searches(ctx.organization_id, kbs, user_id=ctx.user_id)
    left_out = reading.left_out(results)
    return RAGSearchResponse(
        results=[
            RAGSearchResult(
                **hit.model_dump(),
                older_editions=(
                    None
                    if (older := reading.older_than(hit)) is None
                    else ResultOlderEditions(document=older[0], editions=list(older[1]))
                ),
            )
            for hit in results
        ],
        older_editions=None if left_out is None else OlderEditions.model_validate(left_out),
    )


@router.get(
    "/collections/{name}/filter-values",
    response_model=RAGFilterValues,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_filter_values(
    name: str,
    vector_store: VectorStoreSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Distinct in-scope values for the free-form filter dimensions.

    Makes `organizational_unit` - the one author-supplied, corpus-dependent
    filter dimension - discoverable, so a caller narrows on values that exist
    rather than guessing one that returns silently empty. Tenant-scoped by the
    same trusted context every search uses, so it never reveals another
    organization's values.
    """
    collection = await access.readable(ctx, name)
    values = await vector_store.distinct_metadata_values(
        collection.collection_name,
        ["organizational_unit"],
        scope_for(collection.vector_scope),
    )
    return RAGFilterValues(organizational_unit=values.get("organizational_unit", []))


@router.delete(
    "/collections/{name}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_document(
    name: str,
    document_id: str,
    ingestion_service: IngestionSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Delete a specific document by its ID from a collection."""
    collection = await access.writable(ctx, name)
    success = await ingestion_service.remove_document(
        collection.collection_name, document_id, scope=collection.vector_scope
    )
    if not success:
        raise NotFoundError(
            message="Document not found",
            details={"collection": name, "document_id": document_id},
        )


@router.post(
    "/collections/{name}/ingest",
    response_model=RAGIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_file(
    name: str,
    rag_doc_svc: RAGDocumentSvc,
    vector_store: VectorStoreSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    file: UploadFile = File(...),
    replace: bool = Query(False),
    ingestion: str | None = Form(
        default=None,
        description=(
            "JSON object departing from the collection's ingestion configuration "
            "for this file only. Omitted keys keep the collection's setting."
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
    """Upload and queue a file for ingestion into a collection.

    The collection row resolved above is what says how the file is read; the
    `ingestion` field departs from that for this one document and is recorded
    on it. No further permission is required for the override - `collections:edit`
    on this collection already allows changing its configuration outright.
    """
    collection = await access.writable(ctx, name)
    return await rag_doc_svc.dispatch_upload(
        ctx=ctx,
        collection=collection,
        file_data=file.file,
        filename=file.filename or "unknown",
        replace=replace,
        vector_store=vector_store,
        override=parse_override(ingestion),
        organizational_unit=organizational_unit,
        organization_id=ctx.organization_id,
        # Link the document to the KB whose collection this is, the same way the
        # per-KB upload route does. Without it these rows carry no KB id, so a KB
        # delete keyed on it cannot reach them and leaves them orphaned (#1266).
        knowledge_base_id=collection.id,
    )


@router.get(
    "/documents",
    response_model=RAGTrackedDocumentList,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_rag_documents(
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    collection_name: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """List a page of tracked RAG documents.

    Without `collection_name` this answers with the caller's collections -
    not, as it once did, with every document in the deployment - and it pages
    rather than serializing every row across them (#27).
    """
    scopes = await access.readable_scopes_for(ctx, collection_name)
    return await rag_doc_svc.list_documents(scopes=scopes, skip=skip, limit=limit)


@router.get(
    "/documents/{doc_id}/download",
    response_model=None,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def download_rag_document(
    doc_id: str,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Download the original file for a tracked document."""
    doc = await access.readable_document(ctx, doc_id)
    stored, filename, mime_type = await rag_doc_svc.get_download_info(str(doc.id))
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


@router.delete(
    "/documents/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_rag_document(
    doc_id: str,
    rag_doc_svc: RAGDocumentSvc,
    ingestion_service: IngestionSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Delete a document from SQL, vector store, and file storage."""
    doc = await access.writable_document(ctx, doc_id)
    await rag_doc_svc.delete_document(str(doc.id), ingestion_service)


@router.post(
    "/documents/{doc_id}/retry-pictures",
    response_model=RAGRetryResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_pictures(
    doc_id: str,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Retry missing picture descriptions using the indexed original's saved settings.

    Requires document edit access. The worker reuses cached descriptions and
    refreshes the searchable chunks only when more pictures were described.
    """
    tracked = await access.writable_document(ctx, doc_id, reingest=True)
    doc = await rag_doc_svc.retry_ingestion(str(tracked.id), pictures_only=True)
    return RAGRetryResponse(id=str(doc.id), status="processing", message="Picture retry queued")


@router.post(
    "/documents/{doc_id}/retry",
    response_model=RAGRetryResponse,
)
async def retry_ingestion(
    doc_id: str,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    body: RAGRetryRequest | None = None,
) -> Any:
    """Index a stored original or retry ingestion with document edit access.

    It parses with the collection's settings as they are now. A body replaces
    the departures the file was uploaded with by its `ingestion_override` -
    the console sends the ones pending for the next uploads, and an empty or
    absent one means the collection's settings alone. No body keeps the file's
    own.
    """
    tracked = await access.writable_document(ctx, doc_id, reingest=True)
    override = None if body is None else (body.ingestion_override or IngestionOverride())
    doc = await rag_doc_svc.retry_ingestion(str(tracked.id), override=override)
    return RAGRetryResponse(id=str(doc.id), status="processing", message="Retry queued")


@router.post(
    "/documents/{doc_id}/parse",
    response_model=RAGRetryResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def parse_document(
    doc_id: str,
    rag_doc_svc: RAGDocumentSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    body: RAGRetryRequest | None = None,
) -> Any:
    """Parse a stored original for a preview, with document edit access; nothing is indexed.

    It parses as an index would, with the collection's settings as they are now
    and a body's `ingestion_override` as on retry. The document's `parse_state`
    goes `parsing`, then `parsed` - its parsed content is then readable - or
    `failed`, with the reason in `error_message`.
    """
    tracked = await access.writable_document(ctx, doc_id)
    override = None if body is None else (body.ingestion_override or IngestionOverride())
    doc = await rag_doc_svc.request_parse(str(tracked.id), override=override)
    return RAGRetryResponse(id=str(doc.id), status="parsing", message="Parse queued")


@router.get(
    "/sync/logs",
    response_model=RAGSyncLogList,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_sync_logs(
    rag_sync_svc: RAGSyncSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    collection_name: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> Any:
    """List sync operation logs for the caller's collections."""
    scope = await access.readable_sync_log_scope(ctx, collection_name)
    return await rag_sync_svc.list_sync_logs(scope=scope, limit=limit)


# Console-only: it reads a directory on the deployment's own disk, which an
# organization key must never be able to point anywhere.
@router.post("/sync/local", response_model=RAGSyncResponse, openapi_extra=INTERNAL)
async def trigger_local_sync(
    request: RAGSyncRequest,
    rag_sync_svc: RAGSyncSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    _: CurrentAppAdmin,
) -> Any:
    """Trigger a local directory sync via background task.

    The one route here that keeps the platform-admin role, because `path`
    names a directory on the server rather than anything a tenant owns: opening
    it to `collections:edit` would hand every member a read of arbitrary
    server files, ingested into a collection they can then search. It is a
    deployment-operations endpoint that happens to live under /rag, and it is
    still resolved against the caller's organization.
    """
    collection = await access.writable(ctx, request.collection_name)
    refuse_archived(collection)
    sync_log = await rag_sync_svc.start_local_sync(
        collection_name=collection.collection_name,
        mode=request.mode,
        path=request.path,
        # The base the caller was authorized to write, so the sync stamps its rows
        # with that base's tenant instead of writing them untagged into an
        # org-backed collection where normal reads would never see them (#1684).
        knowledge_base_id=collection.id,
        organization_id=ctx.organization_id,
    )
    return RAGSyncResponse(
        id=str(sync_log.id),
        status="running",
        message=f"Sync started for '{collection.collection_name}' (mode={request.mode})",
    )


@router.delete(
    "/sync/{sync_id}",
    response_model=RAGMessageResponse,
)
async def cancel_sync(
    sync_id: str,
    rag_sync_svc: RAGSyncSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Cancel a running sync operation."""
    log = await access.sync_log(ctx, sync_id)
    await rag_sync_svc.cancel_sync(str(log.id))
    return RAGMessageResponse(message="Sync cancelled")


@router.get(
    "/sync/sources",
    response_model=SyncSourceList,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_sync_sources(
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
    collection_name: str | None = Query(None, description="Filter by KB collection name"),
) -> Any:
    """List sync sources for the active organization.

    With `connections:manage`, every source of the organization, assigned and
    unassigned - the list `/org/integrations` returns. Without it, the sources
    feeding a knowledge base the caller can read, and no unassigned ones. Pass
    `collection_name` to see only one collection's sources; without the
    permission, a collection the caller cannot read, or that does not exist, is
    404.
    """
    sources = await access.readable_sync_sources(ctx, collection_name)
    return sync_source_svc.as_list(sources)


@router.post(
    "/sync/sources",
    response_model=SyncSourceRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.COLLECTIONS_EDIT))],
)
async def create_sync_source(
    data: SyncSourceCreate,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Create a new sync source configuration.

    Omit `collection_name` to create an org-level integration template
    that can later be cloned into one or more knowledge bases. Naming a
    collection the caller cannot write is refused: a sync writes *into* the
    collection, so pointing one at another tenant's is an injection, not a read.
    The base checked is the one the sync writes into, not any writable base of
    that name (`CollectionAccessService.source_target`), and the source records
    that base.

    Only `connections:manage` lists an unassigned source, so a caller without it
    keeps the id from this response.
    """
    target = (
        None
        if data.collection_name is None
        else await access.source_target(ctx, data.collection_name)
    )
    return await sync_source_svc.create_source(data, ctx=ctx, knowledge_base=target)


@router.post(
    "/sync/sources/{source_id}/clone",
    response_model=SyncSourceRead,
    status_code=status.HTTP_201_CREATED,
)
async def clone_sync_source(
    source_id: str,
    data: SyncSourceClone,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Clone an existing integration into a different knowledge base.

    Credentials are decrypted from the source and re-encrypted for the clone,
    which is exactly why both ends are resolved first: the source must be this
    organization's, and so must the collection it is being pointed at.
    The clone is independent - its own schedule and sync history.
    """
    target = await access.source_target(ctx, data.collection_name)
    source = await access.writable_sync_source(ctx, source_id)
    return await sync_source_svc.clone_source(str(source.id), data, ctx=ctx, knowledge_base=target)


@router.patch(
    "/sync/sources/{source_id}",
    response_model=SyncSourceRead,
)
async def update_sync_source(
    source_id: str,
    data: SyncSourceUpdate,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Update an existing sync source configuration.

    The caller needs write access to the source's current base and any new target.
    Resending its collection name keeps its recorded base; null detaches it and
    requires Manage connections. A detached source does not sync.
    """
    source = await access.writable_sync_source(ctx, source_id, for_update=False)
    prepared = await sync_source_svc.prepare_update(source_id, data, ctx=ctx)
    # Lock the target name before the source row, as base deletion does.
    target = await access.repoint_target(ctx, source, data.collection_name)
    source = await access.writable_sync_source(ctx, source_id)
    return await sync_source_svc.update_source(
        str(source.id), data, ctx=ctx, prepared=prepared, knowledge_base=target
    )


@router.delete(
    "/sync/sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_sync_source(
    source_id: str,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Delete a sync source configuration.

    A source feeding a knowledge base is deleted only by a caller who can
    write that base (`CollectionAccessService.writable_sync_source`).
    """
    source = await access.writable_sync_source(ctx, source_id)
    await sync_source_svc.delete_source(str(source.id), ctx=ctx)


@router.post(
    "/sync/sources/{source_id}/trigger",
    response_model=RAGSyncResponse,
)
async def trigger_sync_source(
    source_id: str,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Trigger a manual sync for a configured source.

    A run writes into the base the source feeds, so it takes write access to
    that base (`CollectionAccessService.writable_sync_source`).
    """
    source = await access.writable_sync_source(ctx, source_id)
    sync_source_svc.refuse_paused(source)
    sync_log = await sync_source_svc.trigger_sync(str(source.id), user_id=ctx.user_id)
    return RAGSyncResponse(
        id=str(sync_log.id),
        status="running",
        message=f"Sync triggered for source '{source_id}'",
    )


@router.get(
    "/sync/connectors",
    response_model=ConnectorList,
    dependencies=[Depends(require(Perm.COLLECTIONS_VIEW))],
)
async def list_connectors(sync_source_svc: SyncSourceSvc) -> Any:
    """List available sync connector types with their config schemas.

    Deployment configuration, not tenant data: which connectors are compiled in
    is the same answer for everyone, so there is nothing here to scope.
    """
    return sync_source_svc.list_connectors()
