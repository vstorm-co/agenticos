import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { renameGroup, type GroupingDraft } from "@/lib/editions";
import { useGroupingDraft } from "./use-editions";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
}

// The dialogs' flows through this hook are in `editions-bar.integration.test.tsx`.
it("saves nothing that was not previewed", async () => {
  const { result } = renderHook(() => useGroupingDraft("kb-1", { groups: [], takenOut: [] }), {
    wrapper,
  });
  await act(async () => expect(await result.current.save()).toBe(false));
  expect(apiClient.post).not.toHaveBeenCalled();
});

describe("an answer that comes after another edit", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  const draft: GroupingDraft = {
    groups: [{ key: "g", id: "g", name: "Rules", files: [] }],
    takenOut: [],
  };
  const answer = (token: string) => ({
    preview_token: token,
    groups: [],
    unmatched: [],
    totals: {},
  });

  it.each(["answered", "refused"])("is not taken for one about it when %s", async (how) => {
    let settle: () => void = () => {};
    vi.mocked(apiClient.post)
      .mockImplementationOnce(
        () =>
          new Promise((resolve, reject) => {
            settle = () => (how === "refused" ? reject(new Error("late")) : resolve(answer("old")));
          }),
      )
      .mockResolvedValueOnce(answer("new"));
    const { result } = renderHook(() => useGroupingDraft("kb-1", draft), { wrapper });
    await act(() => vi.advanceTimersByTimeAsync(300));
    act(() => result.current.edit((from) => renameGroup(from, "g", "House rules")));
    await act(async () => settle());
    expect(result.current).toMatchObject({ checking: true, preview: null, error: null });

    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(result.current).toMatchObject({ checking: false, current: true });
    expect(result.current.preview?.preview_token).toBe("new");
  });
});
