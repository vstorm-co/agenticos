import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import type { NodeDefinition, WorkflowGraph } from "@/lib/workflows/types";

import { LiveRun, LiveRunStop } from "./live-run";
import { useNodeRunState, useNodeRunSummary } from "./run-overlay";

const watched = vi.hoisted(() => ({
  status: "running",
  mode: "test",
  testedStep: null as { node_id: string } | null,
  cancel: { mutate: vi.fn(), isPending: false },
  start: { mutate: vi.fn(), isPending: false },
  graph: null as unknown,
  rows: [] as unknown[],
}));
vi.mock("@/hooks", () => ({
  useWorkflowRun: () => ({
    run: {
      id: "run-1",
      mode: watched.mode,
      status: watched.status,
      tested_step: watched.testedStep,
    },
    nodes: watched.rows,
    graph: watched.graph,
    cancel: watched.cancel,
  }),
  useWorkflowRuns: () => ({ start: watched.start }),
}));
vi.mock("@/components/workflows/validation", () => ({
  validateGraph: () => [],
  withTableDrift: (problems: unknown[]) => problems,
}));

const store = useWorkflowEditorStore;

function step(id: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    definition_id: id === "a" ? "core.input" : "data.map",
    definition_version: 1,
    config: {},
    layout: { x: 0, y: 0 },
    ...extra,
  };
}

function line(): WorkflowGraph {
  return {
    entry_node_id: "a",
    nodes: [step("a"), step("b"), step("c")],
    edges: [
      { id: "e1", source_node_id: "a", source_port: "out", target_node_id: "b", target_port: "in" },
      { id: "e2", source_node_id: "b", source_port: "out", target_node_id: "c", target_port: "in" },
    ],
    bindings: [],
    scopes: [],
  };
}

function row(nodeId: string, status: string, extra: Record<string, unknown> = {}) {
  return {
    node_instance_id: nodeId,
    status,
    attempts: 1,
    error: null,
    scope_path: [],
    output: status === "succeeded" ? { out: nodeId } : null,
    ...extra,
  };
}

const CATALOG = [] as NodeDefinition[];

beforeEach(() => {
  watched.status = "running";
  watched.mode = "test";
  watched.testedStep = null;
  watched.graph = line();
  watched.rows = [
    row("a", "succeeded", { output: { payload: { name: "Ada" } } }),
    row("b", "running"),
    row("b", "succeeded", { scope_path: [{ action: "lookup", index: 0 }] }),
  ];
  watched.start.mutate.mockReset();
  store.getState().seedGraph(line());
});
afterEach(() => store.getState().teardown());

function Card({ id }: { id: string }) {
  return <span>{`${id}:${useNodeRunSummary(id)?.status ?? "none"}`}</span>;
}

/** How a step reads under the overlay: its state, and whether it moves. */
function Look({ id }: { id: string }) {
  const look = useNodeRunState(id);
  return <span>{`${id}:${look?.state ?? "none"}:${look?.watched ? "watched" : "still"}`}</span>;
}

function props(extra: Partial<ComponentProps<typeof LiveRun>> = {}) {
  return {
    workflowId: "wf",
    runId: "run-1",
    catalog: CATALOG,
    onClose: vi.fn(),
    onContinued: vi.fn(),
    ...extra,
  };
}

function edit(update: (graph: WorkflowGraph) => WorkflowGraph) {
  act(() => store.getState().seedGraph(update(line())));
}

