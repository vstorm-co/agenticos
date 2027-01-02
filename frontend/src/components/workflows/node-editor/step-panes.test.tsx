import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { edge, makeDefinition, node, port } from "@/components/workflows/validation/fixtures";
import { ApiError } from "@/lib/api-error";
import type { NodeDefinition, NodeInstance, WorkflowGraph } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { InputPane, OutputPane } from "./step-panes";

const mutate = vi.fn();
const start = { mutate, isPending: false, error: null as unknown, reset: vi.fn() };
const useWorkflowTable = vi.fn((_id: string | null) => ({ table: null as unknown }));
// The step test's own run, as Stop and the did-not-run warning read it.
const testRun = vi.hoisted(() => ({
  run: { status: "running" } as { status: string } | null,
  nodes: [] as unknown[],
  cancel: { mutate: vi.fn(), isPending: false },
}));
vi.mock("@/hooks", () => ({
  useWorkflowRuns: () => ({ start }),
  useWorkflowTable: (id: string | null) => useWorkflowTable(id),
  useWorkflowRun: () => testRun,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("./webhook-listener", () => ({
  WebhookListener: ({ onCaught }: { onCaught: (delivery: Record<string, unknown>) => void }) => (
    <button type="button" onClick={() => onCaught({ body: { lead: 1 }, delivery_id: "t-1" })}>
      catch a call
    </button>
  ),
}));

vi.mock("@/components/event-sources/live-sample", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/event-sources/live-sample")>()),
  LiveSample: ({
    sourceId,
    onSample,
  }: {
    sourceId: string;
    onSample: (delivery: { body: Record<string, unknown>; delivery_id: string }) => void;
  }) => (
    <button
      type="button"
      onClick={() => onSample({ body: { issue: { title: "Selected" } }, delivery_id: sourceId })}
    >
      capture source
    </button>
  ),
}));

const store = useWorkflowEditorStore;
const STEP = makeDefinition({
  id: "test.step",
  ports: [port("in", "input", null), port("out", "output", null)],
});
const WRITER = { ...STEP, effect_kind: "write" as const };
const DECIDE = makeDefinition({
  id: "logic.if",
  kind: "control",
  ports: [port("in", "input", null), port("true", "output", null)],
});
const MANUAL = makeDefinition({
  id: "trigger.manual",
  category: "triggers",
  ports: [port("out", "output", null)],
});

function line(
  second: Partial<NodeInstance> = {},
  first: NodeInstance = node("a", "test.step"),
): WorkflowGraph {
  return {
    entry_node_id: first.id,
    nodes: [first, { ...node("b", "test.step"), ...second }],
    edges: [edge("e", first.id, "out", "b", "in")],
    bindings: [],
    scopes: [],
  };
}

function seed(graph: WorkflowGraph) {
  store.getState().seedGraph(graph);
}

function renderOutput(definition: NodeDefinition = STEP, catalog = [STEP], readOnly = false) {
  const graph = store.getState().graph as WorkflowGraph;
  const shown = graph.nodes.find((candidate) => candidate.id === "b") as NodeInstance;
  return render(
    <OutputPane
      workflowId="wf"
      catalog={catalog}
      graph={graph}
      node={shown}
      definition={definition}
      readOnly={readOnly}
    />,
  );
}

const KNOWN = { output: { echoed: "hi" }, error: null, runId: "r" };

beforeEach(() => {
  mutate.mockReset();
  start.error = null;
  start.reset.mockReset();
  mutate.mockImplementation((_body, options) => options?.onSuccess?.({ id: "run-2" }));
});
afterEach(() => store.getState().teardown());

describe("InputPane", () => {
  it("reads its source from the selected run iteration", () => {
    const selected = node("b", "test.step");
    const graph = line(selected);
    seed(graph);
    store.getState().mergeStepData({ a: { ...KNOWN, output: { echoed: "second" } } });
    store.getState().setIterationData({ "a/0": { ...KNOWN, output: { echoed: "first" } } });
    store.getState().editNode("b", [0]);
    render(<InputPane graph={graph} catalog={[STEP]} node={selected} names={new Map()} readOnly />);
    expect(screen.getByRole("cell", { name: "first" })).toBeTruthy();
    expect(screen.queryByRole("cell", { name: "second" })).toBeNull();
  });

  it("says a step with nothing before it reads nothing", () => {
    const graph = line();
    render(
      <InputPane
        graph={graph}
        catalog={[STEP]}
        node={graph.nodes[0] as NodeInstance}
        names={new Map()}
      />,
    );
    expect(screen.getByText("Not connected yet")).toBeTruthy();
    expect(screen.getByText(/Connect a step before this one/)).toBeTruthy();
  });

  it("shows the step just before it, and any other it may read from, picked above", async () => {
    const graph: WorkflowGraph = {
      ...line(),
      nodes: [
        { ...node("a", "test.step"), pinned_output: { echoed: "pinned" } },
        node("x", "test.step"),
        node("b", "test.step"),
      ],
      edges: [edge("e", "a", "out", "b", "in"), edge("f", "x", "out", "b", "in")],
    };
    seed(graph);
    render(
      <InputPane
        graph={graph}
        catalog={[STEP]}
        node={graph.nodes[2] as NodeInstance}
        names={new Map([["a", "First"]])}
      />,
    );

    // The nearest first - two as near, in the graph's order - with its pinned data.
    const picker = screen.getByRole("combobox", { name: "Step to read from" });
    expect(picker).toHaveTextContent("First");
    expect(screen.getByText("Test data")).toBeTruthy();
    expect(screen.getByRole("cell", { name: "pinned" })).toBeTruthy();

    await userEvent.click(picker);
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "First",
      "x",
    ]);
    await userEvent.click(screen.getByRole("option", { name: "x" }));
    expect(screen.getByRole("combobox", { name: "Step to read from" })).toHaveTextContent("x");
    expect(screen.getByText(/No data yet/)).toBeTruthy();
    expect(screen.queryByText("Test data")).toBeNull();
  });

  it("offers a step further back that runs before it, nearest first", async () => {
    const graph: WorkflowGraph = {
      entry_node_id: "a",
      nodes: [node("a", "test.step"), node("b", "test.step"), node("c", "test.step")],
      edges: [edge("e", "a", "out", "b", "in"), edge("f", "b", "out", "c", "in")],
      bindings: [],
      scopes: [],
    };
    seed(graph);
    render(
      <InputPane
        graph={graph}
        catalog={[STEP]}
        node={graph.nodes[2] as NodeInstance}
        names={
          new Map([
            ["a", "Start"],
            ["b", "Middle"],
          ])
        }
      />,
    );
    const picker = screen.getByRole("combobox", { name: "Step to read from" });
    expect(picker).toHaveTextContent("Middle");
    await userEvent.click(picker);
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Middle",
      "Start",
    ]);
  });

  it("names the one step before it without a picker when there is no other", () => {
    const graph = line();
    seed(graph);
    render(
      <InputPane
        graph={graph}
        catalog={[STEP]}
        node={graph.nodes[1] as NodeInstance}
        names={new Map([["a", "First"]])}
      />,
    );
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText("First")).toBeTruthy();
  });
});

