import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { ContextMenu, ContextMenuTrigger } from "@/components/ui";
import { makeDefinition, port } from "@/components/workflows/validation/fixtures";
import type { NodeInstance } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { CanvasContextMenu } from "./canvas-context-menu";

const store = useWorkflowEditorStore;
const CATALOG = [
  makeDefinition({
    id: "http.request",
    name: "HTTP",
    ports: [port("in", "input", null), port("out", "output", null)],
  }),
  makeDefinition({
    id: "loop.item",
    name: "Loop item",
    kind: "control",
    ports: [port("out", "output", null)],
    loop_body_only: true,
  }),
];

function step(id: string, layout: NodeInstance["layout"]): NodeInstance {
  return { id, definition_id: "http.request", definition_version: 1, config: {}, layout };
}

async function openMenu(nodeId: string) {
  render(
    <ContextMenu>
      <ContextMenuTrigger>
        <span>card</span>
      </ContextMenuTrigger>
      <CanvasContextMenu nodeId={nodeId} catalog={CATALOG} />
    </ContextMenu>,
  );
  fireEvent.contextMenu(screen.getByText("card"));
  await screen.findByText("Open settings");
}

beforeEach(() => {
  store.getState().teardown();
  store.getState().seedGraph({
    entry_node_id: "a",
    nodes: [
      step("a", { x: 0, y: 0, width: 320, height: 180 }),
      step("b", { x: 0, y: 0 }),
      step("c", { x: 0, y: 0, height: 150 }),
    ],
    edges: [],
    bindings: [],
    scopes: [],
  });
});

afterEach(cleanup);

describe("a step's right-click menu", () => {
  it("puts a resized step back to its default size, leaving where it stands", async () => {
    await openMenu("a");

    await userEvent.click(screen.getByText("Reset size"));

    expect(store.getState().graph?.nodes[0]?.layout).toEqual({ x: 0, y: 0 });
  });

  it("offers it for a step resized in one direction only", async () => {
    await openMenu("c");
    expect(screen.getByText("Reset size")).toBeInTheDocument();
  });

  it("does not offer it for a step that was never resized", async () => {
    await openMenu("b");
    expect(screen.queryByText("Reset size")).not.toBeInTheDocument();
  });
});

describe("the right-click menu of a loop's item or result step", () => {
  it("offers neither deleting nor duplicating it: it goes only with its loop", async () => {
    store.getState().seedGraph({
      entry_node_id: "loop",
      nodes: [
        {
          id: "item",
          definition_id: "loop.item",
          definition_version: 1,
          config: {},
          layout: { x: 0, y: 0 },
          scope_id: "loop",
        },
      ],
      edges: [],
      bindings: [],
      scopes: [],
    });
    await openMenu("item");
    expect(screen.queryByText("Delete step")).toBeNull();
    expect(screen.queryByText("Duplicate")).toBeNull();
  });

  it("keeps a step's last test output as its test data, with the settings digest", async () => {
    store.setState({
      stepData: { b: { output: { ok: true } } } as never,
    });
    await openMenu("b");

    await userEvent.click(screen.getByText("Pin step"));

    const node = store.getState().graph?.nodes[1];
    expect(node?.pinned_output).toEqual({ ok: true });
    expect(node?.pin_digest).toEqual(expect.any(String));
  });

  it("pins a step's last output with the settings it ran with, so a later edit shows", async () => {
    store.setState({
      stepData: { b: { output: { ok: true }, settings: "0badc0de" } } as never,
    });
    await openMenu("b");

    await userEvent.click(screen.getByText("Pin step"));

    expect(store.getState().graph?.nodes[1]?.pin_digest).toBe("0badc0de");
  });

  it("removes a step's test data", async () => {
    store.getState().updateNodeDetails("b", { pinned_output: { ok: true } });
    await openMenu("b");

    await userEvent.click(screen.getByText("Unpin step"));

    const node = store.getState().graph?.nodes[1];
    expect(node?.pinned_output).toBeNull();
    expect(node?.pin_digest).toBeNull();
  });

  it("offers neither without test data or a last output", async () => {
    await openMenu("b");
    expect(screen.queryByText("Pin step")).not.toBeInTheDocument();
    expect(screen.queryByText("Unpin step")).not.toBeInTheDocument();
  });

  it("offers neither for a control step", async () => {
    store.getState().seedGraph({
      entry_node_id: "a",
      nodes: [
        { ...step("l", { x: 0, y: 0 }), definition_id: "loop.item", pinned_output: { a: 1 } },
      ],
      edges: [],
      bindings: [],
      scopes: [],
    });
    store.setState({ stepData: { l: { output: { a: 1 } } } as never });
    await openMenu("l");
    expect(screen.queryByText("Pin step")).not.toBeInTheDocument();
    expect(screen.queryByText("Unpin step")).not.toBeInTheDocument();
  });
});
