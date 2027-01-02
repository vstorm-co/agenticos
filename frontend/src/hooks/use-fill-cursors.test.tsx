import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { qk } from "@/lib/query-keys";
import type { ColumnDef, FillRead, FillStatus } from "@/types/tables";

import { CURSOR_DONE_MS, useFillCursors } from "./use-fill-cursors";

const answers = vi.hoisted(() => ({ fill: vi.fn() }));
vi.mock("@/lib/tables-api", () => ({ getFillStatus: answers.fill }));

const COLUMNS = [
  { id: "c1", fill: { agent_id: "a1" } },
  { id: "c2", fill: null },
] as unknown as ColumnDef[];

const status = (state: FillRead["state"], asking: string | null): FillStatus => ({
  fill: { state, agent_id: "a1", asking_record_id: asking } as FillRead,
});

function setup(first: FillStatus) {
  answers.fill.mockResolvedValue(first);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const view = renderHook(() => useFillCursors("t1", COLUMNS), { wrapper });
  const read = async (next: FillStatus) => {
    await act(async () => void client.setQueryData(qk.tables.fill("t1", "c1"), next));
  };
  return { ...view, read };
}

afterEach(() => vi.useRealTimers());

it("follows the cell being filled, stays between two, and leaves when it is done", async () => {
  const { result, read } = setup(status("running", "r1"));
  const on = (recordId: string, done = false) => ({ c1: { agentId: "a1", recordId, done } });
  await waitFor(() => expect(result.current).toEqual(on("r1")));
  expect(answers.fill).toHaveBeenCalledTimes(1);

  vi.useFakeTimers();
  await read(status("running", null));
  expect(result.current).toEqual(on("r1"));
  await read(status("running", "r2"));
  await act(async () => vi.advanceTimersByTimeAsync(10));
  expect(result.current).toEqual(on("r2"));
  await read(status("done", null));
  await act(async () => vi.advanceTimersByTimeAsync(10));
  expect(result.current).toEqual(on("r2", true));
  await act(async () => vi.advanceTimersByTimeAsync(CURSOR_DONE_MS));
  expect(result.current).toEqual({});
});

it("puts nobody in a column whose fill was over when the table opened", async () => {
  const { result } = setup(status("done", null));
  await waitFor(() => expect(answers.fill).toHaveBeenCalled());
  expect(result.current).toEqual({});
});
