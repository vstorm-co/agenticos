/**
 * Typed client for Virtual Tables (the backend's `tables` resource), on `api-client.ts`.
 *
 * One function per route; every hook that touches a table or its records goes
 * through this file rather than calling `apiClient` inline, so the wire shape
 * lives in one place.
 */

import { apiClient } from "./api-client";
import { ApiError } from "./api-error";
import { saveBlob } from "./file-access";
import type {
  ImportCreate,
  TableImport,
  TableImports,
  FillOutcome,
  FillRead,
  FillStart,
  FillStatus,
  RecordBatchFailure,
  RecordBatchResult,
  RecordCount,
  RecordCountQuery,
  RecordCreate,
  RecordExportQuery,
  RecordList,
  RecordQuery,
  SchemaVersionRead,
  RecordCommentAnswerList,
  RecordCommentCreate,
  RecordCommentList,
  RecordCommentUpdate,
  RecordCommentWrite,
  PageSearch,
  RecordDraftRequest,
  RecordLinkedFrom,
  RunRequestRead,
  RecordRead,
  RecordRevisionList,
  RecordSource,
  RecordUpdate,
  SchemaPreview,
  SchemaUpdate,
  TableCreate,
  TableList,
  TableListItem,
  TableRead,
  TableScope,
  TableTemplate,
  TableUpdate,
} from "@/types/tables";

export interface TableListQuery {
  search?: string;
  includeArchived?: boolean;
  /**
   * `updated_at` orders by a table's own latest change, `last_change` also by its
   * records' latest write. `home` places the viewer's private task board first.
   * The server default is `name`.
   */
  sort?: "name" | "updated_at" | "last_change" | "home";
  /** One tab of the Tables home; none lists everything the caller may open. */
  scope?: TableScope | null;
  /** Also returns each table's first columns and newest records, for the home's cards. */
  previews?: boolean;
  skip?: number;
  limit?: number;
}

/** Records of the caller's tables whose title contains `search`: pages, newest first. */
export function searchTablePages(search: string, limit = 10): Promise<PageSearch> {
  return apiClient.get<PageSearch>("/tables/pages", {
    params: { search, limit: String(limit) },
  });
}

export function listTables(query: TableListQuery = {}): Promise<TableList> {
  const params: Record<string, string> = {};
  if (query.search) params.q = query.search;
  if (query.includeArchived) params.include_archived = "true";
  if (query.sort) params.sort = query.sort;
  if (query.scope) params.scope = query.scope;
  if (query.previews) params.previews = "true";
  params.skip = String(query.skip ?? 0);
  params.limit = String(query.limit ?? 50);
  return apiClient.get<TableList>("/tables", { params });
}

/** Complete live catalog for grant and link pickers, beyond the first 100 tables. */
export async function listAllTables(): Promise<TableListItem[]> {
  const tables = new Map<string, TableListItem>();
  let skip = 0;
  for (;;) {
    const page = await listTables({ skip, limit: 100 });
    for (const table of page.items) tables.set(table.id, table);
    skip += page.items.length;
    if (page.items.length === 0 || skip >= page.total) return [...tables.values()];
  }
}

export function createTable(data: TableCreate): Promise<TableRead> {
  return apiClient.post<TableRead>("/tables", data);
}

export function listTableTemplates(): Promise<{ items: TableTemplate[] }> {
  return apiClient.get<{ items: TableTemplate[] }>("/tables/templates");
}

export function getTable(tableId: string): Promise<TableRead> {
  return apiClient.get<TableRead>(`/tables/${tableId}`);
}

/** Every version of a table's schema, each with the columns it had. */
export function listSchemaVersions(
  tableId: string,
  version?: number,
): Promise<{ items: SchemaVersionRead[] }> {
  const path = `/tables/${tableId}/schema-versions`;
  return version === undefined
    ? apiClient.get<{ items: SchemaVersionRead[] }>(path)
    : apiClient.get<{ items: SchemaVersionRead[] }>(path, { params: { version: String(version) } });
}

export function updateTable(tableId: string, data: TableUpdate): Promise<TableRead> {
  return apiClient.patch<TableRead>(`/tables/${tableId}`, data);
}

/**
 * Archive a table. With `unchangedSince` - undoing a table just made - the server
 * refuses with a conflict naming what changed and who, if anything changed it later.
 */
export function archiveTable(tableId: string, unchangedSince?: string): Promise<TableRead> {
  return apiClient.post<TableRead>(
    unchangedSince === undefined
      ? `/tables/${tableId}/archive`
      : `/tables/${tableId}/archive?unchanged_since=${encodeURIComponent(unchangedSince)}`,
  );
}

export function unarchiveTable(tableId: string): Promise<TableRead> {
  return apiClient.post<TableRead>(`/tables/${tableId}/unarchive`);
}

export function updateSchema(tableId: string, data: SchemaUpdate): Promise<TableRead> {
  return apiClient.put<TableRead>(`/tables/${tableId}/schema`, data);
}

