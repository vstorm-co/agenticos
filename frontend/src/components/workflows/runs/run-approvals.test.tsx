import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowNodeRunRead } from "@/lib/workflows/types";

import { WorkflowRunApprovals } from "./run-approvals";

const state = vi.hoisted(() => ({
  steps: { approvals: [] as { id: string; title: string }[], error: null as Error | null },
  calls: { approvals: [] as { id: string; tool_id: string }[], error: null as Error | null },
  stepsEnabled: undefined as boolean | undefined,
  parkedRuns: [] as readonly string[],
  decideStep: vi.fn(),
  decideCall: vi.fn(),
  decideOptions: undefined as { resumesRun?: boolean } | undefined,
  refetch: vi.fn(),
}));

vi.mock("@/hooks/use-workflow-approvals", () => ({
  useRunWorkflowApprovals: (_runId: string, options: { enabled: boolean }) => {
    state.stepsEnabled = options.enabled;
    return { ...state.steps, isLoading: false, refetch: state.refetch };
  },
  useDecideWorkflowApproval: () => ({ mutate: state.decideStep, isPending: false }),
}));
vi.mock("@/hooks/use-runs", async (original) => ({
  ...(await original<typeof import("@/hooks/use-runs")>()),
  useParkedCalls: (runIds: readonly string[]) => {
    state.parkedRuns = runIds;
    return { ...state.calls, isLoading: false, refetch: state.refetch };
  },
  useDecideApproval: (options?: { resumesRun?: boolean }) => {
    state.decideOptions = options;
    return { mutate: state.decideCall, isPending: false };
  },
}));
vi.mock("@/components/runs/workflow-approvals-card", () => ({
  StepApprovalRow: ({
    approval,
    onDecide,
  }: {
    approval: { title: string };
    onDecide: (approved: boolean) => void;
  }) => (
    <button type="button" onClick={() => onDecide(true)}>
      {approval.title}
    </button>
  ),
}));
vi.mock("@/components/runs/approval-cards", () => ({
  PendingApproval: ({
    approval,
    onDecide,
  }: {
    approval: { tool_id: string };
    onDecide: (approved: boolean) => void;
  }) => (
    <li>
      <button type="button" onClick={() => onDecide(false)}>
        {approval.tool_id}
      </button>
    </li>
  ),
}));

function step(changes: Partial<WorkflowNodeRunRead>): WorkflowNodeRunRead {
  return {
    id: "node-run",
    node_instance_id: "node",
    scope_path: [],
    status: "waiting",
    waiting_reason: null,
    started_at: null,
    ended_at: null,
    attempts: 1,
    cost: 0,
    ...changes,
  } as WorkflowNodeRunRead;
}

function mount(nodes: WorkflowNodeRunRead[]) {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <WorkflowRunApprovals runId="run" nodes={nodes} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  state.steps = { approvals: [], error: null };
  state.calls = { approvals: [], error: null };
});

describe("what a workflow run waits on, on its own page", () => {
  it("lists a step's own approval and decides it there", async () => {
    state.steps.approvals = [{ id: "a1", title: "Send the refund?" }];
    mount([step({ waiting_reason: "approval" })]);

    expect(state.stepsEnabled).toBe(true);
    expect(screen.getByRole("heading", { name: "Waiting on your decision" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Send the refund?" }));
    expect(state.decideStep).toHaveBeenCalledWith(
      expect.objectContaining({ id: "a1", approved: true }),
    );
  });

  it("lists the call an agent step's agent parked on and decides it as the agent's approval", async () => {
    state.calls.approvals = [{ id: "t1", tool_id: "send_email" }];
    mount([step({ waiting_reason: "approval", waiting_agent_run_id: "agent-run" })]);

    expect(state.parkedRuns).toEqual(["agent-run"]);
    // The step wakes on the decision; a resume from the client is refused.
    expect(state.decideOptions).toEqual({ resumesRun: false });
    await userEvent.click(screen.getByRole("button", { name: "send_email" }));
    expect(state.decideCall).toHaveBeenCalledWith(
      { id: "t1", approved: false, note: undefined },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    // The step wakes on its own; the run is read again so it stops reading as waiting.
    const invalidate = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    state.decideCall.mock.calls[0]![1].onSuccess();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["workflows"] });
  });

  it("asks for no step approvals while only a question waits, and shows nothing", () => {
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <WorkflowRunApprovals runId="run" nodes={[step({ waiting_reason: "question" })]} />
      </QueryClientProvider>,
    );

    expect(state.stepsEnabled).toBe(false);
    expect(container).toBeEmptyDOMElement();
  });

  it("says when the approvals could not be read and reads them again", async () => {
    state.steps.error = new Error("down");
    mount([step({ waiting_reason: "approval" })]);

    expect(screen.getByRole("alert")).toHaveTextContent("The approvals could not be loaded.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    // Only the step approvals: with no agent run parked, the calls are not asked for.
    expect(state.refetch).toHaveBeenCalledTimes(1);
  });
});

describe("useParkedCalls", () => {
  it("asks for the given runs' calls only, and nothing for no runs", async () => {
    const { apiClient } = await import("@/lib/api-client");
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({ items: [], total: 0 });
    const { useParkedCalls } =
      await vi.importActual<typeof import("@/hooks/use-runs")>("@/hooks/use-runs");
    const client = new QueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    renderHook(() => useParkedCalls([]), { wrapper });
    renderHook(() => useParkedCalls(["r1", "r2"]), { wrapper });

    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    expect(get).toHaveBeenCalledWith("/approvals", {
      params: [
        ["run_id", "r1"],
        ["run_id", "r2"],
      ],
    });
  });

  it("asks in batches the API accepts and lists every batch's calls", async () => {
    const { apiClient } = await import("@/lib/api-client");
    const get = vi.spyOn(apiClient, "get").mockImplementation(async (_path, options) => ({
      items: (options?.params as [string, string][]).map(([, id]) => ({ id })),
      total: 0,
    }));
    const { useParkedCalls } =
      await vi.importActual<typeof import("@/hooks/use-runs")>("@/hooks/use-runs");
    const client = new QueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const runIds = Array.from({ length: 120 }, (_, index) => `r${index}`);

    const { result } = renderHook(() => useParkedCalls(runIds), { wrapper });

    await waitFor(() => expect(result.current.approvals).toHaveLength(120));
    expect(get).toHaveBeenCalledTimes(3);
    expect(get.mock.calls.map(([, options]) => (options?.params as unknown[]).length)).toEqual([
      50, 50, 20,
    ]);
  });

  it("lists nothing for no runs even when forced to read", async () => {
    const { apiClient } = await import("@/lib/api-client");
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({ items: [{ id: "x" }], total: 1 });
    const { useParkedCalls } =
      await vi.importActual<typeof import("@/hooks/use-runs")>("@/hooks/use-runs");
    const client = new QueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useParkedCalls([]), { wrapper });
    await result.current.refetch();

    expect(get).not.toHaveBeenCalled();
    expect(result.current.approvals).toEqual([]);
  });
});