const LEAD = {
  type: "object",
  properties: { email: { type: "string" }, score: { type: "integer" } },
};
const SCORER = makeDefinition({
  id: "test.scorer",
  ports: [port("in", "input", null), port("out", "output", LEAD)],
});
const ROUTER = makeDefinition({
  id: "test.router",
  ports: [port("in", "input", null), port("hot", "output", LEAD), port("cold", "output", LEAD)],
});

describe("the Input pane's hint", () => {
  it("says fields can be dragged while editing, and not on a run's view", () => {
    const graph = line();
    seed(graph);
    store.getState().mergeStepData({ a: { output: { echoed: "hi" }, error: null, runId: "r" } });
    const pane = (readOnly: boolean) =>
      render(
        <InputPane
          graph={graph}
          catalog={[STEP]}
          node={graph.nodes[1] as NodeInstance}
          names={new Map()}
          readOnly={readOnly}
        />,
      );
    const { unmount } = pane(false);
    const setData = vi.fn();
    fireEvent.dragStart(screen.getByTitle("Whole output"), { dataTransfer: { setData } });
    expect(setData).toHaveBeenCalledWith(
      "application/x-agenticos-step-field",
      JSON.stringify({ nodeId: "a", path: [], type: "object" }),
    );
    expect(screen.getByText(/Drag a field onto a parameter/)).toBeTruthy();
    unmount();
    pane(true);
    expect(screen.queryByTitle("Whole output")).toBeNull();
    expect(screen.queryByText(/Drag a field onto a parameter/)).toBeNull();
  });
});

