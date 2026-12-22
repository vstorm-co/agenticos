import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  echo,
  node,
  nodeOutputBinding,
  edge,
  DEBUG_ECHO,
  makeDefinition,
  port,
} from "@/components/workflows/validation/fixtures";
import { ApiError } from "@/lib/api-error";
import type { NodeInstance } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { RunButton } from "./run-button";

const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
const mutate = vi.fn();
const start = { mutate, isPending: false, error: null as unknown, reset: vi.fn() };
vi.mock("@/hooks", () => ({ useWorkflowRuns: () => ({ start }) }));

const store = useWorkflowEditorStore;
const MANUAL = makeDefinition({
  id: "trigger.manual",
  category: "triggers",
  ports: [port("out", "output", null)],
});
const CATALOG = [MANUAL];

function seed(config: Record<string, unknown> = {}, definitionId = "trigger.manual") {
  const node: NodeInstance = {
    id: "t",
    definition_id: definitionId,
    definition_version: 1,
    config,
    layout: { x: 0, y: 0 },
  };
  store
    .getState()
    .seedGraph({ entry_node_id: "t", nodes: [node], edges: [], bindings: [], scopes: [] });
}

beforeEach(() => {
  mutate.mockReset();
  start.error = null;
  start.reset.mockReset();
  mutate.mockImplementation((_body, options) => options?.onSuccess?.({ id: "run-1" }));
});
afterEach(() => store.getState().teardown());

