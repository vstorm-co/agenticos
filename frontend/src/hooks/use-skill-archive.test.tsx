import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import {
  useArchivedSkillForks,
  useSkillArchive,
  useSkillArchiveImpact,
  useSkillForkArchive,
  useSkillForkUnarchive,
} from "./use-skill-archive";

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

it("reads what archiving a skill reaches only while its confirmation is open", async () => {
  const impact = { agents: [], hidden_agents: 0, sessions_cancelled: 1, checks_cancelled: 2 };
  vi.mocked(apiClient.get).mockResolvedValue(impact);
  const { result, rerender } = renderHook(({ open }) => useSkillArchiveImpact("s1", open), {
    wrapper,
    initialProps: { open: false },
  });
  expect(result.current).toEqual({ impact: null, current: false, failed: false });
  expect(apiClient.get).not.toHaveBeenCalled();

  rerender({ open: true });

  await waitFor(() => expect(result.current).toEqual({ impact, current: true, failed: false }));
  expect(apiClient.get).toHaveBeenCalledWith("/skills/s1/archive-impact");
});

it("says when what archiving reaches could not be read", async () => {
  vi.mocked(apiClient.get).mockRejectedValue(new Error("down"));
  const { result } = renderHook(() => useSkillArchiveImpact("s1", true), { wrapper });

  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.current).toBe(false);
});

it("archives and restores a skill, and says when either is refused", async () => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ id: "s1" })
    .mockResolvedValueOnce({ id: "s1" })
    .mockRejectedValueOnce(new Error("Skill not found"));
  const { result } = renderHook(() => useSkillArchive(), { wrapper });

  await act(() => result.current.archive.mutateAsync("s1"));
  await act(() => result.current.restore.mutateAsync("s1"));
  await act(() => result.current.archive.mutateAsync("s1").catch(() => undefined));

  expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/archive");
  expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/unarchive");
  expect(toast.success).toHaveBeenCalledWith("Skill archived");
  expect(toast.success).toHaveBeenCalledWith("Skill restored");
  expect(toast.error).toHaveBeenCalledWith("Skill not found");
});

it("archives a fork, and says when it is refused", async () => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ id: "f1" })
    .mockRejectedValueOnce(new Error("Fork not found"));
  const { result } = renderHook(() => useSkillForkArchive(), { wrapper });

  await act(() => result.current.mutateAsync({ skillId: "s1", forkId: "f1" }));
  await act(() =>
    result.current.mutateAsync({ skillId: "s1", forkId: "f1" }).catch(() => undefined),
  );

  expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/forks/f1/archive");
  expect(toast.success).toHaveBeenCalledWith("Fork archived");
  expect(toast.error).toHaveBeenCalledWith("Fork not found");
});

it("reads a skill's archived forks only once asked", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [{ id: "f1" }], total: 1 });
  const { result, rerender } = renderHook(({ open }) => useArchivedSkillForks("s1", open), {
    wrapper,
    initialProps: { open: false },
  });
  expect(result.current.forks).toEqual([]);
  expect(apiClient.get).not.toHaveBeenCalled();

  rerender({ open: true });

  await waitFor(() => expect(result.current.forks).toEqual([{ id: "f1" }]));
  expect(apiClient.get).toHaveBeenCalledWith("/skills/s1/forks?archived=true");
});

it("restores a fork, and says when it is refused", async () => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ id: "f1" })
    .mockRejectedValueOnce(new Error("This skill is archived. Restore it first"));
  const { result } = renderHook(() => useSkillForkUnarchive(), { wrapper });

  await act(() => result.current.mutateAsync({ skillId: "s1", forkId: "f1" }));
  await act(() =>
    result.current.mutateAsync({ skillId: "s1", forkId: "f1" }).catch(() => undefined),
  );

  expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/forks/f1/unarchive");
  expect(toast.success).toHaveBeenCalledWith("Fork restored");
  expect(toast.error).toHaveBeenCalledWith("This skill is archived. Restore it first");
});
