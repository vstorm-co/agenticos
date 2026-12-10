import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useAllTables,
  useTable,
  useTablePins,
  useTableRecord,
  useTableTemplates,
  useTables,
} from "./use-tables";
import { apiClient, ApiError } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: {
      get: vi.fn(),
      post: vi.fn(),
      put: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
    },
  };
});
const toastSuccess = vi.fn();
const toastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => toastSuccess(...args),
    error: (...args: unknown[]) => toastError(...args),
  },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("useTables", () => {
  it("lists the catalog page", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ id: "t1", name: "Orders" }],
      total: 1,
    });
    const { result } = renderHook(() => useTables(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.tables[0]?.name).toBe("Orders");
    expect(result.current.total).toBe(1);
  });

  it("creates a table and invalidates the list on success", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(apiClient.post).mockResolvedValue({ id: "t1", name: "Orders" });
    const { result } = renderHook(() => useTables(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    result.current.create.mutate({ name: "Orders" });

    await waitFor(() => expect(result.current.create.isSuccess).toBe(true));
    expect(toastSuccess).toHaveBeenCalled();
    // Create sets no onError - a taken name is shown in the dialog itself.
    expect(toastError).not.toHaveBeenCalled();
  });
});

describe("useTableRecord", () => {
  it.each([
    ["t1", null],
    [null, "r1"],
  ])("waits for both ids before reading (%s, %s)", (tableId, recordId) => {
    const { result } = renderHook(() => useTableRecord(tableId, recordId), { wrapper });
    expect(result.current.record).toBeUndefined();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("reads one record of a table", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "r1", values: {}, revision: 3 });
    const { result } = renderHook(() => useTableRecord("t1", "r1"), { wrapper });
    await waitFor(() => expect(result.current.record?.revision).toBe(3));
    expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1");
  });
});

describe("useTable", () => {
  it("is disabled when no id is given", () => {
    const { result } = renderHook(() => useTable(null), { wrapper });
    expect(result.current.isLoading).toBe(false);
    expect(result.current.table).toBeUndefined();
  });

  it("invalidating with no id is a no-op, rather than a query key built from null", async () => {
    // `update` and `changeSchema` cast `tableId as string` to call the API, so
    // nothing stops a caller from invoking them (or `invalidate` itself)
    // before an id exists; this is what keeps that a no-op instead of a query
    // key built from `null`.
    const { result } = renderHook(() => useTable(null), { wrapper });

    await result.current.invalidate();

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("reads one table by id", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "t1", name: "Orders", columns: [] });
    const { result } = renderHook(() => useTable("t1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.table?.name).toBe("Orders");
  });

  it("updates a table and toasts on success", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "t1", name: "Orders", columns: [] });
    vi.mocked(apiClient.patch).mockResolvedValue({ id: "t1", name: "Renamed", columns: [] });
    const { result } = renderHook(() => useTable("t1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    result.current.update.mutate({ name: "Renamed" });

    await waitFor(() => expect(result.current.update.isSuccess).toBe(true));
    expect(toastSuccess).toHaveBeenCalled();
  });

  it("renames a table without a toast, leaving a refusal to the field", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "t1", name: "Orders", columns: [] });
    vi.mocked(apiClient.patch).mockResolvedValueOnce({ id: "t1", name: "Invoices", columns: [] });
    const { result } = renderHook(() => useTable("t1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await result.current.rename.mutateAsync("Invoices");
    expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1", { name: "Invoices" });

    vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(409, "Name taken"));
    await expect(result.current.rename.mutateAsync("Taken")).rejects.toThrow("Name taken");
    expect(toastSuccess).not.toHaveBeenCalled();
    expect(toastError).not.toHaveBeenCalled();
  });

  it("toasts a localized message when the update is refused", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "t1", name: "Orders", columns: [] });
    vi.mocked(apiClient.patch).mockRejectedValue(new ApiError(409, "Name taken"));
    const { result } = renderHook(() => useTable("t1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    result.current.update.mutate({ name: "Taken" });

    await waitFor(() => expect(result.current.update.isError).toBe(true));
    expect(toastError).toHaveBeenCalled();
  });

  it("changes the schema and invalidates schema versions on success, without a toast on failure path skipped", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      id: "t1",
      name: "Orders",
      columns: [],
      schema_version: 1,
    });
    vi.mocked(apiClient.put).mockResolvedValue({
      id: "t1",
      name: "Orders",
      columns: [],
      schema_version: 2,
    });
    const { result } = renderHook(() => useTable("t1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    result.current.changeSchema.mutate({ expected_version: 1, columns: [] });

    await waitFor(() => expect(result.current.changeSchema.isSuccess).toBe(true));
    expect(toastSuccess).toHaveBeenCalled();
  });

  it("does not toast a schema-change failure - the dialog shows it inline", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      id: "t1",
      name: "Orders",
      columns: [],
      schema_version: 1,
    });
    vi.mocked(apiClient.put).mockRejectedValue(new ApiError(422, "Invalid schema"));
    const { result } = renderHook(() => useTable("t1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    result.current.changeSchema.mutate({ expected_version: 1, columns: [] });

    await waitFor(() => expect(result.current.changeSchema.isError).toBe(true));
    expect(toastError).not.toHaveBeenCalled();
  });
});

