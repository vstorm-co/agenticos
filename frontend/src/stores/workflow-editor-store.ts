"use client";

import {
  applyEdgeChanges as rfApplyEdgeChanges,
  applyNodeChanges as rfApplyNodeChanges,
  type Connection,
  type EdgeChange,
  type Node as FlowNode,
  type NodeChange,
} from "@xyflow/react";
import { create } from "zustand";

import { createHistoryRecorder, type HistoryRecorder } from "@/components/workflows/history";
import { carryPortRenameToMerges } from "@/components/workflows/property-panel/merge-config";
import type { ValidationProblem } from "@/components/workflows/validation";
import { clientUuid } from "@/lib/ids";
import { carryMergeKeyRename, mergeKeyRename } from "@/lib/workflows/merge-key-rename";
import { carryPortRename, portRename } from "@/lib/workflows/port-rename";
import { stepSettingsDigest } from "@/lib/workflows/step-settings";
import type { StepData } from "@/lib/workflows/step-data";
import {
  withRebound,
  type BindingAt,
  type TableDrift,
  type TableRefSite,
} from "@/lib/workflows/table-drift";
import { TRIGGER_IDS } from "@/lib/workflows/triggers";
import {
  outputRefs,
  renameOutputRefs,
  type Binding,
  type CanvasNote,
  type NodeInstance,
  type NodePolicy,
  type NodePosition,
  type ScopeBoundary,
  type TableIORef,
  type Uuid,
  type WorkflowEdge,
  type WorkflowGraph,
} from "@/lib/workflows/types";

/**
 * The workflow editor's ephemeral state — everything that is *not* server data,
 * plus the single source of truth for the in-progress draft graph.
 *
 * The design keeps *server* data (the persisted `WorkflowDetail`) in the
 * TanStack Query cache; the **working copy** being edited lives here, as `graph`.
 * The canvas leaf renders `graph` as controlled `@xyflow/react` props and applies
 * every change back through this store, so palette, property panel, history and
 * clipboard all read and mutate one graph rather than a per-leaf copy.
 *
 * ## Seams for the leaf branches
 *
 * The slices and their setters are defined here so a leaf fills *behaviour*
 * without redefining the store's public shape:
 *
 * - **Working graph** (`#1787` canvas leaf) is seeded by the editor page from
 *   `WorkflowDetail.draft_graph` (`seedGraph`) and mutated through `insertNode`,
 *   `connectNodes`, `applyNodeChanges`/`applyEdgeChanges`, `deleteSelection`,
 *   `updateNodeConfig`, `upsertBinding`/`removeBinding` and `insertSubgraph`.
 *   Every mutation marks the draft dirty and records a history snapshot.
 * - **Canvas selection** (`#1787` canvas leaf) is folded from the `select` and
 *   `remove` changes `applyNodeChanges`/`applyEdgeChanges` receive, and handed
 *   back to `<ReactFlow>` as each node's `selected`, so a graph edit that rebuilds
 *   the nodes keeps what was selected.
 * - **Undo/redo** (history leaf, `components/workflows/history.ts`) keeps the
 *   bounded snapshot stack in its own module; the store owns the recorder for
 *   the current graph and exposes `undo`/`redo`, reporting reachability here via
 *   `setHistoryFlags`; the toolbar reads `history.canUndo`/`canRedo`.
 * - **Clipboard** (clipboard leaf, `components/workflows/clipboard.ts`) computes
 *   a remapped selection and stores it via `setClipboard`; the canvas pastes it
 *   back through `insertSubgraph`.
 * - **Foreach scope** (foreach leaf) pushes/pops `scopePath` with `enterScope` /
 *   `exitScope`; the breadcrumb, palette filter and binding-picker reachability
 *   all read `scopePath`.
 * - **Autosave + conflict** (autosave leaf, ports `save-handler.ts`) reads
 *   `beginSave()` before dispatching a draft `PATCH`, checks `isSaveCurrent`
 *   when it resolves, calls `markSaved` on success and `setConflict` on a 409.
 *
 * ## Generation guard and remount
 *
 * The editor tree is keyed on `workflowId` and remounted on switch, and `load`
 * bumps `generation` every time. A save captured under one generation is
 * refused by `isSaveCurrent` once another `load` (a remount, or a switch to a
 * different workflow) has bumped it — the guard that stops a slow save from a
 * previous editor instance landing on the current one.
 */

/** What the canvas has selected. Node and edge selections are tracked apart. */
export interface EditorSelection {
  nodeIds: Uuid[];
  edgeIds: Uuid[];
}

/**
 * A copied selection, ready to paste. The clipboard leaf produces this from the
 * working graph; the shape is the flat `WorkflowGraph` sub-lists — the copied
 * nodes, the edges induced among them, the bindings those nodes target, and any
 * fully contained scope. It is a self-contained snapshot: paste re-ids it
 * against the current graph, so the originals may be deleted or the workflow
 * switched without the clip going stale. `body_node_ids` is re-mapped on paste,
 * never server-authored here.
 */
export interface WorkflowClipboard {
  notes?: CanvasNote[];
  nodes: NodeInstance[];
  edges: WorkflowEdge[];
  bindings: Binding[];
  scopes: ScopeBoundary[];
}

/** Whether undo and redo can move — the history leaf reports this; the toolbar reads it. */
/**
 * A new step and everything that comes with it, applied as one change: the node,
 * the wire into it, the bindings that wire implies, and whether it becomes the
 * workflow's start. One change is one undo - adding a step and wiring it is one
 * thing the user did.
 */
