import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { useClearMyStatus, useSetMyStatus } from "./use-my-status";
import type { PersonPresence } from "@/lib/presence-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";

const http = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

const ME: User = { id: "me", email: "me@example.com", is_active: true, created_at: "2026-01-01" };
const AVAILABLE: PersonPresence = { user_id: "me", state: "available" };
const FOCUS: PersonPresence = {
  user_id: "me",
  state: "focus",
  until: "2026-12-09T17:00:00Z",
  text: null,
};

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const mine = () => qk.presence.person("org-1", "me", "me");

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ sessionOwnerId: "me", user: ME });
  client.setQueryData(mine(), AVAILABLE);
});

describe("useSetMyStatus", () => {
  it("shows the new status on my own face at once, and asks again afterwards", async () => {
    http.put.mockResolvedValue(FOCUS);
    const { result } = renderHook(() => useSetMyStatus("me"), { wrapper });

    await act(() => result.current.mutateAsync({ state: "focus", until: FOCUS.until, text: null }));

    expect(http.put).toHaveBeenCalledWith("/me/status", {
      state: "focus",
      until: "2026-12-09T17:00:00Z",
      text: null,
    });
    expect(client.getQueryData(mine())).toEqual(FOCUS);
    // Without Redis no change event arrives, so the face cannot wait for one.
    await waitFor(() => expect(client.getQueryState(mine())?.isInvalidated).toBe(true));
  });
});

describe("useClearMyStatus", () => {
  it("clears the status and asks again what my face should show", async () => {
    client.setQueryData(mine(), FOCUS);
    http.delete.mockResolvedValue(undefined);
    const { result } = renderHook(() => useClearMyStatus("me"), { wrapper });

    await act(() => result.current.mutateAsync());

    expect(http.delete).toHaveBeenCalledWith("/me/status");
    await waitFor(() => expect(client.getQueryState(mine())?.isInvalidated).toBe(true));
  });
});
