/**
 * RAG (Retrieval Augmented Generation) API client.
 *
 * Search plus the per-document endpoints of a knowledge base. Everything else
 * about a knowledge base - the list, its documents, sync sources, connectors -
 * goes through `useKnowledgeBases` / `useKBDetail` and the `/kb` routes; the
 * types those payloads share live here.
 */

import { apiClient } from "./api-client";
import { saveBlob, type FileAccess } from "./file-access";
import { qk } from "./query-keys";
import type {
  IngestionOverride,
  KBDocument,
  KBDocumentList,
  KBDocumentPage,
  KBParsedContent,
} from "@/types";
import type { JsonSchema } from "@/types/agents";

/** Narrowing-only business filters (FA-039). None of these can widen access:
 * the tenant conjunct is server-derived and not expressible here. */
export interface RetrievalFilters {
  source?: string[];
  document_type?: string[];
  organizational_unit?: string[];
  date_from?: string; // YYYY-MM-DD
  date_to?: string; // YYYY-MM-DD
  parent_doc_id?: string;
}

export interface RAGSearchRequest {
  query: string;
  collection_name?: string;
  collection_names?: string[];
  limit?: number;
  min_score?: number;
  filters?: RetrievalFilters;
  /** Search one document by its name, in its current version or the one `edition` labels. */
  document?: string;
  edition?: string;
}

export interface RAGSearchResult {
  content: string;
  metadata: Record<string, unknown>;
  score: number;
  parent_doc_id: string;
  /** The older versions of its document that were not read, the newest first. */
  older_editions: { document: string; editions: string[] } | null;
  /**
   * The page a citation may name, or null when the document's format has no
   * pages. Read this rather than `metadata.page_num`, which is 1 for every
   * Markdown, text and `.docx` chunk (#2489).
   */
  page: number | null;
}

export interface RAGSearchResponse {
  results: RAGSearchResult[];
}

export async function searchDocuments(
  request: RAGSearchRequest,
  signal?: AbortSignal,
): Promise<RAGSearchResponse> {
  return apiClient.post<RAGSearchResponse>("/rag/search", request, { signal });
}

/**
 * One stored document, as the shared viewer reads it.
 *
 * `raw` rather than `fetch`: this is an org-scoped endpoint, and without the
 * organization header the backend answers from the caller's personal one.
 *
 * One route answers both bodies here, unlike a workspace file - so which of the two
 * a document gets is decided from its name and its stored `filetype` before the
 * request, and the response's own content type is what a byte-rendered document is
 * then displayed as.
 */
export function kbDocumentAccess(kbId: string, doc: { id: string; filename: string }): FileAccess {
  const read = () => apiClient.raw(`/kb/${kbId}/documents/${doc.id}/download`);

  return {
    textKey: qk.kb.documentText(kbId, doc.id),
    bytesKey: qk.kb.documentBytes(kbId, doc.id),
    readText: async () => ({ content: await (await read()).text(), truncated: false }),
    readBytes: async () => (await read()).blob(),
    download: async () => saveBlob(await (await read()).blob(), doc.filename),
  };
}

/**
 * The document a citation names, in the base it names - or null.
 *
 * A search result and an agent's citation carry a file's name and its collection,
 * not a row id, so the original is found by name. Null when the base no longer
 * holds it: a citation outlives the file it quoted.
 */
export async function findKBDocument(kbId: string, filename: string): Promise<KBDocument | null> {
  const found = await apiClient.get<KBDocumentList>(
    `/kb/${kbId}/documents?filename=${encodeURIComponent(filename)}&limit=1`,
  );
  return found.items[0] ?? null;
}

/**
 * How a KB document parsed: a stored snapshot or indexed chunks, grouped into pages.
 *
 * The counterpart of the download URL above - original bytes there, what the
 * parser made of them here. 404 when no parsed content is available.
 */
/** One knowledge base document, as the listing shows it. */
export async function getKBDocument(kbId: string, docId: string): Promise<KBDocument> {
  return apiClient.get<KBDocument>(`/kb/${kbId}/documents/${docId}`);
}

/**
 * Parse a stored original for a preview, without indexing it.
 *
 * The file is read with the settings it was uploaded with; the result is the
 * parsed-text snapshot `getParsedKBDocument` serves, and nothing reaches the
 * vector store until `indexKBDocument`. Refused (400) while a parse is running.
 */
export async function parseKBDocument(docId: string): Promise<void> {
  await apiClient.post(`/rag/documents/${docId}/parse`);
}

/** Index a stored original with the settings it was uploaded with. */
export async function indexKBDocument(docId: string): Promise<void> {
  await apiClient.post(`/rag/documents/${docId}/retry`);
}

/** The pages of a document's PDF original, in points; none for any other file. */
export async function getKBDocumentPages(kbId: string, docId: string): Promise<KBDocumentPage[]> {
  const { pages } = await apiClient.get<{ pages: KBDocumentPage[] }>(
    `/kb/${kbId}/documents/${docId}/pages`,
  );
  return pages;
}

/**
 * One page of a document's PDF original, drawn `width` pixels wide.
 *
 * Read as bytes rather than pointed at by an `<img>`: an image request cannot
 * carry the active organization's header.
 */
export async function readKBDocumentPage(
  kbId: string,
  docId: string,
  pageNum: number,
  width: number,
): Promise<Blob> {
  const response = await apiClient.raw(
    `/kb/${kbId}/documents/${docId}/pages/${pageNum}?width=${width}`,
  );
  return response.blob();
}

