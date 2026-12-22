import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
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
