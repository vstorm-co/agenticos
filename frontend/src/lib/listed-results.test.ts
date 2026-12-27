import { expect, it } from "vitest";

import type { ToolCall } from "@/types";
import { listedInTurn, namedAt, namedIn, taskScore } from "./listed-results";

const call = (
  name: string,
  result: unknown,
  status: ToolCall["status"] = "completed",
): ToolCall => ({
  id: name,
  name,
  args: {},
  status,
  result: typeof result === "string" ? result : JSON.stringify(result),
});

it("reads what a turn listed, and how many there were in all", () => {
  const found = listedInTurn([
    call("agenticos_list_agents", { items: [{ id: "a", name: "Offers" }, { id: 3 }], total: 14 }),
    call("agenticos_list_routines", { items: [{ id: "r", name: null }] }),
  ]);
  expect([...found.agents!.names]).toEqual([["a", "Offers"]]);
  expect(found.agents!.total).toBe(14);
  expect(found.routines!.total).toBe(1);
});

it("reads nothing from a listing that is unfinished, broken or somebody else's", () => {
  const items = { items: [{ id: "a", name: "Offers" }] };
  expect(
    listedInTurn([
      call("agenticos_list_agents", items, "running"),
      call("agenticos_list_agents", "not json"),
      call("agenticos_list_agents", { error: "forbidden" }),
      call("list_agents_of_mine", items),
    ]),
  ).toEqual({});
});

it("finds a name with another ending, and says where it comes first", () => {
  const answer = "Najpierw zapytaj Kontroli faktur, potem Asystenta ofert.";
  expect(namedIn(answer, "Kontrola faktur")).toBe(true);
  expect(namedIn(answer, "Rekruter")).toBe(false);
  expect(namedIn(answer, "")).toBe(false);
  expect(namedAt(answer, "Kontrola faktur")).toBeLessThan(namedAt(answer, "Asystent ofert"));
});

it("scores a task by the words that say what it is about", () => {
  expect(taskScore("Porównaj dwie oferty", "Porównuje oferty dostawców")).toBeGreaterThan(0);
  expect(taskScore("Porównaj oferty", "Pisze o pracy i do kandydatów", null)).toBe(0);
  expect(taskScore("i do o", "i do o")).toBe(0);
});

it("reads a result that arrived as an object, and nothing from one that is no object", () => {
  const listing = call("agenticos_list_agents", {});
  const items = [{ id: "a", name: "Offers" }];
  const found = listedInTurn([{ ...listing, result: { items } as unknown as ToolCall["result"] }]);
  expect([...found.agents!.names]).toEqual([["a", "Offers"]]);
  expect(listedInTurn([call("agenticos_list_agents", [1])])).toEqual({});
});
