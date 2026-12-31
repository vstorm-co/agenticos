import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { qk } from "@/lib/query-keys";
import * as logsApi from "@/lib/workflows/logs-api";
import { ApiError } from "@/lib/api-error";
import * as api from "@/lib/workflows/runs-api";
import type { WorkflowRunRead } from "@/lib/workflows/types";

import {
  useEditReplyExpectation,
  useCausingRun,
  useReusedOrigins,
  useRunHistory,
  useWorkflowRun,
  useWorkflowRuns,
} from "./use-workflow-runs";

vi.mock("@/lib/workflows/runs-api", () => ({
  listWorkflowRuns: vi.fn(),
  getWorkflowRun: vi.fn(),
  listWorkflowRunNodes: vi.fn(),
  getWorkflowRunGraph: vi.fn(),
  listWorkflowRunFiles: vi.fn(),
  startWorkflowRun: vi.fn(),
  cancelWorkflowRun: vi.fn(),
  listRunHistory: vi.fn(),
  retryWorkflowRun: vi.fn(),
  resolveWorkflowRunStep: vi.fn(),
  editReplyExpectation: vi.fn(),
}));
vi.mock("@/lib/workflows/logs-api", () => ({ listRunLogs: vi.fn() }));
/** The options a routine confirmation goes out with (`toastDone`). */
const routine = expect.objectContaining({ position: "bottom-center" });

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function run(status: WorkflowRunRead["status"]): WorkflowRunRead {
  return { id: "r", status } as WorkflowRunRead;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(logsApi.listRunLogs).mockResolvedValue({ items: [], total: 0 });
});

