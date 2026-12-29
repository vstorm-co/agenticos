import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAgentSelectionStore } from "@/stores";
import { useModelPickerPrefetch } from "./use-model-picker-prefetch";

const state = vi.hoisted(() => ({
  granted: ["agents:view", "secrets:view"],
  saved: "p-key-2" as string | null,
  agents: [] as { id: string; published_model: { profile_id: string } | null }[],
}));

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => state.granted.includes(perm), isLoading: false }),
}));
vi.mock("@/hooks/use-saved-chat-controls", () => ({
  useSavedChatControls: () => ({ modelProfileId: state.saved }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: state.agents }) }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const paths = () => vi.mocked(apiClient.get).mock.calls.map(([path]) => path);

describe("useModelPickerPrefetch", () => {
  beforeEach(() => {
    state.saved = "p-key-2";
    state.agents = [];
    useAgentSelectionStore.setState({ selectedAgentId: null });
    vi.mocked(apiClient.get).mockReset();
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/providers/model-profiles")
        return {
          items: [{ id: "p-key-2", provider: "openrouter", model: "x/y", secret_id: "key-2" }],
          total: 1,
        };
      if (path === "/providers/catalog")
        return { items: [{ id: "openrouter", name: "OpenRouter" }] };
      return { items: [], total: 0 };
    });
  });

  it("reads the picker's providers, keys and the current model's listing on its key", async () => {
    state.granted = ["agents:view", "secrets:view"];
    renderHook(() => useModelPickerPrefetch(), { wrapper });

    await waitFor(() =>
      expect(paths()).toEqual(
        expect.arrayContaining([
          "/secrets/purposes",
          "/secrets",
          "/providers/openrouter/models?secret_id=key-2",
        ]),
      ),
    );
  });

  it("reads the selected agent's published model when the chat has no model of its own", async () => {
    state.granted = ["agents:view", "secrets:view"];
    state.saved = null;
    state.agents = [
      { id: "a-other", published_model: null },
      { id: "a-1", published_model: { profile_id: "p-key-2" } },
    ];
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    renderHook(() => useModelPickerPrefetch(), { wrapper });

    await waitFor(() => expect(paths()).toContain("/providers/openrouter/models?secret_id=key-2"));
  });

  it("prefetches a custom Xindu endpoint only once models:manage is granted", async () => {
    state.granted = ["agents:view", "secrets:view"];
    // Both reads have finished before the first effect, so a missing request
    // cannot be explained by the profile or provider still loading.
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    client.setQueryData(qk.providers.modelProfiles(), {
      items: [
        {
          id: "p-key-2",
          provider: "xindu",
          model: "gpt-6.3-astra",
          secret_id: "key-2",
          base_url: "https://regional.example/v1",
        },
      ],
      total: 1,
    });
    client.setQueryData(qk.providers.catalog(), { items: [{ id: "xindu", name: "Xindu" }] });
    const { rerender } = renderHook(() => useModelPickerPrefetch(), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    expect(paths().filter((path) => path.includes("/models"))).toEqual([]);
    state.granted = ["agents:view", "secrets:view", "models:manage"];
    rerender();
    await waitFor(() =>
      expect(paths().filter((path) => path.includes("/models"))).toEqual([
        "/providers/xindu/models?base_url=https%3A%2F%2Fregional.example%2Fv1&secret_id=key-2",
      ]),
    );
  });

  it("reads no keys or listing for someone who cannot see the vault", async () => {
    state.granted = ["agents:view"];
    renderHook(() => useModelPickerPrefetch(), { wrapper });

    await waitFor(() => expect(paths()).toContain("/providers/catalog"));
    expect(paths().filter((path) => path.startsWith("/secrets"))).toEqual([]);
    expect(paths().some((path) => path.includes("/models"))).toBe(false);
  });
});
