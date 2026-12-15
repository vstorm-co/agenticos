import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useTriggerAttempts, useTriggers } from "./use-triggers";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { Trigger } from "@/types/triggers";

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

function trigger(overrides: Partial<Trigger> = {}): Trigger {
  return {
    id: "t1",
    agent_id: "a1",
    agent_name: null,
    name: null,
    created_by_user_id: null,
    is_active: true,
    can_manage: true,
    environment_id: null,
    runs_as_creator: false,
    trigger_type: "schedule",
    schedule_kind: "interval",
    interval_seconds: 300,
    cron_expression: null,
    time_zone: null,
    overlap: "skip",
    event_source: null,
    event_config: {},
    prompt: "run",
    next_fire_at: null,
    last_fired_at: null,
    last_run_id: null,
    conversation_id: null,
    webhook_url: null,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

async function hook() {
  const { result } = renderHook(() => useTriggers("a1"), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  return result;
}

/**
 * One agent's triggers, and the writes that change them.
 *
 * The load-bearing rule is not visible in the panel: a pause carries exactly
 * `is_active` and nothing read back, so it cannot overwrite an environment
 * somebody rebound in between - the same discipline exposures follows.
 */
describe("useTriggers", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation(async (path) =>
      path.includes("/attempts?") ? { items: [], total: 0 } : { items: [trigger()], total: 1 },
    );
  });

  it("does not fetch until an agent is selected", () => {
    renderHook(() => useTriggers(null), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("reads the agent's triggers", async () => {
    await hook();

    expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/triggers?include_archived=true");
  });

  it("creates a trigger from the payload it is given", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    const result = await hook();

    await result.current.create.mutateAsync({
      prompt: "summarise",
      trigger_type: "schedule",
      schedule_kind: "interval",
      interval_seconds: 300,
    });

    expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/triggers", {
      prompt: "summarise",
      trigger_type: "schedule",
      schedule_kind: "interval",
      interval_seconds: 300,
    });
    expect(toast.success).toHaveBeenCalledWith("Trigger created");
  });

  it("refreshes the chat listing when creation adds a routine log", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidate = vi.spyOn(client, "invalidateQueries");
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ conversation_id: "routine-log" }));
    const { result } = renderHook(() => useTriggers("a1"), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await result.current.create.mutateAsync({
      prompt: "summarise",
      trigger_type: "schedule",
      interval_seconds: 300,
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: qk.conversations.all() });
  });

  it("refreshes cached subscribers on create, rebind, pause and delete without touching samples", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(() => useTriggers("a1"), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    const shared = trigger({ trigger_type: "event", source_id: "new-source" });
    vi.mocked(apiClient.post).mockResolvedValue(shared);
    vi.mocked(apiClient.patch).mockResolvedValue(shared);
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const oldUsage = qk.eventSources.usage("old-source");
    const newUsage = qk.eventSources.usage("new-source");
    const sample = qk.eventSources.capture("new-source", "listener");
    client.setQueryData(sample, {});
    const operations = [
      {
        mutate: () =>
          result.current.create.mutateAsync({
            trigger_type: "event",
            source_id: "new-source",
            prompt: "Triage",
          }),
        refreshOld: false,
      },
      {
        mutate: () =>
          result.current.update.mutateAsync({
            triggerId: "t1",
            patch: { source_id: "new-source" },
          }),
        refreshOld: true,
      },
      {
        mutate: () => result.current.setActive.mutateAsync({ triggerId: "t1", isActive: false }),
        refreshOld: false,
      },
      { mutate: () => result.current.remove.mutateAsync("t1"), refreshOld: true },
    ];
    for (const { mutate, refreshOld } of operations) {
      client.setQueryData(oldUsage, []);
      client.setQueryData(newUsage, []);
      await mutate();
      expect(client.getQueryState(newUsage)?.isInvalidated).toBe(true);
      expect(client.getQueryState(oldUsage)?.isInvalidated).toBe(refreshOld);
      expect(client.getQueryState(sample)?.isInvalidated).toBe(false);
    }
  });

  it("refreshes housekeeping after a pause or a retime, which judged the routine again", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(() => useTriggers("a1"), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    const summary = qk.housekeeping.summary("org1");

    for (const mutate of [
      () => result.current.setActive.mutateAsync({ triggerId: "t1", isActive: false }),
      () =>
        result.current.update.mutateAsync({ triggerId: "t1", patch: { interval_seconds: 3600 } }),
    ]) {
      client.setQueryData(summary, { items: [] });
      await mutate();
      expect(client.getQueryState(summary)?.isInvalidated).toBe(true);
    }
  });

  it("sends only is_active when pausing, and leaves saying so to the switch", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    const result = await hook();

    await result.current.setActive.mutateAsync({ triggerId: "t1", isActive: false });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/triggers/t1", { is_active: false });
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("resumes a trigger without a toast: its switch shows it", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: true }));
    const result = await hook();

    await result.current.setActive.mutateAsync({ triggerId: "t1", isActive: true });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/triggers/t1", { is_active: true });
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("patches only the fields it is handed", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ prompt: "new" }));
    const result = await hook();

    await result.current.update.mutateAsync({ triggerId: "t1", patch: { prompt: "new" } });

    expect(apiClient.patch).toHaveBeenCalledWith("/agents/a1/triggers/t1", { prompt: "new" });
  });

  it("fires a trigger on demand through its run endpoint", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.post).mockResolvedValue({
      ...trigger(),
      activation_id: "requested-fire",
    });
    const result = await hook();

    const pending = await result.current.runNow.mutateAsync("t1");
    expect(pending.activation_id).toBe("requested-fire");

    expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/triggers/t1/run", {});
    expect(toast.success).toHaveBeenCalledWith("Running now");
  });

  it("rotates the signing secret through the rotate endpoint and re-reads the list", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.post).mockResolvedValue({
      ...trigger({ trigger_type: "event" }),
      reveal_secret: "new-secret",
    });
    const result = await hook();

    const rotated = await result.current.rotateSecret.mutateAsync("t1");

    expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/triggers/t1/rotate-secret", {});
    // The new secret rides back on the create-shaped response, shown once.
    expect(rotated.reveal_secret).toBe("new-secret");
    expect(toast.success).toHaveBeenCalledWith("Signing secret rotated");
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/triggers?include_archived=true"),
    );
  });

  it("re-reads the list after a trigger is removed", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const result = await hook();

    await result.current.remove.mutateAsync("t1");

    expect(apiClient.delete).toHaveBeenCalledWith("/agents/a1/triggers/t1");
    expect(toast.success).toHaveBeenCalledWith("Trigger removed");
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/triggers?include_archived=true"),
    );
  });

  it("reads archived routines in the same request and keeps them apart", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [trigger(), trigger({ id: "t2", is_active: false, archived_at: "2026-12-01" })],
      total: 2,
    });
    const result = await hook();

    expect(result.current.triggers.map((row) => row.id)).toEqual(["t1"]);
    expect(result.current.archived.map((row) => row.id)).toEqual(["t2"]);
  });

  it("archives and restores through their endpoints and re-reads the list", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    const result = await hook();
    vi.mocked(apiClient.get).mockClear();

    await result.current.archive.mutateAsync("t1");
    await result.current.unarchive.mutateAsync("t1");

    expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/triggers/t1/archive", {});
    expect(apiClient.post).toHaveBeenCalledWith("/agents/a1/triggers/t1/unarchive", {});
    expect(toast.success).toHaveBeenCalledWith("Routine archived");
    expect(toast.success).toHaveBeenCalledWith(
      "Routine restored. It is paused until you resume it",
    );
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/triggers?include_archived=true"),
    );
  });

  it("surfaces the server's refusal on every mutation instead of failing silently", async () => {
    const { toast } = await import("sonner");
    const refused = new Error("You cannot run this agent");
    vi.mocked(apiClient.post).mockRejectedValue(refused);
    vi.mocked(apiClient.patch).mockRejectedValue(refused);
    vi.mocked(apiClient.delete).mockRejectedValue(refused);
    const result = await hook();

    await expect(
      result.current.create.mutateAsync({ prompt: "x", trigger_type: "schedule" }),
    ).rejects.toThrow(refused);
    await expect(
      result.current.update.mutateAsync({ triggerId: "t1", patch: { prompt: "x" } }),
    ).rejects.toThrow(refused);
    await expect(
      result.current.setActive.mutateAsync({ triggerId: "t1", isActive: false }),
    ).rejects.toThrow(refused);
    await expect(result.current.runNow.mutateAsync("t1")).rejects.toThrow(refused);
    await expect(result.current.remove.mutateAsync("t1")).rejects.toThrow(refused);
    await expect(result.current.rotateSecret.mutateAsync("t1")).rejects.toThrow(refused);
    await expect(result.current.archive.mutateAsync("t1")).rejects.toThrow(refused);
    await expect(result.current.unarchive.mutateAsync("t1")).rejects.toThrow(refused);

    expect(toast.error).toHaveBeenCalledTimes(8);
    expect(toast.error).toHaveBeenCalledWith("You cannot run this agent");
  });
});

it.each([
  { active: true, pending: false },
  { active: false, pending: false },
  { active: true, pending: true },
])("reads bounded history while active=$active pending=$pending", async ({ active, pending }) => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
  const { result } = renderHook(
    () => useTriggerAttempts(trigger({ is_active: active }), 2, pending),
    { wrapper },
  );
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(apiClient.get).toHaveBeenCalledWith("/agents/a1/triggers/t1/attempts?skip=20&limit=10");
});
