import { describe, expect, it } from "vitest";

import type { NodeDefinition, NodeInstance, Port } from "@/lib/workflows/types";

import {
  cardHeight,
  endsTheFlow,
  NODE_HEIGHT,
  NODE_WIDTH,
  stepFootprint,
  textLines,
} from "./node-size";

function step(definitionId: string, extra: Partial<NodeInstance> = {}): NodeInstance {
  return {
    id: "n",
    definition_id: definitionId,
    definition_version: 1,
    config: {},
    layout: { x: 0, y: 0 },
    ...extra,
  };
}

function definition(
  id: string,
  outputs: string[] = ["out"],
  kind: NodeDefinition["kind"] = "action",
): NodeDefinition {
  const ports = [
    { id: "in", label: "in", kind: "input" },
    ...outputs.map((out) => ({ id: out, label: out, kind: "output" })),
  ] as unknown as Port[];
  return { id, version: 1, name: id, kind, ports } as unknown as NodeDefinition;
}

const EMPTY = { bindings: [], edges: [] };

describe("cardHeight", () => {
  it("is 64 px for a plain step, known or not, with a line under its name or without", () => {
    // Two borders around a 62 px first row.
    expect(cardHeight(step("x"), definition("x"), [])).toBe(64);
    expect(cardHeight(step("x"), null, [])).toBe(64);
  });

  it("adds a waits row, labelled output rows, a loop's enter row and an Add step row", () => {
    // The waits row: a 1 px rule over 32 px.
    expect(cardHeight(step("human.approval"), definition("human.approval"), [])).toBe(64 + 33);
    // Two outputs, or an error one, are labelled rows: a 1 px rule over 32 px each.
    expect(cardHeight(step("x"), definition("x", ["a", "b"]), [])).toBe(64 + 66);
    expect(cardHeight(step("x"), definition("x", ["out", "error"]), [])).toBe(64 + 66);
    // The enter row: a 1 px rule, 8 px of padding and a 28 px button.
    const loop = definition("control.foreach", ["body"], "control");
    expect(cardHeight(step("control.foreach"), loop, [])).toBe(64 + 37);
    // The Add step row: a 1 px rule over a 36 px button.
    expect(cardHeight(step("x"), definition("x"), [], true)).toBe(64 + 37);
  });

  it("adds a row of policy badges, and a second one once all three no longer fit", () => {
    const withPolicy = (policy: NodeInstance["policy"], definitionId = definition("x")) =>
      cardHeight(step("x", { policy }), definitionId, []);
    expect(withPolicy({ timeout_seconds: 30 })).toBe(64 + 41);
    expect(withPolicy({ retry: { max_attempts: 3 } } as NodeInstance["policy"])).toBe(64 + 41);
    expect(withPolicy({ on_error: "route" })).toBe(64 + 41);
    expect(withPolicy({ retry: { max_attempts: 1 } } as NodeInstance["policy"])).toBe(64);
    expect(withPolicy(null)).toBe(64);
    // Timeout, retry and routes-errors together wrap onto a second row.
    expect(
      withPolicy({
        timeout_seconds: 30,
        retry: { max_attempts: 3 },
        on_error: "route",
      } as NodeInstance["policy"]),
    ).toBe(64 + 41 + 30);
  });
});

describe("endsTheFlow", () => {
  const wired = [
    { id: "e", source_node_id: "n", source_port: "out", target_node_id: "m", target_port: "in" },
  ];

  it("is a step with one plain output that leads nowhere yet", () => {
    expect(endsTheFlow(step("x"), definition("x"), [])).toBe(true);
    expect(endsTheFlow(step("x"), definition("x"), wired)).toBe(false);
  });

  it("is never a step with labelled outputs, none, or one the catalog does not know", () => {
    expect(endsTheFlow(step("x"), definition("x", ["a", "b"]), [])).toBe(false);
    expect(endsTheFlow(step("x"), definition("x", ["error"]), [])).toBe(false);
    expect(endsTheFlow(step("x"), definition("x", []), [])).toBe(false);
    expect(endsTheFlow(step("x"), null, [])).toBe(false);
  });
});

describe("stepFootprint", () => {
  it("is the size a step was given, else the default width and its natural height", () => {
    expect(stepFootprint(step("x"), definition("x"), EMPTY)).toEqual({
      width: NODE_WIDTH,
      height: 64 + 37,
    });
    expect(
      stepFootprint(step("x", { id: "n" }), definition("x"), {
        bindings: [],
        edges: [
          {
            id: "e",
            source_node_id: "n",
            source_port: "out",
            target_node_id: "m",
            target_port: "in",
          },
        ],
      }),
    ).toEqual({ width: NODE_WIDTH, height: 64 });
    const sized = step("x", { layout: { x: 0, y: 0, width: 320, height: 200 } });
    expect(stepFootprint(sized, definition("x"), EMPTY)).toEqual({ width: 320, height: 200 });
    // The placement default holds a card with a summary line.
    expect(NODE_HEIGHT).toBeGreaterThanOrEqual(64);
  });
});

describe("textLines", () => {
  it("gives one line each at the default size, or any size at or under the natural height", () => {
    expect(textLines(undefined, 76)).toEqual({ name: 1, summary: 1 });
    expect(textLines(60, 76)).toEqual({ name: 1, summary: 1 });
    expect(textLines(76, 76)).toEqual({ name: 1, summary: 1 });
  });

  it("gives the extra height to the name first, then to the summary, to their caps", () => {
    expect(textLines(76 + 19, 76)).toEqual({ name: 1, summary: 1 });
    expect(textLines(76 + 20, 76)).toEqual({ name: 2, summary: 1 });
    expect(textLines(76 + 40, 76)).toEqual({ name: 3, summary: 1 });
    expect(textLines(76 + 57, 76)).toEqual({ name: 3, summary: 1 });
    expect(textLines(76 + 58, 76)).toEqual({ name: 3, summary: 2 });
    expect(textLines(400, 76)).toEqual({ name: 3, summary: 2 });
  });
});
