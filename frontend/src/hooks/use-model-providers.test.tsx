import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useImageProviders,
  useLocalModels,
  useModelProfiles,
  useModelProviders,
  useProviderModels,
  useTextToSpeechProviders,
  useVideoProviders,
  useSpeechToTextProviders,
} from "./use-model-providers";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
const toastSuccess = vi.fn();
vi.mock("sonner", () => ({
  toast: { success: (...args: unknown[]) => toastSuccess(...args), error: vi.fn() },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("useModelProfiles", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("lists the profiles alone, without the provider catalog", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [{ id: "p1", label: "gpt" }], total: 1 });
    const { result } = renderHook(() => useModelProfiles(), { wrapper });
    await waitFor(() => expect(result.current.profiles).toHaveLength(1));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    expect(apiClient.get).toHaveBeenCalledWith("/providers/model-profiles");
  });

  it("asks nothing while the caller may not list models", () => {
    const { result } = renderHook(() => useModelProfiles({ enabled: false }), { wrapper });
    expect(result.current.profiles).toEqual([]);
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("does not retry a refusal, and retries any other failure once", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(403, "Forbidden"));
    const refused = renderHook(() => useModelProfiles(), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    refused.unmount();

    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "Boom"));
    renderHook(() => useModelProfiles(), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2), { timeout: 3000 });
  });
});

