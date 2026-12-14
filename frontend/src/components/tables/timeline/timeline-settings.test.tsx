import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ColumnDef, TimelineConfig } from "@/types/tables";

import { TimelineSettings, timelineStarts } from "./timeline-settings";

const column = (
  id: string,
  type: ColumnDef["type"],
  extra: Partial<ColumnDef> = {},
): ColumnDef => ({
  id,
  label: id,
  type,
  nullable: true,
  default: null,
  options: [],
  archived: false,
  ...extra,
});
const COLUMNS = [
  column("name", "text"),
  column("start", "date"),
  column("due", "date"),
  column("shipped", "date"),
  column("opens", "datetime"),
  column("closes", "datetime"),
  column("lonely", "datetime", { archived: true }),
  column("stage", "single_select"),
  column("project", "link", { link_table_id: "t2" }),
  column("blocked", "link", { link_table_id: "t1" }),
  column("owner", "user"),
  column("agent", "multi_agent"),
  column("done", "number"),
  column("total", "rollup"),
  column("release", "boolean"),
];
const CONFIG: TimelineConfig = {
  start_field: "start",
  end_field: "due",
  title_field: null,
  group_by: null,
  status_field: null,
  owner_field: null,
  progress_field: null,
  dependency_field: null,
  line_field: null,
  scale: "month",
};

function renderSettings(config: TimelineConfig = CONFIG) {
  const onChange = vi.fn();
  render(<TimelineSettings tableId="t1" columns={COLUMNS} config={config} onChange={onChange} />);
  return onChange;
}

const offered = () => screen.getAllByRole("option").map((option) => option.textContent);

describe("timelineStarts", () => {
  it("keeps only live date columns that have another of their own type", () => {
    expect(timelineStarts([column("a", "date"), column("b", "datetime")])).toEqual([]);
    expect(timelineStarts(COLUMNS).map((c) => c.id)).toEqual([
      "start",
      "due",
      "shipped",
      "opens",
      "closes",
    ]);
  });
});

describe("TimelineSettings", () => {
  it("keeps the end when the new start shares its type, or takes the first that does", async () => {
    const onChange = renderSettings();
    const user = userEvent.setup();

    await user.click(screen.getByRole("combobox", { name: "Starts" }));
    await user.click(screen.getByRole("option", { name: "shipped" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...CONFIG, start_field: "shipped" });

    await user.click(screen.getByRole("combobox", { name: "Starts" }));
    await user.click(screen.getByRole("option", { name: "opens" }));
    expect(onChange).toHaveBeenLastCalledWith({
      ...CONFIG,
      start_field: "opens",
      end_field: "closes",
    });
  });

  it("offers as the end only other columns of the start's type", async () => {
    const onChange = renderSettings();
    const user = userEvent.setup();

    await user.click(screen.getByRole("combobox", { name: "Ends" }));
    expect(offered()).toEqual(["due", "shipped"]);
    await user.click(screen.getByRole("option", { name: "shipped" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, end_field: "shipped" });
  });

  it.each([
    ["Group by", "group_by", ["None", "stage", "project", "blocked"], "project"],
    ["Status", "status_field", ["None", "stage"], "stage"],
    ["Owner", "owner_field", ["None", "owner", "agent"], "agent"],
    ["Progress", "progress_field", ["None", "done", "total"], "total"],
    ["Blocked by", "dependency_field", ["None", "blocked"], "blocked"],
    ["Release line", "line_field", ["None", "release"], "release"],
  ] as const)("offers %s only the columns that suit it", async (label, field, choices, pick) => {
    const onChange = renderSettings();
    const user = userEvent.setup();

    await user.click(screen.getByRole("combobox", { name: label }));
    expect(offered()).toEqual(choices);
    await user.click(screen.getByRole("option", { name: pick }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, [field]: pick });
  });

  it("titles by any live column, clears a choice and picks the scale it opens in", async () => {
    const onChange = renderSettings({ ...CONFIG, title_field: "name" });
    const user = userEvent.setup();

    await user.click(screen.getByRole("combobox", { name: "Title" }));
    await user.click(screen.getByRole("option", { name: "None" }));
    expect(onChange).toHaveBeenCalledWith(CONFIG);

    await user.click(screen.getByRole("combobox", { name: "Opens in" }));
    await user.click(screen.getByRole("option", { name: "Quarters" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, title_field: "name", scale: "quarter" });
    expect(screen.getByText(/coloured yellow marks its records at risk/)).toBeInTheDocument();
  });
});
