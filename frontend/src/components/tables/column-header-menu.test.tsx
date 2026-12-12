import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ColumnHeaderMenu } from "./column-header-menu";
import type { ColumnDef } from "@/types/tables";

const seats: ColumnDef = {
  id: "c1",
  label: "Seats",
  type: "integer",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};

function actions() {
  return {
    onSort: vi.fn(),
    onRename: vi.fn(),
    onChangeType: vi.fn(),
    onFill: vi.fn(),
    onHide: vi.fn(),
    onArchive: vi.fn(),
  };
}

describe("ColumnHeaderMenu", () => {
  it("shows which way the grid is sorted by this column", () => {
    const { rerender } = render(
      <ColumnHeaderMenu column={seats} sort={{ by: "c1", direction: "asc" }} actions={actions()} />,
    );
    expect(screen.getByRole("button", { name: "Seats column actions" })).toBeInTheDocument();
    rerender(
      <ColumnHeaderMenu
        column={seats}
        sort={{ by: "c1", direction: "desc" }}
        actions={actions()}
      />,
    );
    rerender(
      <ColumnHeaderMenu
        column={seats}
        sort={{ by: "created_at", direction: "asc" }}
        actions={actions()}
      />,
    );
  });

  it.each([
    ["Sort ascending", "onSort", { by: "c1", direction: "asc" }],
    ["Sort descending", "onSort", { by: "c1", direction: "desc" }],
    ["Rename", "onRename", seats],
    ["Change type", "onChangeType", seats],
    ["Fill with an agent", "onFill", seats],
    ["Hide in this view", "onHide", seats],
    ["Archive column", "onArchive", seats],
  ] as const)("%s", async (item, handler, argument) => {
    const user = userEvent.setup();
    const handlers = actions();
    render(
      <ColumnHeaderMenu
        column={seats}
        sort={{ by: "created_at", direction: "asc" }}
        actions={handlers}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Seats column actions" }));
    await user.click(screen.getByRole("menuitem", { name: item }));

    expect(handlers[handler]).toHaveBeenCalledWith(argument);
  });

  it("moves a column either way, and disables a way it cannot go", async () => {
    const user = userEvent.setup();
    const onMove = vi.fn();
    const canMove = vi.fn((_column: ColumnDef, step: number) => step > 0);
    render(
      <ColumnHeaderMenu
        column={seats}
        sort={{ by: "created_at", direction: "asc" }}
        actions={{ ...actions(), onMove, canMove }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Seats column actions" }));
    expect(screen.getByRole("menuitem", { name: "Move left" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await user.click(screen.getByRole("menuitem", { name: "Move right" }));
    expect(onMove).toHaveBeenCalledWith(seats, 1);
  });

  it("moves a column left when it can go that way", async () => {
    const user = userEvent.setup();
    const onMove = vi.fn();
    render(
      <ColumnHeaderMenu
        column={seats}
        sort={{ by: "created_at", direction: "asc" }}
        actions={{ ...actions(), onMove, canMove: () => true }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Seats column actions" }));
    await user.click(screen.getByRole("menuitem", { name: "Move left" }));
    expect(onMove).toHaveBeenCalledWith(seats, -1);
  });

  it("offers only sorting and hiding to someone who may not change the columns", async () => {
    const user = userEvent.setup();
    render(
      <ColumnHeaderMenu
        column={seats}
        sort={{ by: "created_at", direction: "asc" }}
        actions={{ onSort: vi.fn(), onHide: vi.fn() }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Seats column actions" }));

    expect(screen.getByRole("menuitem", { name: /hide/i })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /rename/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /archive/i })).not.toBeInTheDocument();
  });

  it("offers no sort for a column the service cannot sort", async () => {
    const user = userEvent.setup();
    render(
      <ColumnHeaderMenu
        column={{ ...seats, type: "multi_select" }}
        sort={{ by: "created_at", direction: "asc" }}
        actions={actions()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Seats column actions" }));

    expect(screen.queryByRole("menuitem", { name: "Sort ascending" })).not.toBeInTheDocument();
  });
});

it("offers no type change for a column whose values read as nothing else", async () => {
  const user = userEvent.setup();
  render(
    <ColumnHeaderMenu
      column={{ ...seats, type: "link", link_table_id: "t2" }}
      sort={{ by: "created_at", direction: "asc" }}
      actions={actions()}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Seats column actions" }));
  expect(screen.getByRole("menuitem", { name: "Rename" })).toBeInTheDocument();
  expect(screen.queryByRole("menuitem", { name: "Change type" })).not.toBeInTheDocument();
});

it("marks a column an agent fills, and offers its settings rather than a new fill", async () => {
  const user = userEvent.setup();
  const filled: ColumnDef = {
    ...seats,
    fill: {
      agent_id: "a1",
      instruction: "Count the seats.",
      reads: ["c2"],
      when_added: false,
      when_inputs_change: false,
      review_when_unsure: true,
      configured_by: "u1",
    },
  };
  render(
    <ColumnHeaderMenu
      column={filled}
      sort={{ by: "created_at", direction: "asc" }}
      actions={actions()}
    />,
  );
  expect(screen.getByRole("img", { name: "Filled by an agent" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Seats column actions" }));
  expect(screen.getByRole("menuitem", { name: "Agent fill settings" })).toBeInTheDocument();
});

it("offers no agent for a column of a type an agent cannot fill", async () => {
  const user = userEvent.setup();
  render(
    <ColumnHeaderMenu
      column={{ ...seats, type: "multi_select" }}
      sort={{ by: "created_at", direction: "asc" }}
      actions={actions()}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Seats column actions" }));
  expect(screen.queryByRole("menuitem", { name: "Fill with an agent" })).not.toBeInTheDocument();
});
