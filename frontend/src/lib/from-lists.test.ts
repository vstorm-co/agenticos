import { QueryClient } from "@tanstack/react-query";
import { expect, it } from "vitest";

import { fromLists } from "./from-lists";

it("finds a thing in any page of its lists, and nothing it has not read", () => {
  const client = new QueryClient();
  client.setQueryData(["projects", "list", { skip: 0 }], { items: [{ id: "a", name: "First" }] });
  client.setQueryData(["projects", "list", { skip: 30 }], { items: [{ id: "b", name: "Second" }] });
  client.setQueryData(["projects", "list", "count"], { total: 2 });
  client.setQueryData(["datasets", "list"], { items: [{ id: "c", name: "Elsewhere" }] });
  expect(fromLists(client, ["projects", "list"], "b")).toEqual({ id: "b", name: "Second" });
  expect(fromLists(client, ["projects", "list"], "c")).toBeUndefined();
});
