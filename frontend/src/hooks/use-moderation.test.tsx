import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useAiProcessing,
  useBlockedIds,
  useConsentToAiProcessing,
  useContentReports,
  useDecideReport,
  useReportMessage,
  useUnblockMember,
} from "./use-moderation";
import * as api from "@/lib/moderation-api";
import { qk } from "@/lib/query-keys";

vi.mock("@/lib/moderation-api", () => ({
  reportMessage: vi.fn(),
  listContentReports: vi.fn(),
  dismissContentReport: vi.fn(),
  removeReportedContent: vi.fn(),
  listBlockedMembers: vi.fn(),
  unblockMember: vi.fn(),
  readAiProcessing: vi.fn(),
  consentToAiProcessing: vi.fn(),
}));
const tenant = vi.hoisted(() => ({ id: "org-1" as string | null }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => tenant.id }));

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
  tenant.id = "org-1";
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});

describe("the moderation hooks", () => {
  it("offers a manual retry after a stalled consent read even with automatic retries enabled", async () => {
    client.setDefaultOptions({ queries: { retry: 2, retryDelay: 1 } });
    vi.mocked(api.readAiProcessing).mockRejectedValueOnce(
      new DOMException("Timed out", "TimeoutError"),
    );
    const { result } = renderHook(() => useAiProcessing(true), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(api.readAiProcessing).toHaveBeenCalledTimes(1);
    expect(result.current.data).toBeUndefined();
  });

  it("refreshes the block list only when a report blocked its author", async () => {
    const invalidate = vi.spyOn(client, "invalidateQueries");
    vi.mocked(api.reportMessage).mockResolvedValueOnce({ id: "r-1", blocked_author: false });
    const { result } = renderHook(() => useReportMessage("c-1", "m-1"), { wrapper });
    const body = { reason: "spam" as const, note: null, block_author: false };
    await act(() => result.current.mutateAsync(body));
    expect(api.reportMessage).toHaveBeenCalledWith("c-1", "m-1", body);
    expect(invalidate).not.toHaveBeenCalled();

    vi.mocked(api.reportMessage).mockResolvedValueOnce({ id: "r-2", blocked_author: true });
    await act(() => result.current.mutateAsync({ ...body, block_author: true }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: qk.moderation.blocks("org-1") });
  });

  it("reads reports only when allowed, and settles them after a decision", async () => {
    vi.mocked(api.listContentReports).mockResolvedValue({ items: [], total: 0 });
    renderHook(() => useContentReports("open", false), { wrapper });
    expect(api.listContentReports).not.toHaveBeenCalled();
    const { result } = renderHook(() => useContentReports("open", true), { wrapper });
    await waitFor(() => expect(result.current.data?.pages).toEqual([{ items: [], total: 0 }]));
    expect(api.listContentReports).toHaveBeenCalledWith("open", 0);
    expect(result.current.hasNextPage).toBe(false);

    const invalidate = vi.spyOn(client, "invalidateQueries");
    vi.mocked(api.dismissContentReport).mockResolvedValue({} as never);
    vi.mocked(api.removeReportedContent).mockResolvedValue({} as never);
    const decide = renderHook(() => useDecideReport(), { wrapper }).result;
    await act(() => decide.current.dismiss.mutateAsync("r-1"));
    await act(() => decide.current.remove.mutateAsync("r-2"));
    expect(api.removeReportedContent).toHaveBeenCalledWith("r-2", expect.anything());
    expect(invalidate).toHaveBeenCalledTimes(2);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: qk.moderation.allReports("org-1") });
  });

  it("answers the blocked ids, and nothing before an organization is known", async () => {
    vi.mocked(api.listBlockedMembers).mockResolvedValue([
      {
        user_id: "u-2",
        name: "Anna",
        has_avatar: false,
        avatar_color: null,
        email: "a@x.io",
        blocked_at: "2026-12-09",
      },
    ]);
    tenant.id = null;
    const none = renderHook(() => useBlockedIds(), { wrapper }).result;
    expect(none.current.size).toBe(0);
    expect(api.listBlockedMembers).not.toHaveBeenCalled();

    tenant.id = "org-1";
    const { result } = renderHook(() => useBlockedIds(), { wrapper });
    await waitFor(() => expect(result.current.has("u-2")).toBe(true));

    const invalidate = vi.spyOn(client, "invalidateQueries");
    vi.mocked(api.unblockMember).mockResolvedValue(undefined);
    const unblock = renderHook(() => useUnblockMember(), { wrapper }).result;
    await act(() => unblock.current.mutateAsync("u-2"));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: qk.moderation.blocks("org-1") });
  });

  it("stores the consent the server answers with", async () => {
    const before = { consented_at: null, providers: [] };
    const after = { consented_at: "2026-12-09T10:00:00Z", providers: [] };
    vi.mocked(api.readAiProcessing).mockResolvedValue(before);
    vi.mocked(api.consentToAiProcessing).mockResolvedValue(after);
    renderHook(() => useAiProcessing(false), { wrapper });
    expect(api.readAiProcessing).not.toHaveBeenCalled();
    const read = renderHook(() => useAiProcessing(true), { wrapper }).result;
    await waitFor(() => expect(read.current.data).toEqual(before));

    const consent = renderHook(() => useConsentToAiProcessing(), { wrapper }).result;
    await act(() => consent.current.mutateAsync());
    expect(client.getQueryData(qk.moderation.aiProcessing("org-1"))).toEqual(after);
  });
});
