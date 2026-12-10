/**
 * Continuing a failed test run: which step to start from and what to hand on,
 * and how the draft differs from the graph a run ran.
 *
 * A run's rows say what every step did; the draft says what the steps are now.
 * A step is handed its earlier output only while it is still what the run ran,
 * so an edit - to a step or to anything before it - makes it run again.
 */

import { holdsFileRef, keptInput } from "./test-input";
import type { NodeDefinition, Uuid, WorkflowGraph, WorkflowNodeRunRead } from "./types";
import { stepSettingsKey } from "./step-settings";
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
  /** Steps in both whose settings, inputs or switch differ. */
  changed: Set<Uuid>;
  /** Steps the draft has and the run's graph does not. */
  added: Set<Uuid>;
  /** Whether the run's graph had a step the draft no longer has. */
  removed: boolean;
}

/**
 * What decides how a step behaves: its version, settings, whether it is switched
 * off and the inputs bound into it. Where it sits, what it is called and whether
 * test data is pinned on it decide nothing.
 */
function fingerprint(graph: WorkflowGraph, nodeId: Uuid): string {
  const step = graph.nodes.find((candidate) => candidate.id === nodeId);
  if (step === undefined) return "";
  return JSON.stringify([stepSettingsKey(graph, nodeId), step.disabled === true]);
}

/** How the draft `graph` differs from the graph a run ran. */
export function draftChanges(runGraph: WorkflowGraph, graph: WorkflowGraph): DraftChanges {
  const ran = new Set(runGraph.nodes.map((step) => step.id));
  const now = new Set(graph.nodes.map((step) => step.id));
  const changed = new Set<Uuid>();
  for (const id of now) {
    if (!ran.has(id)) continue;
    if (fingerprint(runGraph, id) !== fingerprint(graph, id)) changed.add(id);
  }
  return {
    changed,
    added: new Set([...now].filter((id) => !ran.has(id))),
    removed: [...ran].some((id) => !now.has(id)),
  };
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

/**
 * The step of the draft that `id` runs as part of: the outermost loop around it, or
 * itself. Nothing leads out of a loop's body, so an edit inside it reaches the steps
 * after the loop only through the loop.
 */
function outermostLoop(graph: WorkflowGraph, id: Uuid): Uuid {
  const scopeOf = new Map(graph.nodes.map((step) => [step.id, step.scope_id ?? null]));
  let current = id;
  const seen = new Set<Uuid>();
  for (let scope = scopeOf.get(current); scope && !seen.has(scope); scope = scopeOf.get(current)) {
    seen.add(scope);
    current = scope;
  }
  return current;
}

/** `value` as text with every object's keys in order, so equal data reads the same. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) =>
      a < b ? -1 : 1,
    );
    return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${canonical(item)}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

/**
 * Steps of the draft with data pinned on them that is not what they gave in the run.
 * A pin stands in for its step in the continued run, so what follows it was made
 * from other data. The trigger's pin is the input kept for test runs, compared as
 * that input.
 */
function repinned(graph: WorkflowGraph, rows: WorkflowNodeRunRead[], entryId: Uuid): Uuid[] {
  const gave = new Map(
    rows
      .filter((row) => row.scope_path.length === 0)
      .map((row) => [row.node_instance_id, row.output]),
  );
  return graph.nodes
    .filter((step) => {
      const pin = step.pinned_output;
      if (pin === null || pin === undefined) return false;
      const output = gave.get(step.id) ?? null;
      return step.id === entryId
        ? canonical(keptInput(pin)) !== canonical(keptInput(output))
        : canonical(pin) !== canonical(output);
    })
    .map((step) => step.id);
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
  kindOf,
}: {
  graph: WorkflowGraph;
  runGraph: WorkflowGraph;
  rows: WorkflowNodeRunRead[];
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

  const { changed, added } = draftChanges(runGraph, graph);
  const edited = [...changed, ...added, ...repinned(graph, own, entry.id)].map((id) =>
    outermostLoop(graph, id),
  );
  const stale = withDescendants(graph, edited);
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
