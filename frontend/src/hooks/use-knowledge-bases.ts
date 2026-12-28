"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { apiClient, ApiError } from "@/lib/api-client";
import { getErrorMessage, parseErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { SYNC_POLL_MS } from "@/lib/rag-status";
import type {
  ConnectorList,
  SyncSourceCheck,
  SyncSourceCheckResult,
  SyncSourceCreate,
  SyncSourceList,
  SyncSourceRead,
  SyncSourceUpdate,
} from "@/lib/rag-api";
import { parseKBDocument, retryKBDocument } from "@/lib/rag-api";
import { listKnowledgeBases } from "@/lib/knowledge-bases";
import { overrideSize } from "@/lib/ingestion-config";
import { useTenantGuard, useTenantId } from "@/hooks/use-organizations";
import { usePermissions } from "./use-permissions";
import type {
  CreateKnowledgeBaseInput,
  IngestionOverride,
  KBDocumentList,
  KBIngestion,
  KnowledgeBase,
  KnowledgeBaseDetail,
  KnowledgeBaseUpdateInput,
} from "@/types";
import type { KBDocumentQuery } from "@/types/knowledge-base";
import { Perm } from "@/types/permissions";
import { useCreatedToast } from "./use-created-toast";

/**
 * The knowledge base holding a collection, for a surface that knows only the name.
 *
 * An agent's citation names the collection a passage came from; the base it
 * belongs to is what a reader recognises and what opening the file needs. Reads
 * the same cached list as the knowledge base pages, and finds nothing for a
 * caller who may not read that base.
 */
export function useKnowledgeBaseFor(): (
  collection: string | undefined,
) => KnowledgeBase | undefined {
  const { data: bases = [] } = useQuery({
    queryKey: qk.kb.list(),
    queryFn: listKnowledgeBases,
    retry: false,
  });
  return (collection) =>
    collection === undefined ? undefined : bases.find((kb) => kb.collection_name === collection);
}

export function useKnowledgeBases() {
  const queryClient = useQueryClient();
  // Every toast the catalog already held. It walked `*.tsx` alone, so this
  // directory had never been read by the guard at all (#425).
  const t = useTranslations("knowledgeBases");
  const created = useCreatedToast();
  const listOrgId = useTenantId();
  const stillSameTenant = useTenantGuard();

  // React Query owns the list: cached across navigations, deduped, no refetch
  // storms. Mutations patch the cache directly so the UI stays instant.
  const {
    data: kbs = [],
    isLoading,
    isFetching,
    error: listError,
  } = useQuery({
    queryKey: qk.kb.list(),
    queryFn: listKnowledgeBases,
  });

  /**
   * Patch the cached list, unless the organization changed while we were away.
   *
   * `qk.kb.list()` names no tenant, and every caller writes after an await, so
   * a creation started in one organization landed in the list the next one is
   * reading - `setQueryData` recreates the key the switch had just dropped. The
   * guard is here rather than at the two call sites because there is no third
   * caller that should be allowed to forget it.
   */
  const writeCache = useCallback(
    (updater: (prev: KnowledgeBase[]) => KnowledgeBase[], startedIn: string | null) => {
      if (!stillSameTenant(startedIn)) return;
      queryClient.setQueryData<KnowledgeBase[]>(qk.kb.list(), (prev = []) => updater(prev));
    },
    [queryClient, stillSameTenant],
  );

  // Kept for API compatibility: the list auto-fetches on mount; this forces a
  // background refresh.
  const fetchKBs = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: qk.kb.list() });
  }, [queryClient]);

  /**
   * Create a collection, and let the caller decide how a refusal is shown.
   *
   * This used to swallow the error and toast "Failed to create knowledge base",
   * which threw away the only sentence that said what was actually wrong. The
   * dialog owns the fields, so the dialog owns the refusal.
   */
  const createKB = useCallback(
    async (input: CreateKnowledgeBaseInput): Promise<KnowledgeBase> => {
      const startedIn = listOrgId;
      const kb = await apiClient.post<KnowledgeBase>("/kb", input);
      writeCache((prev) => [kb, ...prev], startedIn);
      created(t("created"), { kind: "collection", id: kb.id }, kb.name);
      return kb;
    },
    [writeCache, listOrgId, t, created],
  );

  // There is deliberately no delete here. A collection is deleted from its own
  // page, where the document count is on screen - `useKBDetail.deleteCollection`
  // - and a second path that swallowed the refusal and patched this cache
  // optimistically was two answers to one question.
  return { kbs, isLoading, isFetching, listError, fetchKBs, createKB };
}

/**
 * Hook for the KB detail page: fetches one KB and its documents, exposes
 * upload/delete mutations. Refetches the document list after each mutation
 * since ingestion progresses asynchronously on the worker.
 */
