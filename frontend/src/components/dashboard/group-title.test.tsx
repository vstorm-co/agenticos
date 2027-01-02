import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { Group } from "@/types/groups";
import { GroupTitle } from "./group-title";

const GROUPS = [
  { id: "g1", name: "Finance", icon: null },
  { id: "g2", name: "Sales", icon: "briefcase" },
] as unknown as Group[];

it("names the group and moves to another", async () => {
  const onChange = vi.fn();
  render(<GroupTitle group={GROUPS[0]!} groups={GROUPS} onChange={onChange} />);

  await userEvent.click(screen.getByRole("button", { name: "Choose a group: Finance" }));
  expect(screen.getByRole("menuitemcheckbox", { name: "Finance" })).toBeChecked();
  await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "Sales" }));
  expect(onChange).toHaveBeenCalledWith("g2");
});

it("is only a name for the reader's one group", () => {
  render(<GroupTitle group={GROUPS[0]!} groups={GROUPS.slice(0, 1)} onChange={vi.fn()} />);
  expect(screen.getByText("Finance")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});
