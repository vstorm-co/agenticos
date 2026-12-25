import { expect, it } from "vitest";

import { firstRunViewFrom, openingView } from "./first-run";

it("reads a view from the address and nothing else", () => {
  expect(firstRunViewFrom("first.task")).toBe("task");
  expect(firstRunViewFrom("quick.task")).toBeNull();
  expect(firstRunViewFrom(null)).toBeNull();
});

it("opens on the company only for whoever has none, and never cold on a view that needs another", () => {
  expect(openingView(null, true)).toBe("company");
  expect(openingView(null, false)).toBe("source");
  expect(openingView("connect", true)).toBe("source");
  expect(openingView("result", false)).toBe("task");
});