describe("the fields a step declares, before any run", () => {
  it("lists what a step before this one hands on, to drag onto a setting", () => {
    const graph = line({}, node("a", "test.scorer"));
    seed(graph);
    render(
      <InputPane
        graph={graph}
        catalog={[STEP, SCORER]}
        node={graph.nodes[1] as NodeInstance}
        names={new Map()}
      />,
    );

    expect(screen.getByText("Not run yet. It hands on:")).toBeTruthy();
    const email = screen.getByText("email").closest("li") as HTMLElement;
    expect(email).toHaveAttribute("draggable", "true");
    expect(within(email).getByText("text")).toBeTruthy();
    const setData = vi.fn();
    fireEvent.dragStart(email, { dataTransfer: { setData, effectAllowed: "" } });
    expect(JSON.parse(setData.mock.calls[0]?.[1] as string)).toEqual({
      nodeId: "a",
      path: ["email"],
      type: "string",
    });
    expect(screen.getByText("number")).toBeTruthy();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "EMAIL" } });
    expect(screen.queryByText("number")).toBeNull();
    expect(screen.getByText("email")).toBeTruthy();
  });

  it("lists a step's own declared output, naming the port when it has several", () => {
    seed(line({ definition_id: "test.router" }));
    renderOutput(ROUTER, [STEP, ROUTER]);
    fireEvent.click(screen.getByRole("button", { name: "Expected output fields" }));

    expect(screen.getByText("hot · email")).toBeTruthy();
    expect(screen.getByText("cold · score")).toBeTruthy();
    expect(screen.getByText("hot · email").closest("li")).toHaveAttribute("draggable", "true");
    expect(screen.getAllByRole("button", { name: /^Copy reference / })).toHaveLength(4);
  });
});

