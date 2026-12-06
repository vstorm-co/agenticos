import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { ApiError } from "@/lib/api-error";
import { useAuthStore, useOrgStore } from "@/stores";
import { useLiveUpdates } from "./use-live-updates";
import { useProviderModels, type ProviderModel } from "./use-model-providers";
import { useSecrets } from "./use-secrets";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const feed = vi.hoisted<{
  onMessage?: (event: MessageEvent) => void;
}>(() => ({}));
vi.mock("@/hooks/use-websocket", () => ({
  useWebSocket: (options: { onMessage: (event: MessageEvent) => void }) => {
    feed.onMessage = options.onMessage;
    return { connect: () => {}, disconnect: () => {} };
  },
}));
vi.mock("@/components/public-config/public-config-provider", () => ({
  usePublicConfig: () => ({ wsUrl: "wss://api.example.test" }),
}));

afterEach(() => vi.clearAllMocks());

type Listing = { items: ProviderModel[]; total: number; source: "live" };
const listing = (id: string): Listing => ({ items: [{ id, name: id }], total: 1, source: "live" });

it.each(["bedrock", "stav", "openai_compatible"])(
  "drops the old %s account catalog when the selected credential rotates in place",
  async (provider) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const oldRead = Promise.withResolvers<Listing>();
    const newRead = Promise.withResolvers<Listing>();
    let reads = 0;
    const endpoint = provider === "bedrock" ? undefined : "https://gateway.test/v1";
    vi.mocked(apiClient.get).mockImplementation(async (path) => {
      const url = new URL(path, "https://console.test");
      if (
        url.pathname === `/providers/${provider}/models` &&
        url.searchParams.get("secret_id") === "aws-key"
      ) {
        reads += 1;
        if (reads === 1) return listing("account-a-model");
        if (reads === 2) return oldRead.promise;
        return newRead.promise;
      }
      return { items: [], total: 0 };
    });
    vi.mocked(apiClient.patch).mockResolvedValue({
      id: "aws-key",
      name: "AWS",
      hint: "key-b",
      purpose: provider,
    });
    const pinnedProfile = {
      id: "profile",
      model: "explicitly-selected-model",
      secret_id: "aws-key",
    };
    client.setQueryData(qk.providers.modelProfiles(), { items: [pinnedProfile] });
    const unrelated = qk.providers.models(provider, undefined, "other-key");
    client.setQueryData(unrelated, listing("other-account-model"));
    const { result, unmount } = renderHook(
      () => ({
        secrets: useSecrets(),
        catalog: useProviderModels(provider, endpoint, "aws-key"),
      }),
      { wrapper },
    );
    try {
      await waitFor(() => expect(result.current.catalog.models[0]?.id).toBe("account-a-model"));
      // Hold a pre-rotation refresh too: it must not restore the previous account later.
      let staleRefresh: ReturnType<typeof result.current.catalog.refetch> | undefined;
      act(() => {
        staleRefresh = result.current.catalog.refetch();
      });
      await waitFor(() => expect(reads).toBe(2));
      let rotation: Promise<unknown> | undefined;
      act(() => {
        rotation = result.current.secrets.rotate.mutateAsync({
          id: "aws-key",
          value:
            provider === "bedrock"
              ? {
                  kind: "aws_credentials",
                  access_key_id: "account-b",
                  secret_access_key: "test-only",
                  region_name: "eu-west-1",
                }
              : { kind: "api_key", api_key: "account-b-test-only" },
        });
      });
      await waitFor(() => {
        expect(reads).toBe(3);
        expect(result.current.catalog.models).toEqual([]);
        expect(result.current.catalog.isLoading).toBe(true);
      });
      expect(client.getQueryData(unrelated)).toEqual(listing("other-account-model"));
      expect(client.getQueryData(qk.providers.modelProfiles())).toEqual({ items: [pinnedProfile] });
      await act(async () => {
        newRead.resolve(listing("account-b-model"));
        await rotation;
      });
      await waitFor(() => expect(result.current.catalog.models[0]?.id).toBe("account-b-model"));
      await act(async () => {
        oldRead.resolve(listing("late-account-a-model"));
        await staleRefresh;
      });
      expect(result.current.catalog.models[0]?.id).toBe("account-b-model");
    } finally {
      oldRead.resolve(listing("discarded"));
      newRead.resolve(listing("discarded"));
      unmount();
      client.clear();
    }
  },
);

