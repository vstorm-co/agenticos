import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { useKBArchive, useKBArchiveImpact, useKBCanRestore } from "./use-kb-archive";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => vi.clearAllMocks());

it("reads who a knowledge base reaches only while its confirmation is open", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ agents: [], hidden_agents: 1 });
  const { result, rerender } = renderHook(({ open }) => useKBArchiveImpact("kb1", open), {
    wrapper,
    initialProps: { open: false },
  });
  expect(result.current.impact).toBeNull();
  expect(apiClient.get).not.toHaveBeenCalled();

  rerender({ open: true });

  await waitFor(() => expect(result.current.impact).toEqual({ agents: [], hidden_agents: 1 }));
  expect(apiClient.get).toHaveBeenCalledWith("/kb/kb1/archive-impact");
  await waitFor(() => expect(result.current.current).toBe(true));
  expect(result.current.failed).toBe(false);
});

it("says when who a knowledge base reaches could not be read", async () => {
  vi.mocked(apiClient.get).mockRejectedValue(new Error("down"));
  const { result } = renderHook(() => useKBArchiveImpact("kb1", true), { wrapper });

  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.current).toBe(false);
});

it.each([
  [true, true],
  [false, false],
])("offers a restore to whoever may write to the base (%s)", async (canEdit, expected) => {
  vi.mocked(apiClient.get).mockResolvedValue({ id: "kb1", can_edit: canEdit });
  const { result } = renderHook(() => useKBCanRestore("kb1"), { wrapper });

  await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/kb/kb1"));
  await waitFor(() => expect(result.current).toBe(expected));
});

it("archives and restores, and says when either is refused", async () => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ id: "kb1" })
    .mockResolvedValueOnce({ id: "kb1" })
    .mockRejectedValueOnce(new Error("Cannot archive the default knowledge base"));
  const { result } = renderHook(() => useKBArchive(), { wrapper });

  await act(() => result.current.archive.mutateAsync("kb1"));
  await act(() => result.current.restore.mutateAsync("kb1"));
  await act(() => result.current.archive.mutateAsync("kb1").catch(() => undefined));

  expect(apiClient.post).toHaveBeenCalledWith("/kb/kb1/archive");
  expect(apiClient.post).toHaveBeenCalledWith("/kb/kb1/unarchive");
  expect(toast.success).toHaveBeenCalledWith("Knowledge base archived");
  expect(toast.success).toHaveBeenCalledWith("Knowledge base restored");
  expect(toast.error).toHaveBeenCalledWith("Cannot archive the default knowledge base");
});