/** What `updateSchema(data)` would do to each column changing type; writes nothing. */
export function previewSchema(
  tableId: string,
  data: SchemaUpdate,
  signal?: AbortSignal,
): Promise<SchemaPreview> {
  return apiClient.post<SchemaPreview>(`/tables/${tableId}/schema/preview`, data, { signal });
}

/** Estimate filling an agent column and, unless `dry_run`, start it. */
export function startFill(
  tableId: string,
  columnId: string,
  data: FillStart,
): Promise<FillOutcome> {
  return apiClient.post<FillOutcome>(`/tables/${tableId}/columns/${columnId}/fill`, data);
}

export function stopFill(tableId: string, columnId: string): Promise<FillRead> {
  return apiClient.post<FillRead>(`/tables/${tableId}/columns/${columnId}/fill/stop`, {});
}

/** The column's latest fill, running or finished. */
export function getFillStatus(tableId: string, columnId: string): Promise<FillStatus> {
  return apiClient.get<FillStatus>(`/tables/${tableId}/columns/${columnId}/fill`);
}

/** The records whose cell of an agent column waits on a person, unsure ones first. */
export function listCellsToReview(
  tableId: string,
  columnId: string,
  skip = 0,
  limit = 50,
): Promise<RecordList> {
  return apiClient.get<RecordList>(
    `/tables/${tableId}/columns/${columnId}/fill/review?skip=${skip}&limit=${limit}`,
  );
}

/**
 * Keep the answer read at `revision` from run `runId`; a fill that answered again
 * since is refused, even one that wrote the same value.
 */
export function acceptCell(
  tableId: string,
  columnId: string,
  recordId: string,
  revision: number,
  runId: string | null,
): Promise<RecordRead> {
  return apiClient.post<RecordRead>(
    `/tables/${tableId}/columns/${columnId}/fill/review/${recordId}/accept`,
    { revision, run_id: runId },
  );
}

export function queryRecords(tableId: string, query: RecordQuery): Promise<RecordList> {
  return apiClient.post<RecordList>(`/tables/${tableId}/records/query`, query);
}

export function countRecords(tableId: string, query: RecordCountQuery): Promise<RecordCount> {
  return apiClient.post<RecordCount>(`/tables/${tableId}/records/count`, query);
}

/**
 * Records created together, each on its own - at most 200 in one call. The
 * first batch of an import omits `asOf` and the rest send the `as_of` it
 * answered, so a record someone changed meanwhile is reported, not overwritten.
 */
export function createRecords(
  tableId: string,
  records: RecordCreate[],
  updateExisting = false,
  asOf?: string,
): Promise<RecordBatchResult> {
  return apiClient.post<RecordBatchResult>(`/tables/${tableId}/records/batch`, {
    records,
    update_existing: updateExisting,
    ...(asOf ? { as_of: asOf } : {}),
  });
}

/**
 * One refused record of a batch as the error a single create would have thrown,
 * so it is shown the way every other refusal is - in the reader's language where
 * its code has a translation.
 */
export function batchRefusal(failure: RecordBatchFailure): ApiError {
  return new ApiError(422, failure.message, {
    error: { code: failure.code, message: failure.message, details: failure.details },
  });
}

export function listImports(tableId: string): Promise<TableImports> {
  return apiClient.get<TableImports>(`/tables/${tableId}/imports`);
}

export function startImport(tableId: string, body: ImportCreate): Promise<TableImport> {
  return apiClient.post<TableImport>(`/tables/${tableId}/imports`, body);
}

export function uploadImportPart(
  tableId: string,
  importId: string,
  index: number,
  part: Blob,
): Promise<TableImport> {
  // Sent as bytes whatever the file's type: a CSV part is not JSON to the server.
  const bytes = new Blob([part], { type: "application/octet-stream" });
  return apiClient.put<TableImport>(`/tables/${tableId}/imports/${importId}/parts/${index}`, bytes);
}

export function stopImport(tableId: string, importId: string): Promise<TableImport> {
  return apiClient.post<TableImport>(`/tables/${tableId}/imports/${importId}/stop`);
}

/** The records a query matches, as a CSV file saved to disk under the name the server gives. */
export async function exportRecords(tableId: string, query: RecordExportQuery): Promise<void> {
  const response = await apiClient.raw(`/tables/${tableId}/records/export`, {
    method: "POST",
    body: query,
  });
  const disposition = response.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "table.csv";
  saveBlob(await response.blob(), name);
}

export function createRecord(tableId: string, data: RecordCreate): Promise<RecordRead> {
  return apiClient.post<RecordRead>(`/tables/${tableId}/records`, data);
}

export function getRecord(tableId: string, recordId: string): Promise<RecordRead> {
  return apiClient.get<RecordRead>(`/tables/${tableId}/records/${recordId}`);
}

export function updateRecord(
  tableId: string,
  recordId: string,
  data: RecordUpdate,
): Promise<RecordRead> {
  return apiClient.patch<RecordRead>(`/tables/${tableId}/records/${recordId}`, data);
}

