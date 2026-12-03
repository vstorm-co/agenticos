import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { NodeDefinition, WorkflowDetail, WorkflowGraph } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { NODE_DRAG_MIME } from "@/components/workflows/palette";
import { DEBUG_ECHO, DEBUG_RELAY } from "@/components/workflows/validation/fixtures";

import { ERROR_PORT_ID } from "./graph-adapter";
import { WorkflowCanvas } from "./workflow-canvas";

// Adding a step reads the channel bots to start a reply wired; none are known here.
vi.mock("@/hooks/use-permissions", async (original) => ({
  ...(await original<typeof import("@/hooks/use-permissions")>()),
  usePermissions: () => ({ can: () => false }),
}));
vi.mock("@/hooks/use-channel-bots", async (original) => ({
  ...(await original<typeof import("@/hooks/use-channel-bots")>()),
  useChannelBots: () => ({ bots: [], isLoading: false, error: null }),
}));

const store = useWorkflowEditorStore;

/** A minimal `DataTransfer` carrying (or not) a palette node payload. */
function dragData(payload?: NodeDefinition): DataTransfer {
  return {
    dropEffect: "",
    getData: (type: string) => (payload && type === NODE_DRAG_MIME ? JSON.stringify(payload) : ""),
  } as unknown as DataTransfer;
}

function def(overrides: Partial<NodeDefinition>): NodeDefinition {
  return {
    id: "act",
    version: 1,
    name: "Act",
    category: "c",
    description: "",
    kind: "action",
    config_schema: null,
    input_schema: null,
    output_schema: null,
    ports: [
      { id: "in", label: "In", kind: "input", schema: null },
      { id: "out", label: "Out", kind: "output", schema: null },
    ],
    effect_kind: "pure",
    retry_guarantee: "none",
    scopes: [],
    ...overrides,
  };
}

const ACTION = def({ id: "act", name: "Act" });
const CONTROL = def({
  id: "ctrl",
  name: "Ctrl",
  kind: "control",
  ports: [
    { id: "in", label: "In", kind: "input", schema: null },
    { id: "then", label: "Then", kind: "output", schema: null },
    { id: ERROR_PORT_ID, label: "Error", kind: "output", schema: null },
  ],
});
const WAITING = def({ id: "wait", name: "Wait", kind: "waiting" });
const CATALOG = [ACTION, CONTROL, WAITING];

function node(id: string, definitionId: string, version = 1) {
  return {
    id,
    definition_id: definitionId,
    definition_version: version,
    config: {},
    layout: { x: 0, y: 0 },
  };
}

function workflow(): WorkflowDetail {
  return {
    id: "wf-1",
    slug: "wf",
    name: "WF",
    description: null,
    status: "draft",
    visibility: "private",
    owner_user_id: null,
    current_version_id: null,
    live_trigger: null,
    tags: [],
    trigger_active: null,
    draft_revision: 0,
    entry_node: null,
    step_count: 0,
    last_run: null,
    created_at: null,
    updated_at: null,
    draft_graph: null,
    can_edit: true,
    settings: {
      timezone: "UTC",
      default_deadline_seconds: null,
      error_workflow_id: null,
      run_retention_days: null,
      keep_succeeded_runs: true,
      max_concurrent_runs: null,
      run_budget_usd: null,
      monthly_budget_usd: null,
      error_workflow_run_as: null,
    },
  };
}

function seedFourKinds(): void {
  const graph: WorkflowGraph = {
    entry_node_id: "a",
    nodes: [node("a", "act"), node("c", "ctrl"), node("w", "wait"), node("u", "ghost", 9)],
    edges: [],
    bindings: [],
    scopes: [],
  };
  store.getState().seedGraph(graph);
}

function seedTwoActions(): void {
  store.getState().seedGraph({
    entry_node_id: "a",
    nodes: [node("a", "act"), { ...node("b", "act"), layout: { x: 240, y: 0 } }],
    edges: [],
    bindings: [],
    scopes: [],
  });
}

