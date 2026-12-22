import { describe, expect, it } from "vitest";

import { WORKFLOW_RUN_MAX_INPUT_BYTES, continuePoint, draftChanges } from "./continue-run";
import { MAX_PINNED_BYTES } from "./step-data";
import type { Binding, NodeInstance, WorkflowGraph, WorkflowNodeRunRead } from "./types";

function node(id: string, extra: Partial<NodeInstance> = {}): NodeInstance {
  return {
    id,
    definition_id: "data.map",
    definition_version: 1,
    config: {},
    layout: { x: 0, y: 0 },
    ...extra,
  };
}

function bind(target: string, source: string): Binding {
  return {
    target_node_id: target,
    target_field: "source",
    source: { kind: "node_output", node_id: source, port: "out", field_path: ["values"] },
  };
}

function line(...ids: string[]): WorkflowGraph {
  return {
    entry_node_id: ids[0] as string,
    nodes: ids.map((id, index) => node(id, index === 0 ? { definition_id: "core.input" } : {})),
    edges: ids.slice(1).map((id, index) => ({
      id: `e${index}`,
      source_node_id: ids[index] as string,
      source_port: "out",
      target_node_id: id,
      target_port: "in",
    })),
    bindings: ids.slice(1).map((id, index) => bind(id, ids[index] as string)),
    scopes: [],
  };
}

function row(
  nodeId: string,
  status: WorkflowNodeRunRead["status"],
  extra: Partial<WorkflowNodeRunRead> = {},
): WorkflowNodeRunRead {
  return {
    id: `row-${nodeId}`,
    node_instance_id: nodeId,
    scope_path: [],
    status,
    waiting_reason: null,
    attempts: 1,
    cost: 0,
    error: null,
    output: status === "succeeded" ? { out: nodeId } : null,
    last_attempt_status: null,
    late_output: null,
    started_at: null,
    ended_at: null,
    ...extra,
  };
}

const kindOf = (definitionId: string) =>
  definitionId.startsWith("control.") ? "control" : "action";

const ENTRY_ROW = row("a", "succeeded", { output: { payload: { name: "Ada" } } });

