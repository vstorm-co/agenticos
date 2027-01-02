import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import KBDetailPage from "./page";
import { apiClient } from "@/lib/api-client";
import { NO_EDITIONS } from "@/test-utils/editions";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import type { KBDocument, KBIngestion, KnowledgeBaseDetail } from "@/types";
import { Perm } from "@/types/permissions";

/**
 * Whether the KB is still indexing, as the strip under its title says.
 *
 * The collection-info endpoint said `complete` while 231 uploads were still
 * being ingested (#2486), and this page had no KB-level state at all - only the
 * badges of the twenty documents it had loaded, which settle long before the
 * rest of a large batch does. So the strip reads the KB's own counts, and the
 * poll keeps going while they say indexing even when every loaded document has
 * finished.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: string) => permission === Perm.collectionsView }),
}));

const COLLECTION: KnowledgeBaseDetail = {
  id: "kb-1",
  organization_id: "org-1",
  owner_user_id: null,
  name: "Handbook",
  description: "Everything HR keeps",
  collection_name: "org handbook",
  scope: "org",
  is_default: false,
  can_edit: true,
  editions_enabled: true,
  ingestion_config: DEFAULT_INGESTION_CONFIG,
  embedding_model: "text-embedding-3-small",
  embedding_provider: "openrouter",
  embedding_secret_id: null,
  embedding_endpoint_id: null,
  embedding_dim: 1536,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: null,
  document_count: 0,
  indexed_count: 0,
  chunk_count: 0,
};

/** One loaded document, already finished - the page of a batch that settled first. */
const SETTLED: KBDocument = {
  id: "doc-1",
  collection_name: "org handbook",
  filename: "handbook.pdf",
  filetype: "pdf",
  filesize: 1024,
  status: "done",
  error_message: null,
  vector_document_id: "vec-1",
  chunk_count: 4,
  has_file: true,
  has_parsed_content: true,
  created_at: "2026-01-02T00:00:00Z",
  completed_at: "2026-01-02T00:01:00Z",
  parser: "pymupdf",
  image_description_model: null,
  embedding_model: "text-embedding-3-small",
  was_overridden: false,
  organizational_unit: null,
};

const INGESTION_PATH = "/kb/kb-1/ingestion";

function ingestion(overrides: Partial<KBIngestion>): KBIngestion {
  return {
    indexing_status: "complete",
    processing_count: 0,
    indexed_count: 0,
    failed_count: 0,
    ...overrides,
  };
}

/** The page's reads, with the indexing state as given - or refused, for `null`. */
function serve(...answers: (KBIngestion | null)[]) {
  return serveDocuments([SETTLED], ...answers);
}

function serveDocuments(documents: KBDocument[], ...answers: (KBIngestion | null)[]) {
  let reads = 0;
  let documentReads = 0;
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === INGESTION_PATH) {
      // Each read takes the next answer, and the last one repeats.
      const answer = answers[Math.min(reads++, answers.length - 1)];
      if (answer === null) throw new Error("unavailable");
      return answer;
    }
    if (path.includes("/editions")) return NO_EDITIONS;
    if (path.includes("/documents")) {
      const document = documents[Math.min(documentReads++, documents.length - 1)];
      return { items: [document], total: 1 };
    }
    if (path.endsWith("/connectors")) return { items: [] };
    if (path === "/orgs") return { items: [] };
    if (path.includes("/sync-sources")) return { items: [], total: 0 };
    return COLLECTION;
  });
}

function reads(path: string): number {
  return vi.mocked(apiClient.get).mock.calls.filter(([read]) => read === path).length;
}

function ingestionReads(): number {
  return reads(INGESTION_PATH);
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}

async function mount() {
  await act(async () => {
    render(<KBDetailPage params={Promise.resolve({ id: "kb-1" })} />, { wrapper });
  });
  await screen.findByRole("heading", { name: "Handbook", level: 1 });
}

