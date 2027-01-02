import { fireEvent, render } from "@testing-library/react";
import { Position } from "@xyflow/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { WorkflowEdge } from "./workflow-edge";
import type { WorkflowEdgeData } from "./graph-adapter";
import { NodeRunOverlayProvider, type NodeRunSummary } from "./run-overlay";

/** Render the custom edge inside an `<svg>`, the layer `@xyflow/react` gives it. */
function renderEdge(data: WorkflowEdgeData | undefined, selected = false) {
  return render(
    <svg>
      <WorkflowEdge
        id="e1"
        source="a"
        target="b"
        sourceX={0}
        sourceY={0}
        targetX={100}
        targetY={100}
        sourcePosition={Position.Right}
        targetPosition={Position.Left}
        selected={selected}
        data={data}
      />
    </svg>,
  );
}

describe("WorkflowEdge", () => {
  it("strokes a data edge and draws no label", () => {
    const { container, queryByText } = renderEdge({ variant: "data", label: null });
    const path = container.querySelector("path");
    expect(path?.getAttribute("class")).toContain("stroke-muted-foreground");
    expect(queryByText("Then")).toBeNull();
  });

  it("strokes an error edge distinctly", () => {
    const { container } = renderEdge({ variant: "error", label: null });
    expect(container.querySelector("path")?.getAttribute("class")).toContain("stroke-destructive");
  });

  it("labels a branch edge on the wire, in the same muted line as any other", () => {
    const { container, getByText } = renderEdge({ variant: "branch", label: "Then" });
    expect(container.querySelector("path")?.getAttribute("class")).toContain(
      "stroke-muted-foreground",
    );
    expect(getByText("Then")).toBeTruthy();
  });

  it("runs at right angles with rounded corners, into an arrowhead at the step", () => {
    const { container } = renderEdge({ variant: "data", label: null });
    const d = container.querySelector("path")?.getAttribute("d") ?? "";
    // A smooth-step path: straight runs joined by quadratic corners, never a bezier's C.
    expect(d).toContain("Q");
    expect(d).not.toContain("C");
    const arrow = container.querySelector("[data-edge-arrow]");
    expect(arrow?.getAttribute("transform")).toBe("translate(100, 100) rotate(0)");
    expect(arrow?.getAttribute("class")).toContain("fill-muted-foreground");
  });

  it("colours the arrowhead with its wire: red from an error port", () => {
    const { container } = renderEdge({ variant: "error", label: null });
    expect(container.querySelector("[data-edge-arrow]")?.getAttribute("class")).toContain(
      "fill-destructive",
    );
  });

  it("says on a run's canvas how many items the step before handed on", () => {
    const summary = (items: number | null): NodeRunSummary => ({
      status: "succeeded",
      runs: 1,
      succeeded: 1,
      attempts: 1,
      problem: null,
      said: null,
      items,
      durationMs: null,
      startedAt: null,
      standIn: null,
      agentVersion: null,
      reusedFrom: null,
    });
    const onRun = (items: number | null, label: string | null) =>
      render(
        <NodeRunOverlayProvider
          value={{ summaries: new Map([["a", summary(items)]]), live: false, watched: false }}
        >
          <svg>
            <WorkflowEdge
              id="e1"
              source="a"
              target="b"
              sourceX={0}
              sourceY={0}
              targetX={100}
              targetY={100}
              sourcePosition={Position.Right}
              targetPosition={Position.Left}
              data={{ variant: label === null ? "data" : "branch", label }}
            />
          </svg>
        </NodeRunOverlayProvider>,
      );
    expect(onRun(3, null).getByText("3 items")).toBeTruthy();
    expect(onRun(1, "Then").getByText("Then · 1 item")).toBeTruthy();
    expect(onRun(null, null).container.querySelector("text")).toBeNull();
  });

  it("falls back to a data edge when no variant rides along", () => {
    const { container } = renderEdge(undefined);
    expect(container.querySelector("path")?.getAttribute("class")).toContain(
      "stroke-muted-foreground",
    );
  });

  describe("a wire out of an If", () => {
    const wireOut = (condition: unknown, port: string, gap = 400) => {
      useWorkflowEditorStore.getState().teardown();
      useWorkflowEditorStore.getState().seedGraph({
        entry_node_id: "a",
        nodes: [
          {
            id: "a",
            definition_id: "logic.if",
            definition_version: 1,
            config: { condition },
            layout: { x: 0, y: 0 },
          },
        ],
        edges: [],
        bindings: [],
        scopes: [],
      });
      const { container, unmount } = render(
        <svg>
          <WorkflowEdge
            id="e1"
            source="a"
            sourceHandleId={port}
            target="b"
            sourceX={0}
            sourceY={0}
            targetX={gap}
            targetY={100}
            sourcePosition={Position.Right}
            targetPosition={Position.Left}
            data={{ variant: "branch", label: port }}
          />
        </svg>,
      );
      const said = [
        container.querySelector("text")?.textContent,
        container.querySelector("title")?.textContent,
      ];
      unmount();
      return said;
    };

    it("says when it is taken, the way a person would", () => {
      expect(wireOut("value.amount > `5000`", "true")).toEqual(["over 5000", undefined]);
      expect(wireOut("value.amount > `5000`", "false")).toEqual(["otherwise", undefined]);
      expect(wireOut("value.stage == 'Won'", "true")).toEqual(["stage = Won", undefined]);
    });

    it("cuts a long condition to the gap, and keeps all of it for a hover", () => {
      const both = "value.score >= `80` && value.stage == 'Won'";
      expect(wireOut(both, "true", 112)).toEqual(["score ≥ 80 a…", "score ≥ 80 and stage = Won"]);
    });

    it("keeps the port's name where no builder wrote the condition", () => {
      expect(wireOut("length(value.tags) > `2`", "true")[0]).toBe("true");
      expect(wireOut(undefined, "false")[0]).toBe("false");
    });
  });

  it("grows a plus under the pointer on a canvas that can be edited", () => {
    const { container } = renderEdge({ variant: "data", label: null, editable: true });
    const plus = container.querySelector('[aria-label="Add a step in this connection"]');
    expect(plus).toHaveAttribute("tabindex", "-1");
    expect(plus?.getAttribute("class")).toContain("group-hover/wire:opacity-100");
    fireEvent.click(plus as Element);
    expect(useWorkflowEditorStore.getState().splitEdgeId).toBe("e1");
  });

  describe("deleting the connection", () => {
    const store = useWorkflowEditorStore;

    beforeEach(() => {
      store.getState().teardown();
      store.getState().seedGraph({
        entry_node_id: "a",
        nodes: ["a", "b"].map((id) => ({
          id,
          definition_id: "debug.echo",
          definition_version: 1,
          config: {},
          layout: { x: 0, y: 0 },
        })),
        edges: [
          {
            id: "e1",
            source_node_id: "a",
            source_port: "out",
            target_node_id: "b",
            target_port: "in",
          },
        ],
        bindings: [],
        scopes: [],
      });
    });

    it("offers no delete button until the edge is selected", () => {
      const { queryByRole, container } = renderEdge({ variant: "data", label: null });
      expect(queryByRole("button", { name: "Delete connection" })).toBeNull();
      expect(container.querySelector("path")?.getAttribute("style") ?? "").not.toContain("3");
    });

    it("draws a selected edge heavier and puts a delete button on it", () => {
      const { getByRole, container } = renderEdge({ variant: "data", label: null }, true);
      expect(getByRole("button", { name: "Delete connection" })).toBeTruthy();
      const wire = container.querySelector("path")?.getAttribute("class");
      expect(wire).toContain("stroke-primary");
      expect(wire).toContain("[stroke-width:2]");
      expect(container.querySelector("[data-edge-arrow]")?.getAttribute("class")).toContain(
        "fill-primary",
      );
    });

    it("removes the edge from the graph when the button is clicked", () => {
      const { getByRole } = renderEdge({ variant: "data", label: null }, true);
      fireEvent.click(getByRole("button", { name: "Delete connection" }));
      expect(store.getState().graph?.edges).toEqual([]);
    });

    it.each(["Enter", " "])("removes the edge on %j from the keyboard", (key) => {
      const { getByRole } = renderEdge({ variant: "data", label: null }, true);
      fireEvent.keyDown(getByRole("button", { name: "Delete connection" }), { key });
      expect(store.getState().graph?.edges).toEqual([]);
    });

    it("hands focus back to the canvas region once the edge is gone", () => {
      const region = document.createElement("div");
      region.tabIndex = -1;
      region.setAttribute("data-workflow-region", "canvas");
      document.body.appendChild(region);
      const view = render(
        <svg>
          <WorkflowEdge
            id="e1"
            source="a"
            target="b"
            sourceX={0}
            sourceY={0}
            targetX={100}
            targetY={100}
            sourcePosition={Position.Right}
            targetPosition={Position.Left}
            selected
            data={{ variant: "data", label: null }}
          />
        </svg>,
        { container: region.appendChild(document.createElement("div")) },
      );
      fireEvent.click(view.getByRole("button", { name: "Delete connection" }));
      expect(document.activeElement).toBe(region);
      view.unmount();
      region.remove();
    });

    it("ignores other keys", () => {
      const { getByRole } = renderEdge({ variant: "data", label: null }, true);
      fireEvent.keyDown(getByRole("button", { name: "Delete connection" }), { key: "a" });
      expect(store.getState().graph?.edges).toHaveLength(1);
    });

    it("moves the button below a branch label so the two do not overlap", () => {
      const plain = renderEdge({ variant: "data", label: null }, true);
      const plainAt = plain
        .getByRole("button", { name: "Delete connection" })
        .getAttribute("transform");
      plain.unmount();
      const branch = renderEdge({ variant: "branch", label: "Then" }, true);
      expect(
        branch.getByRole("button", { name: "Delete connection" }).getAttribute("transform"),
      ).not.toBe(plainAt);
    });
  });

  it("opens the step picker to put a step into a selected connection", () => {
    const edge = renderEdge({ variant: "data", label: null }, true);
    fireEvent.keyDown(edge.getByRole("button", { name: "Add a step in this connection" }), {
      key: "Enter",
    });
    expect(useWorkflowEditorStore.getState().splitEdgeId).not.toBeNull();
    expect(useWorkflowEditorStore.getState().overlay).toBe("picker");
    useWorkflowEditorStore.getState().setOverlay(null);
    expect(useWorkflowEditorStore.getState().splitEdgeId).toBeNull();

    fireEvent.click(edge.getByRole("button", { name: "Add a step in this connection" }));
    expect(useWorkflowEditorStore.getState().overlay).toBe("picker");
    fireEvent.keyDown(edge.getByRole("button", { name: "Add a step in this connection" }), {
      key: "a",
    });
  });
});

