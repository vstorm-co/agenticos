import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { useWaitingWorkflowQuestions } from "./use-waiting-workflow-questions";

const get = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api-client", () => ({ apiClient: { get } }));

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderHook(useWaitingWorkflowQuestions, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

it("uses the full waiting count and pages through the reader's steps", async () => {
  get
    .mockResolvedValueOnce({ total: 3, items: [{ node_run_id: "one" }, { node_run_id: "two" }] })
    .mockResolvedValueOnce({ total: 3, items: [{ node_run_id: "three" }] });

  const { result } = setup();
  expect(result.current.count).toBe(0);
  expect(result.current.items).toEqual([]);
  await waitFor(() => expect(result.current.count).toBe(3));
  expect(result.current.items.map((item) => item.node_run_id)).toEqual(["one", "two"]);
  expect(result.current.hasNextPage).toBe(true);
  await act(async () => void (await result.current.fetchNextPage()));
  await waitFor(() => expect(result.current.items).toHaveLength(3));
  expect(result.current.hasNextPage).toBe(false);

  for (const [index, skip] of ["0", "2"].entries()) {
    expect(get).toHaveBeenNthCalledWith(index + 1, "/workflow-runs/waiting-questions", {
      params: { skip },
      signal: expect.any(AbortSignal),
    });
  }
});

it("stops paging when the list drains before the next read", async () => {
  get.mockResolvedValueOnce({ total: 2, items: [] });
  const { result } = setup();
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(result.current.hasNextPage).toBe(false);
});
