import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { useModelPickerPrefetch } from "./use-model-picker-prefetch";

const state = vi.hoisted(() => ({ granted: ["agents:view", "secrets:view"], saved: "p-key-2" }));

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => state.granted.includes(perm), isLoading: false }),
}));
vi.mock("@/hooks/use-saved-chat-controls", () => ({
  useSavedChatControls: () => ({ modelProfileId: state.saved }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const paths = () => vi.mocked(apiClient.get).mock.calls.map(([path]) => path);

describe("useModelPickerPrefetch", () => {
  beforeEach(() => {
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

  it("reads no keys or listing for someone who cannot see the vault", async () => {
    state.granted = ["agents:view"];
    renderHook(() => useModelPickerPrefetch(), { wrapper });

    await waitFor(() => expect(paths()).toContain("/providers/catalog"));
    expect(paths().filter((path) => path.startsWith("/secrets"))).toEqual([]);
    expect(paths().some((path) => path.includes("/models"))).toBe(false);
  });
});