describe("continuePoint", () => {
  it("continues from the failed step with what the steps before it output", () => {
    const graph = line("a", "b", "c", "d");
    const rows = [ENTRY_ROW, row("b", "succeeded"), row("c", "failed")];

    expect(continuePoint({ graph, runGraph: graph, rows, kindOf })).toEqual({
      nodeId: "c",
      entryId: "a",
      outputs: {
        a: { payload: { name: "Ada" } },
        b: { out: "b" },
      },
      input: { name: "Ada" },
    });
  });

  it("starts at the loop when a step inside its body failed", () => {
    const graph: WorkflowGraph = {
      ...line("a", "loop", "z"),
      nodes: [
        node("a", { definition_id: "core.input" }),
        node("loop", { definition_id: "control.foreach" }),
        node("item", { scope_id: "loop" }),
        node("z"),
      ],
      scopes: [{ scope_node_id: "loop", body_node_ids: ["item"] }] as WorkflowGraph["scopes"],
    };
    const rows = [
      ENTRY_ROW,
      row("loop", "running"),
      row("item", "failed", { scope_path: [{ loop_node_id: "loop", index: 2 }] }),
    ];

    const point = continuePoint({ graph, runGraph: graph, rows, kindOf });

    expect(point?.nodeId).toBe("loop");
    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("ignores a Python script's call rows and finds the step that failed", () => {
    const graph = line("a", "b", "c");
    const rows = [
      ENTRY_ROW,
      row("b", "failed", { scope_path: [{ action: "lookup", index: 0 }] }),
      row("c", "failed"),
      row("b", "succeeded"),
    ];

    expect(continuePoint({ graph, runGraph: graph, rows, kindOf })?.nodeId).toBe("c");
  });

  it("leaves out a step with no output, one that stood in as pinned and a disabled one", () => {
    const graph = line("a", "b", "c", "d", "e");
    const runGraph: WorkflowGraph = {
      ...graph,
      nodes: graph.nodes.map((n) => (n.id === "c" ? { ...n, disabled: true } : n)),
    };
    const rows = [
      ENTRY_ROW,
      row("b", "succeeded", { stand_in: "pinned" }),
      row("c", "succeeded"),
      row("d", "succeeded", { output: null }),
      row("e", "failed"),
    ];

    const point = continuePoint({ graph, runGraph, rows, kindOf });

    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("leaves out a step edited since the run and everything after it", () => {
    const graph = line("a", "b", "c", "d");
    const edited: WorkflowGraph = {
      ...graph,
      nodes: graph.nodes.map((n) => (n.id === "b" ? { ...n, config: { changed: true } } : n)),
    };
    const rows = [ENTRY_ROW, row("b", "succeeded"), row("c", "succeeded"), row("d", "failed")];

    const point = continuePoint({
      graph: edited,
      runGraph: graph,
      rows,
      kindOf,
    });

    expect(point?.nodeId).toBe("d");
    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("leaves out what follows a loop whose body was edited since the run", () => {
    const runGraph: WorkflowGraph = {
      ...line("a", "loop", "c", "d"),
      nodes: [
        node("a", { definition_id: "core.input" }),
        node("loop", { definition_id: "control.foreach" }),
        node("item", { scope_id: "loop" }),
        node("c"),
        node("d"),
      ],
      scopes: [{ scope_node_id: "loop", body_node_ids: ["item"] }] as WorkflowGraph["scopes"],
    };
    const graph: WorkflowGraph = {
      ...runGraph,
      nodes: runGraph.nodes.map((n) => (n.id === "item" ? { ...n, config: { changed: true } } : n)),
    };
    const rows = [
      ENTRY_ROW,
      row("loop", "succeeded"),
      row("item", "succeeded", { scope_path: [{ loop_node_id: "loop", index: 0 }] }),
      row("c", "succeeded"),
      row("d", "failed"),
    ];

    const point = continuePoint({ graph, runGraph, rows, kindOf });

    expect(point?.nodeId).toBe("d");
    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("leaves out what follows a step added since the run", () => {
    const runGraph = line("a", "c", "d");
    const graph = line("a", "b", "c", "d");
    const rows = [ENTRY_ROW, row("c", "succeeded"), row("d", "failed")];

    const point = continuePoint({ graph, runGraph, rows, kindOf });

    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("leaves out control steps", () => {
    const graph: WorkflowGraph = {
      ...line("a", "b", "c"),
      nodes: [
        node("a", { definition_id: "core.input" }),
        node("b", { definition_id: "control.foreach" }),
        node("c"),
      ],
    };
    const rows = [ENTRY_ROW, row("b", "succeeded"), row("c", "failed")];

    const point = continuePoint({ graph, runGraph: graph, rows, kindOf });

    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("is null when the failed step was deleted since", () => {
    const run = line("a", "b", "c");
    const graph = line("a", "b");
    const rows = [ENTRY_ROW, row("b", "succeeded"), row("c", "failed")];

    expect(continuePoint({ graph, runGraph: run, rows, kindOf })).toBeNull();
  });

  it("is null when the run's trigger is gone from the draft", () => {
    const run = line("a", "b");
    const graph = line("x", "b");
    const rows = [ENTRY_ROW, row("b", "failed")];

    expect(continuePoint({ graph, runGraph: run, rows, kindOf })).toBeNull();
  });

  it("is null unless every failed step is the chosen one or comes after it", () => {
    const graph: WorkflowGraph = {
      ...line("a", "b", "c"),
      edges: [
        {
          id: "e1",
          source_node_id: "a",
          source_port: "out",
          target_node_id: "b",
          target_port: "in",
        },
        {
          id: "e2",
          source_node_id: "a",
          source_port: "out",
          target_node_id: "c",
          target_port: "in",
        },
      ],
    };
    const rows = [ENTRY_ROW, row("b", "failed"), row("c", "failed")];

    expect(continuePoint({ graph, runGraph: graph, rows, kindOf })).toBeNull();
  });

  it("leaves out an output too large to pin, so that step runs again", () => {
    const graph = line("a", "b", "c", "d");
    const big = { text: "x".repeat(MAX_PINNED_BYTES + 1) };
    const rows = [ENTRY_ROW, row("b", "succeeded", { output: big }), row("c", "failed")];

    const point = continuePoint({ graph, runGraph: graph, rows, kindOf });

    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });

  it("stops handing on outputs once they would pass the request budget", () => {
    const ids = ["a", "b", "c", "d", "e", "f", "g", "h", "i"];
    const graph = line(...ids);
    const piece = { text: "x".repeat(MAX_PINNED_BYTES - 100) };
    const rows = [
      ENTRY_ROW,
      ...ids.slice(1, 7).map((id) => row(id, "succeeded", { output: piece })),
      row("h", "failed"),
    ];

    const point = continuePoint({ graph, runGraph: graph, rows, kindOf });

    const handed = Object.keys(point?.outputs ?? {});
    expect(handed.length).toBeGreaterThan(1);
    expect(handed.length).toBeLessThan(7);
    expect(handed[0]).toBe("a");
    const total = JSON.stringify(Object.values(point?.outputs ?? {})).length;
    expect(total).toBeLessThanOrEqual(WORKFLOW_RUN_MAX_INPUT_BYTES);
  });

  it("is null when the failed step is the entry itself", () => {
    const graph = line("a", "b");

    expect(
      continuePoint({
        graph,
        runGraph: graph,
        rows: [row("a", "failed")],
        kindOf,
      }),
    ).toBeNull();
  });

  it("is null when nothing failed", () => {
    const graph = line("a", "b");

    expect(continuePoint({ graph, runGraph: graph, rows: [ENTRY_ROW], kindOf })).toBeNull();
  });

  it("is null when the run's input holds a file", () => {
    const graph = line("a", "b");
    const rows = [
      row("a", "succeeded", {
        output: { payload: { doc: { kind: "file", file_id: "f1" } } },
      }),
      row("b", "failed"),
    ];

    expect(continuePoint({ graph, runGraph: graph, rows, kindOf })).toBeNull();
  });
});

describe("continuePoint with data pinned since the run", () => {
  const withPin = (id: string, pin: Record<string, unknown>) => {
    const graph = line("a", "b", "c", "d");
    return {
      ...graph,
      nodes: graph.nodes.map((n) => (n.id === id ? { ...n, pinned_output: pin } : n)),
    };
  };
  const rows = [ENTRY_ROW, row("b", "succeeded"), row("c", "failed")];

  it("runs again what follows a trigger whose kept input is not the run's", () => {
    const graph = withPin("a", { payload: { name: "Grace" }, triggered_by: "console" });
    const point = continuePoint({ graph, runGraph: line("a", "b", "c", "d"), rows, kindOf });
    expect(point?.outputs).toEqual({});
  });

  it("hands on as before when the kept input is the run's own", () => {
    const graph = withPin("a", { payload: { name: "Ada" }, triggered_by: "console" });
    const point = continuePoint({ graph, runGraph: line("a", "b", "c", "d"), rows, kindOf });
    expect(Object.keys(point?.outputs ?? {})).toEqual(["a", "b"]);
  });

  it("reads a pin of the same data in another key order as what the step gave", () => {
    const graph = withPin("b", { tags: ["x", "y"], out: "b" });
    const ran = [ENTRY_ROW, row("b", "succeeded", { output: { out: "b", tags: ["x", "y"] } })];
    const point = continuePoint({
      graph,
      runGraph: line("a", "b", "c", "d"),
      rows: [...ran, row("c", "failed")],
      kindOf,
    });
    expect(Object.keys(point?.outputs ?? {})).toEqual(["a", "b"]);
  });

  it("runs again what follows a step pinned with other data than it gave", () => {
    const graph = withPin("b", { out: "else" });
    const point = continuePoint({ graph, runGraph: line("a", "b", "c", "d"), rows, kindOf });
    expect(Object.keys(point?.outputs ?? {})).toEqual(["a"]);
  });
});

describe("draftChanges", () => {
  it("names the steps whose settings, bindings or switch differ, never a pin", () => {
    const run = line("a", "b", "c", "d");
    const draft: WorkflowGraph = {
      ...run,
      nodes: run.nodes.map((n) =>
        n.id === "b"
          ? { ...n, config: { x: 1 } }
          : n.id === "c"
            ? { ...n, disabled: true }
            : n.id === "d"
              ? { ...n, pinned_output: { out: 1 } }
              : n,
      ),
    };
    expect(draftChanges(run, draft).changed).toEqual(new Set(["b", "c"]));

    const rebound: WorkflowGraph = { ...run, bindings: [bind("b", "a"), bind("c", "a")] };
    expect(draftChanges(run, rebound).changed).toEqual(new Set(["c", "d"]));
  });

  it("keeps the others, and an undone edit is no change", () => {
    const run = line("a", "b", "c");
    const edited: WorkflowGraph = {
      ...run,
      nodes: run.nodes.map((n) => (n.id === "b" ? { ...n, config: { x: 1 } } : n)),
    };
    expect(draftChanges(run, edited).changed).toEqual(new Set(["b"]));
    expect(draftChanges(run, run).changed.size).toBe(0);
  });

  it("is not moved by a layout, a label, key order or empty values", () => {
    const run = line("a", "b");
    const moved: WorkflowGraph = {
      ...run,
      nodes: run.nodes.map((n) => ({
        ...n,
        layout: { x: 90, y: 40 },
        label: "Named",
        config: { z: 1, y: null },
        pinned_output: null,
        disabled: false,
      })),
    };
    const was: WorkflowGraph = {
      ...run,
      nodes: run.nodes.map((n) => ({ ...n, config: { y: undefined, z: 1 } })),
    };

    const drift = draftChanges(was, moved);

    expect(drift.changed.size).toBe(0);
    expect(drift.added.size).toBe(0);
    expect(drift.removed).toBe(false);
  });

  it("ignores the pin on a step the run handed known data to, and reports added and removed steps", () => {
    const run: WorkflowGraph = {
      ...line("a", "b"),
      nodes: [
        node("a", { definition_id: "core.input", pinned_output: { payload: {} } }),
        node("b"),
      ],
    };
    const draft: WorkflowGraph = {
      ...line("a", "n"),
      nodes: [node("a", { definition_id: "core.input" }), node("n")],
    };

    const drift = draftChanges(run, draft);

    expect(drift.changed.size).toBe(0);
    expect(drift.added).toEqual(new Set(["n"]));
    expect(drift.removed).toBe(true);
  });
});