/** A picture whose description was indexed, by the id its `image_description` tag carries. */
export async function readKBDocumentPicture(
  kbId: string,
  docId: string,
  pictureId: string,
): Promise<Blob> {
  const response = await apiClient.raw(`/kb/${kbId}/documents/${docId}/pictures/${pictureId}`);
  return response.blob();
}

export async function getParsedKBDocument(kbId: string, docId: string): Promise<KBParsedContent> {
  return apiClient.get<KBParsedContent>(`/kb/${kbId}/documents/${docId}/parsed`);
}

/**
 * Parse a failed document again, with its collection's settings as they are now
 * and `override` - the departures pending for the next uploads - in place of the
 * ones the file was uploaded with. Empty means the collection's settings alone,
 * which is what a Revert leaves. Refused (400) when the parser no longer reads
 * the file's format.
 */
export async function retryKBDocument(docId: string, override: IngestionOverride): Promise<void> {
  await apiClient.post(`/rag/documents/${docId}/retry`, { ingestion_override: override });
}

export interface SyncSourceCreate {
  name: string;
  connector_type: string;
  /** Omit to create an org-level integration not yet assigned to a KB. */
  collection_name?: string | null;
  config: Record<string, unknown>;
  /**
   * The vault secret the connector authenticates with.
   *
   * Never the credential itself: `config` says how to find the documents and
   * holds nothing that has to be kept. The server refuses a config carrying the
   * field names this replaced (#937).
   */
  secret_id?: string | null;
  /**
   * Which part of the organization this source's documents belong to.
   *
   * A per-source default stamped on every chunk it ingests, so retrieval can
   * narrow on it. Free text, and blank means none - nobody labels a thousand
   * synced files one at a time (#1777).
   */
  organizational_unit?: string | null;
  sync_mode?: string;
  schedule_minutes?: number | null;
}

/**
 * A change to an existing source: only the fields that change.
 *
 * The connector is fixed once a source exists. `config` is merged into the
 * stored one rather than replacing it, and a `secret_id` sent is checked again
 * as the caller's own choice - so leave it out unless the credential changes.
 */
export type SyncSourceUpdate = Partial<
  Pick<
    SyncSourceCreate,
    "name" | "config" | "secret_id" | "organizational_unit" | "sync_mode" | "schedule_minutes"
  >
> & { is_active?: boolean };

export interface SyncSourceRead {
  id: string;
  organization_id: string;
  name: string;
  connector_type: string;
  /** null = org-level integration, not yet assigned to a KB */
  collection_name: string | null;
  knowledge_base_id: string | null;
  /** Unmasked, because the credential is not in here - it is `secret_id` (#937). */
  config: Record<string, unknown>;
  secret_id: string | null;
  /** The vault's four-character hint, so a reader can tell which credential. */
  secret_hint?: string | null;
  /** The per-source default stamped on every chunk this source ingests (#1777). */
  organizational_unit: string | null;
  sync_mode: string;
  schedule_minutes: number | null;
  is_active: boolean;
  /** Since when it has been paused; null while it is active. */
  paused_at?: string | null;
  last_sync_at: string | null;
  last_sync_status: string | null;
  last_error: string | null;
  /**
   * The newest run's `sync_logs.status` - `running` while one is under way,
   * where `last_sync_status` still holds the previous result - and that run's
   * own reason. Sent on a knowledge base's source list only; null with no run,
   * or for a `running` log nothing settled (the server's backstop).
   */
  last_run_status?: string | null;
  last_run_error?: string | null;
  /** Since when the connector has reported the credential refused; null while it works. */
  credential_refused_at?: string | null;
  created_at: string | null;
}

export interface SyncSourceList {
  items: SyncSourceRead[];
  total: number;
}

/**
 * Every sync source the caller can reach, or only one collection's.
 *
 * The knowledge pages read a collection's sources through `useKBDetail`; this
 * is the unscoped call, and the dashboard is what makes it, to count what is
 * connected across all of them.
 */
export async function listSyncSources(collectionName?: string): Promise<SyncSourceList> {
  const params = collectionName ? `?collection_name=${encodeURIComponent(collectionName)}` : "";
  return apiClient.get<SyncSourceList>(`/rag/sync/sources${params}`);
}

export interface ConnectorInfo {
  type: string;
  name: string;
  /**
   * The JSON Schema of the connector's `CONFIG_MODEL`, the same shape a
   * capability publishes - so the wizard draws it with `SchemaForm` unadapted
   * (#1093).
   */
  config_schema: JsonSchema;
  /**
   * What kind of vault secret this connector authenticates with - so the wizard
   * offers the organization's matching credentials and nothing else. `none` for
   * a connector needing no credential.
   */
  secret_kind: string;
  enabled: boolean;
  /** Whether the connector can test its connection before a source is saved. */
  can_check?: boolean;
}

/** What the wizard posts to test a connection; nothing is stored. */
export interface SyncSourceCheck {
  connector_type: string;
  config: Record<string, unknown>;
  secret_id: string;
}

/** What testing found: plain sentences, never the credential. */
export interface SyncSourceCheckResult {
  ok: boolean;
  findings: string[];
}

export interface ConnectorList {
  items: ConnectorInfo[];
}

export interface RAGSyncLog {
  id: string;
  source: string;
  collection_name: string;
  status: string;
  mode: string;
  total_files: number;
  ingested: number;
  updated: number;
  skipped: number;
  failed: number;
  removed: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  /** A run still under way, so worth reading again; the server decides, backstop included. */
  live: boolean;
}

export interface RAGSyncLogList {
  items: RAGSyncLog[];
  total: number;
}
