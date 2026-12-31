import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DepartmentBudget } from "./department-budget";
import type { Group } from "@/types/groups";

vi.mock("@/hooks", () => ({
  useGroupSpend: () => ({
    spend: { items: [{ group_id: "g1", spent_usd: "9.33", run_count: 15 }] },
    isLoading: false,
    error: null,
  }),
}));

describe("DepartmentBudget", () => {
  it.each([
    ["20", /^This figure leaves out .* platform work, because the monthly budget does not limit/],
    [null, /^This figure leaves out routines, watches and most platform work\. See the full/],
  ])("says what its month leaves out, with a cap of %s", (cap, sentence) => {
    const group = { id: "g1", name: "Finance", monthly_budget_usd: cap } as Group;
    render(<DepartmentBudget orgId="o1" group={group} />);

    expect(screen.getByText("15 runs")).toBeVisible();
    expect(screen.getByText("$9.33")).toBeVisible();
    expect(screen.getByText(/^This figure leaves out/)).toHaveTextContent(sentence);
    expect(
      screen.getByRole("link", { name: "See the full spend on the group's dashboard" }),
    ).toHaveAttribute("href", "/dashboard?view=group&group=g1&period=tm");
  });
});
