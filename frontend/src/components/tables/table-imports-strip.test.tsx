import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TableImportsStrip } from "./table-imports-strip";
import { apiClient, ApiError } from "@/lib/api-client";
import type { TableImport } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});

const MIB = 1024 * 1024;
const item = (overrides: Partial<TableImport> = {}): TableImport => ({
  id: "i1",
  table_id: "t1",
  created_by: "me",
  file_name: "leads.csv",
  size_bytes: 40 * MIB,
  received_bytes: 40 * MIB,
  part_bytes: 8 * MIB,
  state: "running",
  stop_reason: null,
  offset: 10 * MIB,
  rows: 1200,
  created: 1180,
  updated: 0,
  refused: 20,
  failures: [],
  created_at: "2026-12-12T08:00:00Z",
  finished_at: null,
  ...overrides,
});

function serve(...imports: TableImport[]) {
  vi.mocked(apiClient.get).mockResolvedValue({
    imports,
    records: 1180,
    record_limit: 100_000,
    max_bytes: 5000 * MIB,
    part_bytes: 8 * MIB,
  });
}

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const renderStrip = (canEdit = true) =>
  render(<TableImportsStrip tableId="t1" canEdit={canEdit} />, { wrapper });

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});

describe("TableImportsStrip", () => {
  it("shows nothing when the table has no import to show", async () => {
    serve(item({ state: "done", finished_at: "2020-01-01T00:00:00Z" }));
    const { container } = renderStrip();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/imports"));
    expect(container).toBeEmptyDOMElement();
  });

  it("says a failed read failed, and reads again on Retry", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(503, "Service unavailable"));
    const user = userEvent.setup();
    renderStrip();

    expect(await screen.findByRole("alert")).toHaveTextContent("Service unavailable");
    serve(item());
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByText("Importing leads.csv: 1,200 rows read, 1180 added, 20 not imported"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows a running import's progress and stops it", async () => {
    serve(item());
    vi.mocked(apiClient.post).mockResolvedValue(item({ state: "stopped", stop_reason: "asked" }));
    const user = userEvent.setup();
    renderStrip();

    expect(
      await screen.findByText("Importing leads.csv: 1,200 rows read, 1180 added, 20 not imported"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Stop" }));
    expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/imports/i1/stop");
  });

  it("shows an upload's bytes, and no Stop to a reader", async () => {
    serve(item({ state: "uploading", received_bytes: 8 * MIB }));
    renderStrip(false);
    expect(await screen.findByText("Uploading leads.csv: 8.0 MB of 40.0 MB")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("says why stopping failed", async () => {
    serve(item());
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(404, "Import not found"));
    const user = userEvent.setup();
    renderStrip();
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    expect(await screen.findByText("Import not found")).toBeInTheDocument();
  });

  it("lists what an ended import did and why it stopped, until dismissed", async () => {
    serve(
      item({
        state: "stopped",
        stop_reason: "limit",
        updated: 5,
        refused: 3,
        failures: [{ line: 4, message: "Quantity: Expected a whole number" }],
        finished_at: new Date().toISOString(),
      }),
    );
    const user = userEvent.setup();
    renderStrip();

    expect(
      await screen.findByText("Import of leads.csv stopped: 1185 added or updated, 3 not imported"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("5 records updated.")).toBeInTheDocument();
    expect(
      screen.getByText("The table is full, so the rest of the file was not imported."),
    ).toBeInTheDocument();
    expect(screen.getByText("Quantity: Expected a whole number")).toBeInTheDocument();
    expect(screen.getByText("And 2 more.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/Import of leads\.csv/)).toBeNull();
    expect(window.localStorage.getItem("table-import-dismissed:i1")).toBe("1");
  });

  it("says what a finished import added, and folds its details away again", async () => {
    serve(item({ state: "done", updated: 20, refused: 0, finished_at: new Date().toISOString() }));
    const user = userEvent.setup();
    renderStrip();

    expect(
      await screen.findByText("Imported leads.csv: 1200 added or updated, 0 not imported"),
    ).toBeInTheDocument();
    const details = screen.getByRole("button", { name: "Details" });
    await user.click(details);
    expect(screen.getByText("1,180 records added.")).toBeInTheDocument();
    await user.click(details);
    expect(screen.queryByText("1,180 records added.")).toBeNull();
  });

  it("keeps an import dismissed earlier out of view", async () => {
    window.localStorage.setItem("table-import-dismissed:i1", "1");
    serve(item({ state: "done", finished_at: new Date().toISOString() }));
    const { container } = renderStrip();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("refreshes the records each time the import has written more", async () => {
    serve(item({ created: 10 }));
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderStrip();
    await screen.findByText(/10 added/);
    serve(item({ created: 30 }));
    await client.refetchQueries({ queryKey: ["tables", "t1", "imports"] });
    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["tables", "t1", "records"] }),
    );
  });
});
