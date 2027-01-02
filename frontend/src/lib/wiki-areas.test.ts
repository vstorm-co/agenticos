import { expect, it } from "vitest";

import { layoutAreas, matchesWikiPage, wikiFolder, wikiTints } from "./wiki-areas";
import { buildWikiGraph, parseWikiPage } from "./wiki-graph";

const pages = [
  parseWikiPage("notes/plan.md", "[[deal]]"),
  parseWikiPage("notes/meeting.md", "[[deal]]"),
  parseWikiPage("notes/deal.md", "Signed as [the contract](../contracts/2026.md)"),
  parseWikiPage("contracts/2026.md", ""),
  parseWikiPage("readme.md", ""),
];

it("keeps every file inside its own folder's area, and the areas apart", () => {
  const { areas, dots } = layoutAreas(buildWikiGraph(pages), 1.8);
  expect(areas.map((area) => area.folder).sort()).toEqual(["", "contracts", "notes"]);
  for (const dot of dots) {
    const area = areas.find((entry) => entry.folder === wikiFolder(dot.page.path));
    if (!area) throw new Error("a file without an area");
    expect(Math.hypot(dot.x - area.x, dot.y - area.y) + dot.radius).toBeLessThan(area.radius);
    expect(dot.tint).toBe(area.tint);
  }
  for (const [index, a] of areas.entries())
    for (const b of areas.slice(index + 1))
      expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThanOrEqual(a.radius + b.radius);
});

it("draws the most linked file largest and joins linked files with a curve", () => {
  const graph = buildWikiGraph(pages);
  const { dots, lines } = layoutAreas(graph, 1.8);
  const largest = dots.reduce((a, b) => (b.radius > a.radius ? b : a));
  expect(largest.page.path).toBe("notes/deal.md");
  expect(lines).toHaveLength(3);
  expect(lines[0]?.path).toMatch(/^M \S+ \S+ Q /);
  const dangling = { source: "gone.md", target: "readme.md", quote: "" };
  expect(layoutAreas({ ...graph, edges: [dangling] }, 1.8).lines).toEqual([]);
});

it("stacks the areas on a narrow screen, and has nothing to draw without files", () => {
  const rows = (aspect: number) =>
    new Set(layoutAreas(buildWikiGraph(pages), aspect).areas.map((area) => area.y)).size;
  expect(rows(0.5)).toBe(3);
  expect(rows(4)).toBe(1);
  expect(layoutAreas(buildWikiGraph([]), 1)).toEqual({ areas: [], dots: [], lines: [] });
});

it("gives each folder one colour", () => {
  const tints = wikiTints(pages);
  expect(new Set(tints.values()).size).toBe(3);
});

it("finds a file by its title, path, tag or alias", () => {
  const page = parseWikiPage(
    "notes/a.md",
    "---\ntags: [science]\naliases: Discovery\n---\n# Alpha",
  );
  for (const search of ["", " alpha ", "NOTES/a", "#Science", "discovery"])
    expect(matchesWikiPage(page, search)).toBe(true);
  expect(matchesWikiPage(page, "beta")).toBe(false);
});