describe("useWorkflowRuns", () => {
  it.each([false, true])(
    "routes named admission errors to the visible input form: %s",
    async (inForm) => {
      vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
      vi.mocked(api.startWorkflowRun).mockRejectedValue(
        new ApiError(422, "Input rejected", {
          error: {
            code: "WORKFLOW_RUN_INPUT_INVALID",
            message: "Input rejected",
            details: {
              fields: [{ field: "input.items.0.sku", message: "Field required" }],
            },
          },
        }),
      );
      const { result } = renderHook(() => useWorkflowRuns("wf", inForm), { wrapper });
      await act(async () => {
        await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
      });
      if (inForm) expect(toast.error).not.toHaveBeenCalled();
      else expect(toast.error).toHaveBeenCalledWith("input.items.0.sku: Field required");
      await waitFor(() => expect(result.current.start.error).toBeInstanceOf(ApiError));
    },
  );

  it("still toasts non-field failures while the input form is open", async () => {
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.startWorkflowRun).mockRejectedValue(new Error("boom"));
    const { result } = renderHook(() => useWorkflowRuns("wf", true), { wrapper });
    await act(async () => {
      await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalledWith("boom");
  });

  it("toasts orphaned graph fields while the input form owns only input refusals", async () => {
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.startWorkflowRun).mockRejectedValue(
      new ApiError(422, "Graph invalid", {
        error: {
          code: "GRAPH_INVALID",
          message: "Graph invalid",
          details: {
            fields: [
              { field: "nodes.start.config.input_schema", message: "Invalid trigger schema" },
              { field: "input.items", message: "Field required" },
            ],
          },
        },
      }),
    );
    const { result } = renderHook(() => useWorkflowRuns("wf", true), { wrapper });
    await act(async () => {
      await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalledWith(
      "nodes.start.config.input_schema: Invalid trigger schema",
    );
  });
  it("names a refused step by its catalog name when it has no label of its own", async () => {
    const id = "6f1c1b7e-0a4c-4a39-9a51-3d6e5c2b7a10";
    const other = "0b5e6f2c-8f0e-4d0a-9a7c-7d1e2f3a4b5c";
    useWorkflowEditorStore.getState().seedGraph({
      entry_node_id: id,
      nodes: [
        {
          id,
          definition_id: "core.input",
          definition_version: 1,
          config: {},
          layout: { x: 0, y: 0 },
        },
        {
          id: other,
          definition_id: "x.custom",
          definition_version: 1,
          config: {},
          layout: { x: 0, y: 0 },
        },
      ],
      edges: [],
      bindings: [],
      scopes: [],
    });
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.startWorkflowRun).mockRejectedValue(
      new ApiError(422, "Graph invalid", {
        error: {
          code: "GRAPH_INVALID",
          message: "Graph invalid",
          details: {
            fields: [
              { field: `nodes.${id}.config`, message: "Invalid schema" },
              { field: `nodes.${other}.config`, message: "Missing value" },
            ],
          },
        },
      }),
    );
    const { result } = renderHook(() => useWorkflowRuns("wf", true), { wrapper });
    await act(async () => {
      await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalledWith(
      "API request: Invalid schema\nx.custom: Missing value",
    );
    useWorkflowEditorStore.setState({ graph: null });
  });

  it.each([
    "This table's schema has changed",
    "Table not found",
    "You may not read this table",
    "Unknown live column",
  ])("refreshes tables while preserving the actionable refusal: %s", async (message) => {
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.startWorkflowRun).mockRejectedValue(
      new ApiError(422, "Graph invalid", {
        error: {
          code: "GRAPH_INVALID",
          message: "Graph invalid",
          details: {
            fields: [
              { field: "nodes.a.config.table", message },
              { field: "bindings.2", message },
            ],
          },
        },
      }),
    );
    // Binding 2 reads a table; the editor's graph is what says so.
    const table = { kind: "table", table_id: "t", column_ids: null, schema_version: 1 };
    const literal = { kind: "literal", value: 1 };
    useWorkflowEditorStore.getState().seedGraph({
      entry_node_id: "a",
      nodes: [],
      edges: [],
      bindings: [
        { target_node_id: "a", target_field: "x", source: literal },
        { target_node_id: "a", target_field: "y", source: literal },
        { target_node_id: "a", target_field: "rows", source: table },
      ],
      scopes: [],
    } as never);
    const before = useWorkflowEditorStore.getState().tablesStale;
    const { result } = renderHook(() => useWorkflowRuns("wf"), { wrapper });
    await act(async () => {
      await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.error).toHaveBeenCalledWith(
      `nodes.a.config.table: ${message}\nbindings.2: ${message}`,
    );
    expect(useWorkflowEditorStore.getState().tablesStale).toBe(before + 1);
    useWorkflowEditorStore.getState().teardown();
  });

  it("toasts a binding problem as it is when that binding does not read a table", async () => {
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.startWorkflowRun).mockRejectedValue(
      new ApiError(422, "Graph invalid", {
        error: {
          code: "GRAPH_INVALID",
          message: "Graph invalid",
          details: { fields: [{ field: "bindings.0", message: "Not a number" }] },
        },
      }),
    );
    const before = useWorkflowEditorStore.getState().tablesStale;
    const { result } = renderHook(() => useWorkflowRuns("wf"), { wrapper });
    await act(async () => {
      await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalledWith("bindings.0: Not a number");
    expect(useWorkflowEditorStore.getState().tablesStale).toBe(before);
  });

  it("lists a workflow's runs and starts one", async () => {
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [run("running")], total: 1 });
    vi.mocked(api.startWorkflowRun).mockResolvedValue(run("queued"));
    const { result } = renderHook(() => useWorkflowRuns("wf"), { wrapper });
    await waitFor(() => expect(result.current.total).toBe(1));
    await act(() => result.current.start.mutateAsync({ workflow_id: "wf" }));
    expect(toast.success).toHaveBeenCalledWith("Run started", routine);
  });

  it("says why a run could not start", async () => {
    vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.startWorkflowRun).mockRejectedValue(new Error("boom"));
    const { result } = renderHook(() => useWorkflowRuns("wf"), { wrapper });
    await act(async () => {
      await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalled();
    expect(result.current.runs).toEqual([]);
  });
});

describe("useCausingRun", () => {
  it("reads the run that started this one, and nothing for a run nothing started", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("succeeded"));
    const { result } = renderHook(() => useCausingRun("caller"), { wrapper });
    await waitFor(() => expect(result.current.causing).not.toBeNull());
    expect(api.getWorkflowRun).toHaveBeenCalledWith("caller");

    vi.mocked(api.getWorkflowRun).mockClear();
    const none = renderHook(() => useCausingRun(null), { wrapper });
    expect(none.result.current).toEqual({ causing: null, refused: false });
    expect(api.getWorkflowRun).not.toHaveBeenCalled();
  });

  it("says it is refused when the caller may not open that run", async () => {
    vi.mocked(api.getWorkflowRun).mockRejectedValue(new Error("Not found"));
    const { result } = renderHook(() => useCausingRun("hidden"), { wrapper });
    await waitFor(() => expect(result.current.refused).toBe(true));
    expect(result.current.causing).toBeNull();
  });
});

describe("useRunHistory", () => {
  it("reads a filtered page of runs", async () => {
    vi.mocked(api.listRunHistory).mockResolvedValue({ items: [run("succeeded")], total: 30 });
    const query = { status: "succeeded" as const, page: 1 };
    const { result } = renderHook(() => useRunHistory(query), { wrapper });
    await waitFor(() => expect(result.current.total).toBe(30));
    expect(result.current.runs).toHaveLength(1);
    expect(api.listRunHistory).toHaveBeenCalledWith(query);
  });

  it("keeps discovering active runs after an empty page", async () => {
    vi.mocked(api.listRunHistory)
      .mockResolvedValueOnce({ items: [], total: 0 })
      .mockResolvedValue({ items: [run("running")], total: 1 });
    const { result } = renderHook(
      () => useRunHistory({ workflowId: "wf", page: 0 }, { pollWhenEmpty: true }),
      { wrapper },
    );
    await waitFor(() => expect(api.listRunHistory).toHaveBeenCalledTimes(1));
    expect(result.current.runs).toEqual([]);
    await waitFor(() => expect(result.current.runs).toHaveLength(1), { timeout: 2700 });
  });

  it("reads a live page again, and answers nothing before the first read", async () => {
    vi.mocked(api.listRunHistory).mockResolvedValue({ items: [run("running")], total: 1 });
    const { result } = renderHook(() => useRunHistory({ workflowId: "wf", page: 0 }), {
      wrapper,
    });
    expect(result.current.runs).toEqual([]);
    await waitFor(() => expect(result.current.runs).toHaveLength(1));
  });
});

describe("retrying a run", () => {
  it("starts the retry and says so, or says why it could not", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("failed"));
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    vi.mocked(api.retryWorkflowRun)
      .mockResolvedValueOnce({ id: "r2", workflow_id: "wf", status: "running" } as WorkflowRunRead)
      .mockRejectedValueOnce(new Error("no"));
    const { result } = renderHook(() => useWorkflowRun("r"), { wrapper });

    await act(() => result.current.retry.mutateAsync());
    expect(toast.success).toHaveBeenCalledWith("Retry started", routine);
    await act(async () => {
      await result.current.retry.mutateAsync().catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalled();
  });
});

describe("resolving a step", () => {
  it("posts the choice and shows the run as it now stands, or says why it could not", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("needs_attention"));
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    vi.mocked(api.resolveWorkflowRunStep)
      .mockResolvedValueOnce(run("running"))
      .mockRejectedValueOnce(new Error("no"));
    const { result } = renderHook(() => useWorkflowRun("r"), { wrapper });
    await waitFor(() => expect(result.current.run?.status).toBe("needs_attention"));

    await act(() =>
      result.current.resolveStep.mutateAsync({ nodeRunId: "n", choice: "run_again" }),
    );
    expect(api.resolveWorkflowRunStep).toHaveBeenCalledWith("r", "n", "run_again");
    await waitFor(() => expect(result.current.run?.status).toBe("running"));
    expect(toast.success).toHaveBeenCalledWith("Step resolved", routine);
    await act(async () => {
      await result.current.resolveStep
        .mutateAsync({ nodeRunId: "n", choice: "fail_run" })
        .catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalled();
  });
});

describe("resolving a step that is no longer there to resolve", () => {
  it("reads the run and its steps again after a conflict, and not after another failure", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("needs_attention"));
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    vi.mocked(api.resolveWorkflowRunStep)
      .mockRejectedValueOnce(new ApiError(409, "Conflict"))
      .mockRejectedValueOnce(new Error("boom"));
    const { result } = renderHook(() => useWorkflowRun("r"), { wrapper });
    await waitFor(() => expect(result.current.run).not.toBeNull());
    const reads = () => vi.mocked(api.getWorkflowRun).mock.calls.length;

    const before = reads();
    await act(async () => {
      await result.current.resolveStep
        .mutateAsync({ nodeRunId: "n", choice: "run_again" })
        .catch(() => undefined);
    });
    await waitFor(() => expect(reads()).toBe(before + 1));

    await act(async () => {
      await result.current.resolveStep
        .mutateAsync({ nodeRunId: "n", choice: "run_again" })
        .catch(() => undefined);
    });
    expect(reads()).toBe(before + 1);
  });
});