/** Documents fetched per page. Backend `/kb/{id}/documents` caps `limit` at 100. */
const DOCS_PAGE_SIZE = 20;

/** Whether a cached query is one of knowledge base `id`'s numbered documents pages. */
function isDocumentsPage(id: string): (query: { queryKey: readonly unknown[] }) => boolean {
  const prefix = qk.kb.documents(id);
  return ({ queryKey }) =>
    (queryKey.length === prefix.length + 1 || queryKey.length === prefix.length + 2) &&
    prefix.every((part, index) => queryKey[index] === part) &&
    typeof queryKey[prefix.length] === "number";
}

/** Queue only the chosen originals. Leave refused documents selected for retry. */
export function useParseDocuments(kbId: string) {
  const queryClient = useQueryClient();
  const tErrors = useTranslations("errors");
  const organizationId = useTenantId();
  const stillSameTenant = useTenantGuard();

  return async (ids: string[]): Promise<string[]> => {
    const queued: string[] = [];
    for (const id of ids) {
      if (!stillSameTenant(organizationId)) break;
      try {
        await parseKBDocument(id);
        if (!stillSameTenant(organizationId)) break;
        queued.push(id);
        // Parsed snapshots stay cached until an explicit reparse replaces them.
        queryClient.removeQueries({ queryKey: qk.kb.documentParsed(kbId, id) });
        await queryClient.invalidateQueries({ queryKey: qk.kb.documentRow(kbId, id) });
      } catch (error) {
        if (stillSameTenant(organizationId)) toast.error(getErrorMessage(error, tErrors));
      }
    }
    if (queued.length && stillSameTenant(organizationId)) {
      await Promise.all([
        queryClient.invalidateQueries({ predicate: isDocumentsPage(kbId) }),
        queryClient.invalidateQueries({ queryKey: qk.kb.ingestion(kbId) }),
      ]);
    }
    return queued;
  };
}

/** The tracked document an upload answered with (`RAGIngestResponse.id`), if it said. */
function uploadedDocumentId(body: string): string | undefined {
  try {
    const parsed: unknown = JSON.parse(body);
    if (typeof parsed === "object" && parsed !== null && "id" in parsed) {
      const { id } = parsed;
      if (typeof id === "string") return id;
    }
  } catch {
    /* an empty or non-JSON success body names no document */
  }
  return undefined;
}

/**
 * Which of the detail page's side queries failed on the last refresh.
 *
 * The KB and its documents are load-bearing - their failure is the hook's
 * `error` and the whole page says so. These three are sections: a failed one
 * must say "could not load", per section, because its empty state reads as a
 * fact ("no connectors enabled") that a 502 has not established.
 */
export interface KBSectionFailures {
  syncSources: boolean;
  orgIntegrations: boolean;
  connectors: boolean;
}

/** In-flight upload progress entry surfaced by `useKBDetail`. */
export interface UploadProgress {
  /** Stable per-upload id (a file can be uploaded twice with the same name). */
  uploadId: string;
  filename: string;
  /** 0–100. `null` while the browser can't report a determinate size. */
  percent: number | null;
}