describe("a KB's indexing state on its page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    ingestion({ indexing_status: "indexing", processing_count: 220, indexed_count: 11 }),
    ingestion({ indexed_count: 231 }),
    ingestion({ indexed_count: 229, failed_count: 2 }),
  ])("keeps aggregate ingestion out of the header while polling ($index)", async (state) => {
    serve(state);
    await mount();
    await waitFor(() => expect(ingestionReads()).toBe(1));
    expect(screen.getByText("handbook.pdf")).toBeVisible();
    expect(screen.queryByText(/Indexing:|Indexing complete|documents failed/)).toBeNull();
  });

  it("updates page progress on the same row and clears it when indexing settles", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const reading = (completed: number, may_be_stuck: boolean, milestone_at: string) => ({
      ...SETTLED,
      status: "processing" as const,
      ingestion_progress: {
        stage: "reading_pages" as const,
        completed,
        total: 400,
        milestone_at,
        may_be_stuck,
      },
    });
    const first = reading(120, true, "2026-01-02T00:00:00Z");
    serveDocuments(
      [
        first,
        reading(160, false, "2026-01-02T00:06:00Z"),
        {
          ...first,
          ingestion_progress: {
            stage: "describing_pictures",
            completed: null,
            total: null,
            milestone_at: "2026-01-02T00:06:02Z",
            may_be_stuck: false,
          },
        },
        SETTLED,
      ],
      ingestion({ indexing_status: "indexing", processing_count: 1 }),
    );

    await mount();
    expect(await screen.findByText("Reading page 121 of 400")).toBeVisible();
    const filename = screen.getByText("handbook.pdf");
    expect(screen.getByText("May be stuck")).toBeVisible();
    expect(screen.getByText(/Last progress at/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Retry handbook.pdf" })).toBeEnabled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(await screen.findByText("Reading page 161 of 400")).toBeVisible();
    expect(screen.getByText("handbook.pdf")).toBe(filename);
    expect(screen.queryByText("May be stuck")).toBeNull();
    expect(screen.queryByRole("button", { name: "Retry handbook.pdf" })).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3500);
    });
    expect(await screen.findByText("Describing pictures")).toBeVisible();
    // When it last moved is worth saying only of one that may be stuck.
    expect(screen.queryByText(/Last progress at/)).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    await waitFor(() => expect(screen.queryByText("Describing pictures")).toBeNull());
    expect(screen.queryByText(/Last progress at/)).toBeNull();
  });

  it("queues a retry for a stalled document", async () => {
    serveDocuments(
      [
        {
          ...SETTLED,
          status: "processing",
          ingestion_progress: {
            stage: "indexing",
            completed: null,
            total: null,
            milestone_at: "2026-01-02T00:00:00Z",
            may_be_stuck: true,
          },
        },
      ],
      ingestion({ indexing_status: "indexing", processing_count: 1 }),
    );
    await mount();

    await act(async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Retry handbook.pdf" }));
    });

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/retry", {
      ingestion_override: {},
    });
  });

  it("does not announce an empty collection as indexed", async () => {
    serve(ingestion({}));
    await mount();
    await waitFor(() => expect(ingestionReads()).toBe(1));

    expect(screen.queryByText("Indexing complete")).toBeNull();
    expect(screen.queryByText(/in progress/)).toBeNull();
  });

  it("says nothing about indexing when the state could not be read", async () => {
    serve(null);
    await mount();
    await waitFor(() => expect(ingestionReads()).toBe(1));

    // The page is still the collection's - the state is not load-bearing.
    expect(screen.getByText("handbook.pdf")).toBeVisible();
    expect(screen.queryByText("Indexing complete")).toBeNull();
    expect(screen.queryByText(/in progress/)).toBeNull();
  });

  it("drops a state it can no longer read rather than keep showing it", async () => {
    // React Query keeps the last answer through a failed refetch; shown, it
    // would keep the strip at indexing and the poll running on stale data.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    serve(ingestion({ indexing_status: "indexing", processing_count: 5 }), null);
    await mount();
    await waitFor(() => expect(ingestionReads()).toBe(1));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    await waitFor(() => expect(ingestionReads()).toBe(2));

    expect(screen.queryByText(/in progress/)).toBeNull();
  });

  it("keeps polling while the KB indexes, though every loaded document is done", async () => {
    // The one loaded document is `done`, so the loaded page alone would stop
    // the poll; the KB's own state is what keeps it going.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    serve(ingestion({ indexing_status: "indexing", processing_count: 5, indexed_count: 1 }));
    await mount();
    await waitFor(() => expect(ingestionReads()).toBe(1));
    const kbReads = reads("/kb/kb-1");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    await waitFor(() => expect(ingestionReads()).toBe(2));

    // Only what ingestion changes is re-read; the collection itself is not.
    expect(reads("/kb/kb-1")).toBe(kbReads);
    expect(reads("/kb/kb-1/sync-sources/connectors")).toBe(1);
  });

  it("reads the state again after one failed read, rather than stop polling", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    serve(
      ingestion({ indexing_status: "indexing", processing_count: 5 }),
      null,
      ingestion({ indexed_count: 6 }),
    );
    await mount();
    await waitFor(() => expect(ingestionReads()).toBe(1));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });

    await waitFor(() => expect(ingestionReads()).toBeGreaterThanOrEqual(3));
  });
});
