import { describe, expect, it } from "vitest";

import { refusalText } from "./refusal-text";
import type { WorkflowGraph } from "./types";

const ID = "c9d16d2a-9894-4cf6-909d-25b501deb219";
const graph = {
  entry_node_id: ID,
  nodes: [{ id: ID, definition_id: "agent.run", definition_version: 1, config: {}, label: null }],
  edges: [],
  bindings: [],
} as unknown as WorkflowGraph;
const named = (id: string) => (id === "agent.run" ? "Run an agent" : id);
const archived = { field: `nodes.${ID}.config.agent`, message: "Agent 'Menu planner' is archived" };

describe("refusalText", () => {
  it("names the step, never its id", () => {
    expect(refusalText(archived, graph, named)).toBe(
      "Run an agent: Agent 'Menu planner' is archived",
    );
  });

  it("prefers the step's own label", () => {
    const labelled = {
      ...graph,
      nodes: [{ ...graph.nodes[0], label: "Scale recipe" }],
    } as unknown as WorkflowGraph;
    expect(refusalText(archived, labelled, named)).toBe(
      "Scale recipe: Agent 'Menu planner' is archived",
    );
  });

  it("says only the message for a step it cannot find", () => {
    expect(refusalText(archived, null, named)).toBe("Agent 'Menu planner' is archived");
  });

  it("keeps a field that is not a step's", () => {
    expect(refusalText({ field: "input.servings", message: "Required" }, graph, named)).toBe(
      "input.servings: Required",
    );
  });
});
