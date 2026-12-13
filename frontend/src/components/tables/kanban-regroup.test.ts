import { describe, expect, it } from "vitest";

import { regroupConfig } from "./kanban-regroup";
import type { ColumnDef, TableViewConfig } from "@/types/tables";

const column = (id: string, labels: [string, string][]): ColumnDef =>
  ({
    id,
    label: id,
    type: "single_select",
    nullable: true,
    default: null,
    archived: false,
    options: labels.map(([optionId, label]) => ({ id: optionId, label, archived: false })),
  }) as ColumnDef;

const status = column("status", [
  ["s-todo", "To do"],
  ["s-done", "Done"],
]);
const stage = column("stage", [
  ["g-todo", "to do"],
  ["g-review", "Review"],
]);

const sprint = { link_field: "l", start_field: "a", end_field: "b", done_lanes: ["s-done"] };

describe("regroupConfig", () => {
  it("moves limits to the same-named lane and drops what the new column lacks", () => {
    // #3959 review: a board with WIP limits could not change its Group by.
    const config = {
      group_by: "status",
      kanban: { column_limits: { "s-todo": 3, "s-done": 5 }, swimlane_by: "stage", sprint },
    } as unknown as TableViewConfig;

    const next = regroupConfig(config, status, stage);

    expect(next.group_by).toBe("stage");
    expect(next.kanban?.column_limits).toEqual({ "g-todo": 3 });
    expect(next.kanban?.swimlane_by).toBeNull();
    // No "Done" on the new column: the board cannot say what is finished.
    expect(next.kanban?.sprint).toBeNull();
  });

  it("keeps a sprint whose done lane has a same-named option", () => {
    const review = column("review", [["r-done", "DONE"]]);
    const config = { group_by: "status", kanban: { sprint } } as unknown as TableViewConfig;

    expect(regroupConfig(config, status, review).kanban?.sprint?.done_lanes).toEqual(["r-done"]);
  });
});