describe("OutputPane", () => {
  it("copies and drags a specific record from Output without putting its contents on the clipboard", async () => {
    const user = userEvent.setup();
    seed(line({ label: "List records" }));
    store.getState().mergeStepData({
      b: {
        ...KNOWN,
        output: {
          records: [{ fields: { thread_id: "first" } }, { fields: { thread_id: "second" } }],
        },
      },
    });
    renderOutput();
    const cell = screen.getByRole("cell", { name: "second" });
    const reference = "{{List records.records.1.fields.thread_id}}";
    await user.click(within(cell).getByRole("button", { name: "Copy reference " + reference }));
    expect(await navigator.clipboard.readText()).toBe(reference);
    const setData = vi.fn();
    fireEvent.dragStart(cell, { dataTransfer: { setData, effectAllowed: "" } });
    expect(setData).toHaveBeenCalledWith("text/plain", reference);
    expect(JSON.parse(setData.mock.calls[0]?.[1] as string)).toEqual({
      nodeId: "b",
      path: ["records", "1", "fields", "thread_id"],
      type: "string",
    });
    await user.click(screen.getByRole("button", { name: "Fields" }));
    expect(
      screen.getByRole("button", { name: "Copy reference {{List records.records}}" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "JSON" }));
    expect(
      screen.getByRole("button", { name: "Copy reference {{List records.records.1}}" }),
    ).toHaveAttribute("draggable", "true");
  });
  it("shows a run's step as it was in the iteration it was opened at", () => {
    seed(line());
    store.getState().mergeStepData({ b: { ...KNOWN, output: { echoed: "second" } } });
    store.getState().setIterationData({ "b/0": { ...KNOWN, output: { echoed: "first" } } });
    store.getState().editNode("b", [0]);
    renderOutput();

    expect(screen.getByRole("cell", { name: "first" })).toBeTruthy();
    expect(screen.queryByRole("cell", { name: "second" })).toBeNull();
  });

  it("says who decided an approval step above its output, on a run's view only", () => {
    seed(line());
    const approval = {
      status: "approved" as const,
      decided_at: "2026-11-13T10:28:00Z",
      decided_by_name: "Ola Nowak",
    };
    store.getState().mergeStepData({ b: { ...KNOWN, approval } });
    const run = renderOutput(STEP, [STEP], true);
    expect(screen.getByTestId("approval-verdict")).toHaveTextContent(/^Approved by Ola Nowak · /);
    run.unmount();

    renderOutput();
    expect(screen.queryByTestId("approval-verdict")).toBeNull();
  });

  it("says a request was cancelled with its run, though the step handed nothing on", () => {
    seed(line());
    store.getState().mergeStepData({
      b: {
        output: null,
        error: null,
        runId: "r",
        approval: { status: "cancelled", decided_at: null, decided_by_name: null },
      },
    });
    renderOutput(STEP, [STEP], true);
    expect(screen.getByTestId("approval-verdict")).toHaveTextContent("Cancelled with its run");
  });

  it("shows a table step's records in its table's column order", () => {
    useWorkflowTable.mockReturnValueOnce({
      table: {
        columns: [
          { id: "c1", label: "Company" },
          { id: "c2", label: "Notes" },
        ],
      },
    });
    const record = { fields: { Notes: "n", Company: "Acme" } };
    seed(line({ config: { table: { table_id: "t1" } }, pinned_output: { records: [record] } }));
    renderOutput();

    expect(useWorkflowTable).toHaveBeenCalledWith("t1");
    const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["fields.Company", "fields.Notes"]);
  });

  it("pins the call a webhook trigger's test URL caught", async () => {
    const webhook = makeDefinition({
      id: "trigger.webhook",
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    seed(line());
    renderOutput(webhook);

    await userEvent.click(screen.getByRole("button", { name: "catch a call" }));

    expect(store.getState().graph?.nodes[1]?.pinned_output).toEqual({
      body: { lead: 1 },
      delivery_id: "t-1",
    });
  });

  it("allows a pasted sample before a reusable source is chosen without offering a dedicated URL", async () => {
    const webhook = makeDefinition({
      id: "trigger.webhook",
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    seed(line({ config: { require_source: true } }));
    renderOutput(webhook);

    expect(screen.queryByRole("button", { name: "catch a call" })).toBeNull();
    expect(screen.queryByRole("button", { name: "capture source" })).toBeNull();
    await userEvent.click(screen.getByText("Or paste example JSON"));
    fireEvent.change(screen.getByRole("textbox", { name: "Example JSON object" }), {
      target: { value: '{"lead": 1}' },
    });
    await userEvent.click(screen.getByRole("button", { name: "Use example" }));

    expect(store.getState().graph?.nodes[1]?.pinned_output).toEqual({
      body: { lead: 1 },
      delivery_id: "example",
    });
  });

  it("pins a shared source sample only on the selected webhook entry", async () => {
    const webhook = makeDefinition({
      id: "trigger.webhook",
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    seed(
      line(
        { definition_id: "trigger.webhook", config: { source_id: "selected-source" } },
        node("a", "trigger.manual"),
      ),
    );
    const editor = renderOutput(webhook, [webhook]);
    await userEvent.click(screen.getByRole("button", { name: "capture source" }));
    expect(store.getState().graph?.nodes[0]?.pinned_output).toBeUndefined();
    expect(store.getState().graph?.nodes[1]?.pinned_output).toEqual({
      body: { issue: { title: "Selected" } },
      delivery_id: "selected-source",
    });
    expect(screen.queryByRole("button", { name: "catch a call" })).toBeNull();
    editor.unmount();
    renderOutput(webhook, [webhook], true);
    expect(screen.queryByRole("button", { name: "capture source" })).toBeNull();
  });

  it("offers a test URL only on a webhook trigger", () => {
    seed(line());
    renderOutput();
    expect(screen.queryByRole("button", { name: "catch a call" })).toBeNull();
  });

  it("says there is no output yet, and writes data to pin", async () => {
    seed(line());
    renderOutput();
    fireEvent.click(screen.getByRole("button", { name: "Expected output fields" }));
    expect(screen.getByText(/No output yet/)).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Pin data" }));
    const editor = screen.getByLabelText("Pinned data as JSON");
    expect(editor).toHaveValue("{}");
    fireEvent.change(editor, { target: { value: '{"echoed": "typed"}' } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(store.getState().graph?.nodes[1]?.pinned_output).toEqual({ echoed: "typed" });
  });

  it("formats the test data JSON when it is valid, and only then", async () => {
    seed(line());
    renderOutput();
    await userEvent.click(screen.getByRole("button", { name: "Pin data" }));
    const editor = screen.getByLabelText("Pinned data as JSON");
    fireEvent.change(editor, { target: { value: '{"a":1}' } });
    await userEvent.click(screen.getByRole("button", { name: "Format JSON" }));
    expect(editor).toHaveValue('{\n  "a": 1\n}');
    fireEvent.change(editor, { target: { value: "{" } });
    expect(screen.getByRole("button", { name: "Format JSON" })).toBeDisabled();
  });

  it("refuses pinned data that is not a JSON object, or too large, and cancels", async () => {
    seed(line());
    renderOutput();
    await userEvent.click(screen.getByRole("button", { name: "Pin data" }));
    const editor = screen.getByLabelText("Pinned data as JSON");
    const save = screen.getByRole("button", { name: "Save" });

    fireEvent.change(editor, { target: { value: "{" } });
    await userEvent.click(save);
    expect(
      screen.getByText(
        "Line 1, column 2: the JSON ends early. A bracket, brace or quote isn't closed.",
      ),
    ).toBeTruthy();
    fireEvent.change(editor, { target: { value: "[1]" } });
    await userEvent.click(save);
    expect(screen.getByText(/Pinned data must be a JSON object/)).toBeTruthy();
    fireEvent.change(editor, { target: { value: JSON.stringify({ x: "y".repeat(64_000) }) } });
    await userEvent.click(save);
    expect(screen.getByText("Test data may take at most 64000 bytes.")).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("Pinned data as JSON")).toBeNull();
    expect(store.getState().graph?.nodes[1]?.pinned_output).toBeUndefined();
  });

  it("pins what the step handed on last time, edits it and unpins it", async () => {
    seed(line());
    store.getState().mergeStepData({ b: KNOWN });
    const { rerender } = renderOutput();
    expect(screen.getByRole("cell", { name: "hi" })).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Pin step" }));
    const pinned = store.getState().graph as WorkflowGraph;
    expect(pinned.nodes[1]?.pinned_output).toEqual({ echoed: "hi" });
    rerender(
      <OutputPane
        workflowId="wf"
        catalog={[STEP]}
        graph={pinned}
        node={pinned.nodes[1] as NodeInstance}
        definition={STEP}
      />,
    );
    expect(screen.getByText(/Test runs use this data instead of running the step/)).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Edit pinned data" }));
    expect((screen.getByLabelText("Pinned data as JSON") as HTMLTextAreaElement).value).toContain(
      '"echoed": "hi"',
    );
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Unpin step" }));
    expect(store.getState().graph?.nodes[1]?.pinned_output).toBeNull();
  });

  it("warns beside Unpin when the settings changed since the pin, not for an old pin", () => {
    seed(line());
    store.getState().updateNodeDetails("b", { pinned_output: { echoed: "x" } });
    const stale = {
      ...(store.getState().graph as WorkflowGraph).nodes[1]!,
      pin_digest: "00000000",
    };
    const graph = store.getState().graph as WorkflowGraph;
    const render_ = (node: NodeInstance) =>
      render(
        <OutputPane workflowId="wf" catalog={[STEP]} graph={graph} node={node} definition={STEP} />,
      );
    const first = render_(stale);
    expect(screen.getByText("Edited since pinned")).toBeTruthy();
    first.unmount();
    render_({ ...stale, pin_digest: null });
    expect(screen.queryByText("Edited since pinned")).toBeNull();
  });

  it("shows why the step failed last time", () => {
    seed(line());
    store.getState().mergeStepData({
      b: { output: null, error: { code: "BAD", message: "It broke" }, runId: "r" },
    });
    renderOutput();
    expect(screen.getByRole("alert")).toHaveTextContent("BAD");
    expect(screen.getByRole("alert")).toHaveTextContent("It broke");
    expect(screen.queryByText(/No output yet/)).toBeNull();
  });

  it("offers no pinning on a step that decides the route", () => {
    seed(line({ definition_id: "logic.if" }));
    renderOutput(DECIDE, [STEP, DECIDE]);
    expect(screen.queryByRole("button", { name: "Pin data" })).toBeNull();
  });

  it("tests the step on what the steps before it handed on, and follows its run", async () => {
    seed(line());
    store.getState().mergeStepData({
      a: { output: { echoed: "hi", payload: { name: "Ada" } }, error: null, runId: "r" },
    });
    renderOutput();

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));

    expect(mutate).toHaveBeenCalledWith(
      {
        workflow_id: "wf",
        entry_node_id: "a",
        mode: "test",
        input: { name: "Ada" },
        step: { node_id: "b", outputs: { a: { echoed: "hi", payload: { name: "Ada" } } } },
      },
      expect.anything(),
    );
    expect(store.getState().watchedRunId).toBe("run-2");
    expect(store.getState().testingNodeId).toBe("b");
  });

  it("tests a step while a later step still points to a deleted source", async () => {
    const draft = line();
    seed({
      ...draft,
      nodes: [...draft.nodes, node("later", "test.step")],
      edges: [...draft.edges, edge("after", "b", "out", "later", "in")],
      bindings: [
        {
          target_node_id: "later",
          target_field: "message",
          source: { kind: "node_output", node_id: "gone", port: "out", field_path: [] },
        },
      ],
    });
    renderOutput();
    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(mutate).toHaveBeenCalledOnce();
  });

  it("asks before rerunning a named upstream step whose output is too large", async () => {
    seed(line({}, { ...node("a", "test.step"), label: "Load recipes" }));
    store.getState().mergeStepData({
      a: { output: { echoed: "x".repeat(64_000) }, error: null, runId: "r" },
    });
    renderOutput();
    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByText(/will run again: Load recipes/)).toBeVisible();
    await userEvent.click(screen.getAllByRole("button", { name: "Test step" }).at(-1)!);
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ step: { node_id: "b", outputs: {} } }),
      expect.anything(),
    );
  });

  it("asks before testing a step that writes, and starts with the trigger's sample", async () => {
    seed(line());
    renderOutput(WRITER, [WRITER]);

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(mutate).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getAllByRole("button", { name: "Test step" }).at(-1) as HTMLElement,
    );

    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ input: {}, step: { node_id: "b", outputs: {} } }),
      expect.anything(),
    );
  });

  it("asks for the declared input when no earlier run says what it was", async () => {
    const trigger: NodeInstance = {
      ...node("t", "trigger.manual"),
      config: { fields: [{ name: "email", type: "text", required: true }] },
    };
    seed(line({}, trigger));
    renderOutput(STEP, [MANUAL, STEP]);

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));

    expect(mutate).not.toHaveBeenCalled();
    const dialog = within(screen.getByRole("dialog"));
    await userEvent.type(dialog.getByRole("textbox"), "ada@example.com");
    await userEvent.click(dialog.getByRole("button", { name: "Start a run" }));

    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ input: { email: "ada@example.com" } }),
      expect.anything(),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("asks for schema-constrained input before testing a step without earlier data", async () => {
    seed(
      line({}, { ...node("t", "trigger.manual"), config: { input_schema: { type: "object" } } }),
    );
    renderOutput(STEP, [MANUAL, STEP]);
    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(mutate).not.toHaveBeenCalled();
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Expected input schema" })).toBeVisible();
    fireEvent.change(dialog.getByRole("textbox", { name: "Input (JSON)" }), {
      target: { value: '{"contacts":[{"email":"ada@example.com"}]}' },
    });
    await userEvent.click(dialog.getByRole("button", { name: "Start a run" }));
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ input: { contacts: [{ email: "ada@example.com" }] } }),
      expect.anything(),
    );
  });

  it("shows a step test's admission error in its open input dialog", async () => {
    seed(
      line({}, { ...node("t", "trigger.manual"), config: { input_schema: { type: "object" } } }),
    );
    start.error = new ApiError(422, "Input rejected", {
      error: {
        code: "WORKFLOW_RUN_INPUT_INVALID",
        message: "Input rejected",
        details: {
          fields: [{ field: "input.items.0.sku", message: "Field required" }],
        },
      },
    });
    renderOutput(STEP, [MANUAL, STEP]);
    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(screen.getByRole("alert")).toHaveTextContent("input.items.0.sku: Field required");
    fireEvent.change(screen.getByLabelText("Input (JSON)"), { target: { value: '{"items":[]}' } });
    expect(start.reset).toHaveBeenCalledOnce();
  });

  it("opens setup problems from a disabled step test without starting a run", async () => {
    seed(line({ definition_id: "gone.step" }));
    renderOutput();
    expect(screen.getByRole("button", { name: "Test step" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Review setup before testing" }));
    expect(store.getState().problemsRevealed).toBe(true);
    expect(store.getState().editingNodeId).toBe("b");
    expect(mutate).not.toHaveBeenCalled();
  });

  it("opens the setup problem of another step when this one has none", async () => {
    seed(line({}, node("a", "gone.step")));
    renderOutput();

    await userEvent.click(screen.getByRole("button", { name: "Review setup before testing" }));

    expect(store.getState().problemsRevealed).toBe(true);
    expect(store.getState().editingNodeId).toBe("a");
    expect(mutate).not.toHaveBeenCalled();
  });

  it("cannot test a step inside a loop, a draft with problems or one still saving", () => {
    const looped = {
      ...line(),
      scopes: [
        {
          scope_node_id: "a",
          body_node_ids: ["b"],
          exit_node_id: "a",
          exit_port: "done",
        },
      ],
    };
    seed(looped);
    const { unmount } = renderOutput();
    expect(screen.getByRole("button", { name: "Test step" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Test step" })).toHaveAttribute(
      "title",
      "A step inside a loop runs once per item; test the loop instead",
    );
    unmount();

    seed(line({ definition_id: "gone.step" }));
    const second = renderOutput();
    expect(screen.getByRole("button", { name: "Test step" }).getAttribute("title")).toMatch(
      /problem/,
    );
    second.unmount();

    seed(line());
    store.getState().markDirty();
    renderOutput();
    expect(screen.getByRole("button", { name: "Test step" })).toBeDisabled();
  });

  it("shows the test as running until its run ends, with a way to stop it", () => {
    seed(line());
    store.getState().watchRun("run-3", "b");
    renderOutput();
    expect(screen.getByRole("button", { name: "Test step" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(testRun.cancel.mutate).toHaveBeenCalled();
  });

  it("keeps Stop and the warning to the step the test was started from", () => {
    seed(line());
    store.getState().watchRun("run-3", "a");
    renderOutput();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });
});

describe("OutputPane admits a test from the entry that reaches the step", () => {
  const REQUIRES_NAME = {
    type: "object",
    properties: { name: { type: "string" } },
    required: ["name"],
  };

  /** A default Manual root, a secondary Manual root, and an action only the
   * secondary reaches - the default's branch holds nothing after its trigger. */
  function branched(secondaryConfig: Record<string, unknown>): WorkflowGraph {
    const primary = node("default", "trigger.manual");
    const secondary = node("second", "trigger.manual", secondaryConfig);
    const action = node("act", "test.step");
    return {
      entry_node_id: primary.id,
      nodes: [primary, secondary, action],
      edges: [edge("e", secondary.id, "out", action.id, "in")],
      bindings: [],
      scopes: [],
    };
  }

  function renderAction(definition: NodeDefinition = STEP, catalog = [STEP, MANUAL]) {
    const graph = store.getState().graph as WorkflowGraph;
    const action = graph.nodes.find((candidate) => candidate.id === "act") as NodeInstance;
    return render(
      <OutputPane
        workflowId="wf"
        catalog={catalog}
        graph={graph}
        node={action}
        definition={definition}
      />,
    );
  }

  it("asks for the secondary trigger's required input when the default declares none", async () => {
    seed(branched({ input_schema: REQUIRES_NAME }));
    renderAction();

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));

    // The default Manual declares no contract, so a test that read it would start
    // at once with `{}`; the secondary's schema must open a dialog instead.
    expect(mutate).not.toHaveBeenCalled();
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Expected input schema" })).toBeVisible();

    fireEvent.change(dialog.getByRole("textbox", { name: "Input (JSON)" }), {
      target: { value: '{"name":"Ada"}' },
    });
    await userEvent.click(dialog.getByRole("button", { name: "Start a run" }));

    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ entry_node_id: "second", input: { name: "Ada" } }),
      expect.anything(),
    );
  });

  it("shows the schema of the entry that reaches the step, not the default's", async () => {
    const requiresEmail = {
      type: "object",
      properties: { email: { type: "string" } },
      required: ["email"],
    };
    seed({
      entry_node_id: "default",
      nodes: [
        node("default", "trigger.manual", { input_schema: requiresEmail }),
        node("second", "trigger.manual", { input_schema: REQUIRES_NAME }),
        node("act", "test.step"),
      ],
      edges: [edge("e", "second", "out", "act", "in")],
      bindings: [],
      scopes: [],
    });
    renderAction();

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    const dialog = within(screen.getByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Expected input schema" }));

    // The secondary asks for `name`; the default's `email` contract must not show.
    expect(dialog.getByText("name:")).toBeTruthy();
    expect(dialog.queryByText("email:")).toBeNull();
  });

  it("does not reuse the default entry's cached input for a step under another entry", async () => {
    seed(branched({ input_schema: REQUIRES_NAME }));
    store.getState().mergeStepData({
      default: { output: { payload: { name: "from-default" } }, error: null, runId: "r" },
    });
    renderAction();

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));

    // The cached input belongs to the default root, which never reaches this step;
    // the secondary's schema is asked for instead of sending that input along.
    expect(mutate).not.toHaveBeenCalled();
    expect(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Expected input schema" }),
    ).toBeVisible();
  });

  it("reuses the selected entry's cached input and sends its id", async () => {
    seed(branched({}));
    store.getState().mergeStepData({
      second: { output: { payload: { name: "Ada" } }, error: null, runId: "r" },
    });
    renderAction();

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));

    // The cached input is on the entry that reaches this step, so it is sent as-is
    // with that entry named - no dialog, no default root's empty sample.
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ entry_node_id: "second", input: { name: "Ada" } }),
      expect.anything(),
    );
  });
});