describe("useWorkflowRun", () => {
  it("reads a run with its steps and graph, and cancels it", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("running"));
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue({
      entry_node_id: "a",
      nodes: [],
      edges: [],
      bindings: [],
      scopes: [],
    });
    vi.mocked(api.cancelWorkflowRun).mockResolvedValue({ ...run("cancelled"), workflow_id: "wf" });
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({
      items: [{ id: "f1" } as never],
    });
    vi.mocked(logsApi.listRunLogs).mockResolvedValue({ items: [{ id: "l1" } as never], total: 1 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const scopedHistory = qk.workflows.runHistory({ workflowId: "wf", page: 0 });
    const globalHistory = qk.workflows.runHistory({ page: 0 });
    client.setQueryData(scopedHistory, { items: [run("running")], total: 1 });
    client.setQueryData(globalHistory, { items: [run("running")], total: 1 });
    const { result } = renderHook(() => useWorkflowRun("r"), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.graph).not.toBeNull());
    await waitFor(() => expect(result.current.files).toHaveLength(1));
    await waitFor(() => expect(result.current.logs).toHaveLength(1));
    expect(result.current.run?.status).toBe("running");
    await act(() => result.current.cancel.mutateAsync());
    await waitFor(() => expect(result.current.run?.status).toBe("cancelled"));
    expect(toast.success).toHaveBeenCalledWith(
      "Run cancelled",
      expect.objectContaining({
        description: "Already-started external work may continue.",
        position: "bottom-center",
      }),
    );
    expect(client.getQueryState(scopedHistory)?.isInvalidated).toBe(true);
    expect(client.getQueryState(globalHistory)?.isInvalidated).toBe(true);
  });

  it.each([
    ["a cancelled run until its attempt settles", "cancelled", {}],
    ["a failed run until its stopped agent settles", "failed", { stop_requested: true }],
  ] as const)("polls only the steps of %s", async (_case, status, stopped) => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run(status));
    const step = (last_attempt_status: string) => ({
      items: [{ id: "n", status: "cancelled", last_attempt_status, ...stopped } as never],
      total: 1,
    });
    vi.mocked(api.listWorkflowRunNodes)
      .mockResolvedValueOnce(step("in_flight"))
      .mockResolvedValueOnce(step("in_flight"))
      .mockResolvedValue(step("completed"));
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    const { result } = renderHook(() => useWorkflowRun("r"), { wrapper });
    await waitFor(() => expect(result.current.nodes[0]?.last_attempt_status).toBe("in_flight"));
    await waitFor(() => expect(result.current.nodes[0]?.last_attempt_status).toBe("completed"), {
      timeout: 2700,
    });
    await act(() => new Promise((resolve) => setTimeout(resolve, 2100)));
    // Asked for before the run was known to have ended, once after, then one poll.
    expect(api.listWorkflowRunNodes).toHaveBeenCalledTimes(3);
    expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(2);
    // The settled attempt may have booked a late cost and logged: the run and its
    // logs are read once more, and only once.
    expect(api.getWorkflowRun).toHaveBeenCalledTimes(2);
    expect(logsApi.listRunLogs).toHaveBeenCalledTimes(3);
  });

  it("reads its steps once more when the run ends after they were last read", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("running"));
    const step = (status: string) => ({ items: [{ id: "n", status } as never], total: 1 });
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue(step("pending"));
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const own = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useWorkflowRun("r"), { wrapper: own });
    await waitFor(() => expect(result.current.nodes[0]?.status).toBe("pending"));

    // The run is seen to end - no poll involved - after its steps were last read,
    // which by now have settled.
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue(step("skipped"));
    act(() => client.setQueryData(qk.workflows.run("r"), run("succeeded")));

    await waitFor(() => expect(result.current.nodes[0]?.status).toBe("skipped"));
    expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(2);
    // The lines a step wrote as it settled are read again with the rest.
    await waitFor(() => expect(logsApi.listRunLogs).toHaveBeenCalledTimes(2));
  });

  it.each(["before", "after"] as const)(
    "reads a run's steps once more when they were asked for before its end and answer %s it",
    async (order) => {
      const early = { nodes: Promise.withResolvers<never>(), run: Promise.withResolvers<never>() };
      const step = (status: string) => ({ items: [{ id: "n", status }], total: 1 }) as never;
      vi.mocked(api.getWorkflowRun)
        .mockReturnValueOnce(early.run.promise)
        .mockResolvedValue(run("succeeded"));
      vi.mocked(api.listWorkflowRunNodes)
        .mockReturnValueOnce(early.nodes.promise)
        .mockResolvedValue(step("succeeded"));
      vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
      vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
      const client = new QueryClient({
        defaultOptions: { queries: { retry: false, staleTime: Infinity } },
      });
      const own = ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      );
      const { result, unmount } = renderHook(() => useWorkflowRun("r"), { wrapper: own });

      // The run is never seen live: its first answer already says it ended.
      const answers = [
        () => early.nodes.resolve(step("pending")),
        () => early.run.resolve(run("succeeded") as never),
      ];
      if (order === "after") answers.reverse();
      for (const answer of answers) await act(async () => answer());

      await waitFor(() => expect(result.current.nodes[0]?.status).toBe("succeeded"));
      expect(result.current.run?.status).toBe("succeeded");
      // A later read of the run, or opening it again, says nothing new about its steps.
      await act(() => client.refetchQueries({ queryKey: qk.workflows.run("r"), exact: true }));
      unmount();
      const again = renderHook(() => useWorkflowRun("r"), { wrapper: own });
      await act(async () => undefined);
      expect(again.result.current.nodes[0]?.status).toBe("succeeded");

      expect(api.listWorkflowRunNodes).toHaveBeenCalledTimes(2);
      expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(2);
      expect(logsApi.listRunLogs).toHaveBeenCalledTimes(2);
    },
  );

  it("reads a run's steps once more when it ends, and not again on later reads of it", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("running"));
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const own = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    renderHook(() => useWorkflowRun("r"), { wrapper: own });
    await waitFor(() => expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(1));

    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("succeeded"));
    await act(() => client.refetchQueries({ queryKey: qk.workflows.run("r"), exact: true }));
    await waitFor(() => expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(2));

    for (const _ of [1, 2]) {
      await act(() => client.refetchQueries({ queryKey: qk.workflows.run("r"), exact: true }));
    }
    expect(api.listWorkflowRunNodes).toHaveBeenCalledTimes(2);
    expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(2);
  });

  it("says why a run could not be cancelled", async () => {
    vi.mocked(api.getWorkflowRun).mockResolvedValue(run("succeeded"));
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
    vi.mocked(api.cancelWorkflowRun).mockRejectedValue(new Error("no"));
    vi.mocked(api.listWorkflowRunFiles).mockResolvedValue({ items: [] });
    const { result } = renderHook(() => useWorkflowRun("r"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    await act(async () => {
      await result.current.cancel.mutateAsync().catch(() => undefined);
    });
    expect(toast.error).toHaveBeenCalled();
    expect(result.current.nodes).toEqual([]);
  });
});

