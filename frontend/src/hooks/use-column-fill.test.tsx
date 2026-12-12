import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { qk } from "@/lib/query-keys";
import { getFillStatus, startFill, stopFill } from "@/lib/tables-api";
import type { FillRead } from "@/types/tables";

import { useColumnFill, useFillControls, useFillEstimate } from "./use-column-fill";

vi.mock("@/lib/tables-api", () => ({
  getFillStatus: vi.fn(),
  startFill: vi.fn(),
  stopFill: vi.fn(),
}));

function fill(overrides: Partial<FillRead> = {}): FillRead {
  return {
    id: "f1",
    column_id: "c1",
    agent_id: "a1",
    runs_as_user_id: "u1",
    started_by: "u1",
    trigger: "manual",
    refill: false,
    state: "running",
    stop_reason: null,
    total: 4,
    filled: 0,
    review: 0,
    failed: 0,
    skipped: 0,
    queued: 4,
    cost_usd: "0",
    created_at: "2026-12-09T10:00:00Z",
    finished_at: null,
    ...overrides,
  };
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

afterEach(() => vi.clearAllMocks());

describe("useColumnFill", () => {
  it("refreshes the table's records when a reading finds more cells written", async () => {
    const { client, wrapper } = setup();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    vi.mocked(getFillStatus).mockResolvedValueOnce({ fill: fill() });
    const { result } = renderHook(() => useColumnFill("t1", "c1"), { wrapper });
    await waitFor(() => expect(result.current.data?.fill?.filled).toBe(0));
    // The first reading has nothing to compare with: the grid already shows the table.
    expect(invalidate).not.toHaveBeenCalled();

    vi.mocked(getFillStatus).mockResolvedValueOnce({ fill: fill({ filled: 2, review: 1 }) });
    await act(() => result.current.refetch());
    expect(invalidate).toHaveBeenCalledWith({ queryKey: qk.tables.recordsAll("t1") });

    invalidate.mockClear();
    vi.mocked(getFillStatus).mockResolvedValueOnce({ fill: fill({ filled: 2, review: 1 }) });
    await act(() => result.current.refetch());
    expect(invalidate).not.toHaveBeenCalled();
  });

  it("counts a column never filled as nothing written", async () => {
    const { client, wrapper } = setup();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    vi.mocked(getFillStatus).mockResolvedValue({ fill: null });
    const { result } = renderHook(() => useColumnFill("t1", "c1"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await act(() => result.current.refetch());
    expect(invalidate).not.toHaveBeenCalled();
  });
});

describe("useFillEstimate", () => {
  it("asks for a dry run and keeps only the estimate", async () => {
    const { wrapper } = setup();
    const estimate = { cells: 3, more: 0, per_cell_usd: "0.01", total_usd: "0.03", basis: "agent" };
    vi.mocked(startFill).mockResolvedValue({
      estimate: { ...estimate, basis: "agent" },
      fill: null,
    });
    const { result } = renderHook(() => useFillEstimate("t1", "c1", { refill: true, rest: true }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.data).toEqual(estimate));
    expect(startFill).toHaveBeenCalledWith("t1", "c1", { dry_run: true, refill: true, rest: true });
  });

  it("asks nothing while disabled", () => {
    const { wrapper } = setup();
    renderHook(() => useFillEstimate("t1", "c1", { refill: false, rest: false }, false), {
      wrapper,
    });
    expect(startFill).not.toHaveBeenCalled();
  });
});

describe("useFillControls", () => {
  it("keeps the fill a start or a stop answers with", async () => {
    const { client, wrapper } = setup();
    const { result } = renderHook(() => useFillControls("t1", "c1"), { wrapper });
    const estimate = {
      cells: 4,
      more: 0,
      per_cell_usd: null,
      total_usd: null,
      basis: "none" as const,
    };

    vi.mocked(startFill).mockResolvedValueOnce({ estimate, fill: fill() });
    await act(() => result.current.start.mutateAsync({ refill: false, rest: false }));
    expect(startFill).toHaveBeenCalledWith("t1", "c1", { refill: false, rest: false });
    expect(client.getQueryData(qk.tables.fill("t1", "c1"))).toEqual({ fill: fill() });

    // Nothing to fill: the server starts nothing, and the last fill stands.
    vi.mocked(startFill).mockResolvedValueOnce({ estimate, fill: null });
    await act(() => result.current.start.mutateAsync({ refill: true, rest: false }));
    expect(client.getQueryData(qk.tables.fill("t1", "c1"))).toEqual({ fill: fill() });

    const stopped = fill({ state: "stopped", stop_reason: "asked" });
    vi.mocked(stopFill).mockResolvedValueOnce(stopped);
    await act(() => result.current.stop.mutateAsync());
    expect(client.getQueryData(qk.tables.fill("t1", "c1"))).toEqual({ fill: stopped });
  });
});
