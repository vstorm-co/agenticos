import { describe, expect, it } from "vitest";

import { stepSettingsDigest, stepSettingsKey } from "./step-settings";
import type { NodeInstance, WorkflowGraph } from "./types";

function step(over: Partial<NodeInstance> = {}): NodeInstance {
  return {
    id: "a",
    definition_id: "http.request",
    definition_version: 1,
    config: { url: "x", headers: { a: 1, b: 2 } },
    layout: { x: 0, y: 0 },
    ...over,
  };
}

function graphOf(node: NodeInstance, bindings: WorkflowGraph["bindings"] = []): WorkflowGraph {
  return { entry_node_id: "a", nodes: [node], edges: [], bindings, scopes: [] };
}

const BIND = {
  target_node_id: "a",
  target_field: "url",
  source: { kind: "node_output", node_id: "z", port: "out", field_path: [] },
} as WorkflowGraph["bindings"][number];

describe("a step's settings digest", () => {
  it("is short hex and stable under key order", () => {
    const one = stepSettingsDigest(graphOf(step()), "a");
    const two = stepSettingsDigest(
      graphOf(step({ config: { headers: { b: 2, a: 1 }, url: "x" } })),
      "a",
    );
    expect(one).toMatch(/^[0-9a-f]{1,8}$/);
    expect(two).toBe(one);
  });

  it("changes with a setting or a binding", () => {
    const base = stepSettingsDigest(graphOf(step()), "a");
    expect(stepSettingsDigest(graphOf(step({ config: { url: "y" } })), "a")).not.toBe(base);
    expect(stepSettingsDigest(graphOf(step(), [BIND]), "a")).not.toBe(base);
  });

  it("ignores layout, label, notes, disabled and a pin", () => {
    const base = stepSettingsDigest(graphOf(step()), "a");
    const other = step({
      layout: { x: 9, y: 9 },
      label: "L",
      notes: "n",
      disabled: true,
      pinned_output: { q: 1 },
    });
    expect(stepSettingsDigest(graphOf(other), "a")).toBe(base);
  });

  it("ignores resolved tools and the server's cost-cap rewrite, at any depth", () => {
    const base = stepSettingsDigest(graphOf(step()), "a");
    const noisy = step({
      config: {
        url: "x",
        headers: { a: 1, b: 2, monetary_terms: [1] },
        resolved_tools: ["t"],
        monetary_inputs: { cap: { amount: "1", currency: "EUR" } },
      },
    });
    expect(stepSettingsDigest(graphOf(noisy), "a")).toBe(base);
  });

  it("ignores where a binding's target step is, keeping field and source", () => {
    const key = stepSettingsKey(graphOf(step(), [BIND]), "a");
    expect(key).not.toContain("target_node_id");
    expect(key).toContain("target_field");
  });

  it("is empty for a missing step", () => {
    expect(stepSettingsKey(graphOf(step()), "nope")).toBe("");
  });
});
