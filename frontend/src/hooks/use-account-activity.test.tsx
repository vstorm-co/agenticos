import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useMemberAccountActivity, useSecurityActivity } from "./use-account-activity";
import { useOrgStore } from "@/stores/org-store";

const get = vi.fn();

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: (...args: unknown[]) => get(...args) },
}));

function wrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => vi.clearAllMocks());

describe("account activity", () => {
  it("reads the person's own, the most recent first", async () => {
    get.mockResolvedValue({ items: [], total: 0 });

    const { result } = renderHook(() => useSecurityActivity(), {
      wrapper: wrapper(new QueryClient()),
    });

    await waitFor(() => expect(result.current.data).toEqual({ items: [], total: 0 }));
    expect(get).toHaveBeenCalledWith("/users/me/security-activity?limit=20");
  });

  it("reads the members' from the organization's trail", async () => {
    get.mockResolvedValue({ items: [], total: 0 });
    useOrgStore.setState({ activeOrgId: "another-organization" });

    const { result } = renderHook(() => useMemberAccountActivity("o1"), {
      wrapper: wrapper(new QueryClient()),
    });

    await waitFor(() => expect(result.current.data).toEqual({ items: [], total: 0 }));
    expect(get).toHaveBeenCalledWith("/audit/member-accounts?limit=20", {
      headers: { "X-Organization-Id": "o1" },
    });
  });

  it("reads just the selected account with the same organization scope", async () => {
    get.mockResolvedValue({ items: [], total: 0 });

    const { result } = renderHook(() => useMemberAccountActivity("o1", "u2"), {
      wrapper: wrapper(new QueryClient()),
    });

    await waitFor(() => expect(result.current.data).toEqual({ items: [], total: 0 }));
    expect(get).toHaveBeenCalledWith("/audit/member-accounts/u2?limit=20", {
      headers: { "X-Organization-Id": "o1" },
    });
  });
});
