import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import type { CostBlock } from "@/types/stats";

import { SpendWidget } from "./spend";

const useUsageStatsMock = vi.fn();
const useSpendMock = vi.fn();
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [], isLoading: false }) }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
  useProviderCatalog: () => ({ data: undefined }),
  useAgents: () => ({ agents: [] }),
  useMembers: () => ({ members: [] }),
  useSpend: (...args: unknown[]) => useSpendMock(...args),
  useOrganizationList: () => ({ data: [] }),
  usePermissions: () => ({ can: () => true }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-12-01", to: "2026-12-28" };

function renderWidget(totalRuns: number, cost: Partial<CostBlock>, options?: WidgetOptions) {
  useUsageStatsMock.mockReturnValue({
    usage: {
      total_runs: totalRuns,
      cost: {
        period_usd: "0",
        previous_period_usd: "0",
        model_usd: "0",
        eval_usd: "0",
        authoring_usd: "0",
        background_usd: "0",
        ingestion_usd: "0",
        by_provider: [],
        ...cost,
      },
    },
    isLoading: false,
    isStale: false,
    error: null,
    refetch: vi.fn(),
  });
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <SpendWidget title="Spend" period={PERIOD} options={options} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUsageStatsMock.mockReset();
  useSpendMock.mockReset().mockReturnValue({ spend: undefined });
});

const AGENT = { agentId: "a-1" };

describe("what a narrowed card cost", () => {
  it("still shows a bill nobody ran up themselves", () => {
    renderWidget(0, { period_usd: "0.42", background_usd: "0.42" }, AGENT);

    expect(screen.getByText("$0.42")).toBeInTheDocument();
  });

  it("shows runs on a free model as a bill of zero", () => {
    renderWidget(3, {}, AGENT);

    expect(screen.getByText("$0.00")).toBeInTheDocument();
  });

  it("draws no bill only when nothing ran and nothing cost", () => {
    renderWidget(0, {}, { period: "7d" });

    expect(screen.queryByText("$0.00")).toBeNull();
  });

  it("opens the group's bill from a card about a group", () => {
    renderWidget(12, { period_usd: "5.00" }, { groupId: "g-1" });

    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute(
      "href",
      "/runs?group=g-1&tab=spend&period=30d",
    );
  });
});

describe("the organization's month", () => {
  const row = (id: string, cost: string, platform: string) => ({
    agent_id: id,
    agent_slug: id,
    agent_name: `Agent ${id}`,
    cost_usd: cost,
    run_count: 5,
    partial_run_count: 0,
    background_usd: platform,
    background_run_count: 1,
    background_partial_run_count: 0,
  });

  it("ranks agents by what their own runs cost, without the platform's work", () => {
    useSpendMock.mockReturnValue({
      spend: {
        month_to_date_usd: "21.10",
        by_agent: [row("a", "9.00", "8.00"), row("b", "3.00", "0"), row("c", "1.00", "1.00")],
      },
    });
    renderWidget(12, {});

    const names = screen.getAllByRole("link", { name: /^Agent/ });
    expect(names.map((link) => link.textContent)).toEqual(["Agent b", "Agent a"]);
    expect(names[0]).toHaveAttribute("href", "/runs?agent=b&delegated=hide&period=30d");
    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute(
      "href",
      "/runs?tab=spend&period=30d",
    );
  });
});
