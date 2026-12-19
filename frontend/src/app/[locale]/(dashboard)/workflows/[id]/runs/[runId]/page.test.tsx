import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  WorkflowGraph,
  WorkflowNodeRunRead,
  WorkflowRunRead,
  WorkflowRunStatus,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import WorkflowRunPage from "./page";

const RUN_ID = "12345678-1234-4321-afed-123456789abc";

/**
 * The run page's `watched` latch: a run seen while it went keeps moving once it
 * ends - its failure shakes, its wires move - and a run opened after it ended is
 * drawn still. The canvas is a marker reading the overlay it is handed.
 */

const state = vi.hoisted(() => ({
  status: "running" as string,
  mode: "test" as string,
  step: "running" as string,
  waitingReason: null as string | null,
  logs: [] as unknown[],
  logsError: null as Error | null,
  twice: false,
  graphNodes: null as unknown,
  catalog: [] as unknown[],
  can: false,
  canEdit: false,
  runEndedAt: null as string | null,
  stepEndedAt: null as string | null,
  runSource: {} as Partial<WorkflowRunRead>,
  legacyCause: null as Pick<WorkflowRunRead, "id" | "workflow_id"> | null,
  readCause: vi.fn(),
  resolve: vi.fn(),
  standIn: null as string | null,
  origins: new Map<string, { runId: string; durationMs: number | null }>(),
}));

vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => `/workflows/w1/runs/${RUN_ID}`,
}));

const GRAPH: WorkflowGraph = {
  entry_node_id: "a",
  nodes: [],
  edges: [],
  bindings: [],
  scopes: [],
};

vi.mock("@/hooks", async (original) => ({
  ...(await original<typeof import("@/hooks")>()),
  useWorkflow: () => ({ workflow: { id: "w1", name: "Flow", can_edit: state.canEdit } }),
  useNodeCatalog: () => ({ nodes: state.catalog, isLoading: false }),
  usePermissions: () => ({ can: () => state.can }),
  useReusedOrigins: () => state.origins,
  useCausingRun: (runId: string | null) => {
    state.readCause(runId);
    return { causing: runId === null ? null : state.legacyCause, refused: false };
  },
  useWorkflowRun: () => ({
    run: {
      id: RUN_ID,
      workflow_id: "w1",
      mode: state.mode,
      status: state.status as WorkflowRunStatus,
      triggered_by: "api",
      budget_limit: null,
      spent_cost: 0,
      cost_is_partial: false,
      error: null,
      output: null,
      causation_run_id: null,
      retry_of_run_id: null,
      started_at: null,
      ended_at: state.runEndedAt,
      can_cancel: state.can,
      ...state.runSource,
    } as Partial<WorkflowRunRead>,
    isLoading: false,
    nodes: (state.twice ? ["n1", "n2"] : ["n1"]).map(
      (id) =>
        ({
          id,
          node_instance_id: "a",
          scope_path: [],
          status: state.step,
          waiting_reason: state.waitingReason,
          attempts: 1,
          cost: 0,
          error: null,
          output: null,
          last_attempt_status: null,
          late_output: null,
          stand_in: state.standIn,
          started_at: null,
          ended_at: state.stepEndedAt,
        }) as WorkflowNodeRunRead,
    ),
    files: [],
    logs: state.logs,
    logsError: state.logsError,
    graph: state.graphNodes === null ? GRAPH : (state.graphNodes as WorkflowGraph),
    cancel: { mutate: vi.fn(), isPending: false },
    retry: { mutate: vi.fn(), isPending: false },
    resolveStep: { mutate: state.resolve, isPending: false },
  }),
}));

vi.mock("@/components/workflows/canvas", async (original) => {
  const actual = await original<typeof import("@/components/workflows/canvas")>();
  const { useNodeRunState } = await import("@/components/workflows/canvas/run-overlay");
  function Marker() {
    const look = useNodeRunState("a");
    return <span>{`a:${look?.state}:${look?.watched ? "watched" : "still"}`}</span>;
  }
  return { ...actual, WorkflowCanvas: Marker };
});
vi.mock("@/components/workflows/node-editor", () => ({ NodeEditorDialog: () => null }));
vi.mock("@/components/workflows/runs/run-approvals", () => ({
  WorkflowRunApprovals: () => <p>approvals panel</p>,
}));
vi.mock("@/components/workflows/runs/run-questions", () => ({
  WorkflowRunQuestions: () => <p>questions panel</p>,
}));