export interface NodeInsertion {
  node: NodeInstance;
  edge: WorkflowEdge | null;
  bindings: Binding[];
  becomesEntry: boolean;
  /**
   * The node this one takes the place of - the workflow's trigger, when another
   * is added. Its wires leave from the new node instead, through the same port,
   * and the bindings that read it read the new node: a builder switching how a
   * workflow starts keeps the flow they built after it.
   */
  replaces: Uuid | null;
  /**
   * The connection the step is put into the middle of: removed, and replaced by
   * one from the new step to where it led, when their ports fit.
   */
  split?: { edgeId: Uuid; tail: WorkflowEdge | null };
  /** The configs this changes on other steps - a merge the step now feeds - by step. */
  configs?: Record<Uuid, Record<string, unknown>>;
  /** Steps that come with this one - a new loop's Loop item and Loop result. */
  companions?: NodeInstance[];
}

/** What floats over the canvas on request: the step picker, or the shortcut sheet. */
export type CanvasOverlay = "picker" | "shortcuts" | null;

export interface HistoryFlags {
  canUndo: boolean;
  canRedo: boolean;
}

/**
 * The draft-conflict banner state. Set from a `409` on autosave or publish,
 * carrying the revision the server says is current so **Overwrite** can resend
 * against it.
 */
export interface ConflictState {
  currentRevision: number;
}

/**
 * A token the autosave leaf captures before it builds a draft request, and
 * checks against the store when the request resolves.
 */
export interface SaveToken {
  generation: number;
  workflowId: Uuid | null;
}

/** Everything the editor page hands the store when a workflow loads. */
export interface LoadEditorInput {
  workflowId: Uuid;
  /** The `draft_revision` the detail read carried — the first `expected_revision`. */
  expectedRevision: number;
}

export interface WorkflowEditorState {
  /** The workflow being edited, or null before the first `load` / after `teardown`. */
  workflowId: Uuid | null;
  /** Bumped on every `load` and `teardown`; the guard's monotonic clock. */
  generation: number;
  /** The revision the next draft save must send as `expected_revision`. */
  expectedRevision: number | null;
  /** Whether the working graph has un-saved edits. */
  isDirty: boolean;
  /** The working draft graph, or null before the page seeds it / after teardown. */
  graph: WorkflowGraph | null;
  /** The foreach scope, root-to-current (empty at the root scope). */
  scopePath: Uuid[];
  selection: EditorSelection;
  /** A node just added, for the canvas to scroll to once; null when there is none. */
  revealNodeId: Uuid | null;
  /** The step whose settings are open in the editor's dialog; null when none is. */
  editingNodeId: Uuid | null;
  /**
   * The loop iteration the open step is shown at, as `iterationOf` gives it -
   * empty for its latest data.
   */
  editingIteration: number[];
  /**
   * Whether a missing required value is said yet: only once a run or a publish
   * was tried, so a step just added is not covered in red before anything is set.
   */
  problemsRevealed: boolean;
  /** Publish errors belong to one draft and expire with its first edit. */
  editingProblems: { graph: WorkflowGraph; problems: ValidationProblem[] } | null;
  /**
   * Table references whose table's schema moved on in a way the editor would not
   * settle unasked - a column they read was removed or retyped. Each is a
   * problem on its step until the author updates it.
   */
  tableDrift: TableDrift[];
  /**
   * Bumped when the server refused a run or a publish over a table: the editor's
   * copy of the tables is older than the server's, and `useWorkflowTableDrift`
   * reads them again.
   */
  tablesStale: number;
  /** The step picker or the shortcut sheet, when one is open. */
  overlay: CanvasOverlay;
  /** The connection a step picked next goes into the middle of, when one was asked. */
  splitEdgeId: Uuid | null;
  /** Whether the canvas shows its minimap. */
  minimapShown: boolean;
  /**
   * Whether it does on a phone: a choice of its own, off until made, so a narrow
   * screen neither inherits the desktop's minimap nor overwrites that preference.
   */
  phoneMinimapShown: boolean;
  /**
   * What each step handed on in the test runs watched since the editor opened,
   * the latest winning - what a step's Input and Output show, and what a step
   * test pins for the steps before it.
   */
  stepData: Record<Uuid, StepData>;
  /** A run view's steps per loop iteration, from `iterationDataOf`, for `editingIteration`. */
  iterationData: Record<string, StepData>;
  /** The test run whose steps feed `stepData`: the last one started, or found on opening. */
  watchedRunId: string | null;
  /** The step a step test is running for, until its run ends. */
  testingNodeId: Uuid | null;
  /**
   * The last step test started, kept once it ends - whether that step ran in it -
   * until a whole-workflow run is watched.
   */
  lastStepTest: { nodeId: Uuid; runId: string } | null;
  clipboard: WorkflowClipboard | null;
  history: HistoryFlags;
  conflict: ConflictState | null;

  load: (input: LoadEditorInput) => void;
  teardown: () => void;

  /** Seed the working graph from the loaded draft and start a fresh history stack. */
  seedGraph: (graph: WorkflowGraph) => void;

