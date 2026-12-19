import { describe, expect, it } from "vitest";

import { aggregate, aggregatesFor } from "./aggregates";
import { TABLE_SYSTEM_COLUMNS } from "@/lib/table-system-columns";
import type { CellValue, ColumnDef, RecordRead } from "@/types/tables";

function column(type: ColumnDef["type"]): ColumnDef {
  return {
    id: "c",
    label: "C",
    type,
    nullable: true,
    default: null,
    options: [],
    archived: false,
  };
}

function rows(...values: CellValue[]): RecordRead[] {
  return values.map((value, index) => ({
    id: `r${index}`,
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values: { c: value },
    revision: 1,
    created_at: "2026-09-23T00:00:00Z",
  }));
}

describe("aggregatesFor", () => {
  it("offers arithmetic only where cells hold numbers, and ticks only on a yes/no", () => {
    expect(aggregatesFor(column("number"))).toEqual([
      "count",
      "empty",
      "filled",
      "sum",
      "average",
      "min",
      "max",
    ]);
    expect(aggregatesFor(column("rollup"))).toContain("sum");
    expect(aggregatesFor(column("boolean"))).toEqual([
      "count",
      "empty",
      "filled",
      "checked",
      "unchecked",
    ]);
    expect(aggregatesFor(column("text"))).toEqual(["count", "empty", "filled"]);
    expect(aggregatesFor(TABLE_SYSTEM_COLUMNS[0]!)).toEqual(["count", "empty", "filled"]);
  });
});

describe("aggregate", () => {
  it("counts rows, blank cells and filled ones", () => {
    const text = rows("Ada", "  ", null, [], ["o1"], "Bo");
    expect(aggregate(column("text"), text, "count")).toEqual({ tally: 6 });
    expect(aggregate(column("text"), text, "empty")).toEqual({ tally: 3 });
    expect(aggregate(column("text"), text, "filled")).toEqual({ tally: 3 });
  });

  it("reads a missing value as blank", () => {
    const [record] = rows("x");
    expect(aggregate(column("text"), [{ ...record!, values: {} }], "empty")).toEqual({ tally: 1 });
  });

  it("counts a blank yes/no as unchecked, the box it draws", () => {
    const flags = rows(true, false, null, true);
    expect(aggregate(column("boolean"), flags, "checked")).toEqual({ tally: 2 });
    expect(aggregate(column("boolean"), flags, "unchecked")).toEqual({ tally: 2 });
  });

  it("works out sums without floating-point noise, skipping blanks and non-numbers", () => {
    const amounts = rows(0.1, 0.2, null, "n/a", 3);
    expect(aggregate(column("number"), amounts, "sum")).toEqual({ number: 3.3 });
    expect(aggregate(column("number"), amounts, "min")).toEqual({ number: 0.1 });
    expect(aggregate(column("number"), amounts, "max")).toEqual({ number: 3 });
    expect(aggregate(column("number"), amounts, "average")).toEqual({ number: 1.1 });
  });

  it("keeps two places on an average of whole numbers", () => {
    expect(aggregate(column("integer"), rows(1, 2, 7), "average")).toEqual({ number: 3.33 });
  });

  it("keeps every digit a tiny number has", () => {
    expect(aggregate(column("number"), rows(1.5e-7, 1.5e-7), "sum")).toEqual({ number: 3e-7 });
  });

  it("sums nothing to 0 but has no average, least or greatest of nothing", () => {
    const blank = rows(null, "2026-01-01");
    expect(aggregate(column("rollup"), blank, "sum")).toEqual({ number: 0 });
    expect(aggregate(column("rollup"), blank, "average")).toEqual({ number: null });
    expect(aggregate(column("rollup"), blank, "min")).toEqual({ number: null });
    expect(aggregate(column("rollup"), [], "max")).toEqual({ number: null });
  });

  it("reads a system column from the record itself", () => {
    const [created] = TABLE_SYSTEM_COLUMNS;
    expect(aggregate(created!, rows(1, 2), "filled")).toEqual({ tally: 2 });
  });
});
