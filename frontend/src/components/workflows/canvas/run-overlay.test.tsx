import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { WorkflowNodeRunRead } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import {
  NodeRunOverlayProvider,
  type NodeRunSummary,
  listSize,
  nodeRunState,
  summarizeNodeRuns,
  useIsRunView,
  useNodeRunState,
  useNodeRunSummary,
  useWireRunState,
  wireRunState,
} from "./run-overlay";

function row(overrides: Partial<WorkflowNodeRunRead>): WorkflowNodeRunRead {
  return {
    id: crypto.randomUUID(),
    node_instance_id: "A",
    scope_path: [],
    status: "succeeded",
    waiting_reason: null,
    attempts: 1,
    cost: 0,
    error: null,
    output: null,
    last_attempt_status: null,
    late_output: null,
    started_at: null,
    ended_at: null,
    ...overrides,
  };
}

describe("summarizeNodeRuns stand-ins", () => {
  it("reads a stand-in from the step's own rows, even while the row is running", () => {
    const summary = summarizeNodeRuns([row({ status: "running", stand_in: "reused" })]);
    expect(summary.get("A")?.standIn).toBe("reused");
    expect(summary.get("A")?.status).toBe("running");
  });

  it("needs every own row to have stood in, with the same stand-in", () => {
    const some = summarizeNodeRuns([
      row({ stand_in: "reused" }),
      row({ stand_in: null, scope_path: [{ loop_node_id: "L", index: 1 }] }),
    ]);
    expect(some.get("A")?.standIn).toBeNull();
    const mixed = summarizeNodeRuns([row({ stand_in: "reused" }), row({ stand_in: "pinned" })]);
    expect(mixed.get("A")?.standIn).toBeNull();
    const all = summarizeNodeRuns([row({ stand_in: "pinned" }), row({ stand_in: "pinned" })]);
    expect(all.get("A")?.standIn).toBe("pinned");
  });

  it("never takes a stand-in from a Python call's rows", () => {
    const summary = summarizeNodeRuns([
      row({ status: "running" }),
      row({ status: "running", stand_in: "reused", scope_path: [{ action: "lookup", index: 0 }] }),
    ]);
    expect(summary.get("A")?.standIn).toBeNull();
  });

  it("reads old rows without the field as steps that ran", () => {
    expect(summarizeNodeRuns([row({})]).get("A")?.standIn).toBeNull();
  });

  it("keeps the agent version a step's agent ran at", () => {
    const summary = summarizeNodeRuns([row({ agent_version_number: 4 })]);
    expect(summary.get("A")?.agentVersion).toBe(4);
  });

  it("shows a reused step the time of the run that really ran it, or none", () => {
    const rows = [
      row({
        stand_in: "reused",
        started_at: "2026-12-10T10:00:00Z",
        ended_at: "2026-12-10T10:00:01Z",
      }),
    ];
    expect(summarizeNodeRuns(rows).get("A")?.durationMs).toBe(1000);
    const known = summarizeNodeRuns(rows, new Map([["A", { runId: "r0", durationMs: 4200 }]]));
    expect(known.get("A")?.durationMs).toBe(4200);
    expect(known.get("A")?.reusedFrom).toBe("r0");
    const unknown = summarizeNodeRuns(rows, new Map());
    expect(unknown.get("A")?.durationMs).toBeNull();
    expect(unknown.get("A")?.reusedFrom).toBeNull();
  });

  it("leaves a step that really ran alone when origins are given", () => {
    const rows = [row({ started_at: "2026-12-10T10:00:00Z", ended_at: "2026-12-10T10:00:02Z" })];
    expect(summarizeNodeRuns(rows, new Map()).get("A")?.durationMs).toBe(2000);
  });
});

