import { render } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import type { UsageStats } from "@/types/stats";
import { SummaryWidget } from "./summary";

const figures = vi.hoisted(() => [] as { label: string; spark?: number[] }[]);
vi.mock("@/components/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/ui")>()),
  Figure: (props: { label: string; spark?: number[] }) => {
    figures.push(props);
    return null;
  },
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => true }),
  useUsageStats: () => ({
    usage: {
      total_runs: 40,
      partial_runs: 5,
      by_status: [{ status: "completed", runs: 30 }],
      timeline: {
        step_seconds: 86400,
        buckets: [
          { start: "2026-08-04T00:00:00Z", runs: 20, completed: 15, partial: 5, cost_usd: "1" },
          { start: "2026-08-05T00:00:00Z", runs: 20, completed: 15, partial: 0, cost_usd: "1" },
        ],
      },
      cost: { period_usd: "2" },
    } as unknown as UsageStats,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

it("draws the completed sparkline from clean completions, as its value is", () => {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <SummaryWidget
        title="At a glance"
        hint=""
        period={{ preset: "30d", from: "2026-07-07", to: "2026-08-05" }}
      />
    </NextIntlClientProvider>,
  );

  expect(figures.find((figure) => figure.label === "Completed")?.spark).toEqual([10, 15]);
});
