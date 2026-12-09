import { describe, expect, it } from "vitest";

import type {
  CellValue,
  ColumnDef,
  LinkedRecord,
  TimelineConfig,
  TimelineItem,
} from "@/types/tables";

import {
  ROW_HEIGHT,
  dependencyArrows,
  groupItems,
  place,
  spanDays,
  type Placed,
} from "./timeline-layout";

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

const STATUS = column("status", "single_select", {
  options: [
    { id: "ok", label: "On track", color: "green", archived: false },
    { id: "risk", label: "At risk", color: "yellow", archived: false },
  ],
});
const PROJECT = column("project", "link", { link_table_id: "projects" });
const COLUMNS = [column("start", "date"), column("end", "date"), STATUS, PROJECT];
const CONFIG: TimelineConfig = {
  start_field: "start",
  end_field: "end",
  title_field: null,
  group_by: null,
  status_field: "status",
  owner_field: null,
  progress_field: "done",
  dependency_field: "blocked",
  line_field: "release",
  scale: "week",
};
const WINDOW = { first: "2026-12-01", count: 31 };

const item = (
  id: string,
  values: Record<string, CellValue>,
  links: Record<string, LinkedRecord[]> = {},
): TimelineItem => ({
  record: {
    id,
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values,
    revision: 1,
    created_at: "2026-12-01T00:00:00Z",
    links,
  },
  title: id,
  shape: values.start ? "bar" : "marker",
});

describe("groupItems", () => {
  const items = [
    item("a", { status: "risk" }, { project: [{ id: "p2", label: "Zeta" }] }),
    item("b", { status: "ok" }, { project: [{ id: "p1", label: "Alpha" }] }),
    item("c", {}),
  ];

  it("keeps every record in one unnamed group without a grouping column", () => {
    expect(groupItems(items, CONFIG, COLUMNS)).toEqual([
      { key: "__none__", label: null, column: "", items },
    ]);
  });

  it("orders a choice's groups as its options are listed, records with none last", () => {
    const groups = groupItems(items, { ...CONFIG, group_by: "status" }, COLUMNS);

    expect(groups.map((group) => [group.label, group.items.map((it) => it.record.id)])).toEqual([
      ["On track", ["b"]],
      ["At risk", ["a"]],
      ["", ["c"]],
    ]);
  });

  it("orders linked records' groups by name", () => {
    const groups = groupItems(items, { ...CONFIG, group_by: "project" }, COLUMNS);

    expect(groups.map((group) => group.label)).toEqual(["Alpha", "Zeta", ""]);
  });
});

describe("place", () => {
  it("draws a bar from its start day through its end day, with progress and risk", () => {
    const placed = place(
      item("a", { start: "2026-12-03", end: "2026-12-05", status: "risk", done: 42.6 }),
      CONFIG,
      COLUMNS,
      "date",
      WINDOW,
      10,
    );

    expect(placed).toMatchObject({
      startDay: "2026-12-03",
      endDay: "2026-12-05",
      left: 20,
      width: 30,
      atRisk: true,
      progress: 43,
      line: false,
    });
    expect(spanDays(placed)).toBe(2);
  });

  it("clamps progress to 0..100 and keeps a bar ending before it starts one day wide", () => {
    const over = place(
      item("a", { start: "2026-12-05", end: "2026-12-03", done: 140 }),
      CONFIG,
      COLUMNS,
      "date",
      WINDOW,
      10,
    );
    const under = place(
      item("b", { start: "2026-12-05", end: "2026-12-06", done: -3 }),
      CONFIG,
      COLUMNS,
      "date",
      WINDOW,
      10,
    );

    expect([over.width, over.progress, under.progress]).toEqual([10, 100, 0]);
  });

  it("puts a marker at its end day's centre and draws its line when flagged", () => {
    const placed = place(
      item("m", { end: "2026-12-11", release: true }),
      CONFIG,
      COLUMNS,
      "date",
      WINDOW,
      10,
    );

    expect(placed).toMatchObject({
      startDay: null,
      left: 105,
      width: 0,
      line: true,
      progress: null,
    });
    expect(spanDays(placed)).toBe(0);
  });

  it("reads no risk, progress or line without those columns", () => {
    const bare = { ...CONFIG, status_field: null, progress_field: null, line_field: null };
    const bar = place(
      item("a", { start: "2026-12-01", end: "2026-12-01", done: 5 }),
      bare,
      COLUMNS,
      "date",
      WINDOW,
      10,
    );
    const marker = place(
      item("m", { end: "2026-12-01", release: true }),
      bare,
      COLUMNS,
      "date",
      WINDOW,
      10,
    );

    expect([bar.atRisk, bar.progress, marker.line]).toEqual([false, null, false]);
  });
});