describe("LiveRun", () => {
  it("gives each step its run's status, says how the run stands, and hides on close", async () => {
    const onClose = vi.fn();
    render(
      <LiveRun {...props({ onClose })}>
        <Card id="a" />
        <Card id="b" />
      </LiveRun>,
    );
    expect(screen.getByText("a:succeeded")).toBeTruthy();
    expect(screen.getByText("b:running")).toBeTruthy();
    expect(screen.getByText("1 step done")).toBeTruthy();
    expect(screen.queryByText("Draft changed since last run")).toBeNull();
    expect(screen.getByRole("link", { name: /Open run/ }).getAttribute("href")).toBe(
      "/workflows/wf/runs/run-1",
    );

    await userEvent.click(screen.getByRole("button", { name: "Hide the run" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("keeps the states through an edit, drops the edited step's and says the draft changed", () => {
    render(
      <LiveRun {...props()}>
        <Look id="a" />
        <Look id="b" />
        <Look id="c" />
      </LiveRun>,
    );
    expect(screen.getByText("b:running:watched")).toBeTruthy();

    edit((graph) => ({
      ...graph,
      nodes: graph.nodes.map((node) => (node.id === "b" ? { ...node, config: { x: 1 } } : node)),
    }));

    expect(screen.getByText("a:done:watched")).toBeTruthy();
    expect(screen.getByText("b:none:still")).toBeTruthy();
    expect(screen.getByText("c:pending:watched")).toBeTruthy();
    expect(screen.getByText("Draft changed since last run")).toBeTruthy();

    edit((graph) => graph);
    expect(screen.getByText("b:running:watched")).toBeTruthy();
    expect(screen.queryByText("Draft changed since last run")).toBeNull();
  });

  it("is not changed by moving a card, and a step added since has no state", () => {
    render(
      <LiveRun {...props()}>
        <Look id="b" />
        <Look id="n" />
      </LiveRun>,
    );

    edit((graph) => ({
      ...graph,
      nodes: graph.nodes.map((node) => ({ ...node, layout: { x: 50, y: 50 } })),
    }));
    expect(screen.getByText("b:running:watched")).toBeTruthy();
    expect(screen.queryByText("Draft changed since last run")).toBeNull();

    edit((graph) => ({
      ...graph,
      nodes: [...graph.nodes, step("n")],
      edges: [
        ...graph.edges,
        {
          id: "e-n",
          source_node_id: "c",
          source_port: "out",
          target_node_id: "n",
          target_port: "in",
        },
      ],
    }));
    expect(screen.getByText("n:none:still")).toBeTruthy();
    expect(screen.getByText("Draft changed since last run")).toBeTruthy();
  });

  it("does not call another entry's steps a change, but steps added after the run's own entry", () => {
    const other = step("z", { definition_id: "trigger.manual" });
    const side = step("y");
    const twoEntries = (extra: ReturnType<typeof step>[] = []): WorkflowGraph => ({
      ...line(),
      nodes: [...line().nodes, other, side, ...extra],
      edges: [
        ...line().edges,
        {
          id: "e3",
          source_node_id: "z",
          source_port: "out",
          target_node_id: "y",
          target_port: "in",
        },
        ...extra.map((added) => ({
          id: `e-${added.id}`,
          source_node_id: "c",
          source_port: "out",
          target_node_id: added.id,
          target_port: "in",
        })),
      ],
    });
    watched.graph = { ...line(), nodes: line().nodes.filter((n) => n.id !== "z") };
    act(() => store.getState().seedGraph(twoEntries()));
    render(<LiveRun {...props()}>{null}</LiveRun>);
    expect(screen.queryByText("Draft changed since last run")).toBeNull();

    act(() => store.getState().seedGraph(twoEntries([step("n")])));
    expect(screen.getByText("Draft changed since last run")).toBeTruthy();
  });

  it("fades a step the run ended without reaching", () => {
    const { rerender } = render(
      <LiveRun {...props()}>
        <Look id="c" />
      </LiveRun>,
    );
    expect(screen.getByText("c:pending:watched")).toBeTruthy();

    watched.status = "failed";
    rerender(
      <LiveRun {...props()}>
        <Look id="c" />
      </LiveRun>,
    );
    expect(screen.getByText("c:notReached:watched")).toBeTruthy();
  });
});

describe("Continue", () => {
  function failed() {
    watched.status = "failed";
    watched.rows = [
      row("a", "succeeded", { output: { payload: { name: "Ada" } } }),
      row("b", "succeeded"),
      row("c", "failed"),
    ];
  }

  it("starts a test run of the draft from the failed step, and shows it", async () => {
    failed();
    watched.start.mutate.mockImplementation((_body, options) => options.onSuccess({ id: "run-2" }));
    const onContinued = vi.fn();
    const catalog = [{ id: "data.map", kind: "action" }] as NodeDefinition[];
    render(<LiveRun {...props({ onContinued, catalog })}>{null}</LiveRun>);

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(watched.start.mutate.mock.calls[0]?.[0]).toEqual({
      workflow_id: "wf",
      entry_node_id: "a",
      mode: "test",
      input: { name: "Ada" },
      step: {
        node_id: "c",
        outputs: { a: { payload: { name: "Ada" } }, b: { out: "b" } },
        onward: true,
      },
    });
    expect(store.getState().watchedRunId).toBe("run-2");
    expect(onContinued).toHaveBeenCalledWith("run-2");
  });

  it("is still there after the failed step was fixed, without the edited step's output", async () => {
    failed();
    render(<LiveRun {...props()}>{null}</LiveRun>);
    edit((graph) => ({
      ...graph,
      nodes: graph.nodes.map((node) => (node.id === "b" ? { ...node, config: { x: 1 } } : node)),
    }));

    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(watched.start.mutate.mock.calls[0]?.[0].step).toEqual({
      node_id: "c",
      outputs: { a: { payload: { name: "Ada" } } },
      onward: true,
    });
  });

  it("waits while the draft is saving", () => {
    failed();
    store.setState({ isDirty: true });
    render(<LiveRun {...props()}>{null}</LiveRun>);

    expect(screen.getByRole("button", { name: "Continue" }).hasAttribute("disabled")).toBe(true);
    store.setState({ isDirty: false });
  });

  it.each([
    ["a run that is still going", () => undefined],
    [
      "a real run",
      () => {
        failed();
        watched.mode = "real";
      },
    ],
    [
      "a failed step that is gone",
      () => {
        failed();
        watched.rows = [row("a", "succeeded"), row("gone", "failed")];
      },
    ],
  ])("is not offered on %s", (_name, arrange) => {
    arrange();
    render(<LiveRun {...props()}>{null}</LiveRun>);

    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  });
});

describe("LiveRunStop", () => {
  it("stops the run Run started while it goes, and is gone once it ended", async () => {
    watched.status = "running";
    const { unmount } = render(<LiveRunStop runId="run-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel run" }));
    expect(watched.cancel.mutate).toHaveBeenCalledOnce();
    unmount();

    watched.status = "succeeded";
    render(<LiveRunStop runId="run-1" />);
    expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
    watched.status = "running";
  });
});

it("preserves the mounted canvas when a test starts, continues and closes", () => {
  const editor = (runId: string | null) => (
    <LiveRun
      workflowId="wf"
      runId={runId}
      catalog={CATALOG}
      onClose={vi.fn()}
      onContinued={vi.fn()}
    >
      <div data-testid="viewport">
        <Card id="b" />
      </div>
    </LiveRun>
  );
  const view = render(editor(null));
  const canvas = screen.getByTestId("viewport");
  expect(canvas).toHaveTextContent("b:none");
  for (const id of ["run-1", "run-2", null]) {
    view.rerender(editor(id));
    expect(screen.getByTestId("viewport")).toBe(canvas);
    expect(canvas).toHaveTextContent(id === null ? "b:none" : "b:running");
  }
});