export function listRecordRevisions(
  tableId: string,
  recordId: string,
  skip = 0,
  limit = 50,
): Promise<RecordRevisionList> {
  return apiClient.get<RecordRevisionList>(
    `/tables/${tableId}/records/${recordId}/revisions?skip=${skip}&limit=${limit}`,
  );
}

export function restoreRecordRevision(
  tableId: string,
  recordId: string,
  revision: number,
  expectedRevision: number,
): Promise<RecordRead> {
  return apiClient.post<RecordRead>(
    `/tables/${tableId}/records/${recordId}/revisions/${revision}/restore`,
    { expected_revision: expectedRevision },
  );
}

const COMMENT_PAGE = 200;

/** Every comment on a record, oldest first: read a page at a time until none follow. */
export async function listRecordComments(
  tableId: string,
  recordId: string,
): Promise<RecordCommentList> {
  const items: RecordCommentList["items"] = [];
  for (let skip = 0; ; skip += COMMENT_PAGE) {
    const page = await apiClient.get<RecordCommentList>(
      `/tables/${tableId}/records/${recordId}/comments?skip=${skip}&limit=${COMMENT_PAGE}`,
    );
    items.push(...page.items);
    if (!page.has_more) return { items, has_more: false };
  }
}

export function createRecordComment(
  tableId: string,
  recordId: string,
  data: RecordCommentCreate,
): Promise<RecordCommentWrite> {
  return apiClient.post<RecordCommentWrite>(
    `/tables/${tableId}/records/${recordId}/comments`,
    data,
  );
}

export function updateRecordComment(
  tableId: string,
  recordId: string,
  commentId: string,
  data: RecordCommentUpdate,
): Promise<RecordCommentWrite> {
  return apiClient.patch<RecordCommentWrite>(
    `/tables/${tableId}/records/${recordId}/comments/${commentId}`,
    data,
  );
}

export function deleteRecordComment(
  tableId: string,
  recordId: string,
  commentId: string,
): Promise<void> {
  return apiClient.delete<void>(`/tables/${tableId}/records/${recordId}/comments/${commentId}`);
}

/** The agents the caller asked in the record's comments whose answers wait for them. */
export function listRecordCommentAnswers(
  tableId: string,
  recordId: string,
): Promise<RecordCommentAnswerList> {
  return apiClient.get<RecordCommentAnswerList>(
    `/tables/${tableId}/records/${recordId}/comments/answers`,
  );
}

/** Post an asked agent's answer in its thread, as the agent. */
export function postRecordCommentAnswer(
  tableId: string,
  recordId: string,
  requestId: string,
): Promise<RecordCommentWrite> {
  return apiClient.post<RecordCommentWrite>(
    `/tables/${tableId}/records/${recordId}/comments/answers/${requestId}`,
  );
}

/** Set an asked agent's answer aside without posting it. */
export function dismissRecordCommentAnswer(
  tableId: string,
  recordId: string,
  requestId: string,
): Promise<void> {
  return apiClient.delete<void>(
    `/tables/${tableId}/records/${recordId}/comments/answers/${requestId}`,
  );
}

/** Queue a run of an agent that drafts into the record's document. Writes nothing. */
export function askForRecordDraft(
  tableId: string,
  recordId: string,
  data: RecordDraftRequest,
): Promise<RunRequestRead> {
  return apiClient.post<RunRequestRead>(`/tables/${tableId}/records/${recordId}/drafts`, data);
}

/** Where a queued run is, and once finished, what it answered. */
export function getRunRequest(requestId: string): Promise<RunRequestRead> {
  return apiClient.get<RunRequestRead>(`/run-requests/${requestId}`);
}

export function getRecordLinkedFrom(tableId: string, recordId: string): Promise<RecordLinkedFrom> {
  return apiClient.get<RecordLinkedFrom>(`/tables/${tableId}/records/${recordId}/linked-from`);
}

export function deleteRecord(
  tableId: string,
  recordId: string,
  expectedRevision: number,
  organizationId?: string,
): Promise<void> {
  if (organizationId) {
    return apiClient.delete<void>(
      `/tables/${tableId}/records/${recordId}?expected_revision=${expectedRevision}`,
      { headers: { "X-Organization-Id": organizationId } },
    );
  }
  return apiClient.delete<void>(
    `/tables/${tableId}/records/${recordId}?expected_revision=${expectedRevision}`,
  );
}

/** Pasted media inherits the table's grants and storage ceiling. */
export function uploadTableImage(
  tableId: string,
  file: File,
): Promise<{ id: string; url: string }> {
  return apiClient.upload(`/tables/${tableId}/media`, file);
}

/** Idempotent cleanup refuses to remove any live or historical record image. */
export function discardTableImage(tableId: string, mediaId: string): Promise<void> {
  return apiClient.delete(`/tables/${tableId}/media/${mediaId}`);
}

export const getTableAssignees = (tableId: string) =>
  apiClient.get<RecordSource[] | null>(`/tables/${tableId}/assignee-options`);
