import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import {
  useAgentArchivedConnections,
  useArchivedMcpConnections,
  useMcpConnectionArchive,
  useMcpConnectionArchiveImpact,
} from "./use-mcp-connection-archive";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => vi.clearAllMocks());

it("lists archived connections, and reads nothing for a scope it may not manage", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({
    items: [{ id: "c1", archived_at: "2026-12-01T00:00:00Z" }],
  });
  const off = renderHook(() => useArchivedMcpConnections("organization", false), { wrapper });
  expect(off.result.current.connections).toEqual([]);
  expect(off.result.current.isLoading).toBe(false);
  expect(apiClient.get).not.toHaveBeenCalled();

  const { result } = renderHook(() => useArchivedMcpConnections("personal"), { wrapper });

  await waitFor(() => expect(result.current.connections).toHaveLength(1));
  expect(apiClient.get).toHaveBeenCalledWith("/me/mcp-connections?include_archived=true");
});

it("reads an agent's archived connections only when asked to", async () => {
  const skipped = [{ id: "c1", name: "Wiki", archived_at: "2026-12-01T00:00:00Z" }];
  vi.mocked(apiClient.get).mockResolvedValue(skipped);
  const off = renderHook(() => useAgentArchivedConnections("a1", false), { wrapper });
  expect(off.result.current).toEqual([]);
  expect(apiClient.get).not.toHaveBeenCalled();

  const { result } = renderHook(() => useAgentArchivedConnections("a1", true), { wrapper });

  await waitFor(() => expect(result.current).toEqual(skipped));
  expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/archived-connections");
});

it("reads what archiving reaches only while its confirmation is open", async () => {
  const impact = { agents: [], hidden_agents: 0, routines: 1, watches: 2, workflows: 0 };
  vi.mocked(apiClient.get).mockResolvedValue(impact);
  const { result, rerender } = renderHook(
    ({ open }) => useMcpConnectionArchiveImpact("organization", "c1", open),
    { wrapper, initialProps: { open: false } },
  );
  expect(result.current).toEqual({ impact: null, current: false, failed: false });
  expect(apiClient.get).not.toHaveBeenCalled();

  rerender({ open: true });

  await waitFor(() => expect(result.current).toEqual({ impact, current: true, failed: false }));
  expect(apiClient.get).toHaveBeenCalledWith("/mcp-connections/c1/archive-impact");
});

it("archives, restores and deletes, and says when a restored connection needs connecting", async () => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ id: "c1" })
    .mockResolvedValueOnce({ id: "c1", needs_reconnect: false })
    .mockResolvedValueOnce({ id: "c1", needs_reconnect: true });
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  const { result } = renderHook(() => useMcpConnectionArchive("personal"), { wrapper });

  await act(() => result.current.archive.mutateAsync("c1"));
  await act(() => result.current.restore.mutateAsync("c1"));
  await act(() => result.current.restore.mutateAsync("c1"));
  await act(() => result.current.remove.mutateAsync("c1"));

  expect(toast.success).toHaveBeenCalledWith("Connection archived");
  expect(toast.success).toHaveBeenCalledWith("Connection restored");
  expect(toast.warning).toHaveBeenCalledWith(
    "Connection restored, but it could not be reached. Connect it again before an agent uses it.",
  );
  expect(toast.success).toHaveBeenCalledWith("Connection deleted");
});

it("says when what archiving reaches could not be read", async () => {
  vi.mocked(apiClient.get).mockRejectedValue(new Error("down"));
  const { result } = renderHook(() => useMcpConnectionArchiveImpact("personal", "c1", true), {
    wrapper,
  });

  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.current).toBe(false);
});

it("says why an archive is refused", async () => {
  vi.mocked(apiClient.post).mockRejectedValue(new Error("Connection not found"));
  const { result } = renderHook(() => useMcpConnectionArchive("organization"), { wrapper });

  await act(() => result.current.archive.mutateAsync("c1").catch(() => undefined));

  expect(toast.error).toHaveBeenCalledWith("Connection not found");
});