describe("a stand-in's state", () => {
  const summary = (overrides: Partial<NodeRunSummary>): NodeRunSummary => ({
    status: "succeeded",
    runs: 1,
    succeeded: 1,
    attempts: 1,
    problem: null,
    said: null,
    items: null,
    durationMs: null,
    startedAt: null,
    standIn: null,
    agentVersion: null,
    reusedFrom: null,
    ...overrides,
  });

  it("reads reused or pinned, never running, while the row runs", () => {
    expect(nodeRunState(summary({ status: "running", standIn: "reused" }), true)).toBe("reused");
    expect(nodeRunState(summary({ status: "succeeded", standIn: "pinned" }), false)).toBe("pinned");
  });

  it("reads a stand-in that failed as failed", () => {
    expect(nodeRunState(summary({ status: "failed", standIn: "reused" }), false)).toBe("failed");
  });

  it("reads a step without a stand-in as before", () => {
    expect(nodeRunState(summary({ status: "running" }), true)).toBe("running");
  });

  it("draws the wire after a stand-in as after a done step", () => {
    expect(wireRunState("reused", "done")).toBe("done");
    expect(wireRunState("pinned", "running")).toBe("running");
    expect(wireRunState("done", "reused")).toBe("done");
  });
});

describe("summarizeNodeRuns", () => {
  it("folds a node's iterations into the status a reader has to see first", () => {
    const summary = summarizeNodeRuns([
      row({ status: "succeeded" }),
      row({ status: "failed", attempts: 3, error: { code: "BAD", message: "m" } }),
      row({ status: "skipped" }),
      row({ status: "failed", scope_path: [{ action: "lookup", index: 0 }] }),
      row({ node_instance_id: "B", status: "running" }),
    ]);
    expect(summary.get("A")).toEqual({
      status: "failed",
      runs: 3,
      succeeded: 1,
      attempts: 5,
      problem: { code: "BAD", message: "m" },
      items: null,
      said: null,
      durationMs: null,
      startedAt: null,
      standIn: null,
      agentVersion: null,
      reusedFrom: null,
    });
    expect(summary.get("B")?.status).toBe("running");
  });

  it("shows a running call and gives a child decision priority in either order", () => {
    const parent = row({ status: "waiting" });
    const running = row({
      status: "running",
      scope_path: [{ action: "lookup", index: 0 }],
      started_at: "2026-11-10T10:00:01Z",
    });
    const attention = row({
      status: "needs_attention",
      scope_path: [{ action: "notify", index: 1 }],
    });
    expect(summarizeNodeRuns([parent, running]).get("A")).toMatchObject({
      status: "running",
      startedAt: running.started_at,
      runs: 1,
    });
    expect(summarizeNodeRuns([parent, running, attention]).get("A")?.status).toBe(
      "needs_attention",
    );
    expect(summarizeNodeRuns([parent, attention, running]).get("A")?.status).toBe(
      "needs_attention",
    );
  });

  it("does not create a step summary for a call without its parent row", () => {
    const call = row({ status: "running", scope_path: [{ action: "lookup", index: 0 }] });
    expect(summarizeNodeRuns([call]).size).toBe(0);
  });

  it("surfaces a child that needs a decision without counting its attempts, output, or time", () => {
    const child = row({
      status: "needs_attention",
      scope_path: [{ action: "write", index: 0 }],
      attempts: 5,
      output: { list: [1] },
      started_at: "2026-11-10T10:00:01Z",
      ended_at: "2026-11-10T10:00:04Z",
    });
    const parent = row({
      status: "waiting",
      started_at: "2026-11-10T10:00:00Z",
      ended_at: "2026-11-10T10:00:10Z",
    });
    for (const rows of [
      [child, parent],
      [parent, child],
    ]) {
      expect(summarizeNodeRuns(rows).get("A")).toMatchObject({
        status: "needs_attention",
        runs: 1,
        succeeded: 0,
        attempts: 1,
        durationMs: 10000,
        items: null,
      });
    }
    expect(summarizeNodeRuns([child, { ...parent, status: "cancelled" }]).get("A")?.status).toBe(
      "cancelled",
    );
    expect(summarizeNodeRuns([child, { ...parent, status: "failed" }]).get("A")?.status).toBe(
      "failed",
    );
  });

  it("adds up the items each row handed on, while every row handed on a list", () => {
    const summary = summarizeNodeRuns([
      row({ output: { items: [1, 2] } }),
      row({ output: { items: [3] } }),
      row({ node_instance_id: "B", output: { items: [1] } }),
      row({ node_instance_id: "B", output: { text: "no list" } }),
    ]);
    expect(summary.get("A")?.items).toBe(3);
    expect(summary.get("B")?.items).toBeNull();
  });
});

