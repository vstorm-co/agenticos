import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  DEBUG_ECHO,
  echo,
  edge,
  graph,
  makeDefinition,
  literalBinding,
  node,
  nodeOutputBinding,
  port,
} from "@/components/workflows/validation/fixtures";
import { ApiError } from "@/lib/api-error";
import type {
  NodeDefinition,
  WorkflowDetail,
  WorkflowGraph,
  WorkflowPublished,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { PublishDialog } from "./publish-dialog";

const hooks = vi.hoisted(() => ({
  version: undefined as unknown,
  versions: [] as { version: number }[],
}));
vi.mock("@/hooks", () => ({
  useWorkflowVersion: () => ({ version: hooks.version }),
  useWorkflowVersions: () => ({ versions: hooks.versions, isLoading: false }),
}));

const WORKFLOW = { id: "w1", status: "draft", current_version_id: null } as WorkflowDetail;

const EMPTY_GRAPH: WorkflowGraph = {
  entry_node_id: "",
  nodes: [],
  edges: [],
  bindings: [],
  scopes: [],
};

const VALID_GRAPH = graph({ entry: "a", nodes: [echo("a")] });

function publishedVersion(overrides: Partial<WorkflowPublished> = {}): WorkflowPublished {
  return {
    id: "v1",
    version: 1,
    note: null,
    published_by_user_id: null,
    budget_limit: null,
    created_at: null,
    trigger: null,
    exposure: null,
    webhook_secret: null,
    ...overrides,
  };
}

const WEBHOOK: NodeDefinition = {
  ...DEBUG_ECHO,
  id: "trigger.webhook",
  name: "Webhook",
  category: "triggers",
  input_schema: null,
  config_schema: null,
  ports: [DEBUG_ECHO.ports[1]!],
};

function seed(graphValue: WorkflowGraph | null, revision: number | null) {
  act(() => {
    const store = useWorkflowEditorStore.getState();
    store.teardown();
    if (revision !== null) store.load({ workflowId: "w1", expectedRevision: revision });
    if (graphValue !== null) store.seedGraph(graphValue);
  });
}

function graphError(field: string, message: string): ApiError {
  return new ApiError(422, "invalid", {
    error: { code: "GRAPH_INVALID", message: "invalid", details: { fields: [{ field, message }] } },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  hooks.version = undefined;
  hooks.versions = [];
});

describe("PublishDialog", () => {
  it("blocks the confirm while the client validation finds a problem", async () => {
    seed(EMPTY_GRAPH, 0);
    const publish = vi.fn();
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));

    expect(screen.getByText("Fix the problems below before publishing.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Publish version" })).toBeDisabled();
    expect(publish).not.toHaveBeenCalled();
    // Trying to publish is when a missing value is said beside its field too.
    expect(useWorkflowEditorStore.getState().problemsRevealed).toBe(true);
  });

  it("publishes a valid draft with the note against the current revision", async () => {
    seed(VALID_GRAPH, 2);
    const publish = vi.fn().mockResolvedValue(publishedVersion());
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.type(screen.getByLabelText("Release note"), "Ship it");
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    await waitFor(() =>
      expect(publish).toHaveBeenCalledWith({ note: "Ship it", expected_revision: 2 }),
    );
    // The button says so itself, and the dialog closes after it.
    expect(await screen.findByRole("status")).toHaveTextContent(/^Version \d+ is live$/);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 3000,
    });
  });

  it("lists what is worth a look without stopping the publish, and opens the step", async () => {
    const approval = makeDefinition({
      id: "human.approval",
      name: "Ask for approval",
      kind: "control",
      exclusive_branches: true,
      ports: [
        port("in", "input", null),
        { ...port("approved", "output", null), label: "Approved" },
        { ...port("rejected", "output", null), label: "Rejected" },
      ],
    });
    seed(
      graph({
        entry: "a",
        nodes: [echo("a"), node("ok", "human.approval"), echo("b")],
        edges: [edge("e1", "a", "out", "ok", "in"), edge("e2", "ok", "approved", "b", "in")],
      }),
      1,
    );
    // Looking inside a loop when the warning is about a step at the top level.
    act(() => useWorkflowEditorStore.setState({ scopePath: ["elsewhere"] }));
    render(
      <PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO, approval]} publish={vi.fn()} />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));

    expect(screen.getByText("Worth a look - these do not stop publishing:")).toBeVisible();
    expect(screen.getByRole("button", { name: "Publish version" })).toBeEnabled();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Ask for approval: The Rejected outcome leads nowhere, so the run ends here when it is chosen. If that is intended, ignore this.",
      }),
    );
    // The warning opens the step it is about, where it is set up.
    expect(useWorkflowEditorStore.getState().selection.nodeIds).toEqual(["ok"]);
    expect(useWorkflowEditorStore.getState().editingNodeId).toBe("ok");
    expect(useWorkflowEditorStore.getState().scopePath).toEqual([]);
  });

  it("opens a warned step inside the loop it was moved into since the draft loaded", async () => {
    const approval = makeDefinition({
      id: "human.approval",
      name: "Ask for approval",
      kind: "control",
      exclusive_branches: true,
      ports: [
        port("in", "input", null),
        { ...port("approved", "output", null), label: "Approved" },
        { ...port("rejected", "output", null), label: "Rejected" },
      ],
    });
    const loop = makeDefinition({
      id: "control.foreach",
      name: "Loop",
      kind: "control",
      ports: [port("in", "input", null), port("done", "output", null)],
    });
    // The stored scopes are the loaded ones: they do not know the step is in the loop.
    seed(
      graph({
        entry: "a",
        nodes: [
          echo("a"),
          node("L", "control.foreach"),
          { ...node("ok", "human.approval"), scope_id: "L" },
        ],
        edges: [edge("e1", "a", "out", "L", "in")],
      }),
      1,
    );
    render(
      <PublishDialog
        workflow={WORKFLOW}
        catalog={[DEBUG_ECHO, approval, loop]}
        publish={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getAllByRole("button", { name: /^Ask for approval: / })[0]!);

    expect(useWorkflowEditorStore.getState().scopePath).toEqual(["L"]);
    expect(useWorkflowEditorStore.getState().editingNodeId).toBe("ok");
  });

  it("names the trigger it switches on, and shows a new webhook's secret once", async () => {
    const hook = graph({ entry: "w", nodes: [{ ...echo("w"), definition_id: "trigger.webhook" }] });
    seed(hook, 3);
    const url = "https://agents.example.com/api/v1/workflow-webhooks/e1";
    const publish = vi.fn().mockResolvedValue(
      publishedVersion({
        trigger: "trigger.webhook",
        exposure: { webhook_url: url } as WorkflowPublished["exposure"],
        webhook_secret: "s3cret",
      }),
    );
    render(<PublishDialog workflow={WORKFLOW} catalog={[WEBHOOK]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.getByText(/It starts from Webhook/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    expect(await screen.findByDisplayValue(url)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reveals the secret of each webhook a publish switched on, and skips one it has no secret for", async () => {
    const hook = graph({ entry: "w", nodes: [{ ...echo("w"), definition_id: "trigger.webhook" }] });
    seed(hook, 3);
    const first = "https://agents.example.com/api/v1/workflow-webhooks/first";
    const exposures = [
      { node_instance_id: "w", webhook_url: first },
      { node_instance_id: "quiet", webhook_url: "https://agents.example.com/quiet" },
      { node_instance_id: "no-url", webhook_url: null },
    ] as unknown as WorkflowPublished["exposures"];
    const publish = vi.fn().mockResolvedValue({
      ...publishedVersion({ trigger: "trigger.webhook" }),
      exposures,
      trigger_secrets: { w: "first-secret", "no-url": "orphan" },
    });
    render(<PublishDialog workflow={WORKFLOW} catalog={[WEBHOOK]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    expect(await screen.findByDisplayValue(first)).toBeVisible();
    expect(screen.queryByDisplayValue("https://agents.example.com/quiet")).toBeNull();
  });

  it("says a draft with no trigger starts by hand, and a republished webhook shows nothing", async () => {
    seed(VALID_GRAPH, 2);
    const publish = vi.fn().mockResolvedValue(
      publishedVersion({
        exposure: { webhook_url: "https://x" } as WorkflowPublished["exposure"],
      }),
    );
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.getByText(/It has no trigger/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("surfaces a server refusal on the offending node and selects it on click", async () => {
    seed(VALID_GRAPH, 5);
    // A node's own field after its id still names that node.
    const publish = vi
      .fn()
      .mockRejectedValue(graphError("nodes.a.config.table", "This node lost its resource"));
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    // No note typed: the empty note is sent as null.
    await waitFor(() => expect(publish).toHaveBeenCalledWith({ note: null, expected_revision: 5 }));

    // The list starts open, each problem under the step it names.
    expect(await screen.findByText("This node lost its resource")).toBeVisible();
    // A refusal over a table means the editor's copy of it is stale: read again.
    expect(useWorkflowEditorStore.getState().tablesStale).toBe(1);

    await userEvent.click(screen.getByRole("button", { name: /This node lost its resource/ }));
    expect(useWorkflowEditorStore.getState().selection.nodeIds).toEqual(["a"]);
    expect(useWorkflowEditorStore.getState().revealNodeId).toBe("a");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("opens a binding refusal on its field and names the source and types", async () => {
    const pass = {
      ...DEBUG_ECHO,
      ports: [port("in", "input", null), DEBUG_ECHO.ports[1]!],
    };
    const draft = graph({
      entry: "a",
      nodes: [{ ...echo("a"), label: "Source" }, node("b", "debug.echo")],
      edges: [edge("e", "a", "out", "b", "in")],
      bindings: [nodeOutputBinding("b", "message", "a", "out", ["echoed"])],
    });
    seed(draft, 1);
    const error = new ApiError(422, "invalid", {
      error: {
        code: "GRAPH_INVALID",
        message: "invalid",
        details: {
          fields: [{ field: "bindings.0", message: "Cannot bind" }],
        },
      },
    });
    render(
      <PublishDialog
        workflow={WORKFLOW}
        catalog={[pass]}
        publish={vi.fn().mockRejectedValue(error)}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));
    const item = await screen.findByRole("button", { name: /Cannot bind/ });
    expect(item).toHaveTextContent("Message expects string. Source › echoed provides string.");
    await userEvent.click(item);
    const state = useWorkflowEditorStore.getState();
    expect(state.editingNodeId).toBe("b");
    expect(state.editingProblems?.problems[0]?.field).toBe("message");
  });

  it("keeps the original refusal for a literal or missing source without inferring types", async () => {
    seed(
      graph({
        entry: "a",
        nodes: [echo("a"), { ...echo("off"), disabled: true }],
        bindings: [
          literalBinding("a", "message", "Hi"),
          nodeOutputBinding("off", "message", "deleted", "out", ["echoed"]),
        ],
      }),
      1,
    );
    const error = new ApiError(422, "invalid", {
      error: {
        code: "GRAPH_INVALID",
        message: "invalid",
        details: {
          fields: [
            { field: "bindings.0", message: "Literal refused" },
            { field: "bindings.1", message: "Source unavailable" },
          ],
        },
      },
    });
    render(
      <PublishDialog
        workflow={WORKFLOW}
        catalog={[DEBUG_ECHO]}
        publish={vi.fn().mockRejectedValue(error)}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));
    expect(await screen.findByText("Literal refused")).toBeVisible();
    expect(screen.getByText("Source unavailable")).toBeVisible();
  });

  it("names the port when a whole output cannot be used as text", async () => {
    const pass = {
      ...DEBUG_ECHO,
      ports: [port("in", "input", null), DEBUG_ECHO.ports[1]!],
    };
    seed(
      graph({
        entry: "a",
        nodes: [{ ...echo("a"), label: "Earlier" }, node("b", "debug.echo")],
        edges: [edge("e", "a", "out", "b", "in")],
        bindings: [nodeOutputBinding("b", "message", "a", "out", [])],
      }),
      1,
    );
    render(<PublishDialog workflow={WORKFLOW} catalog={[pass]} publish={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.getByText(/Earlier › out provides/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Publish version" })).toBeDisabled();
  });

  it("maps edge- and graph-scoped server problems for display", async () => {
    seed(VALID_GRAPH, 1);
    const error = new ApiError(422, "invalid", {
      error: {
        code: "GRAPH_INVALID",
        message: "invalid",
        details: {
          fields: [
            { field: "edges.e1", message: "This edge crosses a scope" },
            { field: "bindings.0", message: "This binding is unavailable" },
            { field: "root", message: "The graph is empty" },
          ],
        },
      },
    });
    render(
      <PublishDialog
        workflow={WORKFLOW}
        catalog={[DEBUG_ECHO]}
        publish={vi.fn().mockRejectedValue(error)}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    expect(await screen.findByText("This edge crosses a scope")).toBeVisible();
    expect(screen.getByText("This binding is unavailable")).toBeVisible();
    expect(screen.getByText("The graph is empty")).toBeVisible();
  });

  it("surfaces a revision conflict through the store and closes the dialog", async () => {
    // A publish into a stale revision comes back `409 REVISION_CONFLICT`,
    // carrying the current revision but no field problems. It must reach the
    // shared conflict banner (via the store), not vanish for want of a field.
    seed(VALID_GRAPH, 3);
    const conflict = new ApiError(409, "conflict", {
      error: {
        code: "REVISION_CONFLICT",
        message: "conflict",
        details: { current_revision: 7 },
      },
    });
    const publish = vi.fn().mockRejectedValue(conflict);
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    await waitFor(() => expect(publish).toHaveBeenCalledWith({ note: null, expected_revision: 3 }));
    await waitFor(() =>
      expect(useWorkflowEditorStore.getState().conflict).toEqual({ currentRevision: 7 }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("treats a 409 without a current revision as an ordinary refusal", async () => {
    // Defensive: a `409` that carries no numeric `current_revision` cannot seed
    // the conflict banner, so it falls through to the normal problem handling
    // and the dialog stays open rather than closing on nothing.
    seed(VALID_GRAPH, 4);
    const conflict = new ApiError(409, "conflict", {
      error: { code: "REVISION_CONFLICT", message: "conflict", details: {} },
    });
    render(
      <PublishDialog
        workflow={WORKFLOW}
        catalog={[DEBUG_ECHO]}
        publish={vi.fn().mockRejectedValue(conflict)}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
    expect(useWorkflowEditorStore.getState().conflict).toBeNull();
  });

  it("does nothing when a revision is not yet known", async () => {
    seed(VALID_GRAPH, null);
    const publish = vi.fn();
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    expect(publish).not.toHaveBeenCalled();
  });

  it("runs no client validation before a graph is seeded", async () => {
    seed(null, 0);
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.queryByText("Fix the problems below before publishing.")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish version" })).toBeEnabled();
  });

  it("disables the publish trigger while the draft is still saving", async () => {
    // A dirty draft means the last edit has not reached the server, so publishing
    // now would freeze a stale draft and drop the local edits (#1787). The trigger
    // is disabled until the save lands, so the dialog cannot even be opened.
    seed(VALID_GRAPH, 2);
    act(() => useWorkflowEditorStore.getState().markDirty());
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={vi.fn()} />);

    expect(screen.getByRole("button", { name: /Publish/ })).toBeDisabled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("blocks the confirm and shows a hint when the draft turns dirty mid-dialog", async () => {
    // The dialog is opened while the draft is clean, then an autosave-triggering
    // edit lands (the ~400ms debounce or an in-flight PATCH). The confirm must
    // block and a hint must appear rather than freezing the stale server draft.
    seed(VALID_GRAPH, 2);
    const publish = vi.fn();
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.getByRole("button", { name: "Publish version" })).toBeEnabled();

    act(() => useWorkflowEditorStore.getState().markDirty());

    expect(screen.getByText("Finishing save…")).toBeVisible();
    expect(screen.getByRole("button", { name: "Publish version" })).toBeDisabled();
    expect(publish).not.toHaveBeenCalled();
  });

  it("allows publishing once the save lands and the draft is clean", async () => {
    // Once `markSaved` clears `isDirty`, the server draft equals the canvas, so the
    // publish is allowed and carries the revision the save advanced to.
    seed(VALID_GRAPH, 2);
    act(() => useWorkflowEditorStore.getState().markDirty());
    const publish = vi.fn().mockResolvedValue(publishedVersion());
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    expect(screen.getByRole("button", { name: /Publish/ })).toBeDisabled();

    act(() => useWorkflowEditorStore.getState().markSaved(3));
    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Publish version" }));

    await waitFor(() => expect(publish).toHaveBeenCalledWith({ note: null, expected_revision: 3 }));
  });

  it("keeps the confirm blocked by client validation even when the draft is clean", async () => {
    // The save-gate does not weaken the existing validation gate: an invalid graph
    // stays blocked whether or not it is persisted.
    seed(EMPTY_GRAPH, 0);
    const publish = vi.fn();
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={publish} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));

    expect(screen.getByText("Fix the problems below before publishing.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Publish version" })).toBeDisabled();
    expect(publish).not.toHaveBeenCalled();
  });

  it("can be dismissed with Cancel", async () => {
    seed(VALID_GRAPH, 0);
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("the version a publish makes", () => {
  it("names the next version, and says when nothing changed since the live one", async () => {
    seed(VALID_GRAPH, 0);
    hooks.versions = [{ version: 2 }, { version: 1 }];
    hooks.version = { version: 2, graph: VALID_GRAPH };
    const live = { ...WORKFLOW, status: "published", current_version_id: "v2" } as WorkflowDetail;
    const { unmount } = render(
      <PublishDialog workflow={live} catalog={[DEBUG_ECHO]} publish={vi.fn()} />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.getByRole("heading", { name: "Publish version 3" })).toBeInTheDocument();
    expect(screen.getByText(/Nothing has changed since version 2/)).toBeInTheDocument();
    unmount();

    // A first publish makes version 1 and has nothing to compare against.
    hooks.versions = [];
    hooks.version = undefined;
    render(<PublishDialog workflow={WORKFLOW} catalog={[DEBUG_ECHO]} publish={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Publish/ }));
    expect(screen.getByRole("heading", { name: "Publish version 1" })).toBeInTheDocument();
    expect(screen.queryByText(/Nothing has changed/)).toBeNull();
  });
});