  /** Apply a batch of `@xyflow/react` node changes (drag, remove) to the graph. */
  applyNodeChanges: (changes: NodeChange[]) => void;
  /** Apply a batch of `@xyflow/react` edge changes (remove) to the graph. */
  applyEdgeChanges: (changes: EdgeChange[]) => void;
  /** Apply a planned insertion, select the new step and ask the canvas to bring it into view. */
  insertNode: (insertion: NodeInsertion) => void;
  /** The canvas has brought `revealNodeId` into view. */
  clearReveal: () => void;
  /** Select a step and ask the canvas to bring it into view - a problem pointing at it. */
  focusNode: (nodeId: Uuid) => void;
  /** Open one step's settings, selecting it, at a loop iteration; `null` closes them. */
  editNode: (
    nodeId: Uuid | null,
    iteration?: number[],
    editingProblems?: WorkflowEditorState["editingProblems"],
  ) => void;
  /**
   * Add an edge for a validated `@xyflow/react` connection, with any bindings it
   * implies and the configs it changes (a merge's mode and branch names), as one
   * edit - a single undo takes back all of them.
   */
  connectNodes: (
    connection: Connection,
    bindings?: Binding[],
    configs?: Record<Uuid, Record<string, unknown>>,
  ) => void;
  /** Delete the selected nodes and edges, pruning anything left dangling. */
  deleteSelection: () => void;
  /** Replace one node's static `config`. */
  /** Switch an email step to its connected account's MCP action, as one undoable edit. */
  useEmailAccount: (
    nodeId: Uuid,
    definitionVersion: number,
    connectionId: string,
    tool: string,
  ) => void;
  updateNodeConfig: (nodeId: Uuid, config: Record<string, unknown>) => void;
  /** Replace one node's policy - its time limit, retries and error routing; null clears it. */
  updateNodePolicy: (nodeId: Uuid, policy: NodePolicy | null) => void;
  /** Put an empty note on the canvas at `position`, selected, and return its id. */
  addNote: (position: NodePosition) => Uuid;
  /** Change one note's text or size - one undoable edit. */
  updateNote: (
    noteId: Uuid,
    patch: Partial<Pick<CanvasNote, "text" | "width" | "height" | "color">>,
  ) => void;
  /** Open the step picker or the shortcut sheet, or close whichever is open. */
  setOverlay: (overlay: CanvasOverlay) => void;
  /** Open the picker to put a step into the middle of `edgeId`. */
  beginSplit: (edgeId: Uuid) => void;
  /** Show or hide the minimap - the phone's own choice when `onPhone`. */
  toggleMinimap: (onPhone?: boolean) => void;
  /** Move steps to new places at once - one undoable edit. */
  moveNodes: (layouts: ReadonlyMap<Uuid, NodePosition>) => void;
  /** Give a step a size - or `null` to put it back to the default - as one undoable edit. */
  resizeNode: (nodeId: Uuid, size: { width: number; height: number } | null) => void;
  /** A run or a publish was tried: say every problem from now on. */
  revealProblems: () => void;
  /** Which table references still need the author, as `useTableDrift` worked out. */
  setTableDrift: (drift: TableDrift[]) => void;
  /** Remove bindings to columns a table no longer has, as one edit. */
  dropBindings: (bindings: BindingAt[]) => void;
  /** Ask for the tables to be read again - a refusal said they changed. */
  refreshTables: () => void;
  /** Move table references onto their tables' current schemas, as one edit. */
  rebindTables: (updates: { site: TableRefSite; ref: TableIORef }[]) => void;
  /** Follow a test run's steps into `stepData`; `testing` names the step a step test is for. */
  watchRun: (runId: string, testing?: Uuid) => void;
  /** Fold what a watched run's steps did into `stepData`. */
  mergeStepData: (data: Record<Uuid, StepData>) => void;
  /** Replace what a run view's steps did per loop iteration. */
  setIterationData: (data: Record<string, StepData>) => void;
  /** The watched run ended. */
  finishTesting: () => void;
  /** Pin each named step's data at once - one undoable edit. A step not in the graph is left out. */
  /** Pin outputs, each with the settings digest of the run that produced it when known. */
  pinOutputs: (
    outputs: Record<Uuid, Record<string, unknown>>,
    digests?: Record<Uuid, string>,
  ) => void;
  /** Rename a step, note it, switch it off or set its quick log - one undoable edit. */
  updateNodeDetails: (
    nodeId: Uuid,
    details: Partial<
      Pick<
        NodeInstance,
        "label" | "notes" | "disabled" | "pinned_output" | "pin_digest" | "quick_log"
      >
    >,
  ) => void;
  /** Set (or replace) the binding on one node field. */
  upsertBinding: (binding: Binding) => void;
  /** Remove the binding on one node field, if any. */
  removeBinding: (targetNodeId: Uuid, targetField: string) => void;
  /** Merge an already re-ided clip into the graph and select what it added. */
  insertSubgraph: (sub: WorkflowClipboard) => void;

  /** Step the graph back one history entry, if any. */
  undo: () => void;
  /** Step the graph forward one history entry, if any. */
  redo: () => void;

  /** The working graph, for a caller outside React (the clipboard handler). */
  getGraph: () => WorkflowGraph | null;
  /** The single selected node, or null when zero or many are selected. */
  getSelectedNode: () => NodeInstance | null;

  setSelection: (selection: EditorSelection) => void;
  clearSelection: () => void;

  setScopePath: (scopePath: Uuid[]) => void;
  enterScope: (scopeNodeId: Uuid) => void;
  exitScope: () => void;

  setClipboard: (clipboard: WorkflowClipboard | null) => void;
  setHistoryFlags: (history: HistoryFlags) => void;

  markDirty: () => void;
  markSaved: (revision: number) => void;
  setExpectedRevision: (revision: number) => void;

  setConflict: (currentRevision: number) => void;
  clearConflict: () => void;

