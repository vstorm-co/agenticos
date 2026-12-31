import { QueryClient, QueryClientProvider, focusManager } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useAgentAttention,
  usePeopleUsage,
  useRatingsSummary,
  useUsageByHour,
  useUsageStats,
  useVersionUsage,
} from "./use-usage-stats";
import { apiClient } from "@/lib/api-client";
import { DASHBOARD_STALE_MS } from "@/lib/query-freshness";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn() },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const PERIOD = { from: "2026-07-06", to: "2026-08-04" };

describe("useUsageStats", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks for the window at org scope by default", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ total_runs: 3 });
    const { result } = renderHook(() => useUsageStats(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: { from: PERIOD.from, to: PERIOD.to, scope: "org" },
    });
    expect(result.current.usage).toEqual({ total_runs: 3 });
  });

  it("asks for the caller's own rows when scoped so", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ total_runs: 1 });
    const { result } = renderHook(() => useUsageStats(PERIOD, { scope: "own" }), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: { from: PERIOD.from, to: PERIOD.to, scope: "own" },
    });
  });

  it("carries a card's own narrowing, and keys the answer on it", async () => {
    // A card pinned to one agent and a card asking about everybody are two
    // questions. Sent as parameters, and part of the query key - shared, each
    // would show the other's answer.
    vi.mocked(apiClient.get).mockResolvedValue({ total_runs: 2 });
    const { result } = renderHook(
      () => useUsageStats(PERIOD, { filter: { agentId: "agent-1", userId: "user-1" } }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        scope: "org",
        agent_id: "agent-1",
        user_id: "user-1",
      },
    });
  });

  it("narrows to a group's members on the group view", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ total_runs: 1 });
    const { result } = renderHook(() => useUsageStats(PERIOD, { filter: { groupId: "g-1" } }), {
      wrapper,
    });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: { from: PERIOD.from, to: PERIOD.to, scope: "org", group_id: "g-1" },
    });
  });

  it("asks the hourly grid for one agent when a card is pinned to it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ by_hour: [] });
    const { result } = renderHook(
      () => useUsageByHour(PERIOD, { filter: { agentId: "agent-1" } }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        scope: "org",
        group_by: "hour",
        agent_id: "agent-1",
      },
    });
  });

  it("fetches nothing when the widget's gate said no", () => {
    renderHook(() => useUsageStats(PERIOD, { enabled: false }), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("hands back the failure rather than empty numbers", async () => {
    // Zero runs and a refused read look identical on a chart; only one of
    // them deserves the error card.
    vi.mocked(apiClient.get).mockRejectedValue(new Error("Insufficient permissions"));
    const { result } = renderHook(() => useUsageStats(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.error).toBeTruthy());
    expect(result.current.usage).toBeNull();
  });
});

describe("useVersionUsage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks the version question for one agent", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ by_version: [{ version: 3, runs: 10 }] });
    const { result } = renderHook(() => useVersionUsage("agent-1", PERIOD), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        group_by: "version",
        agent_id: "agent-1",
      },
    });
    expect(result.current.byVersion).toEqual([{ version: 3, runs: 10 }]);
  });

  it("asks to leave out what the agent did for another agent", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ by_version: [] });
    renderHook(() => useVersionUsage("agent-1", PERIOD, { delegated: false }), { wrapper });

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledOnce());
    expect(vi.mocked(apiClient.get).mock.calls[0]?.[1]).toEqual({
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        group_by: "version",
        agent_id: "agent-1",
        include_delegations: "false",
      },
    });
  });

  it("asks nothing while no agent qualifies", () => {
    renderHook(() => useVersionUsage(null, PERIOD), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("stays quiet when disabled even with an agent", () => {
    renderHook(() => useVersionUsage("agent-1", PERIOD, { enabled: false }), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("usePeopleUsage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks the person dimension with a bounded row count", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ by_user: [] });
    const { result } = renderHook(() => usePeopleUsage(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        scope: "org",
        group_by: "user",
        limit: "6",
      },
    });
  });

  it("keeps a group's narrowing on the person rows", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ by_user: [] });
    const { result } = renderHook(
      () => usePeopleUsage(PERIOD, { filter: { groupId: "g-1", userId: "ignored" } }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        scope: "org",
        group_by: "user",
        limit: "6",
        group_id: "g-1",
      },
    });
  });

  it("hands back the rows it was given", async () => {
    const row = {
      user_id: "u1",
      email: "k.nowak@example.com",
      full_name: null,
      runs: 381,
      cost_usd: "15.60",
      background_usd: "0.40",
      last_run_at: "2026-08-04T09:30:00Z",
    };
    vi.mocked(apiClient.get).mockResolvedValue({ by_user: [row] });
    const { result } = renderHook(() => usePeopleUsage(PERIOD, { limit: 3 }), { wrapper });

    await waitFor(() => expect(result.current.byUser).toEqual([row]));
    expect(apiClient.get).toHaveBeenCalledWith(
      "/stats/usage",
      expect.objectContaining({ params: expect.objectContaining({ limit: "3" }) }),
    );
  });

  it("hands back the people who only cost money apart from the rows", async () => {
    const withoutUse = { people: 3, cost_usd: "0.42" };
    vi.mocked(apiClient.get).mockResolvedValue({ by_user: [], people_without_use: withoutUse });
    const { result } = renderHook(() => usePeopleUsage(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.withoutUse).toEqual(withoutUse));
  });

  it("answers with no rows rather than undefined while it loads", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => usePeopleUsage(PERIOD), { wrapper });

    expect(result.current.byUser).toEqual([]);
    expect(result.current.withoutUse).toBeNull();
  });

  it("carries a card's own narrowing, and keys the answer on it", async () => {
    // A card pinned to one agent and a card asking about everybody are two
    // questions. Sent as parameters, and part of the query key - shared, each
    // would show the other's answer.
    vi.mocked(apiClient.get).mockResolvedValue({ total_runs: 2 });
    const { result } = renderHook(
      () => useUsageStats(PERIOD, { filter: { agentId: "agent-1", userId: "user-1" } }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        scope: "org",
        agent_id: "agent-1",
        user_id: "user-1",
      },
    });
  });

  it("asks the hourly grid for one agent when a card is pinned to it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ by_hour: [] });
    const { result } = renderHook(
      () => useUsageByHour(PERIOD, { filter: { agentId: "agent-1" } }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/usage", {
      params: {
        from: PERIOD.from,
        to: PERIOD.to,
        scope: "org",
        group_by: "hour",
        agent_id: "agent-1",
      },
    });
  });

  it("fetches nothing when the widget's gate said no", () => {
    renderHook(() => usePeopleUsage(PERIOD, { enabled: false }), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("useRatingsSummary", () => {
  beforeEach(() => vi.clearAllMocks());

  it("reads the organization's answers by default", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ total_ratings: 214, like_count: 195 });
    const { result } = renderHook(() => useRatingsSummary(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/ratings/summary", {
      params: { from: PERIOD.from, to: PERIOD.to, scope: "org" },
    });
    expect(result.current.ratings).toEqual({ total_ratings: 214, like_count: 195 });
  });

  it("narrows to the caller's own conversations when asked", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ total_ratings: 37 });
    const { result } = renderHook(() => useRatingsSummary(PERIOD, { scope: "own" }), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/ratings/summary", {
      params: { from: PERIOD.from, to: PERIOD.to, scope: "own" },
    });
  });

  it("fetches nothing when disabled", () => {
    renderHook(() => useRatingsSummary(PERIOD, { enabled: false }), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("hands back the failure with no summary", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("boom"));
    const { result } = renderHook(() => useRatingsSummary(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.error).toBeTruthy());
    expect(result.current.ratings).toBeNull();
  });
});

