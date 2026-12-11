import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { useArchiveImpact, useArchiveStops } from "./use-agent-archive";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => vi.clearAllMocks());

it("reads the impact only for an agent being archived", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ counts: {}, items: [], others_watches: 0 });
  const { result, rerender } = renderHook(({ id }) => useArchiveImpact(id), {
    wrapper,
    initialProps: { id: null as string | null },
  });
  expect(apiClient.get).not.toHaveBeenCalled();
  rerender({ id: "a1" });
  await waitFor(() =>
    expect(result.current.impact).toEqual({ counts: {}, items: [], others_watches: 0 }),
  );
  expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/archive-impact");
  expect(result.current.current).toBe(true);
  expect(result.current.failed).toBe(false);
});

it("reports a failed impact read, and no current answer", async () => {
  vi.mocked(apiClient.get).mockRejectedValue(new Error("down"));
  const { result } = renderHook(() => useArchiveImpact("a1"), { wrapper });

  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.current).toBe(false);
});

it("turns items on and says when some were refused", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({
    items: [],
    total: 0,
    others_watches: 2,
    hidden_tasks: 1,
  });
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ items: [{ kind: "embed", id: "e1", enabled: true, reason: null }] })
    .mockResolvedValueOnce({
      items: [{ kind: "routine", id: "r1", enabled: false, reason: "Review sources" }],
    })
    .mockRejectedValueOnce(new Error("Restore the agent first"));
  const { result } = renderHook(() => useArchiveStops("a1", true), { wrapper });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/archive-stops"));
  expect(result.current.stops).toEqual([]);
  await waitFor(() => expect(result.current.othersWatches).toBe(2));
  expect(result.current.hiddenTasks).toBe(1);

  await act(() => result.current.turnOn.mutateAsync(null));
  await act(() => result.current.turnOn.mutateAsync(["r1"]));
  await act(() => result.current.turnOn.mutateAsync(null).catch(() => undefined));

  expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/archive-stops/enable", { ids: ["r1"] });
  expect(toast.success).toHaveBeenCalledWith("Turned back on");
  expect(toast.warning).toHaveBeenCalledWith("1 item could not be turned on");
  expect(toast.error).toHaveBeenCalledWith("Restore the agent first");
});