export function useKBDetail(id: string | null) {
  const queryClient = useQueryClient();
  const t = useTranslations("knowledgeBases");
  const tErrors = useTranslations("errors");
  const activeOrgId = useTenantId();

  /**
   * Whether the organization a mutation started in is still the active one.
   *
   * The reads no longer need this: they live in the query cache now, and the
   * tenant switch drops that cache wholesale (`useTenantCacheReset` calls
   * `queryClient.removeQueries()` in a layout effect). The mutations still do -
   * each writes to the cache after an await, and a write that lands past the
   * switch would re-create the key the switch had just dropped, painting the
   * previous tenant's row under the new one's name.
   */
  const stillSameTenant = useTenantGuard();

  // The two failures the paging/loading callbacks report, resolved *here* rather
  // than inside them. A string is a stable dependency by value where a translator
  // is one only as long as it is memoised; `refresh` is a dependency of the page's
  // effect and of the ingest poll, so it must not be able to change identity (#446).
  const failedLoadMessage = t("failedLoad");
  const failedLoadMoreMessage = t("failedLoadMoreDocuments");

  // Per-file upload progress (0–100), keyed by a stable per-upload id. Entries
  // are added when an upload starts and removed once it settles.
  const [uploadProgress, setUploadProgress] = useState<UploadProgress[]>([]);
  // An upload is in flight whenever there's at least one progress entry. Derived
  // rather than stored so sequential/concurrent uploads stay consistent.
  const isUploading = uploadProgress.length > 0;
  // Monotonic counter so concurrent/repeat uploads of same-named files get
  // distinct progress entries.
  const uploadIdRef = useRef(0);

  const enabled = id !== null;

  // The collection, its documents and the three sources feeding it, each a
  // query keyed under `["kb", id]`. `retry: false` because these are one-shot
  // reads with their own error UI: a 403 on a section is that section saying
  // "not for you", not a flake to retry, and a failed collection read is the
  // page's error rather than something to hammer.
  const kbQuery = useQuery({
    queryKey: qk.kb.detail(id ?? "none"),
    queryFn: () => apiClient.get<KnowledgeBaseDetail>(`/kb/${id}`),
    enabled,
    retry: false,
  });

  // One page of the documents at a time, numbered like every other server-paged
  // list. Each page is its own query under the documents prefix, so one
  // invalidation of that prefix re-reads the page on screen.
  const [documentsPage, setDocumentsPage] = useState(0);
  const [documentQuery, setDocumentQuery] = useState<KBDocumentQuery>({});
  const documentsPageQuery = useCallback(
    (page: number, query = documentQuery) => {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(query)) {
        if (value) params.set(key, value);
      }
      const suffix = params.toString();
      return {
        queryKey: qk.kb.documentsPage(id ?? "none", page, suffix),
        queryFn: () =>
          apiClient.get<KBDocumentList>(
            `/kb/${id}/documents?skip=${page * DOCS_PAGE_SIZE}&limit=${DOCS_PAGE_SIZE}${suffix ? "&" + suffix : ""}`,
          ),
        retry: false,
      };
    },
    [id, documentQuery],
  );
  const documentsQuery = useQuery({
    ...documentsPageQuery(documentsPage),
    enabled,
    // A poll or a refresh re-reads the page in place rather than blanking it.
    placeholderData: keepPreviousData,
  });

  const sourcesQuery = useQuery({
    queryKey: qk.kb.syncSources(id ?? "none"),
    queryFn: () => apiClient.get<SyncSourceList>(`/kb/${id}/sync-sources`),
    enabled,
    retry: false,
    // Read again while a source's newest run is under way, so its row moves on
    // to how the run ended. The server reports a log nothing settled as no run,
    // so it does not poll for ever; nor does a failed read, whose last answer
    // would otherwise keep it going.
    refetchInterval: (query) =>
      query.state.status !== "error" &&
      query.state.data?.items.some((source) => source.last_run_status === "running")
        ? SYNC_POLL_MS
        : false,
  });
  // The organization's integrations, every base's, behind `connections:manage`
  // (#2745). Not asked without it: the answer would be a 403, which the wizard
  // reports as a list that failed to load rather than one that is not theirs.
  // Masked below as well: a disabled query keeps its last answer, so a member
  // losing the permission would go on being offered what it already fetched.
  const { can } = usePermissions();
  const managesIntegrations = can(Perm.connectionsManage);
  const orgIntegrationsQuery = useQuery({
    queryKey: qk.kb.orgIntegrations(id ?? "none"),
    queryFn: () => apiClient.get<SyncSourceList>(`/kb/${id}/sync-sources/org-integrations`),
    enabled: enabled && managesIntegrations,
    retry: false,
  });
  const connectorsQuery = useQuery({
    queryKey: qk.kb.connectors(id ?? "none"),
    queryFn: () => apiClient.get<ConnectorList>(`/kb/${id}/sync-sources/connectors`),
    enabled,
    retry: false,
  });

  const kb = kbQuery.data ?? null;

  // Whether the KB is still indexing, counted over every document rather than
  // the page of them loaded below - a batch of two hundred uploads reads as
  // settled from its first twenty while the rest are still queued (#2486). Not
  // load-bearing: a failure leaves the strip without the state, not the page
  // without the collection.
  const ingestionQuery = useQuery({
    queryKey: qk.kb.ingestion(id ?? "none"),
    queryFn: () => apiClient.get<KBIngestion>(`/kb/${id}/ingestion`),
    enabled,
    retry: false,
  });
  // React Query keeps the last answer when a refetch fails; a stale `indexing`
  // would keep the strip spinning, so a failure shows no state. It still keeps
  // the poll going: with `retry: false`, the poll is what reads it again.
  const ingestion = ingestionQuery.isError ? null : (ingestionQuery.data ?? null);
  const ingestionPending =
    ingestionQuery.isError ||
    ingestion?.indexing_status === "indexing" ||
    (ingestion?.parsing_count ?? 0) > 0;

  // Flattened and de-duplicated across pages: a poll can re-read a page the
  // append had already fetched, and two copies of one document would list it
  // twice. `useMemo` over the query's `data` keeps the array's identity stable
  // when a poll finds nothing changed, which is what lets `usePollWhileIngesting`
  // stop scheduling - it keys the next poll on a change in the list.
  const documents = useMemo(() => documentsQuery.data?.items ?? [], [documentsQuery.data]);
  const documentsTotal = documentsQuery.data?.total ?? 0;
  // A page emptied from elsewhere - another session deleted its documents - would
  // show "No documents yet" with no pager to leave it by: the reader goes to the
  // last page that still has some. Adjusted during render, from the page's own
  // answer rather than a placeholder carried over from the page before.
  const emptiedPage =
    documentsPage > 0 &&
    documentsQuery.data !== undefined &&
    !documentsQuery.isPlaceholderData &&
    documentsQuery.data.items.length === 0 &&
    documentsQuery.data.total > 0;
  if (emptiedPage) setDocumentsPage(Math.ceil(documentsTotal / DOCS_PAGE_SIZE) - 1);

  const syncSources = sourcesQuery.data?.items ?? [];
  // When the last run under way ends, the documents it brought in are read: the
  // poll above settles the rows, not the list of documents.
  const syncing = syncSources.some((source) => source.last_run_status === "running");
  const wasSyncing = useRef(false);
  useEffect(() => {
    if (wasSyncing.current && !syncing && id) {
      void queryClient.invalidateQueries({ queryKey: qk.kb.detail(id), exact: true });
      void queryClient.invalidateQueries({ queryKey: qk.kb.documents(id) });
      void queryClient.invalidateQueries({ queryKey: qk.kb.ingestion(id) });
      void queryClient.invalidateQueries({ queryKey: qk.kb.editions(id) });
    }
    wasSyncing.current = syncing;
  }, [syncing, id, queryClient]);
  const orgIntegrations = managesIntegrations ? (orgIntegrationsQuery.data?.items ?? []) : [];
  const connectors = connectorsQuery.data?.items ?? [];
  const sectionFailures: KBSectionFailures = {
    syncSources: sourcesQuery.isError,
    orgIntegrations: managesIntegrations && orgIntegrationsQuery.isError,
    connectors: connectorsQuery.isError,
  };

  // The collection and its documents are load-bearing: their failure is the
  // page's error. The three sections are not - they report through
  // `sectionFailures` instead.
  const loadError = kbQuery.error ?? documentsQuery.error;
  // Through `getErrorMessage`, so a BFF refusal's code resolves against the
  // `errors` catalog rather than arriving humanized into English (#655).
  // Memoized because the React Compiler cannot preserve the surrounding hook's
  // manual memoization across a bare call here.
  const error = useMemo(
    () => (loadError ? getErrorMessage(loadError, tErrors, failedLoadMessage) : null),
    [loadError, tErrors, failedLoadMessage],
  );

  // A first load of a load-bearing read that failed with nothing to show - as
  // opposed to a refresh that failed over data already on screen. `isLoadingError`
  // is exactly that distinction (errored *and* holding no data), and it is what
  // lets the page show its whole-page error on a cold failure while a failed
  // refresh keeps the last good answer under a "may be stale" banner. The
  // documents failing counts: they are not caught to an empty list, so a 502 on
  // them must not read as "no documents".
  const loadFailed = kbQuery.isLoadingError || documentsQuery.isLoadingError;

  const isLoading = kbQuery.isFetching || documentsQuery.isFetching;

  /**
   * Reload the collection, its documents and the three sources feeding it.
   *
   * One invalidation of the `["kb", id]` prefix, which every query above is
   * keyed beneath - so a single call refetches the whole page. Stable in
   * identity (it closes over nothing that changes per render), which the page's
   * `useEffect([refresh])` depends on.
   */
  const refresh = useCallback(async () => {
    if (!id) return;
    await queryClient.invalidateQueries({ queryKey: qk.kb.detail(id) });
  }, [id, queryClient]);

  /**
   * Reload only what ingestion changes - the documents, the indexing state and
   * the sync sources, whose last run a sync's ingest settles.
   *
   * The ingest poll's refresh: a batch can keep it running for minutes, and the
   * collection, its integrations and its connectors do not move meanwhile.
   */
  const refreshIngestion = useCallback(async () => {
    if (!id) return;
    await Promise.all([
      queryClient.invalidateQueries({ predicate: isDocumentsPage(id) }),
      queryClient.invalidateQueries({ queryKey: qk.kb.ingestion(id) }),
      queryClient.invalidateQueries({ queryKey: qk.kb.syncSources(id) }),
      // A name pattern places a file as it is indexed, and the rest wait.
      queryClient.invalidateQueries({ queryKey: qk.kb.editions(id) }),
    ]);
  }, [id, queryClient]);

  // The latest page asked for: Next then Previous before the first page loads
  // must end on the page clicked last, whichever request answers last.
  const pageAsked = useRef(0);
  // Compose fast successive selections while the last successful page stays visible.
  const [pendingQuery, setPendingQuery] = useState<KBDocumentQuery>();
  const requestedQuery = pendingQuery ?? documentQuery;

  /**
   * Show another page of documents, once it has loaded: a page that cannot be read
   * is reported and the one on screen stays, rather than the table going blank.
   * A page asked for before another one is dropped when it answers.
   */
  const goToDocumentsPage = useCallback(
    async (page: number, query = requestedQuery) => {
      if (!id) return;
      const asked = ++pageAsked.current;
      setPendingQuery(query);
      try {
        await queryClient.fetchQuery(documentsPageQuery(page, query));
        if (asked === pageAsked.current) {
          setDocumentQuery(query);
          setDocumentsPage(page);
        }
      } catch (e) {
        if (asked === pageAsked.current) {
          toast.error(getErrorMessage(e, tErrors, failedLoadMoreMessage));
        }
      } finally {
        if (asked === pageAsked.current) setPendingQuery(undefined);
      }
    },
    [id, queryClient, documentsPageQuery, requestedQuery, failedLoadMoreMessage, tErrors],
  );

  /**
   * Replace how this collection's documents are parsed, from now on.
   *
   * The refusal is rethrown rather than toasted here: the dialog owns the
   * fields, so the dialog decides which input a rejected chunk size belongs
   * under. Nothing already indexed is re-parsed, which the dialog says out loud.
   */
  const updateGapHelpers = useCallback(
    async (helpers: {
      gap_drafter_agent_id: string | null;
      gap_classifier_agent_id: string | null;
    }): Promise<KnowledgeBase> => {
      // i18n-exempt: invariant of the detail hook, not user-facing copy.
      if (!id) throw new Error("No knowledge base is open");
      const startedIn = activeOrgId;
      const updated = await apiClient.patch<KnowledgeBase>(`/kb/${id}`, helpers);
      if (stillSameTenant(startedIn)) {
        queryClient.setQueryData(qk.kb.detail(id), updated);
        void queryClient.invalidateQueries({ queryKey: qk.kb.list() });
      }
      return updated;
    },
    [id, activeOrgId, stillSameTenant, queryClient],
  );

  /**
   * Change this collection: any of its name, description, parsing settings and
   * embedding provider, in one request.
   *
   * Written into the detail query, which the header and breadcrumb read, and the
   * list invalidated, which the knowledge base list reads. The refusal is
   * rethrown: the edit dialog owns every field, and a refused value belongs
   * beside the control that set it.
   */
  const updateKnowledgeBase = useCallback(
    async (input: KnowledgeBaseUpdateInput): Promise<KnowledgeBase> => {
      // i18n-exempt: a narrowing guard on a hook only mounted with an id, not copy.
      if (!id) throw new Error("No knowledge base is open");
      const startedIn = activeOrgId;
      const updated = await apiClient.patch<KnowledgeBaseDetail>(`/kb/${id}`, input);
      // The caller is handed the row either way - it asked for the save and the
      // save happened - but it is not written into a page showing somebody else.
      if (stillSameTenant(startedIn)) {
        queryClient.setQueryData(qk.kb.detail(id), updated);
        void queryClient.invalidateQueries({ queryKey: qk.kb.list() });
        toast.success(t("updated"));
      }
      return updated;
    },
    [id, activeOrgId, stillSameTenant, queryClient, t],
  );

  /**
   * Upload one file, resolving with the tracked document's id.
   *
   * `index: false` keeps it as a stored original for the upload preview to
   * parse and index; that dialog shows each file's state, so no toast is raised.
   */
  const uploadDocument = useCallback(
    async (
      file: File,
      override?: IngestionOverride,
      organizationalUnit?: string,
      { index = true }: { index?: boolean } = {},
    ): Promise<string | undefined> => {
      if (!id) return undefined;
      const startedIn = activeOrgId;
      const uploadId = `${uploadIdRef.current++}`;
      setUploadProgress((prev) => [...prev, { uploadId, filename: file.name, percent: 0 }]);

      const setPercent = (percent: number | null) =>
        setUploadProgress((prev) =>
          prev.map((p) => (p.uploadId === uploadId ? { ...p, percent } : p)),
        );
      const clear = () => setUploadProgress((prev) => prev.filter((p) => p.uploadId !== uploadId));

      try {
        const formData = new FormData();
        formData.append("file", file);
        // One form field holding a JSON object, which is how the API takes a
        // per-upload departure - it rides in the multipart body rather than
        // having a schema of its own. Sent only when it says something: an
        // empty object would mark the document as overridden for no reason.
        if (override !== undefined && overrideSize(override) > 0) {
          formData.append("ingestion", JSON.stringify(override));
        }
        // Which part of the organization this file belongs to, carried the same
        // way. Sent only when it says something - the server reads a blank as
        // "none", and an absent field says the same thing without asking it
        // (#1777).
        if (organizationalUnit) {
          formData.append("organizational_unit", organizationalUnit);
        }
        // Use XHR (not fetch) so we can read real byte-level upload progress via
        // upload.onprogress. The BFF route forwards the multipart body raw to
        // FastAPI's UploadFile handler, same as the old fetch path.
        const documentId = await new Promise<string | undefined>((resolve, reject) => {
          const xhr = new XMLHttpRequest();
          xhr.open(
            "POST",
            index ? `/api/kb/${id}/documents` : `/api/kb/${id}/documents?index=false`,
          );
          xhr.withCredentials = true;
          // XHR is here for byte-level progress, which `fetch` cannot report -
          // but going around `apiClient` means going around the header it
          // attaches, and `/kb` is org-scoped. Without it the backend falls
          // back to the personal organization, where this knowledge base does
          // not exist, and the upload fails for a reason nothing on screen
          // explains.
          if (startedIn) xhr.setRequestHeader("X-Organization-Id", startedIn);
          xhr.upload.onprogress = (event) => {
            if (event.lengthComputable) {
              setPercent(Math.min(100, Math.round((event.loaded / event.total) * 100)));
            } else {
              // Indeterminate: browser can't compute total - fall back to null.
              setPercent(null);
            }
          };
          // Bytes are flushed to the server; the server is now ingesting.
          xhr.upload.onload = () => setPercent(100);
          xhr.onload = () => {
            if (xhr.status >= 200 && xhr.status < 300) {
              resolve(uploadedDocumentId(xhr.responseText));
            } else {
              // The backend answers `{"error": {...}}` and this looked for
              // `detail`, so every refusal an upload can produce - an
              // unsupported extension for the chosen parser, a file over the
              // limit, a malformed `ingestion` field - reached the person as
              // "Upload failed". `parseErrorMessage` knows all three wire
              // shapes; the body is handed to `ApiError` as well so a caller
              // can still read the code and details off it.
              let body: unknown = null;
              try {
                body = JSON.parse(xhr.responseText);
              } catch {
                /* non-JSON error body */
              }
              reject(new ApiError(xhr.status, parseErrorMessage(body, t("uploadFailed")), body));
            }
          };
          xhr.onerror = () => reject(new ApiError(0, t("uploadFailed")));
          xhr.send(formData);
        });
        if (index) {
          toast.success(t("uploaded", { name: file.name }));
          await refresh();
        } else {
          // A sibling upload changes the listing, never the open original or its page images.
          await Promise.all([
            queryClient.invalidateQueries({ predicate: isDocumentsPage(id) }),
            queryClient.invalidateQueries({ queryKey: qk.kb.detail(id), exact: true }),
          ]);
        }
        return documentId;
      } catch (e) {
        const msg = getErrorMessage(e, tErrors, t("uploadFailed"));
        toast.error(msg);
        throw e;
      } finally {
        clear();
      }
    },
    [id, refresh, activeOrgId, t, tErrors, queryClient],
  );

  const retryDocument = useCallback(
    async (docId: string, override?: IngestionOverride | "pictures") => {
      if (!id) return;
      const startedIn = activeOrgId;
      try {
        if (override === "pictures") {
          await apiClient.post(`/rag/documents/${docId}/retry-pictures`);
        } else if (override === undefined) {
          await apiClient.post(`/rag/documents/${docId}/retry`);
        } else {
          await retryKBDocument(docId, override);
        }
        if (!stillSameTenant(startedIn)) return;
        queryClient.removeQueries({ queryKey: qk.kb.documentParsed(id, docId) });
        await queryClient.invalidateQueries({ queryKey: qk.kb.documentRow(id, docId) });
        await refreshIngestion();
        if (stillSameTenant(startedIn))
          toast.success(
            t(override === "pictures" ? "pictureRetryQueued" : "documentIndexingQueued"),
          );
      } catch (error) {
        if (stillSameTenant(startedIn)) toast.error(getErrorMessage(error, tErrors));
      }
    },
    [id, activeOrgId, stillSameTenant, queryClient, refreshIngestion, t, tErrors],
  );

  const deleteDocument = useCallback(
    async (docId: string) => {
      if (!id) return;
      const startedIn = activeOrgId;
      try {
        await apiClient.delete(`/kb/${id}/documents/${docId}`);
        if (!stillSameTenant(startedIn)) return;
        // A deletion that empties a later page leaves its reader on the one before.
        const onScreen = queryClient.getQueryData<KBDocumentList>(
          documentsPageQuery(documentsPage).queryKey,
        );
        if (documentsPage > 0 && onScreen?.items.every((d) => d.id === docId))
          setDocumentsPage(documentsPage - 1);
        // Drop the row from every cached page, and the count with it, before the
        // re-read: an optimistic removal is what keeps the table from flashing
        // the document back for a beat. The indexing state is re-read too, since
        // a settled page has no poll to correct its counts.
        // Pages only: a document's file, parse and pictures share the prefix.
        queryClient.setQueriesData<KBDocumentList>({ predicate: isDocumentsPage(id) }, (prev) =>
          prev?.items.some((d) => d.id === docId)
            ? {
                items: prev.items.filter((d) => d.id !== docId),
                total: Math.max(0, prev.total - 1),
              }
            : prev,
        );
        void queryClient.invalidateQueries({ queryKey: qk.kb.detail(id), exact: true });
        // The page fills up again from the one after it.
        void queryClient.invalidateQueries({ queryKey: qk.kb.documents(id) });
        void queryClient.invalidateQueries({ queryKey: qk.kb.ingestion(id) });
        toast.success(t("documentRemoved"));
      } catch (e) {
        toast.error(getErrorMessage(e, tErrors, t("failedDeleteDocument")));
      }
    },
    [id, activeOrgId, stillSameTenant, queryClient, documentsPage, documentsPageQuery, t, tErrors],
  );

  /**
   * Delete the open collection and everything indexed in it.
   *
   * The list's cache is invalidated rather than patched: `useKnowledgeBases`
   * owns `qk.kb.list()`, and the page this returns to is the one that reads it.
   * There is no tenant guard here for the same reason there is nothing to write
   * - the row is gone from the server whichever organization is active by the
   * time it answers.
   *
   * The refusal is rethrown as well as toasted, because the caller navigates
   * away on success: swallowing it would leave somebody looking at `/kb` with a
   * collection still in it and a toast explaining why.
   */
  const deleteCollection = useCallback(async () => {
    if (!id) return;
    try {
      await apiClient.delete(`/kb/${id}`);
      queryClient.invalidateQueries({ queryKey: qk.kb.list() });
      toast.success(t("deleted"));
    } catch (e) {
      toast.error(getErrorMessage(e, tErrors, t("failedDelete")));
      throw e;
    }
  }, [id, queryClient, t, tErrors]);

  /**
   * Wire up a sync source, and leave its refusal to the wizard.
   *
   * This and `updateSyncSource` are the writes here that do not toast what went
   * wrong. The things that stop a source being saved - a folder id that is not one, a
   * credential left empty - are fields on a step the reader can go back to, and
   * the connector now names them (#897). A toast would say the same sentence
   * where it cannot be acted on and then take it away.
   */
  const createSyncSource = useCallback(
    async (data: SyncSourceCreate) => {
      if (!id) return;
      const startedIn = activeOrgId;
      const created = await apiClient.post<SyncSourceRead>(`/kb/${id}/sync-sources`, data);
      // Prepended to the cached list rather than the whole list refetched -
      // and only when the tenant has not moved, so a late answer adds the
      // previous organization's row to its own list, never the new one's.
      if (stillSameTenant(startedIn)) {
        queryClient.setQueryData<SyncSourceList>(qk.kb.syncSources(id), (prev) =>
          prev
            ? { items: [created, ...prev.items], total: prev.total + 1 }
            : { items: [created], total: 1 },
        );
      }
      toast.success(t("syncSourceConnected"));
      return created;
    },
    [id, activeOrgId, stillSameTenant, queryClient, t],
  );

  /** Test a connection for this base's wizard; a refusal is the wizard's to show. */
  const checkSyncSource = useCallback(
    (data: SyncSourceCheck) =>
      apiClient.post<SyncSourceCheckResult>(`/kb/${id}/sync-sources/check`, data),
    [id],
  );

  /** Save an edit to one of this base's sources; a refusal goes back to the wizard. */
  const updateSyncSource = useCallback(
    async (sourceId: string, data: SyncSourceUpdate) => {
      if (!id) return;
      const startedIn = activeOrgId;
      const updated = await apiClient.patch<SyncSourceRead>(
        `/kb/${id}/sync-sources/${sourceId}`,
        data,
      );
      if (stillSameTenant(startedIn)) {
        queryClient.setQueryData<SyncSourceList>(qk.kb.syncSources(id), (prev) =>
          prev
            ? {
                ...prev,
                // The PATCH answers without the newest run, which only the list
                // reads: kept, or an edit mid-run shows the previous result and
                // stops the poll following the run.
                items: prev.items.map((s) =>
                  s.id === sourceId
                    ? {
                        ...updated,
                        last_run_status: s.last_run_status,
                        last_run_error: s.last_run_error,
                      }
                    : s,
                ),
              }
            : prev,
        );
        void queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() });
      }
      toast.success(t("syncSourceUpdated"));
      return updated;
    },
    [id, activeOrgId, stillSameTenant, queryClient, t],
  );

  /** Resume a paused source; a refusal is toasted, as nothing else reads it. */
  const resumeSyncSource = useCallback(
    async (sourceId: string) => {
      try {
        await updateSyncSource(sourceId, { is_active: true });
      } catch (e) {
        toast.error(getErrorMessage(e, tErrors, t("failedResumeSource")));
      }
    },
    [updateSyncSource, t, tErrors],
  );

  const cloneSyncSource = useCallback(
    async (sourceId: string, collectionName: string, name: string) => {
      if (!id) return;
      const startedIn = activeOrgId;
      try {
        const created = await apiClient.post<SyncSourceRead>(
          `/kb/${id}/sync-sources/${sourceId}/clone`,
          { collection_name: collectionName, name },
        );
        if (stillSameTenant(startedIn)) {
          queryClient.setQueryData<SyncSourceList>(qk.kb.syncSources(id), (prev) =>
            prev
              ? { items: [created, ...prev.items], total: prev.total + 1 }
              : { items: [created], total: 1 },
          );
          // Out of the offer list in the same breath, or it is offered again and
          // cloning it twice produces two sources pulling the same folder.
          queryClient.setQueryData<SyncSourceList>(qk.kb.orgIntegrations(id), (prev) =>
            prev
              ? {
                  items: prev.items.filter((s) => s.id !== sourceId),
                  total: Math.max(0, prev.total - 1),
                }
              : prev,
          );
          toast.success(t("integrationCloned"));
        }
        return created;
      } catch (e) {
        toast.error(getErrorMessage(e, tErrors, t("failedCloneIntegration")));
        throw e;
      }
    },
    [id, activeOrgId, stillSameTenant, queryClient, t, tErrors],
  );

  const triggerSyncSource = useCallback(
    async (sourceId: string) => {
      if (!id) return;
      try {
        await apiClient.post(`/kb/${id}/sync-sources/${sourceId}/trigger`);
        toast.success(t("syncStarted"));
        // The trigger opened the run's log, so the sources read now report it
        // running, and their poll follows it until it ends (`refetchInterval`).
        await queryClient.invalidateQueries({ queryKey: qk.kb.syncSources(id) });
        // A run that ended before that read was never seen running, so the effect
        // that reads the documents when a run stops does not fire for it.
        void queryClient.invalidateQueries({ queryKey: qk.kb.documents(id) });
        void queryClient.invalidateQueries({ queryKey: qk.kb.ingestion(id) });
      } catch (e) {
        toast.error(getErrorMessage(e, tErrors, t("failedTriggerSync")));
      }
    },
    [id, queryClient, t, tErrors],
  );

  const deleteSyncSource = useCallback(
    async (sourceId: string) => {
      if (!id) return;
      const startedIn = activeOrgId;
      try {
        await apiClient.delete(`/kb/${id}/sync-sources/${sourceId}`);
        if (!stillSameTenant(startedIn)) return;
        queryClient.setQueryData<SyncSourceList>(qk.kb.syncSources(id), (prev) =>
          prev
            ? {
                items: prev.items.filter((s) => s.id !== sourceId),
                total: Math.max(0, prev.total - 1),
              }
            : prev,
        );
        toast.success(t("syncSourceRemoved"));
      } catch (e) {
        toast.error(getErrorMessage(e, tErrors, t("failedRemoveSyncSource")));
      }
    },
    [id, activeOrgId, stillSameTenant, queryClient, t, tErrors],
  );

  return {
    kb,
    documents,
    documentsTotal,
    documentsPage,
    documentQuery: requestedQuery,
    documentsPageSize: DOCS_PAGE_SIZE,
    goToDocumentsPage,
    /** Whether some documents are on other pages than the one on screen. */
    hasMoreDocuments: documentsTotal > documents.length,
    ingestion,
    ingestionPending,
    loadFailed,
    syncSources,
    orgIntegrations,
    connectors,
    sectionFailures,
    isLoading,
    isUploading,
    uploadProgress,
    error,
    refresh,
    refreshIngestion,
    updateKnowledgeBase,
    updateGapHelpers,
    uploadDocument,
    deleteDocument,
    retryDocument,
    deleteCollection,
    createSyncSource,
    checkSyncSource,
    updateSyncSource,
    resumeSyncSource,
    cloneSyncSource,
    triggerSyncSource,
    deleteSyncSource,
  };
}