function seedTwoConnected(): void {
  store.getState().seedGraph({
    entry_node_id: "a",
    nodes: [node("a", "act"), { ...node("b", "act"), layout: { x: 240, y: 0 } }],
    edges: [
      { id: "e1", source_node_id: "a", source_port: "out", target_node_id: "b", target_port: "in" },
    ],
    bindings: [],
    scopes: [],
  });
}

function seedControlAndAction(): void {
  store.getState().seedGraph({
    entry_node_id: "c",
    nodes: [node("c", "ctrl"), { ...node("b", "act"), layout: { x: 240, y: 0 } }],
    edges: [],
    bindings: [],
    scopes: [],
  });
}

describe("WorkflowCanvas", () => {
  beforeEach(() => {
    store.getState().teardown();
  });

  it("renders the canvas region and a card for every node, known or not", () => {
    seedFourKinds();
    const { container, getByText } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} />,
    );

    expect(container.querySelector('[data-workflow-region="canvas"]')).toBeTruthy();
    expect(getByText("Act")).toBeTruthy();
    expect(getByText("Ctrl")).toBeTruthy();
    expect(getByText("Wait")).toBeTruthy();
    // An unknown definition falls back to its id and draws no handles of its own.
    expect(getByText("ghost")).toBeTruthy();
    expect(container.querySelector('[data-node-id="u"] .react-flow__handle')).toBeNull();
  });

  it("keeps a phone's minimap choice apart from the desktop's, across remounts", () => {
    const wide = vi.mocked(window.matchMedia).getMockImplementation()!;
    vi.mocked(window.matchMedia).mockImplementation((query: string) => ({
      ...wide(query),
      matches: query === "(max-width: 639px)",
    }));
    try {
      seedTwoConnected();
      store.setState({ minimapShown: true, phoneMinimapShown: false });
      const first = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
      expect(first.container.querySelector(".react-flow__minimap")).toBeNull();

      act(() => store.getState().toggleMinimap(true));
      expect(first.container.querySelector(".react-flow__minimap")).not.toBeNull();
      first.unmount();

      // A remount - a live run starting, another workflow - keeps the phone's choice,
      // and the desktop preference was never written over.
      const again = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
      expect(again.container.querySelector(".react-flow__minimap")).not.toBeNull();
      expect(store.getState().minimapShown).toBe(true);
    } finally {
      vi.mocked(window.matchMedia).mockImplementation(wide);
    }
  });

  it("keeps the minimap on a wide screen", () => {
    seedTwoConnected();
    store.setState({ minimapShown: true });
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    expect(container.querySelector(".react-flow__minimap")).not.toBeNull();
  });

  it("selects a step on a click and opens it on a double click", () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const card = container.querySelector('.react-flow__node[data-id="a"]')!;

    fireEvent.click(card);
    expect(store.getState().editingNodeId).toBeNull();
    expect(store.getState().selection.nodeIds).toEqual(["a"]);

    fireEvent.dblClick(card);
    expect(store.getState().editingNodeId).toBe("a");
  });

  it("opens a step on one click where nothing can be selected", () => {
    seedTwoActions();
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );

    fireEvent.click(container.querySelector('.react-flow__node[data-id="b"]')!);
    expect(store.getState().editingNodeId).toBe("b");
  });

  it("marks a step publishing would refuse, and nothing on a read-only version", () => {
    seedFourKinds();
    const { container, unmount } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} />,
    );
    const marker = (root: HTMLElement) =>
      Array.from(root.querySelectorAll<HTMLElement>('[data-node-id="u"] button')).find((button) =>
        /problem|Finish setup/.test(button.getAttribute("aria-label") ?? ""),
      );
    // The step whose type is not in the catalog cannot be published, and its
    // marker opens it to say why.
    fireEvent.click(marker(container)!);
    expect(store.getState().editingNodeId).toBe("u");
    unmount();

    const { container: readOnly } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );
    expect(marker(readOnly)).toBeUndefined();
  });

  it("draws a distinct handle for the error output port", () => {
    seedFourKinds();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    expect(container.querySelectorAll(".react-flow__handle").length).toBeGreaterThan(0);
    expect(container.querySelector('[data-node-id="c"] [data-port-variant="error"]')).toBeTruthy();
  });

  it("connects two nodes through the keyboard connect mode", async () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const region = container.querySelector('[data-workflow-region="canvas"]');
    expect(region?.getAttribute("data-connecting")).toBe("false");

    fireEvent.click(container.querySelector('[data-node-id="a"] button[aria-label^="Start"]')!);
    expect(region?.getAttribute("data-connecting")).toBe("true");
    // The clicked button unmounted with the mode change; focus must stay on the canvas
    // so the shortcuts (Cmd+C, Cmd+V, Cmd+Z) still reach it.
    expect(document.activeElement).toBe(region);

    await waitFor(() =>
      expect(
        container.querySelector('[data-node-id="b"] button[aria-label^="Complete"]'),
      ).toBeTruthy(),
    );
    fireEvent.click(container.querySelector('[data-node-id="b"] button[aria-label^="Complete"]')!);

    await waitFor(() => expect(store.getState().graph?.edges).toHaveLength(1));
    expect(store.getState().graph?.edges[0]).toMatchObject({
      source_node_id: "a",
      source_port: "out",
      target_node_id: "b",
      target_port: "in",
    });
    expect(region?.getAttribute("data-connecting")).toBe("false");
    expect(document.activeElement).toBe(region);
  });

  it("binds the target's fields to the source's when an edge joins matching ports", async () => {
    // The edge only orders the two steps; a Relay reads Echo's output through
    // bindings, and a required input left unbound blocks publishing.
    store.getState().seedGraph({
      entry_node_id: "e",
      nodes: [node("e", "debug.echo"), { ...node("r", "debug.relay"), layout: { x: 240, y: 0 } }],
      edges: [],
      bindings: [],
      scopes: [],
    });
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={[DEBUG_ECHO, DEBUG_RELAY]} />,
    );

    fireEvent.click(container.querySelector('[data-node-id="e"] button[aria-label^="Start"]')!);
    await waitFor(() =>
      expect(
        container.querySelector('[data-node-id="r"] button[aria-label^="Complete"]'),
      ).toBeTruthy(),
    );
    fireEvent.click(container.querySelector('[data-node-id="r"] button[aria-label^="Complete"]')!);

    await waitFor(() => expect(store.getState().graph?.edges).toHaveLength(1));
    expect(store.getState().graph?.bindings).toEqual(
      ["echoed", "received_at"].map((field) => ({
        target_node_id: "r",
        target_field: field,
        source: { kind: "node_output", node_id: "e", port: "out", field_path: [field] },
      })),
    );
  });

  it("switches a merge to all branches when a second parallel leg is wired into it", async () => {
    const split = def({
      id: "logic.split",
      name: "Split",
      kind: "control",
      ports: [{ id: "in", label: "In", kind: "input", schema: null }],
    });
    const merge = def({ id: "logic.merge", name: "Merge", kind: "control" });
    const at = (id: string, definitionId: string, x: number, config = {}) => ({
      ...node(id, definitionId),
      config,
      layout: { x, y: 0 },
    });
    const wire = (id: string, from: string, port: string, to: string) => ({
      id,
      source_node_id: from,
      source_port: port,
      target_node_id: to,
      target_port: "in",
    });
    store.getState().seedGraph({
      entry_node_id: "s",
      nodes: [
        at("s", "logic.split", 0, { branches: [{ name: "a" }, { name: "b" }] }),
        at("a", "act", 240),
        at("b", "act", 480),
        at("j", "logic.merge", 720),
      ],
      edges: [wire("e1", "s", "a", "a"), wire("e2", "s", "b", "b"), wire("e3", "a", "out", "j")],
      bindings: [],
      scopes: [],
    });
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={[ACTION, split, merge]} />,
    );

    fireEvent.click(container.querySelector('[data-node-id="b"] button[aria-label^="Start"]')!);
    await waitFor(() =>
      expect(
        container.querySelector('[data-node-id="j"] button[aria-label^="Complete"]'),
      ).toBeTruthy(),
    );
    fireEvent.click(container.querySelector('[data-node-id="j"] button[aria-label^="Complete"]')!);

    await waitFor(() => expect(store.getState().graph?.edges).toHaveLength(4));
    expect(store.getState().graph?.nodes.find((n) => n.id === "j")?.config).toMatchObject({
      wait_for: "all",
      branch_keys: [{ source_node_id: "a" }, { source_node_id: "b" }],
    });
    store.getState().undo();
    expect(store.getState().graph?.nodes.find((n) => n.id === "j")?.config).toEqual({});
  });

  it("refuses to complete an incompatible connection", async () => {
    const producer = def({
      id: "producer",
      name: "Producer",
      ports: [
        {
          id: "out",
          label: "Out",
          kind: "output",
          schema: { type: "object", title: "A", properties: { a: { type: "string" } } },
        },
      ],
    });
    const consumer = def({
      id: "consumer",
      name: "Consumer",
      ports: [
        {
          id: "in",
          label: "In",
          kind: "input",
          schema: { type: "object", title: "B", properties: { b: { type: "string" } } },
        },
      ],
    });
    store.getState().seedGraph({
      entry_node_id: "p",
      nodes: [node("p", "producer"), { ...node("q", "consumer"), layout: { x: 240, y: 0 } }],
      edges: [],
      bindings: [],
      scopes: [],
    });
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={[producer, consumer]} />,
    );

    fireEvent.click(container.querySelector('[data-node-id="p"] button[aria-label^="Start"]')!);
    await waitFor(() =>
      expect(
        container.querySelector('[data-node-id="q"] button[aria-label^="Complete"]'),
      ).toBeTruthy(),
    );
    fireEvent.click(container.querySelector('[data-node-id="q"] button[aria-label^="Complete"]')!);

    expect(store.getState().graph?.edges).toHaveLength(0);
    expect(
      container.querySelector('[data-workflow-region="canvas"]')?.getAttribute("data-connecting"),
    ).toBe("false");
  });

  it("leaves connect mode on Escape without adding an edge", () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const region = container.querySelector('[data-workflow-region="canvas"]')!;

    fireEvent.click(container.querySelector('[data-node-id="a"] button[aria-label^="Start"]')!);
    expect(region.getAttribute("data-connecting")).toBe("true");

    fireEvent.keyDown(region, { key: "Escape" });
    expect(region.getAttribute("data-connecting")).toBe("false");
    expect(store.getState().graph?.edges).toHaveLength(0);
  });

  it("renders read-only with non-interactive handles and no connect controls", () => {
    seedTwoActions();
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );
    // Handles still mount so xyflow can position edges (error 008 otherwise), but
    // are made non-interactive — pointer events off and not connectable.
    const handles = container.querySelectorAll(".react-flow__handle");
    expect(handles.length).toBeGreaterThan(0);
    handles.forEach((handle) => expect(handle.className).toContain("pointer-events-none"));
    // The keyboard connect controls are gone in read-only.
    expect(container.querySelector('button[aria-label^="Start"]')).toBeNull();
    expect(container.querySelector('button[aria-label^="Complete"]')).toBeNull();
  });

  it("keeps a read-only edge's ports handled, so xyflow can anchor it", () => {
    seedTwoConnected();
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );
    // The regression: with the source/target handles unmounted in read-only,
    // xyflow's getEdgePosition returned null and the edge vanished (error 008).
    // Both referenced port handles must still mount (jsdom lays out no SVG, so the
    // rendered edge path itself is not assertable here — the handles are).
    const source = container.querySelector('[data-node-id="a"] [data-port-variant="output"]');
    const target = container.querySelector('[data-node-id="b"] [data-port-variant="input"]');
    expect(source).toBeTruthy();
    expect(target).toBeTruthy();
    // And they are non-interactive, matching the published view.
    expect(source?.className).toContain("pointer-events-none");
    expect(container.querySelector(".react-flow__edges")).toBeTruthy();
  });

  it.each(["Backspace", "Delete"])("deletes the selected step with %s", async (key) => {
    seedTwoConnected();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const region = container.querySelector('[data-workflow-region="canvas"]')!;
    act(() => store.getState().setSelection({ nodeIds: ["a"], edgeIds: [] }));

    fireEvent.keyDown(region, { key });

    await waitFor(() => expect(store.getState().graph?.nodes.map((n) => n.id)).toEqual(["b"]));
  });

  it("ignores Backspace and Delete when read-only", () => {
    seedTwoConnected();
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );
    const region = container.querySelector('[data-workflow-region="canvas"]')!;
    // Even with a node selected in the store, a published view must not delete:
    // `deleteKeyCode` is null and elements are not selectable.
    store.getState().setSelection({ nodeIds: ["a"], edgeIds: [] });

    fireEvent.keyDown(region, { key: "Backspace" });
    fireEvent.keyDown(region, { key: "Delete" });

    expect(store.getState().graph?.nodes).toHaveLength(2);
    expect(store.getState().graph?.edges).toHaveLength(1);
    expect(store.getState().isDirty).toBe(false);
  });

  it("starts a keyboard connection from a control node's error port, not just the first", async () => {
    seedControlAndAction();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    // Each output port gets its own Start button — the error and branch outputs a
    // mouse user could reach are now reachable by keyboard too.
    expect(
      container.querySelectorAll('[data-node-id="c"] button[aria-label^="Start"]'),
    ).toHaveLength(2);
    const errorStart = container.querySelector(
      '[data-node-id="c"] button[aria-label$="port Error"]',
    );
    expect(errorStart).toBeTruthy();

    fireEvent.click(errorStart!);
    await waitFor(() =>
      expect(
        container.querySelector('[data-node-id="b"] button[aria-label^="Complete"]'),
      ).toBeTruthy(),
    );
    fireEvent.click(container.querySelector('[data-node-id="b"] button[aria-label^="Complete"]')!);

    await waitFor(() => expect(store.getState().graph?.edges).toHaveLength(1));
    expect(store.getState().graph?.edges[0]).toMatchObject({
      source_node_id: "c",
      source_port: "error",
      target_node_id: "b",
      target_port: "in",
    });
  });

  it("keeps the selected node selected while its config is edited", async () => {
    // The property panel edits the graph on every keystroke, and the canvas rebuilds
    // its nodes from the graph each time: a node rebuilt without `selected` reads as
    // deselected, which emptied the selection and closed the panel mid-typing.
    seedTwoActions();
    store.getState().setSelection({ nodeIds: ["a"], edgeIds: [] });
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const selected = () => container.querySelectorAll(".react-flow__node.selected");
    await waitFor(() => expect(selected()).toHaveLength(1));

    act(() => store.getState().updateNodeConfig("a", { message: "h" }));
    act(() => store.getState().updateNodeConfig("a", { message: "he" }));

    await waitFor(() =>
      expect(store.getState().graph?.nodes[0]?.config).toEqual({ message: "he" }),
    );
    expect(store.getState().selection.nodeIds).toEqual(["a"]);
    expect(selected()).toHaveLength(1);
    expect(selected()[0]?.getAttribute("data-id")).toBe("a");
  });

  it("shows the empty-canvas hint before the store has a graph", () => {
    const { container, queryByText, getByText } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} />,
    );
    expect(container.querySelector('[data-workflow-region="canvas"]')).toBeTruthy();
    expect(queryByText("Act")).toBeNull();
    expect(getByText("Add a step to start the workflow.")).toBeTruthy();
  });

  it("adds a node dropped from the palette at the drop point", () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const region = container.querySelector('[data-workflow-region="canvas"]')!;

    expect(fireEvent.dragOver(region, { dataTransfer: dragData(ACTION) })).toBe(false);
    fireEvent.drop(region, { dataTransfer: dragData(ACTION) });

    expect(store.getState().graph?.nodes).toHaveLength(3);
    expect(store.getState().graph?.nodes.at(-1)?.definition_id).toBe("act");
  });

  it("brings a step added out of view into view once, and leaves one in view where it is", async () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const region = container.querySelector('[data-workflow-region="canvas"]') as HTMLElement;
    const add = (id: string, x: number) =>
      act(() =>
        store.getState().insertNode({
          node: {
            id,
            definition_id: "act",
            definition_version: 1,
            config: {},
            layout: { x, y: 0 },
          },
          edge: null,
          bindings: [],
          becomesEntry: false,
          replaces: null,
        }),
      );

    // A region the size of nothing: every step is out of view.
    add("far", 5000);
    await waitFor(() => expect(store.getState().revealNodeId).toBeNull());

    region.getBoundingClientRect = () =>
      ({ left: -1e6, top: -1e6, right: 1e6, bottom: 1e6 }) as DOMRect;
    add("near", 10);
    await waitFor(() => expect(store.getState().revealNodeId).toBeNull());
    // A reveal for a step that is not in the graph is dropped.
    act(() => store.setState({ revealNodeId: "gone" }));
    await waitFor(() => expect(store.getState().revealNodeId).toBeNull());
  });

  it("ignores a drop that carries no palette payload", () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const region = container.querySelector('[data-workflow-region="canvas"]')!;

    fireEvent.drop(region, { dataTransfer: dragData() });
    expect(store.getState().graph?.nodes).toHaveLength(2);
  });

  it("does not accept a drop when read-only", () => {
    seedTwoActions();
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );
    const region = container.querySelector('[data-workflow-region="canvas"]')!;

    // Read-only leaves the drag uncancelled and adds nothing.
    expect(fireEvent.dragOver(region, { dataTransfer: dragData(ACTION) })).toBe(true);
    fireEvent.drop(region, { dataTransfer: dragData(ACTION) });
    expect(store.getState().graph?.nodes).toHaveLength(2);
  });
});

