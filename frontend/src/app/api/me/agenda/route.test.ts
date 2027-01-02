import { expect, it } from "vitest";

import * as route from "./route";

it("only reads: the agenda is what a person's tasks and routines already say", () => {
  expect(Object.keys(route)).toEqual(["GET"]);
  expect(route.GET).toBeTypeOf("function");
});
