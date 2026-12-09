import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { KanbanSettings } from "./kanban-settings";
import type { ColumnDef } from "@/types/tables";

function column(id: string, label: string, type: ColumnDef["type"]): ColumnDef {
  return { id, label, type, nullable: true, default: null, options: [], archived: false };
}

const STATUS: ColumnDef = {
  ...column("status", "Status", "single_select"),
  options: [
    { id: "todo", label: "To do", archived: false },
    { id: "gone", label: "Parked", archived: true },
  ],
};
const COLUMNS = [
  column("title", "Title", "text"),
  STATUS,
  column("epic", "Epic", "single_select"),
  column("owner", "Owner", "user"),
  column("points", "Points", "integer"),
];

describe("KanbanSettings", () => {
  it("offers rows by a choice, person or agent other than the lanes, and sums numbers", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={onChange} />,
    );

    await user.click(screen.getByRole("combobox", { name: "Rows" }));
    expect(screen.queryByRole("option", { name: "Status" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Title" })).toBeNull();
    expect(screen.getByRole("option", { name: "Owner" })).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Epic" }));
    expect(onChange).toHaveBeenLastCalledWith({ swimlane_by: "epic" });

    await user.click(screen.getByRole("combobox", { name: "Sum" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "None",
      "Points",
    ]);
  });

  it("keeps a limit per live lane, saved when the field is left, and drops an emptied one", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const { rerender } = render(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={onChange} />,
    );
    expect(screen.queryByLabelText("Parked")).toBeNull();

    await user.type(screen.getByLabelText("To do"), "4000");
    await user.tab();
    expect(onChange).toHaveBeenLastCalledWith({ column_limits: { todo: 999 } });

    rerender(
      <KanbanSettings
        columns={COLUMNS}
        groupColumn={STATUS}
        config={{ column_limits: { todo: 3 } }}
        onChange={onChange}
      />,
    );
    await user.clear(screen.getByLabelText("To do"));
    await user.tab();
    expect(onChange).toHaveBeenLastCalledWith({ column_limits: {} });
  });
});
