import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useActingCredentials,
  useAfterPasswordChange,
  useDismissCredentialReview,
  useRevokeActingCredentials,
} from "./use-acting-credentials";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";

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

const REVIEWING = {
  id: "u1",
  email: "ada@example.com",
  credential_review_at: "2026-12-14T10:00:00Z",
} as User;

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: null });
});

describe("what acts as the signed-in person", () => {
  it("is read across every organization, from one address", async () => {
    get.mockResolvedValue({ items: [], total: 0 });
    const client = new QueryClient();

    const { result } = renderHook(() => useActingCredentials(), { wrapper: wrapper(client) });

    await waitFor(() => expect(result.current.data).toEqual({ items: [], total: 0 }));
    expect(get).toHaveBeenCalledWith("/users/me/credentials");
  });

  it("is read again on mount when asked for fresh, however recent the cache", async () => {
    get.mockResolvedValue({ items: [], total: 0 });
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: 300_000 } } });
    client.setQueryData(qk.actingCredentials.all(), { items: [], total: 0 });

    const { result } = renderHook(() => useActingCredentials(true, { fresh: true }), {
      wrapper: wrapper(client),
    });

    await waitFor(() => expect(result.current.isFetchedAfterMount).toBe(true));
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

describe("the review a password change left open", () => {
  it("closes when the person keeps what acts as them", async () => {
    useAuthStore.setState({ user: REVIEWING });
    post.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDismissCredentialReview(), {
      wrapper: wrapper(new QueryClient()),
    });
    await result.current.mutateAsync();

    expect(post).toHaveBeenCalledWith("/users/me/credentials/review/dismiss");
    expect(useAuthStore.getState().user?.credential_review_at).toBeNull();
  });

  it("closes when everything is revoked", async () => {
    useAuthStore.setState({ user: REVIEWING });
    post.mockResolvedValue({ api_keys: 1 });

    const { result } = renderHook(() => useRevokeActingCredentials(), {
      wrapper: wrapper(new QueryClient()),
    });
    await result.current.mutateAsync();

    expect(useAuthStore.getState().user?.credential_review_at).toBeNull();
  });

  it("leaves a signed-out store as it is", async () => {
    post.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDismissCredentialReview(), {
      wrapper: wrapper(new QueryClient()),
    });
    await result.current.mutateAsync();

    expect(useAuthStore.getState().user).toBeNull();
  });
});

describe("after the person changed their password", () => {
  it("drops every cached read and closes the review when the change revoked", async () => {
    useAuthStore.setState({ user: REVIEWING });
    const client = new QueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    const { result } = renderHook(() => useAfterPasswordChange(), { wrapper: wrapper(client) });
    await result.current(true);

    expect(invalidate).toHaveBeenCalledWith();
    expect(get).not.toHaveBeenCalled();
    expect(useAuthStore.getState().user?.credential_review_at).toBeNull();
  });

  it("reads back the review the change left open", async () => {
    useAuthStore.setState({ user: { ...REVIEWING, credential_review_at: null } });
    get.mockResolvedValue({ credential_review_at: "2026-12-14T12:00:00Z" });

    const { result } = renderHook(() => useAfterPasswordChange(), {
      wrapper: wrapper(new QueryClient()),
    });
    await result.current(false);

    expect(get).toHaveBeenCalledWith("/users/me");
    expect(useAuthStore.getState().user?.credential_review_at).toBe("2026-12-14T12:00:00Z");
  });

  it("leaves the account as it was when it cannot be read back", async () => {
    get.mockRejectedValue(new Error("offline"));

    const { result } = renderHook(() => useAfterPasswordChange(), {
      wrapper: wrapper(new QueryClient()),
    });
    await result.current(false);

    expect(useAuthStore.getState().user).toBeNull();
  });

  it("reads a review that is not open as closed", async () => {
    useAuthStore.setState({ user: { ...REVIEWING, credential_review_at: null } });
    get.mockResolvedValue({});

    const { result } = renderHook(() => useAfterPasswordChange(), {
      wrapper: wrapper(new QueryClient()),
    });
    await result.current(false);

    expect(useAuthStore.getState().user?.credential_review_at).toBeNull();
  });
});
