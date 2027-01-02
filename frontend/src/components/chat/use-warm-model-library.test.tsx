import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { useAuthStore } from "@/stores";
import type { ModelProfile, ProviderInfo } from "@/types/providers";

import { useWarmModelLibrary } from "./use-warm-model-library";

vi.mock("./chat-model-picker", () => ({ ChatModelPicker: () => null }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));

const catalog = [
  { id: "anthropic" },
  { id: "subscription_accounts", personal_gateway: true },
] as ProviderInfo[];
const profile = { id: "p1", provider: "anthropic", secret_id: "key-2" } as ModelProfile;

describe("useWarmModelLibrary", () => {
  const { requestIdleCallback, cancelIdleCallback } = window;
  afterEach(() => {
    cleanup();
    Object.assign(window, { requestIdleCallback, cancelIdleCallback });
  });

  const get = vi.spyOn(apiClient, "get");
  const paths = () => get.mock.calls.map(([path]) => String(path));
  const warm = (...args: Parameters<typeof useWarmModelLibrary>) => {
    const client = new QueryClient();
    return renderHook(() => useWarmModelLibrary(...args), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
  };

  beforeEach(() => {
    window.requestIdleCallback = (run) =>
      window.setTimeout(() => run({ didTimeout: false, timeRemaining: () => 0 }), 0);
    window.cancelIdleCallback = (id) => window.clearTimeout(id);
    get.mockReset().mockImplementation(async (path: string) => ({
      items:
        path === "/secrets"
          ? [
              { id: "key-1", purpose: "anthropic" },
              { id: "key-2", purpose: "anthropic" },
            ]
          : [],
    }));
    useAuthStore.setState({ user: { id: "u1" } as never });
  });

  it("reads the providers, what is connected and the current provider's models with its own key", async () => {
    warm(true, "anthropic", profile, catalog);
    await waitFor(() => expect(paths().some((path) => path.includes("key-2"))).toBe(true));
    expect(paths()).toEqual(expect.arrayContaining(["/secrets/purposes", "/secrets"]));
    expect(paths().some((path) => path.includes("subscription"))).toBe(true);
  });

  it("lists no models for a provider with no key", async () => {
    warm(true, "openai", undefined, catalog);
    await waitFor(() => expect(paths()).toContain("/secrets"));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(paths().some((path) => path.includes("openai"))).toBe(false);
  });

  it("reads nothing for a person who may not change the model", async () => {
    warm(false, "anthropic", profile, catalog);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(get).not.toHaveBeenCalled();
  });
});