describe("useModelProviders", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
  });

  it("creates a model against a chosen key", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ label: "Claude (prod)" });
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await result.current.createProfile.mutateAsync({
      label: "Claude (prod)",
      provider: "anthropic",
      model: "claude-sonnet-4-6",
      secret_id: "s1",
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      "/providers/model-profiles",
      expect.objectContaining({ model: "claude-sonnet-4-6", secret_id: "s1" }),
    );
  });

  it("silently creates chat selections while refreshing the shared profile list", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ label: "Personal Claude" });
    const { result } = renderHook(() => useModelProviders({ silentCreate: true }), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    const before = vi.mocked(apiClient.get).mock.calls.length;
    await act(async () => {
      await result.current.createProfile.mutateAsync({
        label: "Personal Claude",
        provider: "subscription_accounts",
        secret_id: null,
        model: "claude",
      });
    });
    expect(toastSuccess).not.toHaveBeenCalled();
    expect(vi.mocked(apiClient.get).mock.calls.length).toBeGreaterThan(before);
  });

  it("surfaces a refused removal instead of leaving the row in place silently", async () => {
    // The server refuses deleting a profile an agent still points at, and the
    // panel's only way to say so is the toast.
    const { toast } = await import("sonner");
    vi.mocked(apiClient.delete).mockRejectedValue(new Error("A published agent uses this model"));
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await expect(result.current.deleteProfile.mutateAsync("p1")).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith("A published agent uses this model");
  });

  it("does not call an empty list of models the organization's answer when the read failed", async () => {
    // `profiles` degrades to `[]` either way, so a caller reading it as "this
    // organization has no model" would say that about a 502. `profilesStatus`
    // is the difference, and only the successful read carries `loaded`.
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      path === "/providers/model-profiles"
        ? Promise.reject(new Error("upstream timed out"))
        : Promise.resolve({ items: [], total: 0 }),
    );
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.profiles).toEqual([]);
    expect(result.current.profilesStatus).toBe("failed");
  });

  it("separates a read still in flight from one that failed", async () => {
    // The third state, and the one a pair of booleans loses: a cold render is
    // `[]` too, and a caller that only knew "not loaded" would raise a failure
    // on the ordinary path - every first paint of the Builder.
    let answer: (value: { items: []; total: number }) => void = () => {};
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      path === "/providers/model-profiles"
        ? new Promise((resolve) => {
            answer = resolve;
          })
        : Promise.resolve({ items: [], total: 0 }),
    );
    const { result } = renderHook(() => useModelProviders(), { wrapper });

    expect(result.current.profiles).toEqual([]);
    expect(result.current.profilesStatus).toBe("pending");

    answer({ items: [], total: 0 });
    await waitFor(() => expect(result.current.profilesStatus).toBe("loaded"));
  });

  it("calls an empty list the organization's answer when the read succeeded", async () => {
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.profilesStatus).toBe("loaded"));

    expect(result.current.profiles).toEqual([]);
  });

  it.each([null, "https://gateway.example/v1"])(
    "reclassifies saved models after a late listing without overriding endpoint %s",
    async (baseUrl) => {
      const listing = Promise.withResolvers<{
        items: { id: string; name: string; chat_capable: boolean }[];
        total: number;
        source: string;
      }>();
      vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
        if (path === "/providers/openrouter/models") return listing.promise;
        if (path === "/providers/model-profiles") {
          return {
            items: [
              {
                id: "p1",
                label: "Painter",
                provider: "openrouter",
                model: "acme/painter",
                base_url: baseUrl,
                secret_id: "s1",
                fallback_profile_ids: [],
                chat_capable: true,
              },
            ],
            total: 1,
          };
        }
        return { items: [], total: 0 };
      });
      const { result } = renderHook(
        () => {
          const profiles = useModelProviders();
          useProviderModels("openrouter");
          return profiles;
        },
        { wrapper },
      );
      await waitFor(() => expect(result.current.profilesStatus).toBe("loaded"));
      expect(result.current.profiles[0]?.chat_capable).toBe(true);

      await act(async () =>
        listing.resolve({
          items: [{ id: "acme/painter", name: "Painter", chat_capable: false }],
          total: 1,
          source: "live",
        }),
      );
      await waitFor(() => expect(result.current.profiles[0]?.chat_capable).toBe(baseUrl !== null));
      // A different API replica can still answer unknown. The browser's known
      // listing must continue to apply after such a refetch.
      await act(async () => {
        await result.current.refetchProfiles();
      });
      expect(result.current.profiles[0]?.chat_capable).toBe(baseUrl !== null);
      expect(
        vi
          .mocked(apiClient.get)
          .mock.calls.filter(([path]) => path === "/providers/openrouter/models"),
      ).toHaveLength(1);
    },
  );

  it.each([false, true])(
    "can refetch an observed listing once, including on failure: %s",
    async (fails) => {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      function localWrapper({ children }: { children: ReactNode }) {
        return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
      }
      let listingCalls = 0;
      vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
        if (path === "/providers/model-profiles") {
          return {
            items: [
              {
                id: "p1",
                label: "Chat",
                provider: "openrouter",
                model: "acme/chat",
                secret_id: "s1",
                fallback_profile_ids: [],
              },
            ],
            total: 1,
          };
        }
        if (path === "/providers/openrouter/models") {
          listingCalls += 1;
          if (fails && listingCalls > 1) throw new Error("listing unavailable");
          return {
            items: [{ id: "acme/chat", name: "Chat", chat_capable: true }],
            total: 1,
            source: "live",
          };
        }
        return { items: [], total: 0 };
      });
      const { result } = renderHook(
        () => {
          const listing = useProviderModels("openrouter");
          const profiles = useModelProviders();
          return { listing, profiles };
        },
        { wrapper: localWrapper },
      );
      await waitFor(() => expect(result.current.profiles.profilesStatus).toBe("loaded"));
      await waitFor(() => expect(result.current.listing.models).toHaveLength(1));

      await act(async () => {
        await client.invalidateQueries({ queryKey: qk.providers.models("openrouter") });
      });

      expect(
        vi
          .mocked(apiClient.get)
          .mock.calls.filter(([path]) => path === "/providers/openrouter/models"),
      ).toHaveLength(2);
      expect(client.getQueryState(qk.providers.models("openrouter"))?.status).toBe(
        fails ? "error" : "success",
      );
    },
  );

  it("waits for refreshed provider metadata even with a cached listing", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(qk.providers.models("openrouter"), {
      items: [],
      total: 0,
      source: "live",
    });
    const listing = Promise.withResolvers<{ items: never[]; total: number; source: string }>();
    vi.mocked(apiClient.get).mockReturnValue(listing.promise);
    function localWrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    }
    const { result } = renderHook(() => useProviderModels("openrouter"), { wrapper: localWrapper });
    expect(result.current.isLoading).toBe(false);
    let refresh: Promise<void> | undefined;
    act(() => {
      refresh = client.invalidateQueries({ queryKey: qk.providers.models("openrouter") });
    });
    await waitFor(() => expect(result.current.isLoading).toBe(true));
    await act(async () => {
      listing.resolve({ items: [], total: 0, source: "live" });
      await refresh;
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
  });

  it("changes a model in place, keeping its id", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({ id: "p1", label: "OpenAI · gpt-5" });
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await result.current.updateProfile.mutateAsync({ id: "p1", changes: { secret_id: "s2" } });

    expect(apiClient.patch).toHaveBeenCalledWith("/providers/model-profiles/p1", {
      secret_id: "s2",
    });
    expect(toastSuccess).toHaveBeenCalledWith("Updated OpenAI · gpt-5");
  });

  function inUse(agents: { id: string; name: string; archived?: boolean }[], hidden: number) {
    return new ApiError(409, "in use", {
      error: { code: "IN_USE", message: "in use", details: { agents, hidden_agents: hidden } },
    });
  }

  it("names the agents a refused removal is still used by (#2478)", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ id: "p1", label: "OpenAI · gpt-5", provider: "openai", model: "gpt-5" }],
      total: 1,
    });
    vi.mocked(apiClient.delete).mockRejectedValue(
      inUse(
        [
          { id: "a1", name: "Helpdesk" },
          { id: "a2", name: "Researcher", archived: true },
        ],
        1,
      ),
    );
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.profiles).toHaveLength(1));

    await expect(result.current.deleteProfile.mutateAsync("p1")).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith(
      "OpenAI · gpt-5 is still used by Helpdesk, Researcher and one agent you cannot see. " +
        "Move them to another model first, or change this model's key instead of deleting it. " +
        "One of them is archived: delete it, or restore it and move it.",
    );
  });

  it("counts the agents a refusal could not name", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ id: "p9", label: "Haiku", provider: "anthropic", model: "claude-haiku-5" }],
      total: 1,
    });
    vi.mocked(apiClient.delete).mockRejectedValue(inUse([], 2));
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.profiles).toHaveLength(1));

    await expect(result.current.deleteProfile.mutateAsync("p9")).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith(
      "Haiku is still used by 2 agents you cannot see. " +
        "Ask an admin to move them to another model first.",
    );
  });

  it("falls back on the server's sentence for a model the list no longer holds", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.delete).mockRejectedValue(
      new ApiError(409, "Model 'Old' is used by 1 agent: Helpdesk.", {
        error: {
          code: "IN_USE",
          message: "Model 'Old' is used by 1 agent: Helpdesk.",
          details: { agents: [{ id: "a1", name: "Helpdesk" }], hidden_agents: 0 },
        },
      }),
    );
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await expect(result.current.deleteProfile.mutateAsync("gone")).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith("Model 'Old' is used by 1 agent: Helpdesk.");
  });

  it("removes a model", async () => {
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const { result } = renderHook(() => useModelProviders(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await result.current.deleteProfile.mutateAsync("p1");
    expect(apiClient.delete).toHaveBeenCalledWith("/providers/model-profiles/p1");
  });
});

