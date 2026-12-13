import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useBriefingPreferences, useYourDay } from "./use-your-day";

const calls = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), optedOut: false }));
const showError = vi.hoisted(() => vi.fn());
vi.mock("sonner", () => ({ toast: { error: showError } }));
vi.mock("@/lib/api-client", () => ({ apiClient: calls }));
vi.mock("./use-organizations", () => ({ useTenantId: () => "org" }));
vi.mock("@/stores", () => ({
  useAuthStore: (fn: (ctx: { user: { id: string; proactive_opt_out: boolean } }) => unknown) =>
    fn({ user: { id: "person", proactive_opt_out: calls.optedOut } }),
}));
function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

it("scopes the entry and writes a read receipt for just this edition", async () => {
  calls.get.mockResolvedValue({ read: false, generated_at: "time" });
  const view = renderHook(() => useYourDay(), { wrapper });
  await waitFor(() => expect(view.result.current.entry?.read).toBe(false));
  expect(calls.get).toHaveBeenCalledWith("/me/suggestions/your-day");
  await act(() => view.result.current.read.mutateAsync("2026-12-10T09:00:00+01:00"));
  expect(calls.post).toHaveBeenCalledWith(
    "/me/suggestions/your-day/read?generated_at=2026-12-10T09%3A00%3A00%2B01%3A00",
  );
  calls.optedOut = true;
  view.rerender();
  expect(view.result.current.entry).toBeNull();
  calls.optedOut = false;
});

it("revokes the cached day if a receipt fails and the next read denies access", async () => {
  showError.mockClear();
  calls.get.mockResolvedValueOnce({ read: false, generated_at: "time" }).mockResolvedValue(null);
  calls.post.mockRejectedValueOnce(new Error("offline"));
  const view = renderHook(() => useYourDay(), { wrapper });
  await waitFor(() => expect(view.result.current.entry?.read).toBe(false));
  act(() => view.result.current.read.mutate("time"));
  await waitFor(() => expect(view.result.current.read.isError).toBe(true));
  expect(showError).toHaveBeenCalledOnce();
  expect(view.result.current.entry).toBeNull();
});

it("keeps the previous settings if a table exclusion is refused", async () => {
  showError.mockClear();
  calls.get.mockResolvedValue({ agent_id: null, muted_table_ids: [] });
  calls.put.mockRejectedValueOnce(new Error("not available"));
  const view = renderHook(() => useBriefingPreferences(), { wrapper });
  await waitFor(() => expect(view.result.current.preferences?.muted_table_ids).toEqual([]));
  act(() => view.result.current.save.mutate({ tableId: "table", included: false }));
  await waitFor(() => expect(view.result.current.save.isError).toBe(true));
  expect(showError).toHaveBeenCalledOnce();
  expect(view.result.current.preferences?.muted_table_ids).toEqual([]);
});

it("changes a single table or agent without creating any external watch", async () => {
  calls.get.mockResolvedValue({ agent_id: null, muted_table_ids: [] });
  calls.put.mockResolvedValue({ agent_id: null, muted_table_ids: ["table"] });
  const view = renderHook(() => useBriefingPreferences(), { wrapper });
  await waitFor(() => expect(view.result.current.preferences?.muted_table_ids).toEqual([]));
  await act(() => view.result.current.save.mutateAsync({ tableId: "table", included: false }));
  expect(calls.put).toHaveBeenCalledWith("/me/suggestions/briefing-preferences/tables/table", {
    included: false,
  });
  await waitFor(() => expect(view.result.current.preferences?.muted_table_ids).toEqual(["table"]));
  await act(() => view.result.current.save.mutateAsync({ agentId: null }));
  expect(calls.put).toHaveBeenLastCalledWith("/me/suggestions/briefing-preferences/agent", {
    agent_id: null,
  });
});
