/**
 * Continuing a failed test run: which step to start from and what to hand on,
 * and how the draft differs from the graph a run ran.
 *
 * A run's rows say what every step did; the draft says what the steps are now.
 * A step is handed its earlier output only while it is still what the run ran,
 * so an edit - to a step or to anything before it - makes it run again.
 */

import { holdsFileRef } from "./test-input";
import type { NodeDefinition, Uuid, WorkflowGraph, WorkflowNodeRunRead } from "./types";
import { MAX_PINNED_BYTES, jsonBytes, pythonCallOf } from "./step-data";

/** What all handed-on outputs may add up to. Mirrors the backend `WORKFLOW_RUN_MAX_INPUT_BYTES` setting (default). */
export const WORKFLOW_RUN_MAX_INPUT_BYTES = 262_144;

/** The request a continued run sends: where to start, and what the steps before it handed on. */
export interface ContinuePoint {
  nodeId: Uuid;
  entryId: Uuid;
  outputs: Record<Uuid, Record<string, unknown>>;
  input: Record<string, unknown>;
}

/** How a draft differs from the graph a run ran. */
export interface DraftChanges {
  /** Steps in both whose settings, inputs, switch or pinned data differ. */
  changed: Set<Uuid>;
  /** Steps the draft has and the run's graph does not. */
  added: Set<Uuid>;
  /** Whether the run's graph had a step the draft no longer has. */
  removed: boolean;
}

/** A value with its empty keys left out and the rest in order, as text to compare. */
function normal(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(normal).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, item]) => item !== null && item !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : 1));
    return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${normal(item)}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

/**
 * What decides how a step behaves: its version, settings, whether it is switched
 * off, the inputs bound into it and its pinned data. Where it sits and what it is
 * called decide nothing.
 */
function fingerprint(graph: WorkflowGraph, nodeId: Uuid, withPin: boolean): string {
  const step = graph.nodes.find((candidate) => candidate.id === nodeId);
  if (step === undefined) return "";
  const config = Object.fromEntries(
    Object.entries(step.config).filter(([key]) => key !== "resolved_tools"),
  );
  const bindings = graph.bindings
    .filter((binding) => binding.target_node_id === nodeId)
    .map((binding) => normal(binding))
    .sort();
  return normal({
    definition: [step.definition_id, step.definition_version],
    config,
    disabled: step.disabled === true,
    bindings,
    pin: withPin ? (step.pinned_output ?? null) : null,
  });
}

/**
 * How the draft `graph` differs from the graph a run ran. Pinned data is left out
 * for the steps in `ignorePin`: the one a step test ran and the ones a run handed
 * known data to carry a pin in the run's graph that the draft never had.
 */
export function draftChanges(
  runGraph: WorkflowGraph,
  graph: WorkflowGraph,
  ignorePin: ReadonlySet<Uuid>,
): DraftChanges {
  const ran = new Set(runGraph.nodes.map((step) => step.id));
  const now = new Set(graph.nodes.map((step) => step.id));
  const changed = new Set<Uuid>();
  for (const id of now) {
    if (!ran.has(id)) continue;
    const withPin = !ignorePin.has(id);
    if (fingerprint(runGraph, id, withPin) !== fingerprint(graph, id, withPin)) changed.add(id);
  }
  return {
    changed,
    added: new Set([...now].filter((id) => !ran.has(id))),
    removed: [...ran].some((id) => !now.has(id)),
  };
}

/**
 * The steps whose pinned data a run's graph holds but the draft never did: the one a
 * step test ran, and the ones a run handed known data to.
 */
export function pinnedByTheRun(testedStepId: Uuid | null, rows: WorkflowNodeRunRead[]): Set<Uuid> {
  const ids = new Set(
    rows.filter((row) => row.stand_in === "reused").map((row) => row.node_instance_id),
  );
  if (testedStepId !== null) ids.add(testedStepId);
  return ids;
}

/** `ids` and every step an edge path leads to from them. */
function withDescendants(graph: WorkflowGraph, ids: Iterable<Uuid>): Set<Uuid> {
  const found = new Set<Uuid>();
  const pending = [...ids];
  while (pending.length > 0) {
    const current = pending.pop() as Uuid;
    if (found.has(current)) continue;
    found.add(current);
    for (const edge of graph.edges) {
      if (edge.source_node_id === current) pending.push(edge.target_node_id);
    }
  }
  return found;
}

/** The step of the draft a failed row belongs to: the outermost loop around it, or itself. */
function topStep(row: WorkflowNodeRunRead): Uuid {
  const loop = row.scope_path.find((scope) => "loop_node_id" in scope);
  return loop !== undefined && "loop_node_id" in loop ? loop.loop_node_id : row.node_instance_id;
}

/**
 * Where to continue a failed run of the draft from, and what the steps before it
 * handed on - or null when it cannot be done.
 *
 * The step is the first one that failed (the loop, when one of its items did).
 * Every other failure must come after it. A step hands on its output only when it
 * succeeded in the run and nothing it depends on was edited since; steps that
 * stood in with pinned data, were switched off, decide the way or have no output
 * run again.
 */
export function continuePoint({
  graph,
  runGraph,
  rows,
  ignorePin,
  kindOf,
}: {
  graph: WorkflowGraph;
  runGraph: WorkflowGraph;
  rows: WorkflowNodeRunRead[];
  ignorePin: ReadonlySet<Uuid>;
  kindOf: (definitionId: string) => NodeDefinition["kind"] | undefined;
}): ContinuePoint | null {
  const own = rows.filter((row) => pythonCallOf(row) === null);
  const failed = [...new Set(own.filter((row) => row.status === "failed").map(topStep))];
  const inDraft = new Map(graph.nodes.map((step) => [step.id, step]));
  const entry = inDraft.get(runGraph.entry_node_id);
  const chosen = failed.find((id) => {
    const after = withDescendants(graph, [id]);
    return failed.every((other) => after.has(other));
  });
  if (entry === undefined || chosen === undefined || chosen === entry.id || !inDraft.has(chosen)) {
    return null;
  }

  const { changed } = draftChanges(runGraph, graph, ignorePin);
  const stale = withDescendants(graph, changed);
  const running = withDescendants(graph, [chosen]);
  const switchedOff = new Set(runGraph.nodes.filter((step) => step.disabled).map((s) => s.id));
  const outputs: Record<Uuid, Record<string, unknown>> = {};
  // The request is a JSON list of outputs: the brackets and a comma per item count too.
  let budget = WORKFLOW_RUN_MAX_INPUT_BYTES - 2;
  for (const row of own) {
    const step = inDraft.get(row.node_instance_id);
    if (
      step === undefined ||
      row.scope_path.length > 0 ||
      row.status !== "succeeded" ||
      row.output === null ||
      row.stand_in === "pinned" ||
      running.has(step.id) ||
      stale.has(step.id) ||
      switchedOff.has(step.id) ||
      kindOf(step.definition_id) === "control"
    ) {
      continue;
    }
    // One too large to pin, or past the request's budget, runs again instead.
    const size = jsonBytes(row.output) + 1;
    if (jsonBytes(row.output) > MAX_PINNED_BYTES || size > budget) continue;
    budget -= size;
    outputs[step.id] = row.output;
  }

  const handed = own.find((row) => row.node_instance_id === entry.id && row.scope_path.length === 0)
    ?.output?.["payload"];
  const input =
    typeof handed === "object" && handed !== null && !Array.isArray(handed)
      ? (handed as Record<string, unknown>)
      : {};
  if (holdsFileRef(input)) return null;
  return { nodeId: chosen, entryId: entry.id, outputs, input };
}