describe("dependencyArrows", () => {
  const placedOf = (it: TimelineItem) => place(it, CONFIG, COLUMNS, "date", WINDOW, 10);

  it("runs an arrow from a blocker's end to its dependent's start and marks an early start", () => {
    const blocker = placedOf(item("a", { start: "2026-12-01", end: "2026-12-05" }));
    const early = placedOf(
      item("b", { start: "2026-12-04", end: "2026-12-09" }, { blocked: [{ id: "a", label: "a" }] }),
    );
    const late = placedOf(
      item("c", { start: "2026-12-06", end: "2026-12-09" }, { blocked: [{ id: "a", label: "a" }] }),
    );
    const placed = new Map<string, Placed>([
      ["a", blocker],
      ["b", early],
      ["c", late],
    ]);

    const { arrows, early: starts } = dependencyArrows(
      placed,
      new Map([
        ["a", 0],
        ["b", 2],
        ["c", 3],
      ]),
      CONFIG,
      "date",
    );

    expect(arrows).toEqual([
      {
        key: "a>b",
        from: { x: 50, y: ROW_HEIGHT / 2 },
        to: { x: 30, y: 2.5 * ROW_HEIGHT },
        violated: true,
      },
      {
        key: "a>c",
        from: { x: 50, y: ROW_HEIGHT / 2 },
        to: { x: 50, y: 3.5 * ROW_HEIGHT },
        violated: false,
      },
    ]);
    expect([...starts]).toEqual([["b", "a"]]);
  });

  it("compares instants for a datetime and skips what is not on screen or has no start", () => {
    const at = (id: string, start: string | null, end: string, blocked: string[] = []) =>
      place(
        item(id, start ? { start, end } : { end }, {
          blocked: blocked.map((other) => ({ id: other, label: other })),
        }),
        CONFIG,
        COLUMNS,
        "datetime",
        WINDOW,
        10,
      );
    const placed = new Map<string, Placed>([
      ["a", at("a", "2026-12-01T09:00:00Z", "2026-12-02T12:00:00Z")],
      ["b", at("b", "2026-12-02T11:00:00Z", "2026-12-03T00:00:00Z", ["a", "gone"])],
      ["m", at("m", null, "2026-12-04T00:00:00Z", ["a"])],
      ["off", at("off", "2026-12-05T00:00:00Z", "2026-12-06T00:00:00Z", ["a"])],
    ]);

    const { arrows, early } = dependencyArrows(
      placed,
      new Map([
        ["a", 0],
        ["b", 1],
        ["m", 2],
      ]),
      CONFIG,
      "datetime",
    );

    expect(arrows.map((arrow) => [arrow.key, arrow.violated])).toEqual([["a>b", true]]);
    expect(early.get("b")).toBe("a");
  });

  it("draws nothing without a dependency column", () => {
    const { arrows, early } = dependencyArrows(
      new Map(),
      new Map(),
      { ...CONFIG, dependency_field: null },
      "date",
    );

    expect([arrows, early.size]).toEqual([[], 0]);
  });
});