it("refreshes final files and steps even when an early answer arrives after the end", async () => {
  vi.mocked(api.getWorkflowRun).mockResolvedValue(run("running"));
  vi.mocked(api.listWorkflowRunNodes).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.listWorkflowRunFiles)
    .mockResolvedValueOnce({ items: [] })
    .mockResolvedValue({ items: [{ id: "late-file" } as never] });
  vi.mocked(api.getWorkflowRunGraph).mockResolvedValue(null as never);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const own = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useWorkflowRun("r"), { wrapper: own });
  await waitFor(() => expect(result.current.run?.status).toBe("running"));
  await waitFor(() => expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(1));
  const now = Date.now();
  act(() => {
    client.setQueryData(qk.workflows.runFiles("r"), { items: [] }, { updatedAt: now - 100 });
    client.setQueryData(qk.workflows.run("r"), run("succeeded"), { updatedAt: now });
    client.setQueryData(
      qk.workflows.runNodes("r"),
      { items: [], total: 0 },
      { updatedAt: now + 100 },
    );
  });
  await waitFor(() => expect(result.current.files).toHaveLength(1));
  expect(api.listWorkflowRunNodes).toHaveBeenCalledTimes(2);
  expect(api.listWorkflowRunFiles).toHaveBeenCalledTimes(2);
});