describe("a wire on a run's canvas", () => {
  const summary = (status: NodeRunSummary["status"]): NodeRunSummary => ({
    status,
    runs: 1,
    succeeded: status === "succeeded" ? 1 : 0,
    attempts: 1,
    problem: null,
    said: null,
    items: null,
    durationMs: null,
    startedAt: null,
    standIn: null,
    agentVersion: null,
    reusedFrom: null,
  });
  const wire = (into: NodeRunSummary["status"] | null, live = true, watched = true) => {
    const summaries = new Map([["a", summary("succeeded")]]);
    if (into !== null) summaries.set("b", summary(into));
    const { container } = render(
      <NodeRunOverlayProvider value={{ summaries, live, watched }}>
        <svg>
          <WorkflowEdge
            id="e1"
            source="a"
            target="b"
            sourceX={0}
            sourceY={0}
            targetX={100}
            targetY={100}
            sourcePosition={Position.Right}
            targetPosition={Position.Left}
            data={{ variant: "data", label: null }}
          />
        </svg>
      </NodeRunOverlayProvider>,
    );
    expect(container.querySelector("[data-run-packet]") !== null).toBe(
      ((into === "running" && live) || into === "succeeded") && watched,
    );
    return container.querySelector("path")?.getAttribute("class") ?? "";
  };

  it("moves green into the step running, solid green along the path taken", () => {
    expect(wire("running")).toContain("stroke-success/35");
    wire("running", true, false);
    wire("running", false, false);
    wire("succeeded", false, false);
    expect(wire("running")).toContain("stroke-success");
    expect(wire("succeeded")).toContain("stroke-success");
    expect(wire("succeeded")).not.toContain("run-flow");
  });

  it("waits faint and dashed, turns red into a failure, and fades down a branch not taken", () => {
    expect(wire(null)).toContain("stroke-muted-foreground/45");
    expect(wire("failed")).toContain("stroke-destructive");
    // Faded, yet still drawn: a connection the run did not take.
    expect(wire("skipped")).toContain("opacity-70");
    expect(wire("skipped")).toContain("stroke-muted-foreground");
    // A run that ended before the step: faded, not waiting.
    expect(wire(null, false)).toContain("opacity-70");
  });

  it("marks every width important, or xyflow's unlayered stroke-width wins over it", () => {
    for (const into of [null, "running", "succeeded", "failed", "skipped"] as const) {
      const widths = wire(into)
        .split(" ")
        .filter((name) => name.includes("stroke-width"));
      expect(widths).toHaveLength(1);
      expect(widths[0]).toMatch(/^!\[stroke-width:/);
    }
  });
});
