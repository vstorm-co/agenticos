import { describe, expect, it } from "vitest";

import {
  DEFAULT_VIEW_ROWS,
  directiveBlock,
  parseDirective,
  recordMention,
  type TableDirective,
} from "./table-directives";

const T = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";
const V = "0a1b2c3d-4e5f-4a6b-8c7d-8e9f0a1b2c3d";
const C = "11111111-2222-4333-8444-555555555555";

/** The block's body, as the Markdown renderer hands it over: lines between the fences. */
function body(block: string): { language: string; source: string } {
  const [first, ...rest] = block.split("\n");
  return { language: first!.slice(3), source: rest.slice(0, -1).join("\n") + "\n" };
}

describe("parseDirective", () => {
  it("reads a linked view with its defaults", () => {
    expect(parseDirective("table-view", `table: ${T}\n`)).toEqual({
      kind: "view",
      table: T,
      view: null,
      layout: "table",
      linksHere: null,
      limit: DEFAULT_VIEW_ROWS,
    });
  });

  it("reads every key of a linked view, ids in any case", () => {
    expect(
      parseDirective(
        "table-view",
        `table: ${T.toUpperCase()}\nview: ${V}\nlayout: board\nlinks-here: ${C}\nlimit: 25`,
      ),
    ).toEqual({ kind: "view", table: T, view: V, layout: "board", linksHere: C, limit: 25 });
  });

  it("reads a chart, counted when it names no value", () => {
    expect(
      parseDirective("table-chart", `table: ${T}\ngroup: ${C}\ntype: pie\ntitle: Deals`),
    ).toEqual({ kind: "chart", table: T, type: "pie", group: C, value: null, title: "Deals" });
  });

  it.each([
    ["an unknown language", "table-board", `table: ${T}`],
    ["no language", undefined, `table: ${T}`],
    ["a missing table", "table-view", "layout: list"],
    ["a table that is no id", "table-view", "table: Leads"],
    ["an unknown key", "table-view", `table: ${T}\ncolour: red`],
    ["a key written twice", "table-view", `table: ${T}\ntable: ${T}`],
    ["a line that is no key", "table-view", `table: ${T}\nshow me everything`],
    ["an unknown layout", "table-view", `table: ${T}\nlayout: gallery`],
    ["a limit past the most", "table-view", `table: ${T}\nlimit: 51`],
    ["a limit that is no number", "table-view", `table: ${T}\nlimit: ten`],
    ["a chart without its group", "table-chart", `table: ${T}`],
    ["an unknown chart type", "table-chart", `table: ${T}\ngroup: ${C}\ntype: radar`],
    ["a chart with a key it does not know", "table-chart", `table: ${T}\ngroup: ${C}\nstack: yes`],
    ["a value that is no id", "table-chart", `table: ${T}\ngroup: ${C}\nvalue: amount`],
  ])("leaves %s to render as code", (_, language, source) => {
    expect(parseDirective(language, source)).toBeNull();
  });
});

describe("directiveBlock", () => {
  it.each<TableDirective>([
    {
      kind: "view",
      table: T,
      view: null,
      layout: "table",
      linksHere: null,
      limit: DEFAULT_VIEW_ROWS,
    },
    { kind: "view", table: T, view: V, layout: "calendar", linksHere: C, limit: 3 },
    { kind: "chart", table: T, type: "line", group: C, value: V, title: "Pipeline" },
    { kind: "chart", table: T, type: "bar", group: C, value: null, title: null },
  ])("writes a block the parser reads back as it was", (directive) => {
    const { language, source } = body(directiveBlock(directive));
    expect(parseDirective(language, source)).toEqual(directive);
  });

  it("keeps a title on its one line", () => {
    const block = directiveBlock({
      kind: "chart",
      table: T,
      type: "bar",
      group: C,
      value: null,
      title: "Deals\nlayout: board",
    });
    expect(block).toContain("title: Deals layout: board\n");
  });

  it("writes only the keys that differ from their default", () => {
    expect(
      directiveBlock({
        kind: "view",
        table: T,
        view: null,
        layout: "table",
        linksHere: null,
        limit: DEFAULT_VIEW_ROWS,
      }),
    ).toBe(`\`\`\`table-view\ntable: ${T}\nlayout: table\n\`\`\``);
  });
});

describe("recordMention", () => {
  it("links the record's page, its brackets escaped", () => {
    expect(recordMention("Q1 [draft]", T, V)).toBe(`[Q1 \\[draft\\]](/tables/${T}/records/${V})`);
  });

  it("falls back to the id for a record with no title", () => {
    expect(recordMention("  ", T, V)).toBe(`[${V}](/tables/${T}/records/${V})`);
  });
});