/**
 * The dropdown behind the model-id field.
 *
 * Suggestions, never a constraint: a provider ships a model the morning after
 * this list was cached, so the field stays free text and an unreachable provider
 * has to degrade to an empty list rather than to an error.
 */
describe("useProviderModels", () => {
  beforeEach(() => vi.clearAllMocks());

  it("reads the models one provider offers", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ id: "gpt-5", name: "GPT-5", context_length: 400_000 }],
      total: 1,
      source: "live",
    });

    const { result } = renderHook(() => useProviderModels("openai"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(apiClient.get).toHaveBeenCalledWith("/providers/openai/models");
    expect(result.current.models).toHaveLength(1);
    expect(result.current.source).toBe("live");
  });

  it("leaves out a model the platform knows an agent cannot run on", async () => {
    // Both fields this fills choose a model to talk to (#2487); a model the
    // server did not classify stays, because unknown is never a refusal.
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        { id: "gpt-5", name: "GPT-5", chat_capable: true },
        { id: "gpt-4o-mini-tts", name: "gpt-4o-mini-tts", chat_capable: false },
        { id: "unclassified", name: "unclassified" },
      ],
      total: 3,
      source: "live",
    });

    const { result } = renderHook(() => useProviderModels("openai"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.models.map((entry) => entry.id)).toEqual(["gpt-5", "unclassified"]);
    expect(result.current.refused).toEqual(["gpt-4o-mini-tts"]);
  });

  it("says the list is this deployment's own when the provider published none", () => {
    // The field's helper text differs: a curated list is worth saying out loud,
    // because a model missing from it is not a model that does not exist.
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0, source: "curated" });

    const { result } = renderHook(() => useProviderModels("ollama"), { wrapper });

    return waitFor(() => expect(result.current.source).toBe("curated"));
  });

  it("asks for the region's list, and lists again when the region changes (#3526)", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0, source: "live" });

    const { result, rerender } = renderHook(
      ({ region }: { region: "eu" | "global" }) =>
        useProviderModels("stav", undefined, undefined, false, region),
      { wrapper, initialProps: { region: "eu" } },
    );
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenLastCalledWith("/providers/stav/models?region=eu");

    rerender({ region: "global" });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenLastCalledWith("/providers/stav/models?region=global"),
    );
  });

  it("does not fetch before a provider is chosen", () => {
    renderHook(() => useProviderModels(""), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("degrades to an empty list when the provider cannot be reached", async () => {
    // An empty dropdown is the state the field is built for; an error would put a
    // failure banner over a form that works perfectly well without suggestions.
    vi.mocked(apiClient.get).mockRejectedValue(new Error("upstream timed out"));

    const { result } = renderHook(() => useProviderModels("openai"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.models).toEqual([]);
    expect(result.current.source).toBeNull();
  });
});

describe("useImageProviders", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks the platform which providers can draw and what with", async () => {
    // A catalog, not a listing: no credential is read, and the answer combines
    // what the SDK says a provider can do with what the catalog file offers.
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        {
          provider: "openai",
          name: "OpenAI",
          models: [{ id: "gpt-image-2", name: "GPT Image 2", description: "The best one." }],
        },
      ],
      total: 1,
    });
    const { result } = renderHook(() => useImageProviders(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/providers/image-models");
    expect(result.current.providers[0]?.models[0]?.name).toBe("GPT Image 2");
  });

  it("answers with an empty list and says it failed, rather than throwing", async () => {
    // The picker draws an explanation from this; a hook that threw would take the
    // whole capability panel with it.
    vi.mocked(apiClient.get).mockRejectedValue(new Error("502"));
    const { result } = renderHook(() => useImageProviders(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.providers).toEqual([]);
  });
});

