import { render } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import type { UsageStats } from "@/types/stats";
import { MySummaryWidget } from "./my-summary";

type FigureProps = { label: string; spark?: number[]; sparkFormat?: (value: number) => string };
const figures = vi.hoisted(() => [] as FigureProps[]);
const runs = vi.hoisted(() => ({ total: 0 }));
vi.mock("@/components/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/ui")>()),
  Figure: (props: FigureProps) => {
    figures.push(props);
    return null;
  },
}));
vi.mock("@/hooks/use-waiting-on-me", async (original) => ({
  ...(await original<typeof import("@/hooks/use-waiting-on-me")>()),
  useWaitingOnMe: () => ({ review: 0, suites: 0, suggestions: 0, settled: true }),
}));
vi.mock("@/hooks", () => ({
  useUsageStats: () => ({
    usage: {
      total_runs: runs.total,
      by_status: [],
      cost: { period_usd: "0" },
    } as unknown as UsageStats,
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
  renderSummary();
  const spent = figures.find((figure) => figure.sparkFormat !== undefined);
  expect(spent?.sparkFormat?.(1234.5)).toBe("$1,234.50");
});

it.each([
  [4, false],
  [5, true],
])("draws trend lines only from five runs: %i runs, lines %s", (total, drawn) => {
  runs.total = total;
  renderSummary();
  const lines = figures.filter((figure) => figure.spark !== undefined);
  expect(lines.length > 0).toBe(drawn);
});
