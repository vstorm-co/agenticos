import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import KBDetailPage from "./page";
import { apiClient } from "@/lib/api-client";
import { NO_EDITIONS } from "@/test-utils/editions";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import type { SyncSourceRead } from "@/lib/rag-api";
import type { KBDocument, KBIngestion, KnowledgeBase } from "@/types";
import { Perm } from "@/types/permissions";

/**
 * That a failure is drawn as one.
 *
 * Both badges on this page compared against words nothing writes - the sync
 * badge tested `failed` and the document badge mapped
 * `completed`/`pending`/`failed`, while the worker writes `done` and `error`
 * (#356). So each assertion here is a *comparison* between the two rows rather
 * than a check that a label is on screen: a label being present passed against
 * the broken code, because the fall-through printed the raw token and the
 * colour branch was simply never taken. What could not pass was "these two look
 * different".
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

/** The KB's indexing state, settled: these tests are about the documents. */
const SETTLED_INGESTION: KBIngestion = {
  indexing_status: "complete",
  processing_count: 0,
  indexed_count: 0,
  failed_count: 0,
};

const COLLECTION: KnowledgeBase = {
  id: "kb-1",
  organization_id: "org-1",
  owner_user_id: null,
  name: "Handbook",
  description: "Everything HR keeps",
  collection_name: "org_handbook",
  scope: "org",
  is_default: false,
  editions_enabled: true,
  ingestion_config: DEFAULT_INGESTION_CONFIG,
  embedding_model: "text-embedding-3-small",
  embedding_provider: "openrouter",
  embedding_secret_id: null,
  embedding_endpoint_id: null,
  embedding_dim: 1536,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: null,
  document_count: 2,
  indexed_count: 1,
  chunk_count: 4,
};

/** Statuses as `app/services/rag_document.py` writes them, not as the badge guessed. */
function document_(id: string, status: string, error: string | null): KBDocument {
  return {
    id,
    collection_name: "org_handbook",
    filename: `${id}.pdf`,
    filetype: "pdf",
    filesize: 1024,
    status,
    error_message: error,
    vector_document_id: error === null ? `vec-${id}` : null,
    chunk_count: error === null ? 4 : 0,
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
}

/** As `app/worker/tasks/rag_tasks.py` writes it: `done` if nothing failed, else `error`. */
function source(id: string, status: string, error: string | null): SyncSourceRead {
  return {
    id,
    organization_id: "org-1",
    name: `${id} drive`,
    connector_type: "gdrive",
    collection_name: "org_handbook",
    knowledge_base_id: "kb-1",
    config: {},
    secret_id: null,
    organizational_unit: null,
    sync_mode: "full",
    schedule_minutes: 60,
    is_active: true,
    last_sync_at: "2026-01-03T00:00:00Z",
    last_sync_status: status,
    last_error: error,
    created_at: "2026-01-01T00:00:00Z",
  };
}

const DOCUMENTS = [
  document_("finished", "done", null),
  document_("broken", "error", "The parser gave up on page 4"),
];

const SOURCES = [source("working", "done", null), source("broken", "error", "Token revoked")];

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.includes("/editions")) return NO_EDITIONS;
    if (path.includes("/documents")) return { items: DOCUMENTS, total: DOCUMENTS.length };
    if (path.endsWith("/connectors")) return { items: [] };
    if (path.includes("/sync-sources")) return { items: SOURCES, total: SOURCES.length };
    if (path.endsWith("/ingestion")) return SETTLED_INGESTION;
    if (!path.startsWith("/kb/kb-1")) return { items: [], total: 0 };
    return COLLECTION;
  });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}

/**
 * Select a section's tab.
 *
 * The three sections are tabs since #939, so a test asserting on the sync
 * sources has to choose that tab first - previously they were all stacked and
 * everything was on screen at once.
 */
async function openTab(name: string) {
  // `find`, not `get`: the page draws a skeleton until its collection arrives, so
  // a `get` here races the first render rather than the tab being absent.
  await userEvent.click(await screen.findByRole("tab", { name }));
}

async function mount() {
  await act(async () => {
    render(<KBDetailPage params={Promise.resolve({ id: "kb-1" })} />, { wrapper });
  });
  await screen.findByRole("heading", { name: "Handbook", level: 1 });
}

describe("a status badge on a knowledge base", () => {
  beforeEach(() => {
    // The page writes its tab into the URL, and jsdom's location persists across
    // tests in a file - so without this a test that opened Sync sources leaves the
    // next one mounting on that tab. A browser gets a fresh URL per navigation.
    window.history.replaceState({}, "", "/");
    vi.clearAllMocks();
    serve();
  });

  it("colours a failed sync source unlike the one that worked", async () => {
    await mount();
    await openTab("Sync sources");

    // The failure is found by the explanation hung off it, so this names the
    // sync source's badge and not the document's.
    const failed = screen.getByTitle("Token revoked");
    expect(failed).toHaveTextContent("Failed");
    expect(failed).toHaveClass("text-destructive");

    for (const succeeded of screen.getAllByText("Done")) {
      expect(succeeded).not.toHaveClass("text-destructive");
    }
  });

  it("colours a failed document unlike the one that was ingested", async () => {
    await mount();

    const failed = screen.getByTitle("The parser gave up on page 4");
    expect(failed).toHaveTextContent("Failed");
    expect(failed).toHaveClass("text-destructive");
  });

  it("says what happened in words rather than in the column's own token", async () => {
    // One document and one source, and they are on different tabs since #939 -
    // so the pair is asserted a tab at a time. What it is about survives: neither
    // badge shows `error` or `done`, which is what the worker writes.
    await mount();

    expect(screen.queryByText("error")).toBeNull();
    expect(screen.queryByText("done")).toBeNull();
    expect(screen.getAllByText("Failed")).toHaveLength(1);
    expect(screen.getAllByText("Done")).toHaveLength(1);

    await openTab("Sync sources");

    expect(screen.queryByText("error")).toBeNull();
    expect(screen.queryByText("done")).toBeNull();
    expect(screen.getAllByText("Failed")).toHaveLength(1);
    expect(screen.getAllByText("Done")).toHaveLength(1);
  });

  it("keeps the server's own token for a status this build does not know", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path.includes("/editions")) return NO_EDITIONS;
      if (path.includes("/documents")) {
        return { items: [document_("odd", "quarantined", null)], total: 1 };
      }
      if (path.endsWith("/connectors")) return { items: [] };
      if (path.includes("/sync-sources")) return { items: [], total: 0 };
      if (path.endsWith("/ingestion")) return SETTLED_INGESTION;
      if (!path.startsWith("/kb/kb-1")) return { items: [], total: 0 };
      return COLLECTION;
    });
    await mount();

    // Not a word this build invented for it, and not blank.
    expect(screen.getByText("quarantined")).toBeVisible();
    expect(screen.getByText("quarantined")).not.toHaveClass("text-destructive");
  });

  it("leaves a badge that did not fail with nothing to explain", async () => {
    await mount();

    for (const succeeded of screen.getAllByText("Done")) {
      expect(succeeded).not.toHaveAttribute("title");
    }
  });
});