describe("RunButton", () => {
  it("blocks draft tests when the entry itself is missing", () => {
    store.getState().seedGraph({
      entry_node_id: "gone",
      nodes: [echo("a")],
      edges: [],
      bindings: [],
      scopes: [],
    });
    render(<RunButton workflowId="wf" catalog={[DEBUG_ECHO]} onStarted={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Test draft" })).toBeDisabled();
  });

  it("opens the real form preview instead of testing sample answers", async () => {
    seed({ fields: [{ name: "name", type: "text" }] }, "trigger.form");
    const form = makeDefinition({
      id: "trigger.form",
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    render(<RunButton workflowId="wf" catalog={[form]} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
    expect(router.push).toHaveBeenCalledWith("/workflows/wf/form-preview?entry=t");
    expect(mutate).not.toHaveBeenCalled();
  });
  it("opens chat and waits for a real message", async () => {
    seed({}, "trigger.chat");
    const chat = makeDefinition({
      id: "trigger.chat",
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    render(<RunButton workflowId="wf" catalog={[chat]} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
    expect(screen.getByRole("textbox", { name: "Message" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("textbox", { name: "Message" })).not.toBeInTheDocument();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("runs the live path beside disconnected steps even when they are enabled", async () => {
    seed();
    const draft = store.getState().graph!;
    const agent = { ...node("draft", "agent.run"), disabled: true };
    const off = { ...echo("store"), disabled: true };
    const active = echo("query");
    const graph = {
      ...draft,
      nodes: [...draft.nodes, active, agent, off],
      edges: [edge("first", "t", "out", "query", "in"), edge("old", "draft", "out", "store", "in")],
      bindings: [nodeOutputBinding("store", "message", "draft", "out", ["obsolete"])],
    };
    store.getState().seedGraph(graph);
    const catalog = [MANUAL, DEBUG_ECHO, makeDefinition({ id: "agent.run" })];
    render(<RunButton workflowId="wf" catalog={catalog} onStarted={vi.fn()} />);
    const button = screen.getByRole("button", { name: "Test draft" });
    expect(button).toBeEnabled();
    await userEvent.click(button);
    expect(mutate).toHaveBeenCalledOnce();
    expect(store.getState().graph?.bindings).toEqual(graph.bindings);
    act(() =>
      store.getState().seedGraph({
        ...graph,
        nodes: [...draft.nodes, active, agent, { ...off, disabled: false }],
      }),
    );
    expect(button).toBeEnabled();
  });

  it("starts a test run of the draft at once, and on Ctrl or Cmd + Enter", async () => {
    seed();
    const onStarted = vi.fn();
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={onStarted} />);

    // It says it runs the draft, so a published workflow's builder does not
    // mistake it for a run of the live version.
    expect(screen.getByRole("button", { name: "Test draft" }).getAttribute("title")).toMatch(
      /not the published version/,
    );
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
    expect(mutate).toHaveBeenCalledWith(
      { workflow_id: "wf", mode: "test", input: {} },
      expect.anything(),
    );
    expect(onStarted).toHaveBeenCalledWith("run-1");
    expect(store.getState().watchedRunId).toBe("run-1");

    fireEvent.keyDown(window, { key: "Enter", metaKey: true });
    expect(mutate).toHaveBeenCalledTimes(2);
    fireEvent.keyDown(window, { key: "Enter" });
    expect(mutate).toHaveBeenCalledTimes(2);
    // A field that took Ctrl+Enter for itself - saving a description - does not run.
    const taken = new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, cancelable: true });
    taken.preventDefault();
    window.dispatchEvent(taken);
    expect(mutate).toHaveBeenCalledTimes(2);
  });

  it("says that pinned steps hand on their test data instead of running", async () => {
    seed();
    const graph = store.getState().graph!;
    const pinned = { ...graph.nodes[0]!, label: "Fetch lead", pinned_output: { id: 1 } };
    store.getState().seedGraph({ ...graph, nodes: [pinned] });
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);

    const indicator = screen.getByRole("button", { name: "1 step pinned" });
    expect(indicator).toHaveTextContent("1");
    expect(indicator).not.toHaveTextContent("step pinned");
    await userEvent.click(indicator);
    expect((await screen.findAllByText(/They use their pinned data/))[0]).toBeInTheDocument();
    expect(screen.queryByText(/Fetch lead/)).toBeNull();
  });

  it("says so when a pinned step was edited after pinning", async () => {
    seed();
    const graph = store.getState().graph!;
    const pinned = { ...graph.nodes[0]!, pinned_output: { id: 1 }, pin_digest: "00000000" };
    store.getState().seedGraph({ ...graph, nodes: [pinned] });
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "1 step pinned" }));
    expect(
      await screen.findByText("Some pinned steps were edited after pinning"),
    ).toBeInTheDocument();
  });

  it("stays quiet about a pin saved without a digest", async () => {
    seed();
    const graph = store.getState().graph!;
    const pinned = { ...graph.nodes[0]!, pinned_output: { id: 1 } };
    store.getState().seedGraph({ ...graph, nodes: [pinned] });
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "1 step pinned" }));
    expect(screen.queryByText(/edited after pinning/)).toBeNull();
  });

  it("does not count or name pins on switched-off steps", async () => {
    seed();
    const graph = store.getState().graph!;
    const active = { ...graph.nodes[0]!, label: "Fetch lead", pinned_output: { id: 1 } };
    const disabled = { ...active, id: "off", label: "Disabled pin", disabled: true };
    store.getState().seedGraph({ ...graph, nodes: [active, disabled] });
    const { rerender } = render(
      <RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "1 step pinned" }));
    expect(screen.queryByText(/Disabled pin/)).toBeNull();
    act(() => store.getState().seedGraph({ ...graph, nodes: [disabled] }));
    rerender(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /step pinned/ })).toBeNull();
  });

  it("opens pinned test data from the keyboard even when testing is blocked", async () => {
    seed();
    const graph = store.getState().graph!;
    store.getState().seedGraph({
      ...graph,
      nodes: [{ ...graph.nodes[0]!, label: "Fetch lead", pinned_output: { id: 1 } }],
    });
    store.setState({ isDirty: true });
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Test draft" })).toBeDisabled();
    const indicator = screen.getByRole("button", { name: "1 step pinned" });
    indicator.focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText(/They use their pinned data/)).toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText(/They use their pinned data/)).toBeNull();
    expect(indicator).toHaveFocus();
  });

  it("shows no pinned-data badge when nothing is pinned", () => {
    seed();
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.queryByText(/pinned/)).toBeNull();
  });

  it("asks for the declared fields first", async () => {
    seed({ fields: [{ name: "email", type: "text" }] });
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
    expect(mutate).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("email"), { target: { value: "ada@example.com" } });
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(mutate).toHaveBeenCalledWith(
      // No file field, so no file goes with it.
      { workflow_id: "wf", mode: "test", input: { email: "ada@example.com" }, files: {} },
      expect.anything(),
    );
  });

  it("asks for a JSON object before starting a schema-constrained draft", async () => {
    seed({
      input_schema: {
        type: "object",
        required: ["contacts"],
        properties: { contacts: { type: "array" } },
      },
    });
    render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Expected input schema" })).toBeVisible();
    fireEvent.change(screen.getByLabelText("Input (JSON)"), {
      target: { value: '{"contacts":[{"email":"ada@example.com"}]}' },
    });
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(mutate).toHaveBeenCalledWith(
      { workflow_id: "wf", mode: "test", input: { contacts: [{ email: "ada@example.com" }] } },
      expect.anything(),
    );
  });

  it("keeps a refused draft run open with its input field paths", async () => {
    seed({ input_schema: { type: "object" } });
    mutate.mockImplementation(() => undefined);
    const view = render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    start.error = new ApiError(422, "Input rejected", {
      error: {
        code: "WORKFLOW_RUN_INPUT_INVALID",
        message: "Input rejected",
        details: {
          fields: [{ field: "input.items.0.sku", message: "Field required" }],
        },
      },
    });
    view.rerender(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("input.items.0.sku: Field required");
    fireEvent.change(screen.getByLabelText("Input (JSON)"), { target: { value: '{"items":[]}' } });
    expect(start.reset).toHaveBeenCalledOnce();
  });

  it("says why it cannot run: no steps, problems, or an edit still saving", () => {
    const { rerender } = render(
      <RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: "Test draft" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Test draft" }).getAttribute("title")).toBe(
      "Add a step first",
    );

    seed({}, "gone.step");
    rerender(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Test draft" }).getAttribute("title")).toMatch(/Fix/);

    seed();
    store.setState({ isDirty: true });
    rerender(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Test draft" })).toBeDisabled();
    fireEvent.keyDown(window, { key: "Enter", ctrlKey: true });
    expect(mutate).not.toHaveBeenCalled();
    expect(store.getState().problemsRevealed).toBe(true);
  });
});

it("offers independent starts and sends the selected entry", async () => {
  seed();
  const graph = store.getState().graph!;
  const webhook = {
    ...graph.nodes[0]!,
    id: "hook",
    definition_id: "trigger.webhook",
    label: "Incoming request",
  };
  store.getState().seedGraph({ ...graph, nodes: [...graph.nodes, webhook] });
  const definition = makeDefinition({
    id: "trigger.webhook",
    category: "triggers",
    ports: [port("out", "output", null)],
  });
  render(<RunButton workflowId="wf" catalog={[...CATALOG, definition]} onStarted={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
  expect(mutate).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("combobox", { name: "Start from" }));
  await userEvent.click(screen.getByRole("option", { name: "Incoming request" }));
  await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
  expect(mutate).toHaveBeenCalledWith(
    expect.objectContaining({ entry_node_id: "hook", input: { body: {}, delivery_id: "test" } }),
    expect.anything(),
  );
});

describe("keeping the input for test runs", () => {
  const EMAIL = { fields: [{ name: "email", type: "text" }] };
  const REF = { kind: "file", file_id: "f1", content_type: "text/plain", byte_size: 3 };

  function pinTrigger(
    pin: Record<string, unknown> | null,
    config: Record<string, unknown> = EMAIL,
  ) {
    seed(config);
    const graph = store.getState().graph!;
    store.getState().seedGraph({
      ...graph,
      nodes: [{ ...graph.nodes[0]!, label: "Start", pinned_output: pin }],
    });
  }
  const pin = () => store.getState().graph?.nodes[0]?.pinned_output;
  const saved = () => act(() => store.getState().markSaved(2));
  const mount = () => render(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
  const openDialog = async () => {
    await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
  };

  it("pins the input before the run and starts only once the draft is saved", async () => {
    seed(EMAIL);
    mount();
    await openDialog();
    fireEvent.change(screen.getByLabelText("email"), { target: { value: "ada@example.com" } });
    await userEvent.click(screen.getByRole("checkbox", { name: "Keep this input for test runs" }));
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));

    expect(pin()).toEqual({ payload: { email: "ada@example.com" }, triggered_by: "api" });
    expect(store.getState().isDirty).toBe(true);
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Saving the draft");

    mutate.mockImplementation((_body, options) => {
      options?.onSuccess?.({ id: "run-1" });
      options?.onSettled?.();
    });
    saved();
    expect(mutate).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Saving the draft")).toBeNull();
    expect(mutate).toHaveBeenCalledWith(
      { workflow_id: "wf", mode: "test", input: { email: "ada@example.com" }, files: {} },
      expect.anything(),
    );
  });

  it("does not start a run a cancelled dialog asked for", async () => {
    seed(EMAIL);
    mount();
    await openDialog();
    fireEvent.change(screen.getByLabelText("email"), { target: { value: "ada@example.com" } });
    await userEvent.click(screen.getByRole("checkbox", { name: "Keep this input for test runs" }));
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    saved();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("writes no pin, and starts at once, when the box is left unticked", async () => {
    seed(EMAIL);
    mount();
    await openDialog();
    fireEvent.change(screen.getByLabelText("email"), { target: { value: "ada@example.com" } });
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(pin()).toBeUndefined();
    expect(mutate).toHaveBeenCalledTimes(1);
  });

  it("starts with the kept input without asking", async () => {
    pinTrigger({ payload: { email: "kept@example.com" }, triggered_by: "api" });
    mount();
    await openDialog();
    expect(screen.queryByRole("button", { name: "Start a run" })).toBeNull();
    expect(mutate).toHaveBeenCalledWith(
      { workflow_id: "wf", mode: "test", input: { email: "kept@example.com" } },
      expect.anything(),
    );
  });

  it("changes the kept input from the pinned steps, prefilled and ticked", async () => {
    pinTrigger({ payload: { email: "kept@example.com" }, triggered_by: "api" });
    mount();
    await userEvent.click(screen.getByRole("button", { name: "1 step pinned" }));
    await userEvent.click(await screen.findByRole("button", { name: "Change test input" }));
    expect(screen.getByLabelText("email")).toHaveValue("kept@example.com");
    expect(screen.getByRole("checkbox", { name: "Keep this input for test runs" })).toBeChecked();
    fireEvent.change(screen.getByLabelText("email"), { target: { value: "new@example.com" } });
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(pin()).toEqual({ payload: { email: "new@example.com" }, triggered_by: "api" });
    expect(mutate).not.toHaveBeenCalled();
    saved();
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ input: { email: "new@example.com" } }),
      expect.anything(),
    );
  });

  it("clears the pin before the run when the box is unticked", async () => {
    pinTrigger({ payload: { email: "kept@example.com" }, triggered_by: "api" });
    mount();
    await userEvent.click(screen.getByRole("button", { name: "1 step pinned" }));
    await userEvent.click(await screen.findByRole("button", { name: "Change test input" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Keep this input for test runs" }));
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(pin()).toBeNull();
    expect(mutate).not.toHaveBeenCalled();
    saved();
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ input: { email: "kept@example.com" } }),
      expect.anything(),
    );
  });

  it("offers Change test input for the trigger's pin only", async () => {
    pinTrigger({ id: 1 });
    mount();
    await userEvent.click(screen.getByRole("button", { name: "1 step pinned" }));
    expect(await screen.findAllByText(/They use their pinned data/)).not.toHaveLength(0);
    expect(screen.queryByRole("button", { name: "Change test input" })).toBeNull();
  });

  it("asks instead when the kept input holds a file", async () => {
    pinTrigger(
      { payload: { note: "kept", doc: REF }, triggered_by: "api" },
      {
        fields: [
          { name: "note", type: "text" },
          { name: "doc", type: "file", required: false },
        ],
      },
    );
    mount();
    await openDialog();
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByLabelText("note")).toHaveValue("kept");
  });

  it("asks instead, prefilled, when the pin is not a payload object", async () => {
    pinTrigger({ id: 1 });
    mount();
    await openDialog();
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Start a run" })).toBeVisible();
    expect(
      screen.getByRole("checkbox", { name: "Keep this input for test runs" }),
    ).not.toBeChecked();
    // A pin written by hand is the author's: starting does not clear it.
    fireEvent.change(screen.getByLabelText("email"), { target: { value: "ada@example.com" } });
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    expect(pin()).toEqual({ id: 1 });
    expect(mutate).toHaveBeenCalledTimes(1);
  });

  it("asks instead, with the refusal shown, when the server refuses the kept input", async () => {
    pinTrigger({ payload: { email: "kept@example.com" }, triggered_by: "api" });
    const refusal = new ApiError(422, "Input rejected", {
      error: {
        code: "WORKFLOW_RUN_INPUT_INVALID",
        message: "Input rejected",
        details: { fields: [{ field: "input.email", message: "Field required" }] },
      },
    });
    mutate.mockImplementation((_body, options) => {
      start.error = refusal;
      options?.onError?.(refusal);
    });
    const view = mount();
    await openDialog();
    view.rerender(<RunButton workflowId="wf" catalog={CATALOG} onStarted={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("input.email: Field required");
    expect(screen.getByLabelText("email")).toHaveValue("kept@example.com");
  });

  it("prefills the dialog from the last test run of the entry", async () => {
    seed(EMAIL);
    store.setState({
      stepData: {
        t: { output: { payload: { email: "last@example.com" } }, error: null, runId: "r" },
      },
    });
    mount();
    await openDialog();
    expect(screen.getByLabelText("email")).toHaveValue("last@example.com");
    expect(
      screen.getByRole("checkbox", { name: "Keep this input for test runs" }),
    ).not.toBeChecked();
  });

  it("does not prefill from the output of a trigger whose payload is not the run input", async () => {
    seed(EMAIL, "trigger.workflow_call");
    store.setState({
      stepData: {
        t: { output: { payload: { email: "last@example.com" } }, error: null, runId: "r" },
      },
    });
    const call = makeDefinition({
      id: "trigger.workflow_call",
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    render(<RunButton workflowId="wf" catalog={[call]} onStarted={vi.fn()} />);
    await openDialog();
    expect(screen.getByLabelText("email")).toHaveValue("");
  });

  async function twoEntries(second: string) {
    seed();
    const graph = store.getState().graph!;
    const other = { ...graph.nodes[0]!, id: "other", definition_id: second, label: "Other" };
    store.getState().seedGraph({ ...graph, nodes: [...graph.nodes, other] });
    const definition = makeDefinition({
      id: second,
      category: "triggers",
      ports: [port("out", "output", null)],
    });
    render(<RunButton workflowId="wf" catalog={[...CATALOG, definition]} onStarted={vi.fn()} />);
    await openDialog();
    await userEvent.click(screen.getByRole("combobox", { name: "Start from" }));
    await userEvent.click(screen.getByRole("option", { name: "Other" }));
  }

  it("keeps the input of the entry that was picked", async () => {
    await twoEntries("core.input");
    await userEvent.click(screen.getByRole("checkbox", { name: "Keep this input for test runs" }));
    await userEvent.click(screen.getByRole("button", { name: "Start a run" }));
    const pinned = store.getState().graph!.nodes.find((node) => node.id === "other");
    expect(pinned?.pinned_output).toEqual({ payload: {}, triggered_by: "api" });
    expect(store.getState().graph!.nodes[0]?.pinned_output).toBeUndefined();
  });

  it("offers no box for a trigger whose output is not the run's input", async () => {
    await twoEntries("trigger.webhook");
    expect(screen.queryByRole("checkbox", { name: "Keep this input for test runs" })).toBeNull();
  });
});
