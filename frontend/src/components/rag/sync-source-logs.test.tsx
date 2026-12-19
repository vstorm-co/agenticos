import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SyncSourceLogs } from "./sync-source-logs";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { RAGSyncLog } from "@/lib/rag-api";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
// Short, so a test watches a poll go round rather than waiting out three seconds.
vi.mock("@/lib/rag-status", async () => ({
  ...(await vi.importActual<typeof import("@/lib/rag-status")>("@/lib/rag-status")),
  SYNC_POLL_MS: 20,
}));

const LOGS = "/kb/k/sync-sources/s/logs";
let client: QueryClient;

function mount() {
  return render(
    <QueryClientProvider client={client}>
      <SyncSourceLogs kbId="k" sourceId="s" />
    </QueryClientProvider>,
  );
}

function reads(): number {
  return vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === LOGS).length;
}

const wait = (ms: number) => act(() => new Promise((resolve) => setTimeout(resolve, ms)));

function log(counts: Partial<RAGSyncLog>): RAGSyncLog {
  return {
    id: "log-1",
    source: "web",
    collection_name: "docs",
    mode: "new_only",
    status: "done",
    total_files: 0,
    ingested: 0,
    updated: 0,
    skipped: 0,
    failed: 0,
    removed: 0,
    error_message: null,
    started_at: "2026-09-22T10:00:00Z",
    completed_at: "2026-09-22T10:00:05Z",
    live: false,
    ...counts,
  };
}

async function shown(entry: RAGSyncLog): Promise<HTMLElement> {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [entry], total: 1 });
  mount();
  fireEvent.click(screen.getByRole("button"));
  return screen.findByText(/removed|ingested|no files processed/);
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
});

/**
 * The counts line says what the run did, and only that. A complete listing
 * that only removed documents used to read " · 3 removedno files processed":
 * a separator with nothing before it, glued to the empty state.
 */
describe("SyncSourceLogs counts", () => {
  it("shows a removal-only run as its removals alone", async () => {
    const line = await shown(log({ removed: 3 }));

    expect(line.textContent).toBe("3 removed");
  });

  it("joins the counts that happened, whichever comes first", async () => {
    const line = await shown(log({ total_files: 4, updated: 1, skipped: 2, removed: 1 }));

    expect(line.textContent).toBe("1 updated · 2 skipped · 1 removed");
  });

  it("says no files were processed only when nothing was counted", async () => {
    const line = await shown(log({}));

    expect(line.textContent).toBe("no files processed");
  });
});

/**
 * The history used to be read once into the component's own state, so a run
 * read while `running` stayed running until the page was reloaded - the page's
 * Refresh could not reach it.
 */
describe("SyncSourceLogs stays current", () => {
  function serve(entries: () => RAGSyncLog[]) {
    vi.mocked(apiClient.get).mockImplementation(async () => {
      const items = entries();
      return { items, total: items.length };
    });
  }

  it("moves a running run on to how it ended without being reopened", async () => {
    let status = "running";
    serve(() => [log({ status, live: status === "running", completed_at: null })]);
    mount();
    fireEvent.click(screen.getByRole("button"));
    expect(await screen.findByText("running")).toBeTruthy();

    status = "done";

    expect(await screen.findByText("done")).toBeTruthy();
    const settled = reads();
    await wait(120);
    expect(reads()).toBe(settled);
  });

  it("does not poll a history with nothing running", async () => {
    serve(() => [log({ status: "error" })]);
    mount();
    fireEvent.click(screen.getByRole("button"));
    await screen.findByText("error");

    await wait(120);

    expect(reads()).toBe(1);
  });

  it("does not poll a running log the server says is not live", async () => {
    // The backstop for a log nothing settled is the server's (`sync_run_live`).
    serve(() => [log({ status: "running", live: false, completed_at: null })]);
    mount();
    fireEvent.click(screen.getByRole("button"));
    await screen.findByText("running");

    await wait(120);

    expect(reads()).toBe(1);
  });

  it("is read again by the page's Refresh while open", async () => {
    let status = "error";
    serve(() => [log({ status })]);
    mount();
    fireEvent.click(screen.getByRole("button"));
    await screen.findByText("error");

    status = "done";
    await act(() => client.invalidateQueries({ queryKey: qk.kb.detail("k") }));

    expect(await screen.findByText("done")).toBeTruthy();
  });

  it("is read again each time it is opened", async () => {
    serve(() => [log({ status: "done" })]);
    mount();
    const toggle = screen.getByRole("button");
    fireEvent.click(toggle);
    await screen.findByText("done");

    fireEvent.click(toggle);
    fireEvent.click(toggle);

    await waitFor(() => expect(reads()).toBe(2));
  });

  it("stops polling once its read fails", async () => {
    let fail = false;
    vi.mocked(apiClient.get).mockImplementation(async () => {
      if (fail) throw new Error("502");
      return { items: [log({ status: "running", live: true })], total: 1 };
    });
    mount();
    fireEvent.click(screen.getByRole("button"));
    await waitFor(() => expect(reads()).toBeGreaterThan(1));

    fail = true;
    const failedAt = reads() + 1;
    await waitFor(() => expect(reads()).toBeGreaterThanOrEqual(failedAt));
    await wait(120);

    expect(reads()).toBe(failedAt);
  });
});
