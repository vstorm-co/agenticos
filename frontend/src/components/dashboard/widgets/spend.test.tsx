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
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
  useProviderCatalog: () => ({ data: undefined }),
  useAgents: () => ({ agents: [] }),
  useMembers: () => ({ members: [] }),
  useSpend: (...args: unknown[]) => useSpendMock(...args),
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
        <SpendWidget title="Spend" hint="" period={PERIOD} options={options} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUsageStatsMock.mockReset();
  useSpendMock.mockReset().mockReturnValue({ spend: undefined });
});

describe("what the period cost", () => {
  it("names every part of the bill something was spent on, the platform's work among them", () => {
    renderWidget(12, {
      period_usd: "8.00",
      model_usd: "5.00",
      eval_usd: "1.00",
      authoring_usd: "0.50",
      background_usd: "0.75",
      ingestion_usd: "0.75",
    });

    expect(
      screen.getByText(
        "$5.00 on agent work · $1.00 on evals · $0.50 on improvements · $0.75 on platform work · $0.75 on indexing",
      ),
    ).toBeInTheDocument();
  });

  it("splits nothing when the agents' models are the whole bill", () => {
    renderWidget(12, { period_usd: "5.00", model_usd: "5.00" });

    expect(screen.getByText("$5.00 spent")).toBeInTheDocument();
    expect(screen.queryByText(/on agent work/)).toBeNull();
  });

  it("still shows a bill nobody ran up themselves", () => {
    renderWidget(0, { period_usd: "0.42", background_usd: "0.42" });

    expect(screen.getByText("$0.42 spent")).toBeInTheDocument();
    expect(screen.getByText("$0.00 on agent work · $0.42 on platform work")).toBeInTheDocument();
  });

  it("shows runs on a free model as a bill of zero", () => {
    renderWidget(3, {});

    expect(screen.getByText("$0.00 spent")).toBeInTheDocument();
  });

  it("says nothing was spent only when nothing ran and nothing cost", () => {
    renderWidget(0, {});

    expect(screen.getByText(messages.dashboard.widgets.spend.empty.title)).toBeInTheDocument();
  });

  it("opens the Spend tab of Activity for the same period", () => {
    renderWidget(12, { period_usd: "5.00" });

    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute(
      "href",
      "/runs?tab=spend&period=30d",
    );
  });

  it("opens the group's bill from a card about a group", () => {
    renderWidget(12, { period_usd: "5.00" }, { groupId: "g-1" });

    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute(
      "href",
      "/runs?group=g-1&tab=spend&period=30d",
    );
  });
});

describe("the month so far", () => {
  beforeEach(() => useSpendMock.mockReturnValue({ spend: { month_to_date_usd: "21.10" } }));

  it.each([
    ["with nothing chosen", undefined],
    ["with its own period", { period: "7d" as const }],
  ])("stands under the organization's bill %s", (_, options) => {
    renderWidget(12, { period_usd: "5.00" }, options);

    expect(screen.getByText("This month so far: $21.10")).toBeInTheDocument();
  });

  it.each([
    ["a group", { groupId: "g-1" }],
    ["an agent", { agentId: "a-1" }],
    ["a person", { userId: "u-1" }],
  ])("is left out for %s, whose month nobody counted", (_, options) => {
    renderWidget(12, { period_usd: "2.22" }, options);

    expect(screen.getByText("$2.22 spent")).toBeInTheDocument();
    expect(screen.queryByText(/This month so far/)).toBeNull();
    expect(useSpendMock).toHaveBeenLastCalledWith(30, { enabled: false });
  });
});
