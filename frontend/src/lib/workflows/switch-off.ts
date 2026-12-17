import { entryNodes, TRIGGER_IDS } from "./triggers";
import type { NodeDefinition, NodeInstance, WorkflowGraph } from "./types";

/**
 * Disabled components disconnected from every enabled step and trigger.
 * Walk in both directions like set_aside in the server graph validator.
 */
export function setAside(graph: WorkflowGraph): Set<string> {
  const parked = new Set(graph.nodes.filter((node) => node.disabled).map((node) => node.id));
  if (parked.size === 0) return parked;
  for (const entry of entryNodes(graph)) parked.delete(entry.id);
  const neighbors = new Map<string, string[]>();
  function link(from: string, to: string) {
    const list = neighbors.get(from);
    if (list) list.push(to);
    else neighbors.set(from, [to]);
  }
  for (const edge of graph.edges) {
    link(edge.source_node_id, edge.target_node_id);
    link(edge.target_node_id, edge.source_node_id);
  }
  const queue = [...neighbors.keys()].filter((id) => !parked.has(id));
  for (const current of queue) {
    for (const other of neighbors.get(current) ?? []) {
      if (parked.delete(other)) queue.push(other);
    }
  }
  return parked;
}

/** Preserve the draft. Parked cycles and unused bindings do not participate in analysis. */
export function graphForAnalysis(draft: WorkflowGraph): WorkflowGraph {
  const disabled = new Set(draft.nodes.filter((node) => node.disabled).map((node) => node.id));
  if (disabled.size === 0) return draft;
  const parked = setAside(draft);
  return {
    ...draft,
    edges: draft.edges.filter((edge) => !parked.has(edge.source_node_id)),
    bindings: draft.bindings.filter((binding) => !disabled.has(binding.target_node_id)),
  };
}

/** A loop's own item and result steps: every iteration starts them, wired or not. */
export function isLoopPart(definitionId: string): boolean {
  return definitionId === "loop.item" || definitionId === "loop.yield";
}

/** Whether any connection starts or ends at `nodeId`. */
export function isWired(graph: WorkflowGraph, nodeId: string): boolean {
  return graph.edges.some((e) => e.source_node_id === nodeId || e.target_node_id === nodeId);
}

/**
 * Whether the editor offers to switch `node` off or back on. A step that is off can
 * always be switched back on. Otherwise the trigger and a loop's item and result
 * steps stay on. A decision can only be disabled outside the active graph.
 * Mirrors what rule 13 refuses at publish.
 */
export function canSwitchOff(
  graph: WorkflowGraph,
  node: NodeInstance,
  definition: NodeDefinition | null | undefined,
): boolean {
  if (node.disabled === true) return true;
  if (
    node.id === graph.entry_node_id ||
    TRIGGER_IDS.has(node.definition_id) ||
    isLoopPart(node.definition_id)
  )
    return false;
  if (definition?.kind !== "control" || !isWired(graph, node.id)) return true;
  const nodes = graph.nodes.map((item) =>
    item.id === node.id ? { ...item, disabled: true } : item,
  );
  return setAside({ ...graph, nodes }).has(node.id);
}
