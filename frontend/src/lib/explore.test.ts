import { expect, it } from "vitest";

import { catalogItems, choices, isRunnable, kindOf, matchesSearch } from "./explore";

const agent = (extra: object) =>
  ({ id: "a", name: "Agent", status: "published", ...extra }) as never;

it("offers what can be opened now, each once and with its own address", () => {
  const items = catalogItems(
    [
      agent({ id: "a1", description: "Reads", visibility: "org", my_departments: ["HR"] }),
      agent({ id: "a2", status: "draft" }),
    ],
    [
      {
        id: "p1",
        title: "Prices",
        current_version: {},
        shared_groups: ["g"],
        environment_name: "x",
      },
      { id: "p2", title: "Old", current_version: {}, archived_at: "2026-01-01" },
      { id: "p3", title: "Empty", current_version: null },
      { id: "p4", title: "Plain", current_version: {}, visibility: "org" },
    ] as never,
    [
      { id: "j1", name: "Budget", shared_groups: [], visibility: "org" },
      { id: "j2", name: "Hiring", description: "New people", shared_groups: ["g"] },
    ] as never,
    [
      { id: "t1", name: "Clients", description: "All" },
      { id: "t2", name: "Leads" },
      { id: "t3", name: "Gone", archived_at: "2026-01-01" },
    ] as never,
  );
  expect(items.map((item) => [item.key, item.href, item.organization])).toEqual([
    ["agent:a1", "/chat?with=a1", true],
    ["app:p1", "/apps/p1", false],
    ["app:p4", "/apps/p4", true],
    ["project:j1", "/projects/j1", true],
    ["project:j2", "/projects/j2", false],
    ["table:t1", "/tables/t1", false],
    ["table:t2", "/tables/t2", false],
  ]);
  expect(kindOf(items[1]!)).toBe("app");
  expect(catalogItems([], [])).toEqual([]);
});

it("counts an agent awaiting setup only for somebody who may run it", () => {
  expect(isRunnable(agent({ can_run: false }))).toBe(false);
  expect(isRunnable(agent({ status: "draft", setup_required: true, can_run: true }))).toBe(true);
  expect(isRunnable(agent({ status: "draft", setup_required: true }))).toBe(false);
});

it("searches without minding case, and lists each choice once in order", () => {
  expect(matchesSearch(" ", "x")).toBe(true);
  expect(matchesSearch("PRI", null, "Prices")).toBe(true);
  expect(matchesSearch("no", undefined, "Prices")).toBe(false);
  expect(choices(["b", "a", "b"])).toEqual(["a", "b"]);
});