describe("OutputPane refuses a test once its entry no longer reaches the step", () => {
  it("refuses a write step confirmed after its entry was disconnected", async () => {
    const graph = line();
    seed(graph);
    const target = graph.nodes[1] as NodeInstance;
    const { rerender } = render(
      <OutputPane
        workflowId="wf"
        catalog={[WRITER]}
        graph={graph}
        node={target}
        definition={WRITER}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(mutate).not.toHaveBeenCalled();

    // The step is disconnected from its entry while the confirmation is open.
    rerender(
      <OutputPane
        workflowId="wf"
        catalog={[WRITER]}
        graph={{ ...graph, edges: [] }}
        node={target}
        definition={WRITER}
      />,
    );
    await userEvent.click(
      screen.getAllByRole("button", { name: "Test step" }).at(-1) as HTMLElement,
    );

    expect(mutate).not.toHaveBeenCalled();
  });

  it("refuses an input submitted after its entry was disconnected", async () => {
    const trigger = {
      ...node("t", "trigger.manual"),
      config: { input_schema: { type: "object" } },
    };
    const graph: WorkflowGraph = {
      entry_node_id: "t",
      nodes: [trigger, node("b", "test.step")],
      edges: [edge("e", "t", "out", "b", "in")],
      bindings: [],
      scopes: [],
    };
    seed(graph);
    const target = graph.nodes[1] as NodeInstance;
    const { rerender } = render(
      <OutputPane
        workflowId="wf"
        catalog={[MANUAL, STEP]}
        graph={graph}
        node={target}
        definition={STEP}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Test step" }));
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();

    // The step is disconnected from its entry while the dialog is open.
    rerender(
      <OutputPane
        workflowId="wf"
        catalog={[MANUAL, STEP]}
        graph={{ ...graph, edges: [] }}
        node={target}
        definition={STEP}
      />,
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Start a run" }),
    );

    expect(mutate).not.toHaveBeenCalled();
  });
});

it("blocks testing an isolated switched-off step with an actionable reason", () => {
  const graph = { ...line({ disabled: true }), edges: [] };
  seed(graph);
  renderOutput();
  expect(screen.getByRole("button", { name: "Test step" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Test step" })).toHaveAttribute(
    "title",
    "Connect this step to a trigger before testing it.",
  );
});
