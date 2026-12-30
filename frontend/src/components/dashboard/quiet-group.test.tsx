import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Group } from "@/types/groups";

import { QuietGroup } from "./quiet-group";

const data = vi.hoisted(() => ({
  usage: null as { total_runs: number; cost?: { period_usd: string } } | null,
  isStale: false,
}));

vi.mock("@/hooks", () => ({
  useUsageStats: () => ({ usage: data.usage, isStale: data.isStale }),
}));

const GROUP: Group = {
  id: "g1",
  organization_id: "o1",
  name: "Engineering",
  description: null,
  icon: null,
  monthly_budget_usd: null,
  member_count: 4,
  created_at: "2026-10-01T00:00:00Z",
};
const PERIOD = { preset: "30d" as const, from: "2026-09-15", to: "2026-10-14" };

beforeEach(() => {
  data.usage = null;
  data.isStale = false;
});

function renderQuiet(props: Partial<Parameters<typeof QuietGroup>[0]> = {}) {
  return render(
    <QuietGroup group={GROUP} period={PERIOD} {...props}>
      <p>the cards</p>
    </QuietGroup>,
  );
}

describe("a group's dashboard", () => {
  it("shows its cards while the usage loads and once it ran anything", () => {
    renderQuiet();
    expect(screen.getByText("the cards")).toBeInTheDocument();

    data.usage = { total_runs: 3 };
    renderQuiet();
    expect(screen.getAllByText("the cards")).toHaveLength(2);
  });

  it("says once that a quiet group ran nothing, and where to go", async () => {
    data.usage = { total_runs: 0 };
    const onWiden = vi.fn();
    renderQuiet({ onWiden });

    expect(screen.queryByText("the cards")).toBeNull();
    expect(
      screen.getByRole("heading", { name: "Engineering ran nothing in this period" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/None of its 4 members ran an agent/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the group/ })).toHaveAttribute(
      "href",
      "/groups/g1",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show the last 90 days" }));
    expect(onWiden).toHaveBeenCalled();
  });

  it("says what a group that ran nothing still cost, and only when it did", () => {
    data.usage = { total_runs: 0, cost: { period_usd: "0" } };
    const { unmount } = renderQuiet();
    expect(screen.queryByText(/still cost/)).toBeNull();
    unmount();

    data.usage = { total_runs: 0, cost: { period_usd: "1.20" } };
    renderQuiet();
    expect(
      screen.getByText("Work for the group still cost $1.20 in this period."),
    ).toBeInTheDocument();
  });

  it("marks the last period's words, and not the buttons, while the next one loads", () => {
    const card = (period: typeof PERIOD) => (
      <QuietGroup group={GROUP} period={period} onWiden={vi.fn()}>
        <p>the cards</p>
      </QuietGroup>
    );
    data.usage = { total_runs: 0 };
    const { rerender } = render(card(PERIOD));
    expect(screen.getByRole("heading").closest("[aria-busy='true']")).toBeNull();

    data.isStale = true;
    rerender(card({ ...PERIOD, from: "2026-10-01" }));
    expect(screen.getByRole("heading").closest("[aria-busy='true']")).not.toBeNull();
    const widen = screen.getByRole("button", { name: "Show the last 90 days" });
    expect(widen.closest("[aria-busy='true']")).toBeNull();
  });

  it("says nothing about the next group from the last one's answer", () => {
    const support = { ...GROUP, id: "g2", name: "Support" };
    const view = (group: Group) => (
      <QuietGroup group={group} period={PERIOD}>
        <p>the cards</p>
      </QuietGroup>
    );
    data.usage = { total_runs: 0, cost: { period_usd: "1.20" } };
    const { rerender } = render(view(GROUP));

    data.isStale = true;
    rerender(view(support));
    expect(screen.getByText("the cards")).toBeInTheDocument();
    expect(screen.queryByRole("heading")).toBeNull();

    data.isStale = false;
    data.usage = { total_runs: 0 };
    rerender(view(support));
    expect(
      screen.getByRole("heading", { name: "Support ran nothing in this period" }),
    ).toBeInTheDocument();
  });

  it("keeps the same cards on screen from one group to the next, so they can dim", () => {
    const view = (group: Group) => (
      <QuietGroup group={group} period={PERIOD}>
        <p>the cards</p>
      </QuietGroup>
    );
    data.usage = { total_runs: 3 };
    const { rerender } = render(view(GROUP));
    const cards = screen.getByText("the cards");

    data.isStale = true;
    rerender(view({ ...GROUP, id: "g2", name: "Support" }));

    expect(screen.getByText("the cards")).toBe(cards);
  });

  it("offers no wider window when it already shows the widest", () => {
    data.usage = { total_runs: 0 };
    renderQuiet();

    expect(screen.queryByRole("button", { name: "Show the last 90 days" })).toBeNull();
  });
});