describe("dashboard freshness", () => {
  beforeEach(() => vi.clearAllMocks());

  /** The app's real defaults - without them this test proves nothing. */
  function appWrapper({ children }: { children: ReactNode }) {
    const client = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: 5 * 60 * 1000, refetchOnWindowFocus: false },
      },
    });
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }

  it("reuses its answer for half an hour, then asks again when the tab is looked at", async () => {
    // Half an hour because what moves is pushed: the live feed marks runs stale
    // as they change. A focus inside the window costs nothing.
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.mocked(apiClient.get).mockResolvedValue({ total_runs: 1 });
      const { result } = renderHook(() => useUsageStats(PERIOD), { wrapper: appWrapper });
      await waitFor(() => expect(result.current.isLoading).toBe(false));

      focusManager.setFocused(false);
      focusManager.setFocused(true);
      expect(apiClient.get).toHaveBeenCalledTimes(1);

      vi.setSystemTime(Date.now() + DASHBOARD_STALE_MS + 1);
      focusManager.setFocused(false);
      focusManager.setFocused(true);

      await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("useAgentAttention", () => {
  beforeEach(() => vi.clearAllMocks());

  it("reads the agents that need a look in the window, and nothing while held back", async () => {
    const item = {
      agent_id: "a1",
      name: "Refund desk",
      rated_down: 5,
      failed_runs: 0,
      failing_suites: 1,
      can_edit: true,
    };
    vi.mocked(apiClient.get).mockResolvedValue({ from: PERIOD.from, to: PERIOD.to, items: [item] });
    const { result } = renderHook(() => useAgentAttention(PERIOD), { wrapper });

    await waitFor(() => expect(result.current.agents).toEqual([item]));
    expect(apiClient.get).toHaveBeenCalledWith("/stats/attention", {
      params: { from: PERIOD.from, to: PERIOD.to },
    });

    vi.mocked(apiClient.get).mockClear();
    const held = renderHook(() => useAgentAttention(PERIOD, { enabled: false }), { wrapper });
    expect(held.result.current.agents).toEqual([]);
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("the last window's answer, while the next one loads", () => {
  beforeEach(() => vi.clearAllMocks());

  it.each([
    ["useUsageStats", (period: typeof PERIOD) => useUsageStats(period)],
    ["useVersionUsage", (period: typeof PERIOD) => useVersionUsage("a1", period)],
    ["usePeopleUsage", (period: typeof PERIOD) => usePeopleUsage(period)],
    ["useUsageByHour", (period: typeof PERIOD) => useUsageByHour(period)],
    ["useRatingsSummary", (period: typeof PERIOD) => useRatingsSummary(period)],
    ["useAgentAttention", (period: typeof PERIOD) => useAgentAttention(period)],
  ])("%s says that it is old", async (_, useAnswer) => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({});
    const { result, rerender } = renderHook(({ period }) => useAnswer(period), {
      wrapper,
      initialProps: { period: PERIOD },
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isStale).toBe(false);

    vi.mocked(apiClient.get).mockReturnValueOnce(new Promise(() => {}));
    rerender({ period: { ...PERIOD, from: "2026-08-01" } });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.isStale).toBe(true);
  });
});