it("refreshes the paused step after an expectation change and after a refused change", async () => {
  const { result } = renderHook(() => useEditReplyExpectation("run", "node"), { wrapper });
  const body = {
    paused: true,
    review_mailbox: false,
    thread_id: "thread",
    expected_sender: "sender@example.com",
    not_before: "2026-11-06T12:00:00Z",
    deadline: "2026-11-07T12:00:00Z",
    anchor_message_id: null,
  };
  vi.mocked(api.editReplyExpectation).mockResolvedValue({
    ...body,
    provider: "google",
    connection_id: "account",
    authorization_generation: "generation",
  });
  await act(() => result.current.mutateAsync(body));
  expect(api.editReplyExpectation).toHaveBeenCalledWith("run", "node", body);
  vi.mocked(api.editReplyExpectation).mockRejectedValue(new Error("Mailbox access changed"));
  await act(async () => {
    await result.current.mutateAsync(body).catch(() => undefined);
  });
  expect(toast.error).toHaveBeenCalled();
});

it("lets an inline run surface own start feedback while keeping admission errors visible", async () => {
  vi.mocked(api.listWorkflowRuns).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.startWorkflowRun).mockResolvedValue(run("queued"));
  const { result } = renderHook(() => useWorkflowRuns("wf", false, { startFeedback: "inline" }), {
    wrapper,
  });
  await act(() => result.current.start.mutateAsync({ workflow_id: "wf" }));
  expect(toast.success).not.toHaveBeenCalled();
  vi.mocked(api.startWorkflowRun).mockRejectedValue(new Error("admission refused"));
  await act(async () => {
    await result.current.start.mutateAsync({ workflow_id: "wf" }).catch(() => undefined);
  });
  expect(toast.error).toHaveBeenCalled();
});

