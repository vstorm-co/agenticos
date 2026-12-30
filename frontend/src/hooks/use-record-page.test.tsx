import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  createRecordComment: vi.fn(),
  deleteRecordComment: vi.fn(),
  dismissRecordCommentAnswer: vi.fn(),
  getRecord: vi.fn(),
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

import {
  useChangedRecords,
  useRecordCommentAnswers,
  useRecordComments,
  useRecordRevisions,
  useUndoRecordChanges,
} from "./use-record-page";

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

describe("the changes one turn made to a record", () => {
  it("reads on until it has the first of them", async () => {
    api.listRecordRevisions
      .mockResolvedValueOnce({ items: [{ revision: 5 }, { revision: 4 }], has_more: true })
      .mockResolvedValueOnce({ items: [{ revision: 3 }, { revision: 2 }], has_more: true });
    api.getRecord.mockResolvedValue({ id: "r-1", revision: 6 });
    const changes = [{ id: "r-1", from: 3, to: 5 }];
    const { result } = renderHook(() => useChangedRecords("t-1", changes), { wrapper });

    await waitFor(() =>
      expect(result.current.items[0]?.revisions.map((item) => item.revision)).toEqual([5, 4, 3]),
    );
    expect(api.listRecordRevisions.mock.calls.map((call) => call[2])).toEqual([1, 3]);
  });

  it("says why they could not be undone", async () => {
    api.restoreRecordRevision.mockRejectedValue(new Error("Changed since"));
    const { result } = renderHook(() => useUndoRecordChanges("t-1"), { wrapper });

    await act(async () => {
      await result.current.mutateAsync([{ id: "r-1", from: 3, to: 5 }]).catch(() => {});
    });
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Changed since"));
    expect(api.restoreRecordRevision).toHaveBeenCalledWith("t-1", "r-1", 2, 5);
  });
});
