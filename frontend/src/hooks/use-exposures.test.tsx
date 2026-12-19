import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { toast } from "sonner";

import { useBotBindings, useExposures } from "./use-exposures";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import type { Exposure } from "@/types/exposures";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function exposure(overrides: Partial<Exposure> = {}): Exposure {
  return {
    id: "e1",
    agent_id: "a1",
    surface: "slack",
    channel_bot_id: "b1",
    channel_bot_name: "Acme Support",
    environment_id: null,
    session_scope: null,
    prompt: null,
    tools: [],
    available_tools: [],
    available_variables: [],
    usage_reporting: { mode: "near_limit", near_limit_percent: 80, every_n: 10 },
    is_active: true,
    created_at: null,
    ...overrides,
  };
}

function serve(exposures: Exposure[], targetIds: string[] = []) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.endsWith("/targets")) {
      return {
        items: targetIds.map((id) => ({ id, platform: "slack", name: id, is_active: true })),
        total: targetIds.length,
      };
    }
    return { items: exposures, total: exposures.length };
  });
}

async function hook() {
  const { result } = renderHook(() => useExposures("a1"), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  return result;
}

/**
 * The bindings between one agent and the channel bots it answers on.
 *
 * Two rules are load-bearing and neither is visible in the panel: each PATCH
 * carries exactly one field, because the server applies what it was sent and a
 * pause that also echoed `environment_id` would overwrite a rebinding somebody
 * made in between; and every mutation re-reads rather than patching the cache,
 * because the bot's name is resolved server-side.
 */
describe("useExposures", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    serve([exposure()]);
  });

  it("does not fetch until an agent is selected", () => {
    renderHook(() => useExposures(null), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("keeps discovery summaries out of the editor when configuration access is lost", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.endsWith("/targets")
        ? { items: [], total: 0 }
        : { items: [{ surface: "slack", is_active: true }], total: 1 },
    );
    const result = await hook();
    expect(result.current.exposures).toEqual([]);
  });

  it("reads the bindings and the bots separately", async () => {
    // Merging them would re-fetch a list that changes almost never every time a
    // binding moved.
    await hook();

    expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/exposures");
    expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/exposures/targets");
  });

  it("offers only bots the agent is not already on", async () => {
    serve([exposure({ channel_bot_id: "b1" })], ["b1", "b2"]);
    const result = await hook();

    await waitFor(() => expect(result.current.available).toHaveLength(1));
    expect(result.current.available[0]?.id).toBe("b2");
  });

  it("names the new place once the server has resolved it", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.post).mockResolvedValue(exposure({ channel_bot_name: "Ops bot" }));
    const result = await hook();

    await result.current.expose.mutateAsync({ channelBotId: "b2" });

    expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/exposures", { channel_bot_id: "b2" });
    expect(toast.success).toHaveBeenCalledWith("Now available on Ops bot");
  });

  it("sends only is_active when pausing", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ is_active: false }));
    const result = await hook();

    await result.current.setActive.mutateAsync({ exposureId: "e1", isActive: false });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/exposures/e1", { is_active: false });
    expect(toast.success).toHaveBeenCalledWith("Paused on Acme Support");
  });

  it("says a binding is answering again when it is resumed", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ is_active: true }));
    const result = await hook();

    await result.current.setActive.mutateAsync({ exposureId: "e1", isActive: true });

    expect(toast.success).toHaveBeenCalledWith("Answering again on Acme Support");
  });

  it("sends only environment_id when rebinding, including the null", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(exposure());
    const result = await hook();

    await result.current.setEnvironment.mutateAsync({ exposureId: "e1", environmentId: null });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/exposures/e1", {
      environment_id: null,
    });
  });

  it("re-reads the bindings after one is removed", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const result = await hook();

    await result.current.revoke.mutateAsync("e1");

    expect(apiClient.delete).toHaveBeenCalledWith("/agents/a1/exposures/e1");
    expect(toast.success).toHaveBeenCalledWith("No longer available there");
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/exposures"));
  });

  it("surfaces the server's refusal on every mutation instead of failing silently", async () => {
    // `agents:publish` is enforced server-side; a viewer who got this far learns
    // it from the toast, not from a panel that simply does nothing.
    const { toast } = await import("sonner");
    const refused = new Error("You cannot publish this agent");
    vi.mocked(apiClient.post).mockRejectedValue(refused);
    vi.mocked(apiClient.patch).mockRejectedValue(refused);
    vi.mocked(apiClient.delete).mockRejectedValue(refused);
    const result = await hook();

    await expect(result.current.expose.mutateAsync({ channelBotId: "b2" })).rejects.toThrow(
      refused,
    );
    await expect(
      result.current.setActive.mutateAsync({ exposureId: "e1", isActive: false }),
    ).rejects.toThrow(refused);
    await expect(
      result.current.setEnvironment.mutateAsync({ exposureId: "e1", environmentId: "env-1" }),
    ).rejects.toThrow(refused);
    await expect(
      result.current.setPrompt.mutateAsync({ exposureId: "e1", prompt: "Be terse." }),
    ).rejects.toThrow(refused);
    await expect(
      result.current.setTools.mutateAsync({ exposureId: "e1", tools: ["get_channel_info"] }),
    ).rejects.toThrow(refused);
    await expect(
      result.current.setUsageReporting.mutateAsync({
        exposureId: "e1",
        usageReporting: { mode: "off", near_limit_percent: 80, every_n: 10 },
      }),
    ).rejects.toThrow(refused);
    await expect(result.current.revoke.mutateAsync("e1")).rejects.toThrow(refused);

    expect(toast.error).toHaveBeenCalledTimes(7);
    expect(toast.error).toHaveBeenCalledWith("You cannot publish this agent");
  });
  it("sends only the cost-reporting mode, and only that field", async () => {
    // It moved here from the bot: whether a reply says what the turn cost is
    // part of what this agent says on this surface, not a property of the chat
    // server. Sending anything more would let it overwrite a prompt somebody
    // changed in between.
    vi.mocked(apiClient.patch).mockResolvedValue(exposure());
    const result = await hook();

    await result.current.setUsageReporting.mutateAsync({
      exposureId: "e1",
      usageReporting: { mode: "always", near_limit_percent: 80, every_n: 10 },
    });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/exposures/e1", {
      usage_reporting: { mode: "always", near_limit_percent: 80, every_n: 10 },
    });
  });

  it("sends the whole grant of channel lookups, and only that field", async () => {
    // What a binding grants is what it is - a patch describing one checkbox
    // could not say "and nothing else" - and sending anything more would let a
    // grant overwrite a prompt somebody changed in between.
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ tools: ["get_channel_info"] }));
    const result = await hook();

    await result.current.setTools.mutateAsync({
      exposureId: "e1",
      tools: ["get_channel_info"],
    });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/exposures/e1", {
      tools: ["get_channel_info"],
    });
  });

  it("sends only the prompt, so a concurrent edit is not overwritten", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ prompt: "Be terse." }));
    const result = await hook();

    await result.current.setPrompt.mutateAsync({ exposureId: "e1", prompt: "Be terse." });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/exposures/e1", {
      prompt: "Be terse.",
      prompt_replaces_defaults: true,
    });
  });

  describe("when an administrator has to decide", () => {
    const deferred = { request_id: "r1", waiting_for: "administrator" };

    it("sends the note with the request, and says it is waiting rather than live", async () => {
      const { toast } = await import("sonner");
      vi.mocked(apiClient.post).mockResolvedValue(deferred);
      const result = await hook();
      const listReads = () =>
        vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/agents/a1/exposures")
          .length;
      const before = listReads();

      await result.current.expose.mutateAsync({
        channelBotId: "b2",
        requestNote: "Front desk for the shop",
      });

      expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/exposures", {
        channel_bot_id: "b2",
        request_note: "Front desk for the shop",
      });
      expect(toast.success).toHaveBeenCalledWith(
        "Request sent - an administrator has to approve it",
      );
      expect(toast.success).not.toHaveBeenCalledWith(expect.stringContaining("Now available"));
      // The request moved, not the bindings: nothing is live to re-read.
      expect(listReads()).toBe(before);
    });

    it("says so for a pause lifted and an environment changed too", async () => {
      const { toast } = await import("sonner");
      vi.mocked(apiClient.patch).mockResolvedValue(deferred);
      const result = await hook();

      await result.current.setActive.mutateAsync({ exposureId: "e1", isActive: true });
      await result.current.setEnvironment.mutateAsync({ exposureId: "e1", environmentId: "env-1" });

      expect(toast.success).toHaveBeenCalledTimes(2);
      expect(toast.success).toHaveBeenCalledWith(
        "Request sent - an administrator has to approve it",
      );
    });
  });
});

