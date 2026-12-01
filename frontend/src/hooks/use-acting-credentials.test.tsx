import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useActingCredentials, useRevokeActingCredentials } from "./use-acting-credentials";

const get = vi.fn();
const post = vi.fn();

vi.mock("@/lib/api-client", () => ({
  apiClient: {
    get: (...args: unknown[]) => get(...args),
    post: (...args: unknown[]) => post(...args),
  },
}));

function wrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => vi.clearAllMocks());

describe("what acts as the signed-in person", () => {
  it("is read across every organization, from one address", async () => {
    get.mockResolvedValue({ items: [], total: 0 });
    const client = new QueryClient();

    const { result } = renderHook(() => useActingCredentials(), { wrapper: wrapper(client) });

    await waitFor(() => expect(result.current.data).toEqual({ items: [], total: 0 }));
    expect(get).toHaveBeenCalledWith("/users/me/credentials");
  });

  it("is not read until asked", () => {
    renderHook(() => useActingCredentials(false), { wrapper: wrapper(new QueryClient()) });

    expect(get).not.toHaveBeenCalled();
  });

  it("is revoked at once, and every cached read is refreshed after", async () => {
    post.mockResolvedValue({
      api_keys: 1,
      connected_apps: 0,
      chat_accounts: 0,
      routine_secrets: 0,
    });
    const client = new QueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    const { result } = renderHook(() => useRevokeActingCredentials(), {
      wrapper: wrapper(client),
    });
    await result.current.mutateAsync();

    expect(post).toHaveBeenCalledWith("/users/me/credentials/revoke");
    expect(invalidate).toHaveBeenCalledWith();
  });
});
