import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { AgentSpendCard } from "./agent-spend-card";

const state = vi.hoisted(() => ({
  can: true,
  stats: {} as { usage?: unknown; isLoading?: boolean; error?: Error },
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => state.can }) }));
vi.mock("@/hooks/use-usage-stats", () => ({ useUsageStats: () => state.stats }));

const show = (cap: number | null) =>
  render(
    <AgentSpendCard agentId="a" cap={cap} canEdit>
      <input aria-label="Limit" />
    </AgentSpendCard>,
  );

beforeEach(() => {
  state.can = true;
  state.stats = {
    usage: {
      cost: { period_usd: "5" },
      granularity: "day",
      timeline: { buckets: [{ start: "2026-12-01", runs: 1, cost_usd: "5" }] },
    },
  };
});

it("sets the month's spend against the limit, which is edited in a dialog", async () => {
  show(10);
  expect(screen.getByRole("meter")).toHaveAccessibleName(/\$5\.00.*\$10\.00/);
  expect(screen.queryByLabelText("Limit")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Change limit" }));
  expect(screen.getByLabelText("Limit")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.queryByLabelText("Limit")).toBeNull();
});

it("says what is left, what a run costs and where the month is heading", () => {
  state.stats = { usage: { ...(state.stats.usage as object), total_runs: 4 } };
  show(4);
  const fact = (label: string) => screen.getByText(label).nextElementSibling;
  // Spent past the limit is nothing left, never a debt.
  expect(fact("Left")).toHaveTextContent("$0.00");
  expect(fact("Runs")).toHaveTextContent("4");
  expect(fact("Per run")).toHaveTextContent("$1.25");
  expect(fact("At this pace")).toHaveTextContent("$");
});

it("has nothing to measure without a limit", () => {
  show(null);
  expect(screen.getAllByText("$5.00")[0]).toBeInTheDocument();
  expect(screen.queryByText("Left")).toBeNull();
  expect(screen.queryByRole("meter")).toBeNull();
});

it("never shows a failed or a loading read as no spend", () => {
  state.stats = { error: new Error("down") };
  const { rerender } = show(10);
  expect(screen.getByText("—")).toBeInTheDocument();
  state.stats = { isLoading: true };
  rerender(
    <AgentSpendCard agentId="a" cap={10} canEdit>
      <i />
    </AgentSpendCard>,
  );
  expect(screen.queryByText("—")).toBeNull();
  expect(screen.queryByText(/\$0/)).toBeNull();
});

it("leaves only the limit to somebody who may not read runs", () => {
  state.can = false;
  state.stats = {};
  show(10);
  expect(screen.getByText("$10.00")).toBeInTheDocument();
  expect(screen.queryByText("—")).toBeNull();
});