it("saves only participation configuration and surfaces a refused update", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue(exposure());
  const result = await hook();
  const observation = {
    enabled: false,
    model_profile_id: null,
    instructions: "Focus",
    unmentioned_interval_minutes: 20,
    mentioned_interval_minutes: 1,
  };
  await result.current.setObservation.mutateAsync({ exposureId: "e1", observation });
  expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/exposures/e1", { observation });
  vi.mocked(apiClient.patch).mockRejectedValueOnce(new Error("Denied"));
  await expect(
    result.current.setObservation.mutateAsync({ exposureId: "e1", observation }),
  ).rejects.toThrow("Denied");
  expect(toast.error).toHaveBeenCalled();
});

describe("a binding made on the agent page", () => {
  it("also refreshes the channels list and every agent's targets", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(exposure());
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const spy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useExposures("a1"), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await result.current.expose.mutateAsync({ channelBotId: "b2" });

    expect(spy).toHaveBeenCalledWith({ queryKey: qk.exposures.all() });
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.channelBots.list() });
  });
});

describe("pausing and removing a binding on the agent page", () => {
  async function spied() {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const spy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useExposures("a1"), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    return { result, spy };
  }

  it("refreshes the channels list when a binding is paused", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ is_active: false }));
    const { result, spy } = await spied();

    await result.current.setActive.mutateAsync({ exposureId: "e1", isActive: false });

    expect(spy).toHaveBeenCalledWith({ queryKey: qk.exposures.all() });
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.channelBots.list() });
  });

  it("refreshes the channels list when a binding is removed", async () => {
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const { result, spy } = await spied();

    await result.current.revoke.mutateAsync("e1");

    expect(spy).toHaveBeenCalledWith({ queryKey: qk.exposures.all() });
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.channelBots.list() });
  });
});