describe("useTextToSpeechProviders", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks the platform which providers can speak, with which models and voices", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        {
          provider: "elevenlabs",
          name: "ElevenLabs",
          formats: ["mp3", "wav"],
          account_voices: true,
          models: [],
        },
      ],
      total: 1,
    });
    const { result } = renderHook(() => useTextToSpeechProviders(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/providers/text-to-speech-models");
    expect(result.current.providers[0]?.account_voices).toBe(true);
  });

  it("answers with an empty list and says it failed, rather than throwing", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("502"));
    const { result } = renderHook(() => useTextToSpeechProviders(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.providers).toEqual([]);
  });
});

describe("useVideoProviders", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks the platform which providers can make video and what each model makes", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ provider: "xai", name: "xAI (Grok)", models: [] }],
      total: 1,
    });
    const { result } = renderHook(() => useVideoProviders(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/providers/video-models");
    expect(result.current.providers[0]?.provider).toBe("xai");
  });

  it("answers with an empty list and says it failed, rather than throwing", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("502"));
    const { result } = renderHook(() => useVideoProviders(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.providers).toEqual([]);
  });
});

describe("useSpeechToTextProviders", () => {
  beforeEach(() => vi.clearAllMocks());

  it("passes on the languages a recording may be pinned to", async () => {
    // The organization's Voice card offers exactly these, so the list is the
    // server's and not a copy kept here.
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0, languages: ["en", "pl"] });
    const { result } = renderHook(() => useSpeechToTextProviders(), { wrapper });

    await waitFor(() => expect(result.current.languages).toEqual(["en", "pl"]));
    expect(apiClient.get).toHaveBeenCalledWith("/providers/speech-to-text-models");
  });

  it("answers with no providers and no languages when the catalog cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("502"));
    const { result } = renderHook(() => useSpeechToTextProviders(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.providers).toEqual([]);
    expect(result.current.languages).toEqual([]);
  });
});

