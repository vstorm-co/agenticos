import { expect, it } from "vitest";

import { firstRunViewFrom, openingView } from "./first-run";

it("reads a view from the address and nothing else", () => {
  expect(firstRunViewFrom("first.connect")).toBe("connect");
  expect(firstRunViewFrom("first.task")).toBeNull();
  expect(firstRunViewFrom(null)).toBeNull();
});

it("opens on the company only for whoever has none, and never cold on a view that needs another", () => {
  expect(openingView(null, true)).toBe("company");
  expect(openingView(null, false)).toBe("source");
  expect(openingView("connect", true)).toBe("source");
});
