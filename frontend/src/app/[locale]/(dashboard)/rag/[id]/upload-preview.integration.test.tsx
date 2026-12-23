import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import KBDetailPage from "./page";
import { apiClient } from "@/lib/api-client";
import { NO_EDITIONS } from "@/test-utils/editions";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import type { KnowledgeBaseDetail } from "@/types";
import { Perm } from "@/types/permissions";

/**
 * A file added to a knowledge base is stored and shown in the upload preview,
 * not indexed: parsing and indexing are the person's next two clicks there.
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
vi.mock("@/components/files/file-content", () => ({
  FileContent: ({ name }: { name: string }) => <div>original of {name}</div>,
}));

const COLLECTION: KnowledgeBaseDetail = {
  id: "kb-1",
  organization_id: "org-1",
  owner_user_id: null,
  name: "Handbook",
  description: null,
  collection_name: "org handbook",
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
  document_count: 0,
  indexed_count: 0,
  chunk_count: 0,
  can_edit: true,
};

const opened: string[] = [];
let finishSecond: (() => void) | undefined;

class FakeXhr {
  status = 202;
  responseText = JSON.stringify({ id: "doc-9", status: "stored" });
  withCredentials = false;
  upload: { onprogress?: () => void; onload?: () => void } = {};
  onload?: () => void;
  onerror?: () => void;
  setRequestHeader = vi.fn();
  open(_method: string, url: string) {
    opened.push(url);
  }
  send() {
    if (opened.length === 2) {
      this.responseText = JSON.stringify({ id: "doc-10", status: "stored" });
      finishSecond = () => this.onload?.();
    } else queueMicrotask(() => this.onload?.());
  }
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}

describe("adding files to a knowledge base", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    opened.length = 0;
    finishSecond = undefined;
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/kb/kb-1/documents/doc-9") return { id: "doc-9", parse_state: null };
      if (path.includes("/editions")) return NO_EDITIONS;
      if (path.endsWith("/pages")) return { pages: [] };
      if (path.endsWith("/ingestion")) return { indexing_status: "complete" };
      if (path.includes("/documents")) return { items: [], total: 0 };
      if (path.endsWith("/connectors")) return { items: [] };
      if (path.includes("/sync-sources")) return { items: [], total: 0 };
      return COLLECTION;
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps the active PDF mounted and its pages cached as later uploads finish", async () => {
    const { container } = await act(async () =>
      render(<KBDetailPage params={Promise.resolve({ id: "kb-1" })} />, { wrapper }),
    );
    await screen.findByRole("heading", { name: "Handbook", level: 1 });
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, {
      target: { files: [new File(["a"], "first.pdf"), new File(["b"], "second.pdf")] },
    });
    const original = await screen.findByText("original of first.pdf");
    await waitFor(() => expect(finishSecond).toBeDefined());
    await act(async () => finishSecond?.());
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Remove second.pdf" })).toBeEnabled(),
    );
    expect(screen.getByText("original of first.pdf")).toBe(original);
    expect(
      vi.mocked(apiClient.get).mock.calls.filter(([path]) => path.endsWith("/pages")),
    ).toHaveLength(1);
  });

  it("stores the file and opens the preview instead of indexing it", async () => {
    const { container } = await act(async () =>
      render(<KBDetailPage params={Promise.resolve({ id: "kb-1" })} />, { wrapper }),
    );
    await screen.findByRole("heading", { name: "Handbook", level: 1 });
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;

    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(["x"], "policy.pdf")] } });
    });

    expect(await screen.findByText("Add documents to Handbook")).toBeVisible();
    await waitFor(() => expect(opened).toEqual(["/api/kb/kb-1/documents?index=false"]));
    expect(await screen.findByText("original of policy.pdf")).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});
