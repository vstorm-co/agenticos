import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BudgetHeadroomWidget } from "./budget-headroom";

const PERIOD = { preset: "30d", from: "2026-09-12", to: "2026-10-11" } as const;

let held: string[] = [];

const agent = (id: string, name: string, cap: number | null) => ({
  id,
  name,
  slug: name.toLowerCase(),
  budget_monthly_usd: cap,
});

vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: string) => held.includes(permission) }),
  useOrganizationList: () => ({
    data: [{ id: "o-1", name: "Northwind", monthly_budget_usd: "100" }],
    isLoading: false,
  }),
  useSpend: () => ({
    spend: {
      month_to_date_usd: "40",
      by_agent: [
        { agent_id: "a-near", cost_usd: "9" },
        { agent_id: "a-half", cost_usd: "5" },
        { agent_id: "a-low", cost_usd: "1" },
      ],
    },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useAgents: () => ({
    agents: [
      agent("a-low", "Low", 50),
      agent("a-near", "Near", 10),
      agent("a-free", "Uncapped", null),
      agent("a-half", "Half", 10),
    ],
  }),
}));
vi.mock("@/stores", () => ({
  useOrgStore: (select: (state: { activeOrgId: string }) => unknown) =>
    select({ activeOrgId: "o-1" }),
}));

beforeEach(() => {
  held = [];
});

describe("the budget headroom card", () => {
  it.each(["budgets:manage", "approvals:decide", "org:settings"])(
    "links %s to the tab that holds the cap",
    (permission) => {
      held = [permission];
      render(<BudgetHeadroomWidget title="Budget headroom" period={PERIOD} />);
      expect(screen.getByRole("link", { name: /See all/ })).toHaveAttribute(
        "href",
        "/orgs/o-1/members?tab=governance",
      );
    },
  );

  it("offers no link to a reader who cannot open that tab", () => {
    held = ["runs:view"];
    render(<BudgetHeadroomWidget title="Budget headroom" period={PERIOD} />);
    expect(screen.getByText("Northwind")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /See all/ })).toBeNull();
  });

  it("shows the agents closest to their cap", () => {
    render(<BudgetHeadroomWidget title="Budget headroom" period={PERIOD} />);

    // The organization and the three agents nearest their cap.
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
    expect(screen.getByText("Northwind")).toBeInTheDocument();
    expect(screen.getByText("$40.00 of $100.00")).toBeInTheDocument();
    expect(screen.getByText("Near")).toBeInTheDocument();
    expect(screen.getByText("Half")).toBeInTheDocument();
    expect(screen.getByText("Low")).toBeInTheDocument();
    expect(screen.queryByText("Uncapped")).toBeNull();
  });
});