describe("archiving and restoring a table", () => {
  it("archives the table and toasts on success", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "t1", archived_at: "2026-09-23" });
    const { result } = renderHook(() => useTable("t1"), { wrapper });

    await result.current.archive.mutateAsync();

    expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/archive");
    expect(toastSuccess).toHaveBeenCalledWith("Table archived");
  });

  it("leaves a refused archive to the dialog rather than a toast", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(409, "In use"));
    const { result } = renderHook(() => useTable("t1"), { wrapper });

    result.current.archive.mutate();

    await waitFor(() => expect(result.current.archive.isError).toBe(true));
    expect(toastError).not.toHaveBeenCalled();
  });

  it("restores the table and toasts on success", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "t1", archived_at: null });
    const { result } = renderHook(() => useTable("t1"), { wrapper });

    await result.current.unarchive.mutateAsync();

    expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/unarchive");
    expect(toastSuccess).toHaveBeenCalledWith("Table restored");
  });

  it("toasts a refused restore, such as a name taken since", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(409, "Another table is now named 'Orders'"),
    );
    const { result } = renderHook(() => useTable("t1"), { wrapper });

    result.current.unarchive.mutate();

    await waitFor(() => expect(result.current.unarchive.isError).toBe(true));
    expect(toastError).toHaveBeenCalledWith("Another table is now named 'Orders'");
  });
});

describe("what a table write refreshes", () => {
  const LIST = qk.tables.list({
    search: "",
    includeArchived: false,
    sort: "name",
    scope: null,
    skip: 0,
    limit: 50,
  });
  const UNDER_T1 = [
    qk.tables.records("t1", { skip: 0 }),
    qk.tables.views("t1"),
    qk.tables.schemaVersions("t1"),
  ];
  const OTHER_TABLE = qk.tables.records("t2", { skip: 0 });

  function seeded() {
    // `staleTime: Infinity` so a seeded entry never refetches on its own.
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity, enabled: false } },
    });
    for (const key of [LIST, qk.tables.detail("t1"), ...UNDER_T1, OTHER_TABLE]) {
      client.setQueryData(key, { seeded: true });
    }
    const withClient = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const invalidated = (key: readonly unknown[]) => client.getQueryState(key)?.isInvalidated;
    return { withClient, invalidated };
  }

  it("a rename or a sharing change refreshes the table and the catalog, not its records or views", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "t1", columns: [] });
    const { withClient, invalidated } = seeded();
    const { result } = renderHook(() => useTable("t1"), { wrapper: withClient });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    vi.mocked(apiClient.get).mockClear();

    await result.current.invalidate();

    // The table is on screen, so invalidating it refetches it at once.
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/tables/t1"));
    expect(invalidated(LIST)).toBe(true);
    for (const key of [...UNDER_T1, OTHER_TABLE]) expect(invalidated(key)).toBe(false);
  });

  it("a schema change also refreshes the table's records, views and schema versions", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({ id: "t1", columns: [], schema_version: 2 });
    const { withClient, invalidated } = seeded();
    const { result } = renderHook(() => useTable("t1"), { wrapper: withClient });

    await result.current.changeSchema.mutateAsync({ expected_version: 1, columns: [] });

    for (const key of UNDER_T1) expect(invalidated(key)).toBe(true);
    expect(invalidated(OTHER_TABLE)).toBe(false);
  });

  it.each(["archive", "unarchive"] as const)(
    "an %s refreshes the catalog and that table, not every table's records",
    async (action) => {
      vi.mocked(apiClient.get).mockResolvedValue({ id: "t1", columns: [] });
      vi.mocked(apiClient.post).mockResolvedValue({ id: "t1" });
      const { withClient, invalidated } = seeded();
      const { result } = renderHook(() => useTable("t1"), { wrapper: withClient });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      vi.mocked(apiClient.get).mockClear();

      await result.current[action].mutateAsync();

      // The table is on screen, so invalidating it refetches it at once.
      await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/tables/t1"));
      expect(invalidated(LIST)).toBe(true);
      for (const key of [...UNDER_T1, OTHER_TABLE]) expect(invalidated(key)).toBe(false);
    },
  );
});