it("refreshes a cached implicit catalog after the first provider credential is created", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  let created = false;
  vi.mocked(apiClient.get).mockImplementation(async (path) =>
    path === "/providers/openai/models"
      ? created
        ? listing("first-account-model")
        : { items: [], total: 0, source: "live" }
      : { items: [], total: 0 },
  );
  vi.mocked(apiClient.post).mockImplementation(async () => {
    created = true;
    return { id: "first-key", name: "OpenAI", purpose: "openai", hint: "key" };
  });
  const { result, unmount } = renderHook(
    () => ({
      secrets: useSecrets(),
      catalog: useProviderModels("openai"),
    }),
    { wrapper },
  );
  try {
    await waitFor(() => expect(result.current.catalog.hasCachedListing).toBe(true));
    expect(result.current.catalog.models).toEqual([]);
    await act(async () => {
      await result.current.secrets.create.mutateAsync({
        name: "OpenAI",
        purpose: "openai",
        value: { kind: "api_key", api_key: "test-only" },
      });
    });
    await waitFor(() => expect(result.current.catalog.models[0]?.id).toBe("first-account-model"));
  } finally {
    unmount();
    client.clear();
  }
});

it("removes cached explicit and default models after the credential is deleted", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  let deleted = false;
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    if (path.startsWith("/providers/bedrock/models")) {
      if (deleted) throw new ApiError(404, "Credential no longer available");
      return listing("deleted-account-model");
    }
    if (path === "/secrets" && !deleted)
      return { items: [{ id: "aws-key", purpose: "bedrock" }], total: 1 };
    return { items: [], total: 0 };
  });
  vi.mocked(apiClient.delete).mockImplementation(async () => {
    deleted = true;
  });
  const { result, unmount } = renderHook(
    () => ({
      secrets: useSecrets(),
      catalog: useProviderModels("bedrock", undefined, "aws-key"),
      implicit: useProviderModels("bedrock"),
    }),
    { wrapper },
  );
  try {
    await waitFor(() => {
      expect(result.current.catalog.models[0]?.id).toBe("deleted-account-model");
      expect(result.current.implicit.models[0]?.id).toBe("deleted-account-model");
    });
    await act(async () => {
      await result.current.secrets.remove.mutateAsync("aws-key");
    });
    await waitFor(() => {
      expect(result.current.catalog.models).toEqual([]);
      expect(result.current.implicit.models).toEqual([]);
      expect(result.current.catalog.error).toBeInstanceOf(ApiError);
      expect(result.current.implicit.error).toBeInstanceOf(ApiError);
    });
  } finally {
    unmount();
    client.clear();
  }
});

it("keeps model catalogs when only the credential name changes", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const reads = vi.fn(async () => listing("account-model"));
  vi.mocked(apiClient.get).mockImplementation(async (path) =>
    path.startsWith("/providers/bedrock/models") ? reads() : { items: [], total: 0 },
  );
  vi.mocked(apiClient.patch).mockResolvedValue({
    id: "aws-key",
    purpose: "bedrock",
    name: "Renamed",
    hint: "same",
  });
  const { result, unmount } = renderHook(
    () => ({ secrets: useSecrets(), catalog: useProviderModels("bedrock", undefined, "aws-key") }),
    { wrapper },
  );
  try {
    await waitFor(() => expect(result.current.catalog.models[0]?.id).toBe("account-model"));
    await act(async () => {
      await result.current.secrets.rotate.mutateAsync({ id: "aws-key", name: "Renamed" });
    });
    expect(reads).toHaveBeenCalledTimes(1);
    expect(result.current.catalog.models[0]?.id).toBe("account-model");
  } finally {
    unmount();
    client.clear();
  }
});

it.each(["updated", "deleted"] as const)(
  "clears an open account catalog after a remote secret is %s",
  async (action) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    useAuthStore.setState({ accessToken: "jwt", user: null });
    useOrgStore.setState({ activeOrgId: "org-1" });
    const refreshed = Promise.withResolvers<Listing>();
    let changed = false;
    vi.mocked(apiClient.get).mockImplementation(async (path) =>
      path.startsWith("/providers/bedrock/models")
        ? changed
          ? refreshed.promise
          : listing("remote-account-a")
        : { items: [], total: 0 },
    );
    const { result, unmount } = renderHook(
      () => {
        useLiveUpdates();
        return useProviderModels("bedrock", undefined, "aws-key");
      },
      { wrapper },
    );
    try {
      await waitFor(() => expect(result.current.models[0]?.id).toBe("remote-account-a"));
      act(() => {
        changed = true;
        feed.onMessage?.(
          new MessageEvent("message", {
            data: JSON.stringify({
              organization_id: "org-1",
              resource: "secret",
              id: "aws-key",
              action,
              surface: "console",
              actor_user_id: "other-admin",
              actor_name: "Admin",
              origin_tab: null,
            }),
          }),
        );
      });
      await waitFor(() => {
        expect(result.current.models).toEqual([]);
        expect(result.current.isLoading).toBe(true);
      });
      await act(async () => {
        refreshed.resolve(
          action === "deleted"
            ? { items: [], total: 0, source: "live" }
            : listing("remote-account-b"),
        );
      });
      await waitFor(() => {
        expect(result.current.isLoading).toBe(false);
        expect(result.current.models.map((model) => model.id)).toEqual(
          action === "deleted" ? [] : ["remote-account-b"],
        );
      });
    } finally {
      refreshed.resolve(listing("discarded"));
      unmount();
      client.clear();
    }
  },
);
