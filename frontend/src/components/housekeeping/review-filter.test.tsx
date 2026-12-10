import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReviewFilter } from "./review-filter";

const summary = vi.hoisted(() => ({ items: [] as { resource_type: string; count: number }[] }));
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useHousekeepingSummary: () => ({ data: { ...summary, as_of: null, money_visible: false } }),
}));

const OPTIONS = [
  { value: "all", label: "All" },
  { value: "archived", label: "Archived" },
];

beforeEach(() => {
  summary.items = [];
});

describe("the To review control", () => {
  it("lists the list's own views, then To review with what the list holds to review", async () => {
    summary.items = [
      { resource_type: "skill", count: 2 },
      { resource_type: "skill_fork", count: 1 },
      { resource_type: "agent", count: 5 },
    ];
    const onValueChange = vi.fn();
    render(
      <ReviewFilter
        value="all"
        onValueChange={onValueChange}
        options={OPTIONS}
        resourceTypes={["skill", "skill_fork"]}
        aria-label="Show"
      />,
    );

    await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
    const options = screen.getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["All", "Archived", "To review (3)"]);
    await userEvent.click(screen.getByRole("option", { name: "To review (3)" }));
    expect(onValueChange).toHaveBeenCalledWith("review");
  });

  it("offers Hidden by you after To review on a list that shows it", async () => {
    const onValueChange = vi.fn();
    render(
      <ReviewFilter
        value="all"
        onValueChange={onValueChange}
        options={OPTIONS}
        resourceTypes={["agent"]}
        hidden
        aria-label="Show"
      />,
    );

    await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
    const options = screen.getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["All", "Archived", "To review", "Hidden by you"]);
    await userEvent.click(screen.getByRole("option", { name: "Hidden by you" }));
    expect(onValueChange).toHaveBeenCalledWith("hidden");
  });

  it("says To review without a count when there is nothing to review", async () => {
    render(
      <ReviewFilter
        value="review"
        onValueChange={vi.fn()}
        options={OPTIONS}
        resourceTypes={["agent"]}
        aria-label="Show"
      />,
    );

    expect(screen.getByRole("combobox", { name: "Show" })).toHaveTextContent("To review");
  });
});