describe("useBotBindings", () => {
  function setup() {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const spy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useBotBindings(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    return { result, spy };
  }

  beforeEach(() => vi.clearAllMocks());

  it("binds with only the bot, on the default environment, and refreshes both families", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(exposure({ channel_bot_name: "Ops bot" }));
    const { result, spy } = setup();

    await result.current.bind.mutateAsync({ agentId: "a2", botId: "b2", agentSlug: "writer" });

    expect(apiClient.post).toHaveBeenCalledWith("/agents/a2/exposures", { channel_bot_id: "b2" });
    expect(toast.success).toHaveBeenCalledWith("@writer now answers on Ops bot");
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.exposures.all() });
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.channelBots.list() });
  });

  it("unbinds by the binding's id and refreshes both families", async () => {
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const { result, spy } = setup();

    await result.current.unbind.mutateAsync({
      agentId: "a1",
      exposureId: "e1",
      agentSlug: "support",
      botName: "Acme Support",
    });

    expect(apiClient.delete).toHaveBeenCalledWith("/agents/a1/exposures/e1");
    expect(toast.success).toHaveBeenCalledWith("@support no longer answers on Acme Support");
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.exposures.all() });
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.channelBots.list() });
  });

  it("toasts a refusal and re-reads the bots only after a conflict", async () => {
    const { result, spy } = setup();

    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(404, "Agent not found"));
    await expect(
      result.current.bind.mutateAsync({ agentId: "a2", botId: "b2", agentSlug: "writer" }),
    ).rejects.toThrow("Agent not found");
    expect(toast.error).toHaveBeenCalledWith("Agent not found");
    expect(spy).not.toHaveBeenCalled();

    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(409, "Bot already serves one"));
    await expect(
      result.current.bind.mutateAsync({ agentId: "a2", botId: "b2", agentSlug: "writer" }),
    ).rejects.toThrow("Bot already serves one");
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.channelBots.list() });

    vi.mocked(apiClient.delete).mockRejectedValueOnce(new ApiError(404, "Not found"));
    await expect(
      result.current.unbind.mutateAsync({
        agentId: "a1",
        exposureId: "e1",
        agentSlug: "support",
        botName: "Acme Support",
      }),
    ).rejects.toThrow("Not found");
    expect(toast.error).toHaveBeenCalledWith("Not found");
  });
});