describe("listSize", () => {
  it("is the length of the one list in an output, and null otherwise", () => {
    expect(listSize({ records: [1, 2, 3], total: 3 })).toBe(3);
    expect(listSize({ a: [1], b: [2] })).toBeNull();
    expect(listSize({ text: "x" })).toBeNull();
    expect(listSize(null)).toBeNull();
  });
});

function Probe({ nodeId }: { nodeId: string }) {
  const summary = useNodeRunSummary(nodeId);
  return <span>{`${useIsRunView()}:${summary?.status ?? "none"}`}</span>;
}

describe("the overlay context", () => {
  it("is absent on the editor's canvas", () => {
    render(<Probe nodeId="A" />);
    expect(screen.getByText("false:none")).toBeTruthy();
  });

  it("answers each node's summary on a run's canvas", () => {
    render(
      <NodeRunOverlayProvider
        value={{ summaries: summarizeNodeRuns([row({})]), live: false, watched: false }}
      >
        <Probe nodeId="A" />
        <Probe nodeId="Z" />
      </NodeRunOverlayProvider>,
    );
    expect(screen.getByText("true:succeeded")).toBeTruthy();
    expect(screen.getByText("true:none")).toBeTruthy();
  });
});

describe("a step's state on a run's canvas", () => {
  const summary = (status: NodeRunSummary["status"]) => ({ status }) as unknown as NodeRunSummary;

  it("reads a step not reached yet as pending, one handed its work as under way", () => {
    expect(nodeRunState(null, true)).toBe("pending");
    expect(nodeRunState(null, false)).toBe("notReached");
    // Reached, and only waiting for the engine to pick it up: under way.
    expect(nodeRunState(summary("pending"), true)).toBe("starting");
    expect(nodeRunState(summary("pending"), false)).toBe("notReached");
  });

  it("names every other status by how it reads", () => {
    expect(
      (
        [
          "running",
          "waiting",
          "succeeded",
          "failed",
          "needs_attention",
          "skipped",
          "cancelled",
        ] as const
      ).map((status) => nodeRunState(summary(status), true)),
    ).toEqual(["running", "waiting", "done", "failed", "attention", "skipped", "notReached"]);
  });

  it("reads a step switched off as so, whatever its row says", () => {
    expect(nodeRunState(null, true, true)).toBe("switchedOff");
    expect(nodeRunState(summary("pending"), true, true)).toBe("switchedOff");
    expect(nodeRunState(summary("succeeded"), false, true)).toBe("switchedOff");
  });

  it("draws a wire by the step it leads into, once the step before has done its part", () => {
    expect(wireRunState("done", "running")).toBe("running");
    expect(wireRunState("done", "starting")).toBe("running");
    expect(wireRunState("done", "done")).toBe("done");
    expect(wireRunState("done", "waiting")).toBe("done");
    expect(wireRunState("done", "pending")).toBe("pending");
    expect(wireRunState("done", "failed")).toBe("failed");
    expect(wireRunState("done", "attention")).toBe("failed");
    expect(wireRunState("running", "pending")).toBe("pending");
    // Down a branch the run never took, or past where it stopped.
    expect(wireRunState("done", "skipped")).toBe("faded");
    expect(wireRunState("failed", "notReached")).toBe("faded");
    expect(wireRunState("skipped", "skipped")).toBe("faded");
  });

  it("follows the step a failure was routed to, and fades where it was never reached", () => {
    // A step whose policy routes its error ends failed and hands on through its error port.
    expect(wireRunState("failed", "starting")).toBe("running");
    expect(wireRunState("failed", "running")).toBe("running");
    expect(wireRunState("failed", "done")).toBe("done");
    expect(wireRunState("failed", "failed")).toBe("failed");
    // Not reached yet while the run goes on; never reached once it ended.
    expect(wireRunState("failed", "pending")).toBe("pending");
    expect(wireRunState("failed", "notReached")).toBe("faded");
  });

  it("keeps when the row running now started, for its timer", () => {
    const start = "2026-10-19T10:00:00Z";
    expect(
      summarizeNodeRuns([row({ status: "running", started_at: start })]).get("A")?.startedAt,
    ).toBe(start);
    const loop = summarizeNodeRuns([row({}), row({ status: "running", started_at: start })]);
    expect(loop.get("A")?.startedAt).toBe(start);
    expect(summarizeNodeRuns([row({ started_at: start })]).get("A")?.startedAt).toBeNull();
  });

  it("sums how long a step's rows took", () => {
    const timed = (start: string, end: string | null) =>
      row({
        started_at: `2026-10-19T10:00:${start}Z`,
        ended_at: end && `2026-10-19T10:00:${end}Z`,
      });
    expect(summarizeNodeRuns([timed("00", "02")]).get("A")?.durationMs).toBe(2000);
    expect(summarizeNodeRuns([timed("00", "02"), timed("05", "06")]).get("A")?.durationMs).toBe(
      3000,
    );
    expect(summarizeNodeRuns([timed("00", null)]).get("A")?.durationMs).toBeNull();
    // Rows with no ends add up to unknown, not to nothing.
    expect(
      summarizeNodeRuns([timed("00", null), timed("01", null)]).get("A")?.durationMs,
    ).toBeNull();
    expect(summarizeNodeRuns([timed("00", null), timed("01", "03")]).get("A")?.durationMs).toBe(
      2000,
    );
    const later = summarizeNodeRuns([timed("00", "02"), timed("05", null)]);
    expect(later.get("A")?.durationMs).toBe(2000);
  });

  it("answers a step's and a wire's state only on a run's canvas", () => {
    function States() {
      const step = useNodeRunState("A");
      const wire = useWireRunState("A", "Z");
      return <span>{`${step?.state ?? "none"}:${wire ?? "none"}:${step?.watched ?? "-"}`}</span>;
    }
    const { unmount } = render(<States />);
    expect(screen.getByText("none:none:-")).toBeTruthy();
    unmount();
    render(
      <NodeRunOverlayProvider
        value={{ summaries: summarizeNodeRuns([row({})]), live: true, watched: true }}
      >
        <States />
      </NodeRunOverlayProvider>,
    );
    expect(screen.getByText("done:pending:true")).toBeTruthy();
  });

  it("reads a step switched off in the run's graph as so", () => {
    const before = useWorkflowEditorStore.getState().graph;
    useWorkflowEditorStore.setState({
      graph: {
        entry_node_id: "A",
        nodes: [
          {
            id: "A",
            definition_id: "t",
            definition_version: 1,
            config: {},
            layout: { x: 0, y: 0 },
            disabled: true,
          },
        ],
        edges: [],
        bindings: [],
        scopes: [],
      },
    });
    function State() {
      return (
        <span>{`${useNodeRunState("A")?.state ?? "none"}:${useWireRunState("Z", "A") ?? "none"}`}</span>
      );
    }
    // A run that ended down another branch: Z done, A never reached.
    render(
      <NodeRunOverlayProvider
        value={{
          summaries: summarizeNodeRuns([row({ node_instance_id: "Z" })]),
          live: false,
          watched: false,
        }}
      >
        <State />
      </NodeRunOverlayProvider>,
    );
    // The card says what A is; the wire into it says the run never went there.
    expect(screen.getByText("switchedOff:faded")).toBeTruthy();
    useWorkflowEditorStore.setState({ graph: before });
  });
});

describe("a hidden step", () => {
  it("shows no state, no summary and no wire, while its neighbours keep theirs", () => {
    function Look() {
      return (
        <span>
          {[
            useNodeRunState("A")?.state ?? "none",
            useNodeRunSummary("A")?.status ?? "none",
            useWireRunState("A", "B") ?? "none",
            useWireRunState("B", "C") ?? "none",
            useNodeRunState("B")?.state ?? "none",
          ].join(":")}
        </span>
      );
    }
    render(
      <NodeRunOverlayProvider
        value={{
          summaries: summarizeNodeRuns([
            row({ node_instance_id: "A" }),
            row({ node_instance_id: "B" }),
          ]),
          live: false,
          watched: true,
          hidden: new Set(["A"]),
        }}
      >
        <Look />
      </NodeRunOverlayProvider>,
    );

    expect(screen.getByText("none:none:none:faded:done")).toBeTruthy();
  });
});