  /**
   * Stop any save of the current working copy from landing: the debounced one
   * (the draft is no longer dirty, so the timer is cleared) and one already in
   * flight (the generation moves, so `isSaveCurrent` drops its result). Returns
   * whether the draft was dirty, so a caller whose own write then fails can put
   * the edits back in line with `markDirty`.
   */
  discardPendingSave: () => boolean;
  /**
   * Replace the working copy with a draft the server just wrote (a restored
   * version), at that draft's revision. History starts over from it: undoing
   * past the restore would autosave the pre-restore graph straight back over it.
   */
  replaceDraft: (graph: WorkflowGraph, revision: number) => void;

  /** Snapshot the guard token before dispatching a save. */
  beginSave: () => SaveToken;
  /** Whether a captured token still names the current editor instance. */
  isSaveCurrent: (token: SaveToken) => boolean;
}

const EMPTY_SELECTION: EditorSelection = { nodeIds: [], edgeIds: [] };
const NO_HISTORY: HistoryFlags = { canUndo: false, canRedo: false };

/** The blank graph a mutation falls back to before the page has seeded one. */
const EMPTY_GRAPH: WorkflowGraph = {
  entry_node_id: "",
  nodes: [],
  edges: [],
  bindings: [],
  scopes: [],
};

/** The ephemeral slices reset on every `load` and cleared on `teardown`. */
const CLEARED = {
  isDirty: false,
  graph: null as WorkflowGraph | null,
  scopePath: [] as Uuid[],
  selection: EMPTY_SELECTION,
  revealNodeId: null,
  editingNodeId: null,
  editingIteration: [] as number[],
  problemsRevealed: false,
  editingProblems: null,
  tableDrift: [] as TableDrift[],
  tablesStale: 0,
  overlay: null as CanvasOverlay,
  splitEdgeId: null as Uuid | null,
  stepData: {} as Record<Uuid, StepData>,
  iterationData: {} as Record<string, StepData>,
  watchedRunId: null as string | null,
  testingNodeId: null as Uuid | null,
  lastStepTest: null as { nodeId: Uuid; runId: string } | null,
  clipboard: null,
  history: NO_HISTORY,
  conflict: null,
} as const;

/** `nodes` with the config of each step `configs` names replaced. */
function withConfigs(
  nodes: NodeInstance[],
  configs: Record<Uuid, Record<string, unknown>>,
): NodeInstance[] {
  return nodes.map((node) => {
    const config = configs[node.id];
    return config === undefined ? node : { ...node, config };
  });
}

/**
 * `notes` after the moves, resizes and removals xyflow reports for them. The
 * same array when nothing changed, so a selection change alone writes nothing.
 */
function applyNoteChanges(notes: CanvasNote[], changes: NodeChange[]): CanvasNote[] {
  let changed = false;
  const next: CanvasNote[] = [];
  for (const note of notes) {
    let current: CanvasNote | null = note;
    for (const change of changes) {
      if (current === null || !("id" in change) || change.id !== note.id) continue;
      if (change.type === "remove") current = null;
      else if (change.type === "position" && change.position) {
        current = { ...current, layout: { x: change.position.x, y: change.position.y } };
      } else if (change.type === "dimensions" && change.dimensions && change.resizing) {
        current = { ...current, width: change.dimensions.width, height: change.dimensions.height };
      }
    }
    if (current !== note) changed = true;
    if (current !== null) next.push(current);
  }
  return changed ? next : notes;
}

/** A loop's own Loop item and Loop result: they go only with their loop. */
const LOOP_PARTS = new Set(["loop.item", "loop.yield"]);

/**
 * The ids in `removing` that may actually go: all but a Loop item or Loop result
 * whose loop stays - every body keeps the step it starts at and the one it ends at.
 */
function removable(graph: WorkflowGraph, removing: ReadonlySet<string>): Set<string> {
  const kept = new Set<string>();
  for (const node of graph.nodes) {
    if (!removing.has(node.id)) continue;
    const stays = node.scope_id != null && !removing.has(node.scope_id);
    if (LOOP_PARTS.has(node.definition_id) && stays) continue;
    kept.add(node.id);
  }
  return kept;
}

/**
 * `graph` without the bodies of the loops in `removed`, nested bodies too. Only a
 * loop being deleted takes steps with it: a step naming a loop the graph never held
 * stays, for validation to report.
 */
function withoutBodiesOf(graph: WorkflowGraph, removed: ReadonlySet<string>): WorkflowGraph {
  const gone = new Set(removed);
  for (let grew = true; grew;) {
    grew = false;
    for (const node of graph.nodes) {
      if (node.scope_id != null && gone.has(node.scope_id) && !gone.has(node.id)) {
        gone.add(node.id);
        grew = true;
      }
    }
  }
  const nodes = graph.nodes.filter((node) => !gone.has(node.id));
  return nodes.length === graph.nodes.length ? graph : { ...graph, nodes };
}

/** Whether `node` is a trigger on the top-level canvas - a way the workflow can start. */
function isRootTrigger(node: NodeInstance | undefined): node is NodeInstance {
  return node !== undefined && !node.scope_id && TRIGGER_IDS.has(node.definition_id);
}

/**
 * Drop everything the current node set no longer supports — an edge or binding
 * or scope that names a removed node — and re-home the entry if it was the one
 * removed: on a surviving trigger, else on the first surviving node. A step the
 * trigger feeds would be a start that a wire leads into, which publishing
 * refuses. The client mirror of the invariant the server keeps: the graph never
 * references a node it does not hold.
 */