describe("the canvas's zoom bar", () => {
  beforeEach(() => {
    store.getState().teardown();
  });

  const bar = () => screen.getByRole("toolbar", { name: "Canvas view" });
  const pane = (container: HTMLElement) =>
    container.querySelector(".react-flow__pane") as HTMLElement;

  it("says how far the canvas is zoomed, and zooms from its menu", async () => {
    seedTwoActions();
    render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);

    const zoom = screen.getByRole("button", { name: /^Zoom, \d+%$/ });
    expect(zoom).toHaveTextContent(/^\d+%$/);
    await userEvent.click(zoom);
    for (const item of ["Zoom in", "Zoom out", "Zoom to 100%", "Fit to view"]) {
      expect(screen.getByRole("menuitem", { name: item })).toBeInTheDocument();
    }
  });

  it("switches a left drag between selecting steps and moving the canvas", () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    const select = screen.getByRole("button", { name: "Select: drag to select steps" });
    const hand = screen.getByRole("button", { name: "Hand: drag to move the canvas" });

    expect(select).toHaveAttribute("aria-pressed", "true");
    expect(pane(container)).not.toHaveClass("draggable");
    fireEvent.click(hand);
    expect(hand).toHaveAttribute("aria-pressed", "true");
    expect(select).toHaveAttribute("aria-pressed", "false");
    // xyflow marks a pane a left drag moves.
    expect(pane(container)).toHaveClass("draggable");
  });

  it("keeps only zoom and fit on a canvas that cannot be edited, where a drag always pans", () => {
    seedTwoActions();
    const { container } = render(
      <WorkflowCanvas workflow={workflow()} catalog={CATALOG} readOnly />,
    );

    expect(bar()).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fit to view" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Hand/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Tidy up" })).toBeNull();
    expect(pane(container)).toHaveClass("draggable");
  });

  it("replaces xyflow's own zoom controls", () => {
    seedTwoActions();
    const { container } = render(<WorkflowCanvas workflow={workflow()} catalog={CATALOG} />);
    expect(container.querySelector(".react-flow__controls")).toBeNull();
    expect(screen.getByRole("button", { name: "Tidy up" })).toBeInTheDocument();
  });
});
