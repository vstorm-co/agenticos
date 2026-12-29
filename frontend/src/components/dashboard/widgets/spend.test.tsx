import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";
import type { CostBlock } from "@/types/stats";

import { SpendWidget } from "./spend";

const useUsageStatsMock = vi.fn();
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
  useProviderCatalog: () => ({ data: undefined }),
  useSpend: () => ({ spend: undefined }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-12-01", to: "2026-12-28" };

function renderWidget(totalRuns: number, cost: Partial<CostBlock>) {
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
        <SpendWidget title="Spend" hint="" period={PERIOD} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => useUsageStatsMock.mockReset());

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
        "$5.00 on models · $1.00 on evals · $0.50 on improvements · $0.75 on platform work · $0.75 on indexing",
      ),
    ).toBeInTheDocument();
  });

  it("splits nothing when the agents' models are the whole bill", () => {
    renderWidget(12, { period_usd: "5.00", model_usd: "5.00" });

    expect(screen.getByText("$5.00 spent")).toBeInTheDocument();
    expect(screen.queryByText(/on models/)).toBeNull();
  });

  it("still shows a bill nobody ran up themselves", () => {
    renderWidget(0, { period_usd: "0.42", background_usd: "0.42" });

    expect(screen.getByText("$0.42 spent")).toBeInTheDocument();
    expect(screen.getByText("$0.00 on models · $0.42 on platform work")).toBeInTheDocument();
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
});