function pruneToNodes(graph: WorkflowGraph): WorkflowGraph {
  const ids = new Set(graph.nodes.map((node) => node.id));
  const edges = graph.edges.filter(
    (edge) => ids.has(edge.source_node_id) && ids.has(edge.target_node_id),
  );
  const bindings = graph.bindings.filter(
    (binding) =>
      ids.has(binding.target_node_id) &&
      outputRefs(binding.source).every((ref) => ids.has(ref.node_id)),
  );
  const scopes = graph.scopes.filter(
    (scope) =>
      ids.has(scope.scope_node_id) &&
      ids.has(scope.exit_node_id) &&
      scope.body_node_ids.every((id) => ids.has(id)),
  );
  const rehomed = graph.nodes.find(isRootTrigger) ?? graph.nodes[0];
  const entry_node_id = ids.has(graph.entry_node_id) ? graph.entry_node_id : (rehomed?.id ?? "");
  // Notes name no step, so nothing here prunes them.
  return { ...graph, entry_node_id, edges, bindings, scopes };
}

/**
 * Fold `select` and `remove` changes into a list of selected ids: the controlled
 * `<ReactFlow>` contract, where the caller owns the selection. Returns `ids`
 * itself when nothing changed, so a caller can compare by identity.
 */
function foldSelection(ids: string[], changes: ReadonlyArray<NodeChange | EdgeChange>): string[] {
  const next = new Set(ids);
  for (const change of changes) {
    if (change.type === "select") {
      if (change.selected) next.add(change.id);
      else next.delete(change.id);
    } else if (change.type === "remove") {
      next.delete(change.id);
    }
  }
  return next.size === ids.length && ids.every((id) => next.has(id)) ? ids : [...next];
}

/** A stable signature over node identity, place and size, to tell a real edit from a re-select. */
function nodesSignature(nodes: NodeInstance[]): string {
  return nodes
    .map(
      (node) =>
        `${node.id}:${node.layout.x}:${node.layout.y}:${node.layout.width ?? ""}:${node.layout.height ?? ""}`,
    )
    .join("|");
}