afterEach(() => {
  useWorkflowEditorStore.getState().teardown();
  state.mode = "test";
  state.status = "running";
  state.step = "running";
  state.waitingReason = null;
  state.logs = [];
  state.logsError = null;
  state.twice = false;
  state.graphNodes = null;
  state.catalog = [];
  state.can = false;
  state.canEdit = false;
  state.runEndedAt = null;
  state.stepEndedAt = null;
  state.runSource = {};
  state.legacyCause = null;
  state.readCause.mockReset();
  state.resolve.mockReset();
  state.standIn = null;
  state.origins = new Map();
});

const params = Promise.resolve({ id: "w1", runId: RUN_ID });
const page = () => (
  <Suspense fallback={null}>
    <WorkflowRunPage params={params} />
  </Suspense>
);
// The page reads its params with `use()`: the first render suspends until they resolve.
async function renderPage() {
  let rendered: ReturnType<typeof render> | undefined;
  await act(async () => {
    rendered = render(page());
  });
  return rendered as ReturnType<typeof render>;
}

describe("a run's page", () => {
  it("shows the short run ID and copies the full UUID from the header", async () => {
    const user = userEvent.setup();
    await renderPage();

    expect(screen.getByText("12345678")).toHaveAttribute("title", RUN_ID);
    await user.click(screen.getByRole("button", { name: "Copy full ID for run 12345678" }));
    expect(await navigator.clipboard.readText()).toBe(RUN_ID);
  });

  it("links to an authorized caller separately from the run being retried", async () => {
    state.runSource = {
      triggered_by: "workflow_call",
      causation_run_id: "caller-run",
      causing_run: { run_id: "caller-run", workflow_id: "caller", workflow_name: "Contact intake" },
      retry_of_run_id: "original",
    };
    await renderPage();

    expect(screen.getByRole("link", { name: "Contact intake · caller-r" })).toHaveAttribute(
      "href",
      "/workflows/caller/runs/caller-run",
    );
    expect(screen.getByRole("link", { name: "Run original" })).toHaveAttribute(
      "href",
      "/workflows/w1/runs/original",
    );
    expect(state.readCause).toHaveBeenLastCalledWith(null);
  });

  it("looks up an originating run only on older responses without the source field", async () => {
    state.runSource = { triggered_by: "workflow_failed", causation_run_id: "caller-run" };
    state.legacyCause = { id: "caller-run", workflow_id: "caller" };
    const { rerender } = await renderPage();

    expect(state.readCause).toHaveBeenLastCalledWith("caller-run");
    expect(screen.getByRole("link", { name: "Run caller-r" })).toHaveAttribute(
      "href",
      "/workflows/caller/runs/caller-run",
    );

    state.runSource.causing_run = null;
    rerender(page());

    expect(state.readCause).toHaveBeenLastCalledWith(null);
    expect(screen.queryByRole("link", { name: "Run caller-r" })).not.toBeInTheDocument();
    expect(screen.getByText("Started by A failed run")).toBeInTheDocument();
  });

  it("links to the Logs page filtered to this run, showing test lines for a test run", async () => {
    await renderPage();
    expect(screen.getByRole("link", { name: "See in Logs" })).toHaveAttribute(
      "href",
      `/workflows/w1/logs?run=${RUN_ID}&test=1`,
    );
  });

  it("leaves test lines out of the link for a real run", async () => {
    state.mode = "real";
    await renderPage();
    expect(screen.getByRole("link", { name: "See in Logs" })).toHaveAttribute(
      "href",
      `/workflows/w1/logs?run=${RUN_ID}`,
    );
  });

  it("labels a reused step Reused, never Running, and counts it in the summary", async () => {
    state.runSource = { retry_of_run_id: "original" };
    state.standIn = "reused";
    state.status = "succeeded";
    state.origins = new Map([["a", { runId: "original", durationMs: 4200 }]]);
    await renderPage();
    expect(screen.getByText("Reused")).toBeInTheDocument();
    expect(screen.queryByText("Running")).toBeNull();
    expect(screen.getByText("1 step reused")).toBeInTheDocument();
    expect(screen.getByText("4.2 s")).toBeInTheDocument();
    // The retry's own reference, and the one under the reused step.
    expect(screen.getByText("Reused from")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Run original" })).toHaveLength(2);
  });

  it("shows no duration for a reused step whose original run cannot be read", async () => {
    state.runSource = { retry_of_run_id: "original" };
    state.standIn = "reused";
    state.stepEndedAt = "2026-12-10T10:00:05Z";
    await renderPage();
    expect(screen.getByText("Reused")).toBeInTheDocument();
    expect(screen.queryByText("Reused from")).toBeNull();
    expect(screen.queryByText("1 step reused")).toBeInTheDocument();
  });

  it("labels a pinned step Pinned and does not count it as reused", async () => {
    state.standIn = "pinned";
    await renderPage();
    expect(screen.getByText("Pinned")).toBeInTheDocument();
    expect(screen.queryByText(/reused/)).toBeNull();
  });

  it("focuses the first step that really ran on a retry, and none on another run", async () => {
    const focusNode = vi.fn();
    useWorkflowEditorStore.setState({ focusNode });
    state.runSource = { retry_of_run_id: "original" };
    state.standIn = null;
    await renderPage();
    expect(focusNode).toHaveBeenCalledWith("a");
    focusNode.mockClear();
    state.runSource = {};
    state.standIn = null;
    await renderPage();
    expect(focusNode).not.toHaveBeenCalled();
  });

  it("keeps a run it watched moving once it has ended", async () => {
    const { rerender } = await renderPage();
    expect(screen.getByText("a:running:watched")).toBeInTheDocument();

    state.status = "failed";
    state.step = "failed";
    rerender(page());
    expect(screen.getByText("a:failed:watched")).toBeInTheDocument();
  });

  it("draws a run opened after it ended still", async () => {
    state.status = "failed";
    state.step = "failed";
    await renderPage();
    expect(screen.getByText("a:failed:still")).toBeInTheDocument();
  });

  it("lists what a step's quick log wrote under that step, and nothing under another", async () => {
    state.logs = [
      {
        id: "l1",
        node_instance_id: "a",
        outcome: "error",
        message: "Fetch failed: timeout",
        created_at: "2026-10-28T09:00:00Z",
        is_test: true,
        is_pinned: false,
      },
      {
        id: "l2",
        node_instance_id: "other",
        outcome: "out",
        message: "Another step's line",
        created_at: "2026-10-28T09:00:01Z",
        is_test: false,
        is_pinned: false,
      },
    ];
    await renderPage();

    const lines = screen.getAllByTestId("step-logs");
    expect(lines).toHaveLength(1);
    expect(lines[0]).toHaveTextContent("Fetch failed: timeout");
    expect(lines[0]).toHaveTextContent("error");
    expect(screen.queryByText("Another step's line")).toBeNull();
  });

  it("draws no list for a step that wrote nothing", async () => {
    await renderPage();
    expect(screen.queryByTestId("step-logs")).toBeNull();
  });

  it("says so when the lines could not be read, rather than that nothing was written", async () => {
    state.logsError = new Error("boom");
    await renderPage();
    expect(screen.getByRole("alert")).toHaveTextContent("could not be read");
    expect(screen.queryByTestId("step-logs")).toBeNull();
  });

  it("lists a looping step's lines once, under its first row", async () => {
    state.twice = true;
    state.logs = [
      {
        id: "l1",
        node_instance_id: "a",
        outcome: "out",
        message: "Once only",
        created_at: "2026-10-28T09:00:00Z",
        is_test: false,
        is_pinned: false,
      },
    ];
    await renderPage();
    expect(screen.getAllByTestId("step-logs")).toHaveLength(1);
    expect(screen.getAllByText("Once only")).toHaveLength(1);
  });

  it("reads an outcome as its port's label, with seconds in the time", async () => {
    state.graphNodes = {
      ...GRAPH,
      nodes: [{ id: "a", definition_id: "http.request", definition_version: 1, config: {} }],
    };
    state.catalog = [
      {
        id: "http.request",
        version: 1,
        name: "HTTP",
        ports: [
          { id: "in", label: "in", kind: "input", schema: null },
          { id: "out", label: "Done", kind: "output", schema: null },
        ],
      },
    ];
    state.logs = [
      {
        id: "l1",
        node_instance_id: "a",
        outcome: "out",
        message: "Fetched",
        created_at: "2026-10-28T09:00:07Z",
        is_test: false,
        is_pinned: false,
      },
    ];
    await renderPage();
    const lines = screen.getByTestId("step-logs");
    expect(lines).toHaveTextContent("Done");
    expect(lines).toHaveTextContent(/:07/);
  });
});

describe("a step waiting on a person", () => {
  it.each([
    ["approval", "Waiting for a decision"],
    ["question", "Waiting for an answer"],
  ])("says it waits for %s and offers both panels on a live run", async (reason, caption) => {
    state.status = "waiting";
    state.step = "waiting";
    state.waitingReason = reason;
    await renderPage();

    expect(screen.getByText(caption)).toBeInTheDocument();
    expect(screen.getByText("approvals panel")).toBeInTheDocument();
    expect(screen.getByText("questions panel")).toBeInTheDocument();
  });

  it("says nothing of a wait on an outside event", async () => {
    state.status = "waiting";
    state.step = "waiting";
    state.waitingReason = "external_event";
    await renderPage();

    expect(screen.queryByText("Waiting for a decision")).toBeNull();
    expect(screen.queryByText("Waiting for an answer")).toBeNull();
  });
});

describe("a step that needs attention", () => {
  const GRAPH_WITH_STEP: WorkflowGraph = {
    ...GRAPH,
    nodes: [
      { id: "a", definition_id: "act", definition_version: 1, config: {}, layout: { x: 0, y: 0 } },
    ],
  };

  function needsAttention(mode: "real" | "test") {
    state.mode = mode;
    state.status = "needs_attention";
    state.step = "needs_attention";
    state.graphNodes = GRAPH_WITH_STEP;
  }

  it("marks a step that finished after the run stopped", async () => {
    state.status = "failed";
    state.step = "succeeded";
    state.runEndedAt = "2026-10-30T10:00:00Z";
    state.stepEndedAt = "2026-10-30T10:00:05Z";
    await renderPage();
    expect(screen.getByText("Finished after the run stopped.")).toBeInTheDocument();
  });

  it("does not mark a step that finished before the run stopped", async () => {
    state.status = "failed";
    state.step = "succeeded";
    state.runEndedAt = "2026-10-30T10:00:05Z";
    state.stepEndedAt = "2026-10-30T10:00:00Z";
    await renderPage();
    expect(screen.queryByText("Finished after the run stopped.")).toBeNull();
  });

  it("resolving a step posts the choice and refreshes the run", async () => {
    needsAttention("real");
    state.can = true;
    state.resolve.mockImplementation((_variables, options: { onSuccess: () => void }) =>
      options.onSuccess(),
    );
    await renderPage();

    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    fireEvent.click(screen.getByRole("button", { name: "Fail the run" }));

    expect(state.resolve).toHaveBeenCalledWith(
      { nodeRunId: "n1", choice: "fail_run" },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    // The dialog closes once the choice went through.
    expect(screen.queryByRole("button", { name: "Fail the run" })).toBeNull();
  });

  it("closes the dialog without a choice", async () => {
    needsAttention("real");
    state.can = true;
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(state.resolve).not.toHaveBeenCalled();
  });
});

it("labels a successful skeleton as unverified for integrations", async () => {
  state.status = "succeeded";
  await renderPage();
  expect(screen.getByRole("note")).toHaveTextContent(
    "Only the workflow skeleton was tested. No integration actions were executed.",
  );
});

it("does not show test verification copy on a real run", async () => {
  state.mode = "real";
  await renderPage();
  expect(screen.queryByRole("note")).toBeNull();
});
