import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui";
import type { UsageStats } from "@/types/stats";
import { UsageTabs } from "./usage-tabs";

/** Forty runs over two days: five partial answers, six failures. */
const USAGE = {
  total_runs: 40,
  previous_total_runs: 32,
  partial_runs: 5,
  by_status: [
    { status: "completed", runs: 30 },
    { status: "failed", runs: 4 },
    { status: "budget_exceeded", runs: 2 },
    { status: "cancelled", runs: 4 },
  ],
  timeline: {
    step_seconds: 86400,
    buckets: [
      {
        start: "2026-08-04T00:00:00Z",
        runs: 20,
        completed: 15,
        partial: 5,
        failed: 6,
        cost_usd: "2.5",
      },
      {
        start: "2026-08-05T00:00:00Z",
        runs: 20,
        completed: 15,
        partial: 0,
        failed: 0,
        cost_usd: "10",
      },
    ],
  },
  cost: { period_usd: "12.50", previous_period_usd: "10.00" },
  first_run_at: "2026-01-01T00:00:00Z",
} as unknown as UsageStats;

const show = (usage: Partial<UsageStats> = {}) =>
  render(<UsageTabs usage={{ ...USAGE, ...usage }} />, { wrapper: TooltipProvider });
const tab = (name: string) => screen.getByRole("button", { name: new RegExp(name) });
const bars = () =>
  within(screen.getByRole("list"))
    .getAllByRole("listitem")
    .map((bar) => bar.textContent);

describe("the chart's tabs", () => {
  it("prints how much ran, how much finished and what it cost", () => {
    show();
    expect(tab("Runs")).toHaveTextContent("40");
    expect(tab("Runs")).toHaveTextContent("+25%");
    // A partial answer finished, but not cleanly.
    expect(tab("Finished")).toHaveTextContent("63%");
    expect(tab("Finished")).toHaveTextContent("6 failed");
    expect(tab("Spent|Cost")).toHaveTextContent("$12.50");
    expect(screen.queryByText("Filling up")).toBeNull();
  });

  it("draws the figure that is chosen", async () => {
    show();
    expect(tab("Runs")).toHaveAttribute("aria-pressed", "true");
    expect(bars()).toEqual(["Aug 4: 20 runs, 6 failed", "Aug 5: 20 runs"]);

    await userEvent.click(tab("Finished"));
    // Clean completions, as the share above them is.
    expect(bars()).toEqual(["Aug 4: 10 finished", "Aug 5: 15 finished"]);

    await userEvent.click(tab("Spent|Cost"));
    expect(bars()).toEqual(["Aug 4: $2.50", "Aug 5: $10.00"]);
  });

  it("counts instead of a share while there are too few runs for one", () => {
    show({ total_runs: 3, partial_runs: 0, by_status: [{ status: "completed", runs: 3 }] });
    expect(tab("Finished")).toHaveTextContent("3 of 3");
    expect(tab("Finished")).not.toHaveTextContent("%");
  });

  it("draws the days before the very first run as outlines, not zeros", () => {
    show({
      first_run_at: "2026-08-05T09:00:00Z",
      timeline: {
        step_seconds: 86400,
        buckets: [
          { start: "2026-08-04T00:00:00Z", runs: 0, completed: 0, cost_usd: "0" },
          { start: "2026-08-05T00:00:00Z", runs: 3, completed: 3, cost_usd: "1" },
        ],
      } as UsageStats["timeline"],
    });
    expect(bars()).toEqual(["Aug 5: 3 runs"]);
  });
});