export const useWorkflowEditorStore = create<WorkflowEditorState>()((set, get) => {
  /**
   * The undo/redo stack for the *current* graph, or null before it is seeded.
   * Held here rather than in the reactive state because it is an imperative
   * object, not a value the UI renders; it is recreated per `seedGraph` and
   * cleared on `load`/`teardown`, so no stack survives a workflow switch.
   */
  let recorder: HistoryRecorder | null = null;

  /** Set the graph, mark the draft dirty and record a history snapshot. */
  const commit = (graph: WorkflowGraph): void => {
    set({ graph, isDirty: true });
    recorder?.record(graph);
  };

  return {
    workflowId: null,
    generation: 0,
    expectedRevision: null,
    // The builder's own view preference: kept across workflows, not a draft's.
    minimapShown: true,
    phoneMinimapShown: false,
    ...CLEARED,

    load: ({ workflowId, expectedRevision }) => {
      recorder?.dispose();
      recorder = null;
      set((state) => ({
        ...CLEARED,
        workflowId,
        expectedRevision,
        generation: state.generation + 1,
      }));
    },

    teardown: () => {
      recorder?.dispose();
      recorder = null;
      set((state) => ({
        ...CLEARED,
        workflowId: null,
        expectedRevision: null,
        generation: state.generation + 1,
      }));
    },

    seedGraph: (graph) => {
      recorder?.dispose();
      recorder = createHistoryRecorder(graph, {
        onFlagsChange: (flags) => get().setHistoryFlags(flags),
      });
      set({ graph, history: NO_HISTORY });
    },

    applyNodeChanges: (changes) => {
      const { graph, selection } = get();
      if (graph === null) return;
      const nodeIds = foldSelection(selection.nodeIds, changes);
      if (nodeIds !== selection.nodeIds) set({ selection: { ...selection, nodeIds } });
      // A note is drawn among the steps but kept apart from them: its moves,
      // resizes and removals change `notes`, never the steps.
      const noteIds = new Set((graph.notes ?? []).map((note) => note.id));
      const notes = graph.notes === undefined ? undefined : applyNoteChanges(graph.notes, changes);
      const removing = new Set(
        changes.flatMap((change) => (change.type === "remove" ? [change.id] : [])),
      );
      const allowed = removable(graph, removing);
      const stepChanges = changes.filter(
        (change) =>
          !("id" in change && noteIds.has(change.id)) &&
          !(change.type === "remove" && !allowed.has(change.id)),
      );
      const flowNodes: FlowNode[] = graph.nodes.map((node) => ({
        id: node.id,
        position: node.layout,
        // The size rides along so a resize is applied to it, never invented.
        ...(node.layout.width != null ? { width: node.layout.width } : {}),
        ...(node.layout.height != null ? { height: node.layout.height } : {}),
        data: {},
      }));
      const resized = new Set(
        stepChanges.flatMap((change) =>
          change.type === "dimensions" && change.resizing ? [change.id] : [],
        ),
      );
      const applied = rfApplyNodeChanges(stepChanges, flowNodes);
      const byId = new Map(graph.nodes.map((node) => [node.id, node] as const));
      const nodes: NodeInstance[] = [];
      for (const flow of applied) {
        const instance = byId.get(flow.id);
        if (instance === undefined) continue;
        // A size is taken only from a drag of a resize handle: xyflow also reports
        // a card's measured size, which is the layout's business only once a person chose it.
        const size = resized.has(flow.id)
          ? {
              ...(flow.width !== undefined ? { width: flow.width } : {}),
              ...(flow.height !== undefined ? { height: flow.height } : {}),
            }
          : {};
        nodes.push({
          ...instance,
          layout: { ...instance.layout, x: flow.position.x, y: flow.position.y, ...size },
        });
      }
      const nodesChanged = nodesSignature(nodes) !== nodesSignature(graph.nodes);
      if (!nodesChanged && notes === graph.notes) return;
      const updated = {
        ...graph,
        nodes: nodesChanged ? nodes : graph.nodes,
        ...(notes !== undefined ? { notes } : {}),
      };
      const removed = new Set(
        graph.nodes.flatMap((node) => (nodes.some((kept) => kept.id === node.id) ? [] : [node.id])),
      );
      commit(nodesChanged ? pruneToNodes(withoutBodiesOf(updated, removed)) : updated);
    },

    applyEdgeChanges: (changes) => {
      const { graph, selection } = get();
      if (graph === null) return;
      const edgeIds = foldSelection(selection.edgeIds, changes);
      if (edgeIds !== selection.edgeIds) set({ selection: { ...selection, edgeIds } });
      const flowEdges = graph.edges.map((edge) => ({
        id: edge.id,
        source: edge.source_node_id,
        target: edge.target_node_id,
      }));
      const applied = rfApplyEdgeChanges(changes, flowEdges);
      // Only a removal changes the edge count; a selection change leaves it, and
      // this editor offers no edge reconnection, so nothing else can differ.
      if (applied.length === graph.edges.length) return;
      const kept = new Set(applied.map((edge) => edge.id));
      commit({ ...graph, edges: graph.edges.filter((edge) => kept.has(edge.id)) });
    },

    insertNode: ({
      node,
      edge,
      bindings,
      becomesEntry,
      replaces,
      split,
      configs = {},
      companions = [],
    }) => {
      const graph = get().graph ?? EMPTY_GRAPH;
      const base =
        split === undefined
          ? graph
          : {
              ...graph,
              edges: [
                ...graph.edges.filter((item) => item.id !== split.edgeId),
                ...(split.tail === null ? [] : [split.tail]),
              ],
            };
      const kept =
        replaces === null
          ? base
          : {
              ...base,
              nodes: base.nodes.filter((item) => item.id !== replaces),
              edges: base.edges
                .filter((item) => item.target_node_id !== replaces)
                .map((item) =>
                  item.source_node_id === replaces ? { ...item, source_node_id: node.id } : item,
                ),
              bindings: base.bindings
                .filter((item) => item.target_node_id !== replaces)
                .map((item) => ({
                  ...item,
                  source: renameOutputRefs(item.source, (nodeId) =>
                    nodeId === replaces ? node.id : nodeId,
                  ),
                })),
            };
      commit({
        ...kept,
        entry_node_id: becomesEntry ? node.id : kept.entry_node_id,
        nodes: [...withConfigs(kept.nodes, configs), node, ...companions],
        edges: edge === null ? kept.edges : [...kept.edges, edge],
        bindings: [...kept.bindings, ...bindings],
      });
      set({
        selection: { nodeIds: [node.id], edgeIds: [] },
        revealNodeId: node.id,
        splitEdgeId: null,
      });
    },

    clearReveal: () => set({ revealNodeId: null }),

    focusNode: (nodeId) =>
      set({ selection: { nodeIds: [nodeId], edgeIds: [] }, revealNodeId: nodeId }),

    editNode: (nodeId, iteration = [], editingProblems = null) =>
      set(
        nodeId === null
          ? { editingNodeId: null, editingIteration: [], editingProblems: null }
          : {
              editingNodeId: nodeId,
              editingIteration: iteration,
              editingProblems,
              selection: { nodeIds: [nodeId], edgeIds: [] },
            },
      ),

    connectNodes: (connection, bindings = [], configs = {}) => {
      const { graph } = get();
      if (graph === null) return;
      const { source, target, sourceHandle, targetHandle } = connection;
      if (sourceHandle === null || targetHandle === null) return;
      // The same output wired into the same input again changes nothing - not a
      // second edge, which publishing would refuse.
      const already = graph.edges.some(
        (wire) =>
          wire.source_node_id === source &&
          wire.source_port === sourceHandle &&
          wire.target_node_id === target &&
          wire.target_port === targetHandle,
      );
      if (already) return;
      const edge: WorkflowEdge = {
        id: clientUuid(),
        source_node_id: source,
        source_port: sourceHandle,
        target_node_id: target,
        target_port: targetHandle,
      };
      // A trigger wired into the start takes its place: the start cannot be a
      // wire's target, and the builder means the trigger to run what follows.
      const takesEntry =
        target === graph.entry_node_id &&
        isRootTrigger(graph.nodes.find((node) => node.id === source));
      commit({
        ...graph,
        entry_node_id: takesEntry ? source : graph.entry_node_id,
        nodes: withConfigs(graph.nodes, configs),
        edges: [...graph.edges, edge],
        bindings: [...graph.bindings, ...bindings],
      });
    },

    deleteSelection: () => {
      const { graph, selection } = get();
      if (graph === null) return;
      const noteIds = new Set(
        (graph.notes ?? []).flatMap((note) =>
          selection.nodeIds.includes(note.id) ? [note.id] : [],
        ),
      );
      const nodeIds = new Set([...removable(graph, new Set(selection.nodeIds)), ...noteIds]);
      const edgeIds = new Set(selection.edgeIds);
      if (nodeIds.size === 0 && edgeIds.size === 0) return;
      const nodes = graph.nodes.filter((node) => !nodeIds.has(node.id));
      const edges = graph.edges.filter((edge) => !edgeIds.has(edge.id));
      const notes = graph.notes?.filter((note) => !nodeIds.has(note.id));
      commit(
        pruneToNodes(
          withoutBodiesOf({ ...graph, nodes, edges, ...(notes ? { notes } : {}) }, nodeIds),
        ),
      );
      set({ selection: EMPTY_SELECTION });
    },

    useEmailAccount: (nodeId, definitionVersion, connectionId, tool) => {
      const { graph } = get();
      const node = graph?.nodes.find((one) => one.id === nodeId);
      if (!graph || node?.definition_id !== "email.send") return;
      commit({
        ...graph,
        nodes: graph.nodes.map((one) =>
          one.id !== nodeId
            ? one
            : {
                ...one,
                definition_id: "mcp.call",
                definition_version: definitionVersion,
                config: { connection_id: connectionId, tool },
              },
        ),
        // MCP argument names come from the server, so the account's form asks for
        // them again. Keep outgoing bindings: validation flags incompatible outputs.
        bindings: graph.bindings.filter((binding) => binding.target_node_id !== nodeId),
      });
    },
    updateNodeConfig: (nodeId, config) => {
      const { graph } = get();
      if (graph === null) return;
      const before = graph.nodes.find((node) => node.id === nodeId);
      const nodes = graph.nodes.map((node) => (node.id === nodeId ? { ...node, config } : node));
      // A renamed rule, category, branch or choice keeps what reads it, in the same edit.
      const rename = before === undefined ? null : portRename(before, config, graph);
      const edited = { ...graph, nodes };
      // A merge the step feeds keeps naming that branch, and what reads it.
      const carried =
        rename === null
          ? edited
          : carryPortRenameToMerges(carryPortRename(edited, nodeId, rename), nodeId, rename);
      // A renamed merge branch keeps what reads `branches.<name>`, in the same edit.
      const keyRename = before === undefined ? null : mergeKeyRename(before, config, graph);
      commit(keyRename === null ? carried : carryMergeKeyRename(carried, nodeId, keyRename));
    },

    updateNodePolicy: (nodeId, policy) => {
      const { graph } = get();
      if (graph === null) return;
      const nodes = graph.nodes.map((node) => (node.id === nodeId ? { ...node, policy } : node));
      commit({ ...graph, nodes });
    },

    revealProblems: () => set({ problemsRevealed: true }),
    setTableDrift: (tableDrift) => set({ tableDrift }),
    dropBindings: (dropped) => {
      const { graph } = get();
      if (graph === null || dropped.length === 0) return;
      const gone = new Set(dropped.map(({ nodeId, field }) => `${nodeId}\u0000${field}`));
      commit({
        ...graph,
        bindings: graph.bindings.filter(
          (binding) => !gone.has(`${binding.target_node_id}\u0000${binding.target_field}`),
        ),
      });
    },
    refreshTables: () => set((state) => ({ tablesStale: state.tablesStale + 1 })),
    rebindTables: (updates) => {
      const { graph } = get();
      if (graph === null || updates.length === 0) return;
      const applicable = updates.filter(
        ({ site }) =>
          !get().tableDrift.some(
            (entry) =>
              entry.requiresReview &&
              entry.site.nodeId === site.nodeId &&
              entry.site.binding === site.binding &&
              entry.site.action === site.action,
          ),
      );
      if (applicable.length > 0) commit(withRebound(graph, applicable));
    },

    watchRun: (runId, testing) =>
      set({
        watchedRunId: runId,
        testingNodeId: testing ?? null,
        // A whole-workflow run answers for every step, so what the last step
        // test said about one - that it did not run - is no longer the latest.
        lastStepTest: testing === undefined ? null : { nodeId: testing, runId },
      }),

    mergeStepData: (data) => set({ stepData: { ...get().stepData, ...data } }),

    setIterationData: (data) => set({ iterationData: data }),

    finishTesting: () => set({ testingNodeId: null }),

    setOverlay: (overlay) =>
      set(overlay === "picker" ? { overlay } : { overlay, splitEdgeId: null }),

    beginSplit: (edgeId) => set({ overlay: "picker", splitEdgeId: edgeId }),

    toggleMinimap: (onPhone = false) =>
      set(
        onPhone
          ? { phoneMinimapShown: !get().phoneMinimapShown }
          : { minimapShown: !get().minimapShown },
      ),

    moveNodes: (layouts) => {
      const { graph } = get();
      if (graph === null) return;
      const nodes = graph.nodes.map((node) => {
        const layout = layouts.get(node.id);
        // Only the place moves: a step keeps the size it was given.
        return layout === undefined
          ? node
          : { ...node, layout: { ...node.layout, x: layout.x, y: layout.y } };
      });
      commit({ ...graph, nodes });
    },

    resizeNode: (nodeId, size) => {
      const { graph } = get();
      if (graph === null) return;
      const nodes = graph.nodes.map((node) => {
        if (node.id !== nodeId) return node;
        const { x, y } = node.layout;
        return { ...node, layout: size === null ? { x, y } : { x, y, ...size } };
      });
      commit({ ...graph, nodes });
    },

    addNote: (position) => {
      const base = get().graph ?? EMPTY_GRAPH;
      const id = clientUuid();
      commit({ ...base, notes: [...(base.notes ?? []), { id, text: "", layout: position }] });
      set({ selection: { nodeIds: [id], edgeIds: [] } });
      return id;
    },

    updateNote: (noteId, patch) => {
      const { graph } = get();
      if (graph === null) return;
      const notes = (graph.notes ?? []).map((note) =>
        note.id === noteId ? { ...note, ...patch } : note,
      );
      commit({ ...graph, notes });
    },

    pinOutputs: (outputs, digests = {}) => {
      const { graph } = get();
      if (graph === null) return;
      // Each pin is stamped with the settings its data was produced with, or the
      // draft's as they are now when those are not known.
      const nodes = graph.nodes.map((node) =>
        outputs[node.id] === undefined
          ? node
          : {
              ...node,
              pinned_output: outputs[node.id],
              pin_digest: digests[node.id] ?? stepSettingsDigest(graph, node.id),
            },
      );
      commit({ ...graph, nodes });
    },

    updateNodeDetails: (nodeId, details) => {
      const { graph } = get();
      if (graph === null) return;
      const nodes = graph.nodes.map((node) =>
        node.id === nodeId ? { ...node, ...details } : node,
      );
      const updated = { ...graph, nodes };
      // Pinning records the settings its data came from - given, or the draft's now;
      // unpinning forgets them.
      const stamped =
        "pinned_output" in details
          ? nodes.map((node) =>
              node.id === nodeId
                ? {
                    ...node,
                    pin_digest:
                      details.pinned_output == null
                        ? null
                        : (details.pin_digest ?? stepSettingsDigest(updated, nodeId)),
                  }
                : node,
            )
          : nodes;
      commit({ ...graph, nodes: stamped });
    },

    upsertBinding: (binding) => {
      const { graph } = get();
      if (graph === null) return;
      const others = graph.bindings.filter(
        (existing) =>
          !(
            existing.target_node_id === binding.target_node_id &&
            existing.target_field === binding.target_field
          ),
      );
      commit({ ...graph, bindings: [...others, binding] });
    },

    removeBinding: (targetNodeId, targetField) => {
      const { graph } = get();
      if (graph === null) return;
      const bindings = graph.bindings.filter(
        (binding) =>
          !(binding.target_node_id === targetNodeId && binding.target_field === targetField),
      );
      commit({ ...graph, bindings });
    },

    insertSubgraph: (sub) => {
      const { graph } = get();
      if (graph === null) return;
      const first = sub.nodes[0];
      const entry_node_id =
        graph.nodes.length === 0 && first !== undefined ? first.id : graph.entry_node_id;
      commit({
        ...graph,
        entry_node_id,
        nodes: [...graph.nodes, ...sub.nodes],
        edges: [...graph.edges, ...sub.edges],
        bindings: [...graph.bindings, ...sub.bindings],
        scopes: [...graph.scopes, ...sub.scopes],
        notes: [...(graph.notes ?? []), ...(sub.notes ?? [])],
      });
      set({
        selection: {
          nodeIds: [
            ...sub.nodes.map((node) => node.id),
            ...(sub.notes ?? []).map((note) => note.id),
          ],
          edgeIds: [],
        },
      });
    },

    undo: () => {
      if (recorder === null) return;
      const snapshot = recorder.undo();
      if (snapshot === null) return;
      set({ graph: snapshot, isDirty: true });
    },

    redo: () => {
      if (recorder === null) return;
      const snapshot = recorder.redo();
      if (snapshot === null) return;
      set({ graph: snapshot, isDirty: true });
    },

    getGraph: () => get().graph,

    getSelectedNode: () => {
      const { graph, selection } = get();
      if (graph === null || selection.nodeIds.length !== 1) return null;
      const [id] = selection.nodeIds;
      return graph.nodes.find((node) => node.id === id) ?? null;
    },

    setSelection: (selection) => set({ selection }),
    clearSelection: () => set({ selection: EMPTY_SELECTION }),

    // Switching scope drops the selection: what was selected is no longer drawn,
    // so xyflow could never deselect it, and the next click would add to it.
    setScopePath: (scopePath) => set({ scopePath, selection: EMPTY_SELECTION }),
    enterScope: (scopeNodeId) =>
      set((state) => ({
        scopePath: [...state.scopePath, scopeNodeId],
        selection: EMPTY_SELECTION,
      })),
    exitScope: () =>
      set((state) => ({ scopePath: state.scopePath.slice(0, -1), selection: EMPTY_SELECTION })),

    setClipboard: (clipboard) => set({ clipboard }),
    setHistoryFlags: (history) => set({ history }),

    markDirty: () => set({ isDirty: true }),
    markSaved: (revision) => set({ isDirty: false, expectedRevision: revision, conflict: null }),
    setExpectedRevision: (revision) => set({ expectedRevision: revision }),

    // A publish can conflict on an otherwise clean draft. Its visible graph
    // must be saved again before Run or Publish, and Overwrite must trigger that save.
    setConflict: (currentRevision) => set({ conflict: { currentRevision }, isDirty: true }),
    clearConflict: () => set({ conflict: null }),

    discardPendingSave: () => {
      const wasDirty = get().isDirty;
      set((state) => ({ isDirty: false, generation: state.generation + 1 }));
      return wasDirty;
    },

    replaceDraft: (graph, revision) => {
      recorder?.dispose();
      recorder = createHistoryRecorder(graph, {
        onFlagsChange: (flags) => get().setHistoryFlags(flags),
      });
      set((state) => ({
        ...CLEARED,
        workflowId: state.workflowId,
        // A copied selection is the user's, not the draft's: keep it pasteable.
        clipboard: state.clipboard,
        graph,
        history: NO_HISTORY,
        expectedRevision: revision,
        generation: state.generation + 1,
      }));
    },

    beginSave: () => {
      const { generation, workflowId } = get();
      return { generation, workflowId };
    },
    isSaveCurrent: (token) => {
      const { generation, workflowId } = get();
      return token.generation === generation && token.workflowId === workflowId;
    },
  };
});
