import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  createRecordComment: vi.fn(),
  deleteRecordComment: vi.fn(),
  dismissRecordCommentAnswer: vi.fn(),
  getRecordLinkedFrom: vi.fn(),
  listRecordCommentAnswers: vi.fn(),
  listRecordComments: vi.fn(),
  postRecordCommentAnswer: vi.fn(),
  listRecordRevisions: vi.fn(),
  restoreRecordRevision: vi.fn(),
  updateRecordComment: vi.fn(),
}));
vi.mock("@/lib/tables-api", () => api);
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));

import { useRecordCommentAnswers, useRecordComments, useRecordRevisions } from "./use-record-page";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
  api.listRecordRevisions.mockResolvedValue({ items: [] });
  api.listRecordComments.mockResolvedValue({ items: [] });
  api.listRecordCommentAnswers.mockResolvedValue({ items: [] });
});

// A write the server refuses says why, whichever of the record's panels made it.
describe("a refused write on a record's page", () => {
  it("says why a restore was refused", async () => {
    api.restoreRecordRevision.mockRejectedValue(new Error("The column changed type"));
    const { result } = renderHook(() => useRecordRevisions("t-1", "r-1"), { wrapper });

    await act(async () => {
      await result.current.restore.mutateAsync({ revision: 2, expected: 5 }).catch(() => {});
    });
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("The column changed type"));
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("says why a comment was refused", async () => {
    api.createRecordComment.mockRejectedValue(new Error("Too long"));
    const { result } = renderHook(() => useRecordComments("t-1", "r-1"), { wrapper });

    await act(async () => {
      await result.current.create.mutateAsync({ body: "Hi" }).catch(() => {});
    });
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Too long"));
  });

  it("says why posting an agent's answer was refused", async () => {
    api.postRecordCommentAnswer.mockRejectedValue(new Error("Already answered"));
    const { result } = renderHook(() => useRecordCommentAnswers("t-1", "r-1"), { wrapper });

    await act(async () => {
      await result.current.post.mutateAsync("req-1").catch(() => {});
    });
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Already answered"));
  });
});
