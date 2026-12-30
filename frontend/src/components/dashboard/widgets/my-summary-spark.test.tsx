import { render } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import type { UsageStats } from "@/types/stats";
import { MySummaryWidget } from "./my-summary";

type FigureProps = { label: string; spark?: number[]; sparkFormat?: (value: number) => string };
const figures = vi.hoisted(() => [] as FigureProps[]);
const usageHolder = vi.hoisted(() => ({ value: null as unknown }));
vi.mock("@/components/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/ui")>()),
  Figure: (props: FigureProps) => {
    figures.push(props);
    return null;
  },
}));
vi.mock("@/hooks/use-waiting-on-me", async (original) => ({
  ...(await original<typeof import("@/hooks/use-waiting-on-me")>()),
  useWaitingOnMe: () => ({ approvals: 0, questions: 0, suggestions: 0, settled: true }),
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => true }),
  useUsageStats: () => ({
    usage: (usageHolder.value ?? {
      total_runs: 0,
      by_status: [],
      cost: { period_usd: "0" },
    }) as UsageStats,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

function renderSummary() {
  figures.length = 0;
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <MySummaryWidget
        title="Your period"
        hint=""
        period={{ preset: "30d", from: "2026-09-14", to: "2026-10-13" }}
      />
    </NextIntlClientProvider>,
  );
}

it("reads the spend sparkline's points as dollars", () => {
  usageHolder.value = null;
  renderSummary();
  const spent = figures.find((figure) => figure.sparkFormat !== undefined);
  expect(spent?.sparkFormat?.(1234.5)).toBe("$1,234.50");
});

it.each([
  [4, false],
  [5, true],
])("draws trend lines only from five runs: %i runs, lines %s", (total, drawn) => {
  usageHolder.value = { total_runs: total, by_status: [], cost: { period_usd: "0" } };
  renderSummary();
  const lines = figures.filter((figure) => figure.spark !== undefined);
  expect(lines.length > 0).toBe(drawn);
});

it("draws the finished sparkline from clean completions, as its value is", () => {
  usageHolder.value = {
    total_runs: 40,
    by_status: [{ status: "completed", runs: 30 }],
    partial_runs: 5,
    timeline: {
      step_seconds: 86400,
      buckets: [
        { start: "2026-10-12T00:00:00Z", runs: 20, completed: 15, partial: 5, cost_usd: "1" },
        { start: "2026-10-13T00:00:00Z", runs: 20, completed: 15, partial: 0, cost_usd: "1" },
      ],
    },
    cost: { period_usd: "2" },
  };
  renderSummary();
  expect(figures.find((figure) => figure.label === "Finished")?.spark).toEqual([10, 15]);
});