it("keeps a regional OpenRouter listing separate from the global list", async () => {
  vi.mocked(apiClient.get).mockImplementation(async (path) => ({
    items: [
      { id: String(path).includes("base_url") ? "vendor/eu" : "vendor/global", name: "Test" },
    ],
    total: 1,
    source: "live",
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function localWrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  const initialEndpoint: { url: string | undefined } = { url: undefined };
  const { result, rerender } = renderHook(
    ({ url }: { url: string | undefined }) => useProviderModels("openrouter", url),
    { wrapper: localWrapper, initialProps: initialEndpoint },
  );
  await waitFor(() => expect(result.current.models[0]?.id).toBe("vendor/global"));
  rerender({ url: "https://eu.openrouter.ai/api/v1" });
  await waitFor(() => expect(result.current.models[0]?.id).toBe("vendor/eu"));
  expect(apiClient.get).toHaveBeenCalledWith(
    "/providers/openrouter/models?base_url=https%3A%2F%2Feu.openrouter.ai%2Fapi%2Fv1",
  );
  rerender({ url: undefined });
  await waitFor(() => expect(result.current.models[0]?.id).toBe("vendor/global"));
});

it("isolates Stav catalogs by the selected vault key", async () => {
  vi.mocked(apiClient.get).mockImplementation(async (path) => ({
    items: [
      { id: String(path).includes("secret_id=key-b") ? "account/b" : "account/a", name: "Test" },
    ],
    total: 1,
    source: "live",
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function localWrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  const { result, rerender } = renderHook(
    ({ secretId }: { secretId: string }) =>
      useProviderModels("stav", "https://stav.example/v1", secretId),
    { wrapper: localWrapper, initialProps: { secretId: "key-a" } },
  );
  await waitFor(() => expect(result.current.models[0]?.id).toBe("account/a"));
  rerender({ secretId: "key-b" });
  await waitFor(() => expect(result.current.models[0]?.id).toBe("account/b"));
  expect(apiClient.get).toHaveBeenCalledWith(
    "/providers/stav/models?base_url=https%3A%2F%2Fstav.example%2Fv1&secret_id=key-b",
  );
});

it.each([
  "stav",
  "otari",
  "zai",
  "kimi_code",
  "alibaba_coding_plan",
  "opencode_go",
  "ollama_cloud",
  "cliproxyapi",
  "martllm",
  "requesty",
  "atlara",
  "straitly",
  "bf16",
  "worldrouter",
  "cheaper_inference",
  "hopscotch",
  "voight",
  "xindu",
  "aiapi_network",
])("does not list a custom %s endpoint before a key is selected", (provider) => {
  vi.mocked(apiClient.get).mockClear();
  renderHook(() => useProviderModels(provider, "https://gateway.example/api/v1"), { wrapper });
  expect(apiClient.get).not.toHaveBeenCalled();
});

it("does not send an Otari key anywhere before its destination is chosen", () => {
  vi.mocked(apiClient.get).mockClear();
  renderHook(() => useProviderModels("otari", undefined, "self-hosted-key"), { wrapper });
  expect(apiClient.get).not.toHaveBeenCalled();
});

it("keeps native decision suggestions separate from chat models in the query cache", async () => {
  vi.clearAllMocks();
  const native = { id: "jev", name: "Jev", chat_capable: false, apis: ["decisions"] };
  vi.mocked(apiClient.get).mockResolvedValue({ items: [native], total: 1, source: "live" });
  const { result } = renderHook(() => useProviderModels("typesafe", undefined, "key-1", true), {
    wrapper,
  });
  await waitFor(() => expect(result.current.models).toEqual([native]));
  expect(apiClient.get).toHaveBeenCalledWith(
    "/providers/typesafe/models?api=decisions&secret_id=key-1",
  );
  expect(result.current.refused).toEqual([]);
});

it("lists official ChatGPT models only for an explicitly selected grant and separates accounts", async () => {
  vi.mocked(apiClient.get).mockClear();
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => ({
    items: [
      {
        id: url.includes("key-b") ? "account-b-model" : "account-a-model",
        name: "Account model",
        apis: ["responses"],
        chat_capable: true,
      },
    ],
    total: 1,
    source: "live",
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const hook = renderHook(
    ({ id }: { id: string | undefined }) => useProviderModels("openai_chatgpt", undefined, id),
    {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
      initialProps: { id: undefined as string | undefined },
    },
  );
  expect(apiClient.get).not.toHaveBeenCalled();
  hook.rerender({ id: "key-a" });
  await waitFor(() => expect(hook.result.current.models[0]?.id).toBe("account-a-model"));
  hook.rerender({ id: "key-b" });
  await waitFor(() => expect(hook.result.current.models[0]?.id).toBe("account-b-model"));
  expect(apiClient.get).toHaveBeenLastCalledWith(
    "/providers/openai_chatgpt/models?secret_id=key-b",
  );
});

it("bypasses the backend catalog cache only on explicit refresh and exposes refresh failures", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({
    items: [{ id: "vendor/chat", name: "Chat" }],
    total: 1,
    source: "live",
  });
  const { result } = renderHook(() => useProviderModels("openrouter"), { wrapper });
  await waitFor(() => expect(result.current.models).toHaveLength(1));
  expect(apiClient.get).toHaveBeenLastCalledWith("/providers/openrouter/models");
  await act(async () => {
    await result.current.refetch();
  });
  expect(apiClient.get).toHaveBeenLastCalledWith("/providers/openrouter/models?refresh=true");
  vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("catalog offline"));
  await act(async () => {
    const refreshed = await result.current.refetch();
    expect(refreshed.isError).toBe(true);
  });
  await waitFor(() => expect(result.current.error).toBeInstanceOf(Error));
  expect(result.current.models).toHaveLength(1);
});

it.each([
  ["", undefined, undefined],
  ["openai_chatgpt", undefined, undefined],
  ["openai_compatible", undefined, undefined],
])(
  "does not offer refresh for an incomplete provider connection %s",
  (provider, endpoint, secret) => {
    const { result } = renderHook(() => useProviderModels(provider ?? "", endpoint, secret), {
      wrapper,
    });
    expect(result.current.canRefresh).toBe(false);
  },
);

it("partitions Bedrock metadata and refresh by the selected AWS vault credential", async () => {
  vi.mocked(apiClient.get).mockImplementation(async (path) => ({
    items: [
      {
        id: String(path).includes("secret_id=aws-b") ? "amazon.nova-b" : "amazon.nova-a",
        name: "Nova",
      },
    ],
    total: 1,
    source: "live",
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function localWrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  const { result, rerender } = renderHook(
    ({ secretId }: { secretId: string }) => useProviderModels("bedrock", undefined, secretId),
    { wrapper: localWrapper, initialProps: { secretId: "aws-a" } },
  );
  await waitFor(() => expect(result.current.models[0]?.id).toBe("amazon.nova-a"));
  expect(apiClient.get).toHaveBeenCalledWith("/providers/bedrock/models?secret_id=aws-a");
  rerender({ secretId: "aws-b" });
  await waitFor(() => expect(result.current.models[0]?.id).toBe("amazon.nova-b"));
  await act(async () => {
    await result.current.refetch();
  });
  expect(apiClient.get).toHaveBeenLastCalledWith(
    "/providers/bedrock/models?secret_id=aws-b&refresh=true",
  );
});

describe("useLocalModels", () => {
  it("looks where a server usually is, or at the address given", async () => {
    vi.mocked(apiClient.get).mockReset().mockResolvedValue({ models: [] });
    const { result, rerender } = renderHook(({ address }) => useLocalModels(address), {
      wrapper,
      initialProps: { address: null as string | null },
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(apiClient.get).toHaveBeenLastCalledWith("/providers/local-models");

    rerender({ address: "http://pc:11434" });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenLastCalledWith(
        "/providers/local-models?base_url=http%3A%2F%2Fpc%3A11434",
      ),
    );
  });
});