describe("useAllTables", () => {
  it("keeps complete picker catalogs under the table-list invalidation prefix", async () => {
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [{ id: "t1", name: "First" }], total: 2 })
      .mockResolvedValueOnce({ items: [{ id: "t2", name: "Second" }], total: 2 });
    const { result } = renderHook(() => useAllTables(), { wrapper });
    await waitFor(() => expect(result.current.tables).toHaveLength(2));
    expect(qk.tables.catalog().slice(0, 2)).toEqual(qk.tables.lists());
  });

  it("does not fetch a picker that is not needed", () => {
    renderHook(() => useAllTables(false), { wrapper });
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("useTablePins", () => {
  const pinned = (ids: string[]) => ({ items: ids.map((id) => ({ id, name: id })) });

  it("pins after the others, unpins one in place, and reports a refusal", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(pinned(["a", "b"]));
    const { result } = renderHook(() => useTablePins(), { wrapper });
    await waitFor(() => expect(result.current.pinned).toHaveLength(2));
    expect(result.current.isPinned("a")).toBe(true);
    expect(result.current.isFull).toBe(false);

    vi.mocked(apiClient.put).mockResolvedValue(pinned(["a", "b", "c"]));
    result.current.pin("c");
    await waitFor(() => expect(result.current.isPinned("c")).toBe(true));
    expect(apiClient.put).toHaveBeenLastCalledWith("/tables/pins", { table_ids: ["a", "b", "c"] });

    vi.mocked(apiClient.put).mockResolvedValue(pinned(["a", "c"]));
    result.current.unpin("b");
    await waitFor(() => expect(result.current.isPinned("b")).toBe(false));
    expect(apiClient.put).toHaveBeenLastCalledWith("/tables/pins", { table_ids: ["a", "c"] });

    vi.mocked(apiClient.put).mockRejectedValue(new ApiError(404, "Table not found"));
    result.current.pin("gone");
    await waitFor(() => expect(toastError).toHaveBeenCalled());
  });

  it("applies two quick unpins one after the other, so neither restores the other", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(pinned(["a", "b"]));
    const { result } = renderHook(() => useTablePins(), { wrapper });
    await waitFor(() => expect(result.current.pinned).toHaveLength(2));

    vi.mocked(apiClient.put).mockImplementation(async (_url, body) =>
      pinned((body as { table_ids: string[] }).table_ids),
    );
    result.current.unpin("a");
    result.current.unpin("b");
    await waitFor(() => expect(result.current.pinned).toHaveLength(0));
    expect(vi.mocked(apiClient.put).mock.calls.map(([, body]) => body)).toEqual([
      { table_ids: ["b"] },
      { table_ids: [] },
    ]);
  });

  it("is full at the server's limit", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      pinned(Array.from({ length: 12 }, (_, index) => `t${index}`)),
    );
    const { result } = renderHook(() => useTablePins(), { wrapper });
    await waitFor(() => expect(result.current.isFull).toBe(true));
  });
});

describe("useTableTemplates", () => {
  it("reads the templates once", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [{ id: "note" }] });
    const { result } = renderHook(() => useTableTemplates(), { wrapper });
    await waitFor(() => expect(result.current.templates).toEqual([{ id: "note" }]));
    expect(apiClient.get).toHaveBeenCalledWith("/tables/templates");
  });
});
