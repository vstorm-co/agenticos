import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";
import { useAuthStore } from "@/stores";
import type { User } from "@/types/auth";
import type { UsageStats } from "@/types/stats";
import { MySummaryWidget } from "./my-summary";

const useUsageStatsMock = vi.fn();
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("@/hooks/use-usage-stats", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
}));

const PERIOD: Period = { preset: "30d", from: "2026-09-14", to: "2026-10-13" };

function usage(overrides: Partial<UsageStats> = {}): UsageStats {
  return {
    from: PERIOD.from,
    to: PERIOD.to,
    scope: "own",
    total_runs: 73,
    previous_total_runs: 0,
    by_day: [
      { date: "2026-10-12", runs: 30, completed: 25, cost_usd: "2.00" },
      { date: "2026-10-13", runs: 43, completed: 38, cost_usd: "3.00" },
    ],
    timeline: {
      step_seconds: 86400,
      buckets: [
        { start: "2026-10-12T00:00:00Z", runs: 30, completed: 25, cost_usd: "2.00" },
        { start: "2026-10-13T00:00:00Z", runs: 43, completed: 38, cost_usd: "3.00" },
      ],
    },
    by_surface: null,
    by_agent: null,
    by_status: [
      { status: "completed", runs: 63 },
      { status: "failed", runs: 10 },
    ],
    by_model: null,
    latency_ms: null,
    cost: {
      period_usd: "5.00",
      previous_period_usd: "0",
      model_usd: "5.00",
      background_usd: "0",
      ingestion_usd: "0",
      by_provider: [],
    },
    active_users: null,
    pending_approvals: 1,
    agent_id: null,
    by_version: null,
    ...overrides,
  } as UsageStats;
}

function renderWidget(state: Record<string, unknown>, period = PERIOD) {
  useUsageStatsMock.mockReturnValue({
    usage: null,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
    ...state,
  });
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <MySummaryWidget title="Your period" period={period} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useAuthStore.setState({ user: { id: "user-1" } as User });
  useUsageStatsMock.mockReset();
});

describe("a person's own period", () => {
  it("reads the caller's own usage, for the period on screen", () => {
    renderWidget({ usage: usage() });

    expect(useUsageStatsMock).toHaveBeenCalledWith(
      { from: PERIOD.from, to: PERIOD.to },
      expect.objectContaining({ scope: "own" }),
    );
  });

  it("does not name a period the person chose by its days", () => {
    renderWidget({ usage: usage() });
    expect(screen.getAllByText("Last 30 days").length).toBeGreaterThan(0);
    cleanup();
    renderWidget({ usage: usage() }, { ...PERIOD, preset: "custom" });
    expect(screen.queryByText("Last 30 days")).toBeNull();
  });

  it("offers a retry when the read fails, and a skeleton while it loads", async () => {
    const refetch = vi.fn();
    renderWidget({ error: new Error("502"), refetch });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("holds a skeleton while the first read is in flight", () => {
    renderWidget({ isLoading: true });

    expect(screen.queryByText("Your runs")).toBeNull();
  });
});
