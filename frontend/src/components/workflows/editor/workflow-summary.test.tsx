import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ValidationProblem } from "@/components/workflows/validation";
import type {
  NodeDefinition,
  WorkflowDetail,
  WorkflowGraph,
  WorkflowRunRead,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { useSummaryPanelStore, WorkflowSummary } from "./workflow-summary";

const state = vi.hoisted(() => ({
  version: undefined as unknown,
  runs: [] as unknown[],
  total: 0,
  isLoading: false,
  problems: [] as unknown[],
}));
vi.mock("@/hooks", () => ({
  useWorkflowVersion: () => ({ version: state.version }),
  useWorkflowRuns: () => ({
    runs: state.runs,
    total: state.total,
    isLoading: state.isLoading,
  }),
}));
// The checklist reads the editor's own problem list; what makes a problem is validation's concern.
vi.mock("@/components/workflows/canvas/use-draft-problems", () => ({
  useDraftProblems: () => state.problems,
}));

const catalog = [
  { id: "trigger.manual", version: 1, name: "Manual start" },
  { id: "core.llm", version: 1, name: "Ask a model" },
] as unknown as NodeDefinition[];

const graph: WorkflowGraph = {
  entry_node_id: "start",
  nodes: [
    {
      id: "start",
      definition_id: "trigger.manual",
      definition_version: 1,
      config: {},
      layout: { x: 0, y: 0 },
    },
    {
      id: "ask",
      definition_id: "core.llm",
      definition_version: 1,
      config: {},
      layout: { x: 0, y: 200 },
      label: "Draft a reply",
    },
  ],
  edges: [],
  bindings: [],
  scopes: [],
};

function workflow(overrides: Partial<WorkflowDetail> = {}): WorkflowDetail {
  return {
    id: "w1",
    name: "Triage inbox",
    description: "Sorts new mail into folders.",
    icon: null,
    status: "published",
    current_version_id: "v1",
    trigger_active: null,
    step_count: 7,
    ...overrides,
  } as WorkflowDetail;
}

function problem(over: Partial<ValidationProblem>): ValidationProblem {
  return { nodeId: null, edgeId: null, field: null, code: "x", message: "msg", ...over };
}

function run(over: Partial<WorkflowRunRead>): WorkflowRunRead {
  return {
    id: "r1",
    status: "succeeded",
    created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
    started_at: null,
    ...over,
  } as WorkflowRunRead;
}

const checks = () =>
  Array.from(document.querySelectorAll("[data-check]")).map((row) => [
    row.getAttribute("data-check"),
    row.textContent,
  ]);

beforeEach(() => {
  state.version = { version: 4, graph };
  state.runs = [];
  state.total = 0;
  state.isLoading = false;
  state.problems = [];
  localStorage.clear();
  useSummaryPanelStore.setState({ collapsed: false });
  useWorkflowEditorStore.setState({
    graph,
    selection: { nodeIds: [], edgeIds: [] },
    editingNodeId: null,
    problemsRevealed: false,
  });
});

describe("WorkflowSummary", () => {
  it("names the workflow and describes it", () => {
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    const panel = screen.getByRole("complementary", { name: "Workflow summary" });
    expect(within(panel).getByRole("heading", { name: "Triage inbox" })).toBeInTheDocument();
    expect(within(panel).getByText("Sorts new mail into folders.")).toBeInTheDocument();
  });

  it("steps aside while anything on the canvas is selected", () => {
    const { rerender } = render(
      <WorkflowSummary workflow={workflow()} catalog={catalog} editing />,
    );
    expect(screen.getByRole("complementary")).toBeInTheDocument();

    useWorkflowEditorStore.setState({ selection: { nodeIds: ["ask"], edgeIds: [] } });
    rerender(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    expect(screen.queryByRole("complementary")).toBeNull();

    useWorkflowEditorStore.setState({ selection: { nodeIds: [], edgeIds: ["e1"] } });
    rerender(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("is a column for wide screens only, beside the canvas rather than over it", () => {
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    const panel = screen.getByRole("complementary");
    expect(panel).toHaveClass("hidden", "xl:flex", "shrink-0");
    expect(panel).not.toHaveClass("absolute");
  });

  it("folds to a rail and remembers that in this browser", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    await user.click(screen.getByRole("button", { name: "Hide the summary" }));

    expect(screen.queryByRole("heading", { name: "Triage inbox" })).toBeNull();
    expect(screen.getByRole("button", { name: "Show the summary" })).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("workflow-summary-panel") ?? "{}")).toMatchObject({
      state: { collapsed: true },
    });

    unmount();
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    await user.click(screen.getByRole("button", { name: "Show the summary" }));
    expect(screen.getByRole("heading", { name: "Triage inbox" })).toBeInTheDocument();
  });

  it("ticks every part of a draft that is ready", () => {
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    expect(screen.getByText("Nothing to fix before publishing.")).toBeInTheDocument();
    expect(checks()).toEqual([
      ["ready", "Starts with Manual start"],
      ["ready", "Every step is set up"],
      ["ready", "Live · version 4"],
    ]);
  });

  it("gives a step with several problems one row and their number", () => {
    state.problems = [
      problem({ nodeId: "ask", message: "Choose a model." }),
      problem({ nodeId: "ask", message: "Required." }),
      problem({ message: "Two steps have no way in." }),
      problem({ message: "A connection leads nowhere." }),
    ];
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    expect(screen.getByRole("heading", { name: "Checklist 4" })).toBeInTheDocument();
    expect(checks().slice(1, -1)).toEqual([
      ["problem", "Draft a reply: Choose a model.2"],
      ["problem", "Two steps have no way in."],
      ["problem", "A connection leads nowhere."],
    ]);
  });

  it("lists each problem in place of the part it holds back", () => {
    state.problems = [
      problem({ nodeId: "start", message: "Pick when it runs." }),
      problem({ nodeId: "ask", message: "Choose a model." }),
      problem({ message: "Two steps have no way in." }),
    ];
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);

    expect(screen.getByText("Fix these before publishing.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Checklist 3" })).toBeInTheDocument();
    expect(checks()).toEqual([
      ["problem", "Manual start: Pick when it runs."],
      ["problem", "Draft a reply: Choose a model."],
      ["problem", "Two steps have no way in."],
      ["ready", "Live · version 4"],
    ]);
    // A problem with no step has nothing to open.
    expect(screen.queryByRole("button", { name: /no way in/ })).toBeNull();
  });

  it("keeps a problem quiet until a run or a publish is tried, then marks it amber", () => {
    state.problems = [problem({ nodeId: "ask", message: "Choose a model." })];
    const { rerender } = render(
      <WorkflowSummary workflow={workflow()} catalog={catalog} editing />,
    );
    const icon = () => document.querySelector('[data-check="problem"] svg');
    expect(icon()).toHaveClass("text-muted-foreground");
    expect(document.querySelector(".text-warning")).toBeNull();

    useWorkflowEditorStore.setState({ problemsRevealed: true });
    rerender(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    expect(icon()).toHaveClass("text-warning");
  });

  it("opens the step a problem belongs to, as the problem list does", async () => {
    const user = userEvent.setup();
    state.problems = [problem({ nodeId: "ask", message: "Choose a model." })];
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);

    await user.click(screen.getByRole("button", { name: "Draft a reply: Choose a model." }));

    const { selection, editingNodeId } = useWorkflowEditorStore.getState();
    expect(selection.nodeIds).toEqual(["ask"]);
    expect(editingNodeId).toBe("ask");
    // Selected now, so the step's own settings take the space.
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("says a publish is still to come, without calling it a problem", () => {
    const { unmount } = render(
      <WorkflowSummary
        workflow={workflow({ current_version_id: null, status: "draft" })}
        catalog={catalog}
        editing
      />,
    );
    expect(checks().at(-1)).toEqual(["pending", "Draft, not published"]);
    unmount();

    state.version = { version: 4, graph: { ...graph, nodes: graph.nodes.slice(0, 1) } };
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing />);
    expect(checks().at(-1)).toEqual(["pending", "Unpublished changes"]);
  });

  it("keeps no checklist for a view that cannot edit", () => {
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing={false} />);
    expect(screen.queryByRole("heading", { name: /Checklist/ })).toBeNull();
    expect(screen.getByRole("heading", { name: "Details" })).toBeInTheDocument();
  });

  it.each([
    [{ status: "archived" }, "Archived"],
    [{ current_version_id: null, status: "draft" }, "Draft"],
    [{ trigger_active: true }, "Active"],
    [{ trigger_active: false }, "Paused"],
    [{ trigger_active: null }, "Live"],
  ] as const)("states where %o stands as %s", (overrides, label) => {
    render(<WorkflowSummary workflow={workflow(overrides)} catalog={catalog} editing={false} />);
    expect(detail("Status")).toBe(label);
  });

  it("counts the draft's steps, and the saved count before the draft loads", () => {
    const { unmount } = render(
      <WorkflowSummary workflow={workflow()} catalog={catalog} editing={false} />,
    );
    expect(detail("Steps")).toBe("2");
    expect(detail("Trigger")).toBe("Manual start");
    unmount();

    useWorkflowEditorStore.setState({ graph: null });
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing={false} />);
    expect(detail("Steps")).toBe("7");
    expect(screen.queryByText("Trigger")).toBeNull();
  });

  it("links the last run with its status and how long ago it was, and counts the runs", () => {
    state.runs = [run({ id: "r9", status: "failed" }), run({ id: "r8" })];
    state.total = 12;
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing={false} />);

    const link = screen.getByRole("link", { name: "5m ago" });
    expect(link).toHaveAttribute("href", "/workflows/w1/runs/r9");
    expect(link.querySelector("[aria-hidden]")).toHaveClass("bg-destructive");
    expect(detail("Runs")).toBe("12");
  });

  it("says when there are no runs, and claims no count while the list loads", () => {
    const { unmount } = render(
      <WorkflowSummary workflow={workflow()} catalog={catalog} editing={false} />,
    );
    expect(detail("Last run")).toBe("No runs yet");
    expect(detail("Runs")).toBe("0");
    unmount();

    state.isLoading = true;
    render(<WorkflowSummary workflow={workflow()} catalog={catalog} editing={false} />);
    expect(detail("Last run")).toBe("…");
    expect(screen.queryByText("Runs")).toBeNull();
  });
});

function detail(term: string): string | null {
  const dt = screen.getByText(term, { selector: "dt" });
  return dt.nextElementSibling?.textContent ?? null;
}
