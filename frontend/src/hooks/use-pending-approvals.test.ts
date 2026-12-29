import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { usePendingApprovals } from "./use-pending-approvals";

const state = vi.hoisted(() => ({
  allowed: true,
  permissions: { isLoaded: true, isLoading: false, error: null as Error | null },
  refetchPermissions: vi.fn(),
  get: vi.fn(),
  decidable: vi.fn(),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: () => state.allowed,
    ...state.permissions,
    refetch: state.refetchPermissions,
  }),
}));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: state.get } }));
vi.mock("@/lib/workflows/approvals-api", () => ({
  listDecidableWorkflowApprovals: state.decidable,
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return createElement(QueryClientProvider, { client }, children);
}

beforeEach(() => {
  state.allowed = true;
  state.permissions = { isLoaded: true, isLoading: false, error: null };
  state.refetchPermissions.mockReset();
  state.get.mockReset().mockResolvedValue({ items: [{ id: "t1" }], total: 3 });
  state.decidable.mockReset().mockResolvedValue({ items: [{ id: "s1" }], total: 60 });
});

it("counts what the server says waits on the reader, past the rows it lists", async () => {
  const { result } = renderHook(() => usePendingApprovals(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));

  expect(result.current.count).toBe(3 + 60);
  expect(result.current.toolsTotal).toBe(3);
  expect(result.current.decidesAll).toBe(true);
  expect(result.current.tools.map((call) => call.id)).toEqual(["t1"]);
  expect(result.current.steps.map((step) => step.id)).toEqual(["s1"]);
  expect(state.get).toHaveBeenCalledWith("/approvals", {
    params: { outside_live_calls: "true", limit: "5" },
  });
  expect(state.decidable).toHaveBeenCalledWith(5);
});

it("includes directly assigned workflow steps alongside personal tool calls for a member", async () => {
  state.allowed = false;
  const { result } = renderHook(() => usePendingApprovals(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));

  expect(result.current).toMatchObject({
    decidesAll: false,
    steps: [{ id: "s1" }],
    count: 63,
    error: null,
  });
  expect(result.current.tools.map((call) => call.id)).toEqual(["t1"]);
  await result.current.refetch();
  expect(state.get).toHaveBeenCalledTimes(2);
  expect(state.decidable).toHaveBeenCalledTimes(2);
  expect(state.refetchPermissions).not.toHaveBeenCalled();
});

it("knows nothing while the reader's permissions load, and says so", () => {
  state.allowed = false;
  state.permissions = { isLoaded: false, isLoading: true, error: null };
  const { result } = renderHook(() => usePendingApprovals(), { wrapper });
  expect(result.current).toMatchObject({ count: 0, isLoading: true });
});

it("reports permissions that failed to load, and reads them again on a retry", async () => {
  const refused = new Error("offline");
  state.allowed = false;
  state.permissions = { isLoaded: false, isLoading: false, error: refused };
  const { result } = renderHook(() => usePendingApprovals(), { wrapper });
  expect(result.current.error).toBe(refused);
  await result.current.refetch();
  expect(state.refetchPermissions).toHaveBeenCalledOnce();
  expect(state.get).not.toHaveBeenCalled();
});

it("reports a queue that failed to load, and reads both again on a retry", async () => {
  const failed = new Error("offline");
  state.decidable.mockRejectedValue(failed);
  const { result } = renderHook(() => usePendingApprovals(), { wrapper });
  await waitFor(() => expect(result.current.error).toBe(failed));

  await result.current.refetch();
  expect(state.get).toHaveBeenCalledTimes(2);
  expect(state.decidable).toHaveBeenCalledTimes(2);
});

it("reuses both approval queues across mounts without a second loading state", async () => {
  state.get.mockResolvedValue({ items: [], total: 2 });
  state.decidable.mockResolvedValue({ items: [], total: 1 });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const shared = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
  const first = renderHook(() => usePendingApprovals(), { wrapper: shared });
  await waitFor(() => expect(first.result.current.count).toBe(3));
  first.unmount();
  const second = renderHook(() => usePendingApprovals(), { wrapper: shared });
  expect(second.result.current.isLoading).toBe(false);
  expect(second.result.current.count).toBe(3);
  expect(state.get).toHaveBeenCalledOnce();
  expect(state.decidable).toHaveBeenCalledOnce();
  second.unmount();
  client.clear();
});