describe("useReusedOrigins", () => {
  const nodeRow = (stand_in: "reused" | null, ms: number) =>
    ({
      id: "n",
      node_instance_id: "A",
      scope_path: [],
      status: "succeeded",
      stand_in,
      started_at: "2026-12-10T10:00:00Z",
      ended_at: new Date(Date.parse("2026-12-10T10:00:00Z") + ms).toISOString(),
    }) as unknown as import("@/lib/workflows/types").WorkflowNodeRunRead;
  const page = (rows: ReturnType<typeof nodeRow>[]) => ({ items: rows, total: rows.length });

  it("reads nothing for a run that is not a retry", async () => {
    const { result } = renderHook(() => useReusedOrigins(null, ["A"]), { wrapper });
    expect(result.current.size).toBe(0);
    expect(api.listWorkflowRunNodes).not.toHaveBeenCalled();
  });

  it("reads nothing when no step was reused", async () => {
    renderHook(() => useReusedOrigins("r0", []), { wrapper });
    expect(api.listWorkflowRunNodes).not.toHaveBeenCalled();
  });

  it("finds the run that really ran a step, one read of the steps per run on the way", async () => {
    vi.mocked(api.listWorkflowRunNodes).mockImplementation(async (id) =>
      id === "r1" ? page([nodeRow("reused", 5)]) : page([nodeRow(null, 4200)]),
    );
    vi.mocked(api.getWorkflowRun).mockImplementation(
      async (id) => ({ id, retry_of_run_id: id === "r1" ? "r0" : null }) as WorkflowRunRead,
    );
    const { result } = renderHook(() => useReusedOrigins("r1", ["A"]), { wrapper });
    await waitFor(() => expect(result.current.get("A")).toEqual({ runId: "r0", durationMs: 4200 }));
    expect(api.listWorkflowRunNodes).toHaveBeenCalledTimes(2);
    expect(api.getWorkflowRun).toHaveBeenCalledTimes(1);
  });

  it("gives no origin when the chain ends before the step really ran", async () => {
    vi.mocked(api.listWorkflowRunNodes).mockResolvedValue(page([nodeRow("reused", 5)]));
    vi.mocked(api.getWorkflowRun).mockResolvedValue({
      id: "r0",
      retry_of_run_id: null,
    } as WorkflowRunRead);
    const { result } = renderHook(() => useReusedOrigins("r0", ["A"]), { wrapper });
    await waitFor(() => expect(api.getWorkflowRun).toHaveBeenCalled());
    expect(result.current.size).toBe(0);
  });
});
