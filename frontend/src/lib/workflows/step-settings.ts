/**
 * What a step's settings are, as one comparable text and a short digest of it.
 *
 * Where a step sits, what it is called, whether it is switched off and the data
 * pinned on it decide nothing about how it behaves, so none of them is part of it.
 */

import type { NodeInstance, Uuid, WorkflowGraph } from "./types";

/** Config the server rewrites on save, which the editor never adopts, or derives itself. */
const SERVER_OWNED = new Set(["resolved_tools", "monetary_inputs", "monetary_terms"]);

/** A value with its empty keys and the server's own keys left out, the rest in order, as text. */
function normal(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(normal).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([key, item]) => item !== null && item !== undefined && !SERVER_OWNED.has(key))
      .sort(([a], [b]) => (a < b ? -1 : 1));
    return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${normal(item)}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

/** The part of a graph a step's settings are read from. */
export type SettingsGraph = Pick<WorkflowGraph, "nodes" | "bindings">;

/**
 * A step's version, settings and the inputs bound into it, as text to compare; empty
 * for a step the graph does not have. A binding counts by its field and source, not by
 * which step it targets, so a copy of the step reads the same as the original.
 */
export function stepSettingsKey(graph: SettingsGraph, nodeId: Uuid): string {
  const step = graph.nodes.find((candidate) => candidate.id === nodeId);
  if (step === undefined) return "";
  const bindings = graph.bindings
    .filter((binding) => binding.target_node_id === nodeId)
    .map((binding) => normal({ target_field: binding.target_field, source: binding.source }))
    .sort();
  return normal({
    definition: [step.definition_id, step.definition_version],
    config: step.config,
    bindings,
  });
}

/** A short stable digest (FNV-1a, eight hex digits) of a step's settings. */
export function stepSettingsDigest(graph: SettingsGraph, nodeId: Uuid): string {
  let hash = 0x811c9dc5;
  for (const char of stepSettingsKey(graph, nodeId)) {
    hash ^= char.codePointAt(0) ?? 0;
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash.toString(16).padStart(8, "0");
}

/** Whether a step with pinned data had its settings changed after it was pinned; a step switched off never counts. */
export function pinEdited(graph: SettingsGraph, node: NodeInstance): boolean {
  return (
    node.disabled !== true &&
    node.pinned_output != null &&
    node.pin_digest != null &&
    node.pin_digest !== stepSettingsDigest(graph, node.id)
  );
}
