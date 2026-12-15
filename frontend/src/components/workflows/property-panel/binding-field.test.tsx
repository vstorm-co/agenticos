import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Binding } from "@/lib/workflows/types";
import {
  DEBUG_ECHO,
  DEBUG_ECHO_OUTPUT,
  INTEGER,
  echo,
  edge,
  graph,
  makeCatalog,
} from "@/components/workflows/validation/fixtures";

import { BindingField } from "./binding-field";
import type { Schema } from "./schema-model";

const catalog = makeCatalog([DEBUG_ECHO]);
const chain = graph({
  entry: "A",
  nodes: [echo("A"), echo("B")],
  edges: [edge("e", "A", "out", "B", "in")],
});

function mount(
  props: Partial<{
    schema: Schema;
    targetField: string;
    bindings: Binding[];
    error: string;
    disabled: boolean;
    required: boolean;
    configValue: unknown;
  }> = {},
) {
  const onUpsert = vi.fn();
  const onRemove = vi.fn();
  render(
    <BindingField
      targetNodeId="B"
      targetField={props.targetField ?? "message"}
      name="message"
      schema={props.schema ?? { type: "string", title: "Message" }}
      required={props.required ?? false}
      bindings={props.bindings ?? []}
      graph={chain}
      catalog={catalog}
      error={props.error}
      disabled={props.disabled}
      onUpsert={onUpsert}
      onRemove={onRemove}
      configValue={props.configValue}
    />,
  );
  return { onUpsert, onRemove };
}

describe("a value set in the node's configuration", () => {
  it("shows what a run would use while nothing is bound", () => {
    mount({ configValue: "https://jsonplaceholder.typicode.com/posts/1" });
    expect(screen.getByRole("textbox")).toHaveValue("https://jsonplaceholder.typicode.com/posts/1");
  });

  it("gives way to a binding, which is what a run uses instead", () => {
    mount({
      configValue: "https://old.example.com",
      bindings: [
        {
          target_node_id: "B",
          target_field: "message",
          source: { kind: "literal", value: "https://new.example.com" },
        },
      ],
    });
    expect(screen.getByRole("textbox")).toHaveValue("https://new.example.com");
  });
});

describe("a parameter that is not text", () => {
  it("ignores drops while the parameter is read-only", () => {
    const { onUpsert } = mount({ schema: { ...INTEGER, title: "Count" }, disabled: true });
    const input = screen.getByLabelText("Count");
    fireEvent.dragOver(input);
    fireEvent.drop(input);
    expect(onUpsert).not.toHaveBeenCalled();
  });
  it("preserves the source when changing the calculation", () => {
    const source = {
      kind: "node_output" as const,
      node_id: "A",
      port: "out",
      field_path: [],
      expression: "length(echoed)",
    };
    const binding = { target_node_id: "B", target_field: "message", source };
    const { onUpsert } = mount({ schema: INTEGER, bindings: [binding] });
    const input = screen.getByRole("textbox", { name: /Expression on Echo/ });
    fireEvent.change(input, { target: { value: "length(echoed) + 1" } });
    expect(onUpsert).toHaveBeenCalledWith({
      ...binding,
      source: { ...source, expression: "length(echoed) + 1" },
    });
  });
  it("stores a typed value, and removes it when cleared", async () => {
    const { onUpsert } = mount({ schema: { ...INTEGER, title: "Count" } });
    await userEvent.type(screen.getByLabelText("Count"), "3");
    expect(onUpsert).toHaveBeenLastCalledWith({
      target_node_id: "B",
      target_field: "message",
      source: { kind: "literal", value: 3 },
    });
  });

  it("removes a typed value when it is cleared", async () => {
    const { onRemove } = mount({
      schema: { ...INTEGER, title: "Count" },
      bindings: [
        { target_node_id: "B", target_field: "message", source: { kind: "literal", value: 3 } },
      ],
    });
    await userEvent.clear(screen.getByLabelText("Count"));
    expect(onRemove).toHaveBeenCalledWith("B", "message");
  });

  it("lets a number use an expression on an object output", async () => {
    const { onUpsert } = mount({ schema: { ...INTEGER, title: "Count" } });
    await userEvent.click(screen.getByRole("button", { name: "Expression for Count" }));
    await userEvent.click(screen.getByRole("option", { name: /^Echo/ }));
    await userEvent.click(screen.getByRole("option", { name: /everything it hands on/ }));
    expect(onUpsert).toHaveBeenCalledWith({
      target_node_id: "B",
      target_field: "message",
      source: { kind: "node_output", node_id: "A", port: "out", field_path: [], expression: "@" },
    });
  });
  it("takes its value from an earlier step through Data", async () => {
    const { onUpsert } = mount({ schema: DEBUG_ECHO_OUTPUT });
    await userEvent.click(
      screen.getByRole("button", { name: "Take DebugEchoOutput from an earlier step" }),
    );
    // Steps start folded: the one to take from is opened first.
    await userEvent.click(screen.getByRole("option", { name: /^Echo/ }));
    await userEvent.click(screen.getByRole("option", { name: /everything it hands on/ }));
    expect(onUpsert).toHaveBeenCalledWith({
      target_node_id: "B",
      target_field: "message",
      source: { kind: "node_output", node_id: "A", port: "out", field_path: [] },
    });
  });

  it("says so when no earlier step hands on anything it can take", async () => {
    mount({ schema: INTEGER });
    await userEvent.click(screen.getByRole("button", { name: /from an earlier step/ }));
    expect(screen.getByText("No compatible upstream outputs")).toBeVisible();
  });

  it("offers no Data when it cannot be edited", () => {
    mount({ schema: INTEGER, disabled: true });
    expect(screen.queryByRole("button", { name: /from an earlier step/ })).toBeNull();
  });

  it("puts Data beside a yes-or-no switch, not over it", () => {
    mount({ schema: { type: "boolean", title: "Quote the original" } });
    const data = screen.getByRole("button", { name: /from an earlier step/ });
    const toggle = screen.getByRole("switch");
    // Siblings in one row: the switch's column and Data's own, neither laid over the other.
    const dataColumn = data.parentElement as HTMLElement;
    expect(dataColumn).toHaveClass("shrink-0");
    expect(dataColumn).not.toHaveClass("absolute");
    expect(dataColumn.parentElement).toContainElement(toggle);
    expect(dataColumn).not.toContainElement(toggle);
  });
});

describe("a parameter read from an earlier step", () => {
  const readFrom = (nodeId: string, path: string[] = ["echoed"]): Binding => ({
    target_node_id: "B",
    target_field: "message",
    source: { kind: "node_output", node_id: nodeId, port: "out", field_path: path },
  });
  const bound = readFrom("A");

  it("shows the step and field it reads, and what kind of value it is", () => {
    mount({ schema: { type: "string", title: "Message" }, bindings: [bound] });
    // Two Echo steps: the name tells this one apart the way the canvas does.
    expect(screen.getByText(/^Echo · \w+ › echoed$/)).toBeTruthy();
    expect(screen.getByText("text")).toBeTruthy();
    expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
  });

  it("goes back to a typed value with the x", async () => {
    const { onRemove } = mount({ schema: { type: "string", title: "Message" }, bindings: [bound] });
    await userEvent.click(screen.getByRole("button", { name: "Type Message instead" }));
    expect(onRemove).toHaveBeenCalledWith("B", "message");
  });

  it("changes the field it reads through Data", async () => {
    const { onUpsert } = mount({ schema: DEBUG_ECHO_OUTPUT, bindings: [bound] });
    await userEvent.click(screen.getByRole("button", { name: /from an earlier step/ }));
    // The step it reads from is open already, though the field it reads is not offered here.
    await userEvent.click(screen.getByRole("option", { name: /everything it hands on/ }));
    expect(onUpsert).toHaveBeenLastCalledWith({
      ...bound,
      source: { ...bound.source, field_path: [] },
    });
  });

  it("says when the step it read from is no longer before this one", () => {
    mount({
      schema: { type: "string", title: "Message" },
      bindings: [readFrom("gone")],
    });
    expect(screen.getByText("A step that no longer comes before this one")).toBeTruthy();
  });

  it("marks a required field and shows its error", () => {
    mount({
      schema: { type: "string", title: "Message" },
      bindings: [bound],
      required: true,
      error: "Unfilled",
    });
    expect(screen.getByText("*")).toBeVisible();
    expect(screen.getByText("Unfilled")).toBeVisible();
  });

  it("reads nothing but shows its source when it cannot be edited", () => {
    mount({ schema: { type: "string", title: "Message" }, bindings: [bound], disabled: true });
    expect(screen.getByText(/› echoed$/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Type Message instead" })).toBeNull();
  });
});

it("adds a link beside a reply without changing its workflow value", async () => {
  const user = userEvent.setup();
  const reply = { label: "Yes", value: "accept" };
  const { onUpsert } = mount({
    targetField: "buttons",
    schema: { type: "array", "x-widget": "message-buttons" },
    configValue: [reply],
  });
  await user.click(screen.getByRole("button", { name: "Add link" }));
  expect(onUpsert).toHaveBeenCalledWith(
    expect.objectContaining({
      source: { kind: "literal", value: [reply, { label: "", url: "" }] },
    }),
  );
});

describe("message buttons", () => {
  const field = {
    targetField: "buttons",
    schema: { type: "array", "x-widget": "message-buttons" },
  };
  it("adds a reply and removes the binding after the last button", async () => {
    const { onUpsert, onRemove } = mount({ ...field, configValue: [{ label: "Yes" }] });
    await userEvent.click(screen.getByRole("button", { name: "Add reply" }));
    expect(onUpsert.mock.lastCall?.[0].source.value).toEqual([{ label: "Yes" }, { label: "" }]);
    await userEvent.click(screen.getByRole("button", { name: "Remove button" }));
    expect(onRemove).toHaveBeenCalledWith("B", "buttons");
  });

  it("falls back to the label after clearing the reply value", async () => {
    const { onUpsert } = mount({ ...field, configValue: [{ label: "Yes", value: "accept" }] });
    await userEvent.clear(screen.getByLabelText("Reply value (optional)"));
    expect(onUpsert.mock.lastCall?.[0].source.value).toEqual([{ label: "Yes" }]);
  });

  it("edits labels, reply values and HTTPS addresses in place and caps the list", async () => {
    const { onUpsert } = mount({
      ...field,
      configValue: [{ label: "" }, { label: "Open", url: "" }, { label: "Cancel" }],
    });
    expect(screen.queryByRole("button", { name: "Add link" })).toBeNull();
    const [label] = screen.getAllByLabelText("Button label");
    const [value] = screen.getAllByLabelText("Reply value (optional)");
    if (!label || !value) throw new Error("Missing button fields");
    await userEvent.type(label, "A");
    expect(onUpsert.mock.lastCall?.[0].source.value[0]).toEqual({ label: "A" });
    await userEvent.type(value, "Y");
    expect(onUpsert.mock.lastCall?.[0].source.value[0].value).toBe("Y");
    await userEvent.type(screen.getByLabelText("HTTPS address"), "h");
    expect(onUpsert.mock.lastCall?.[0].source.value[1].url).toBe("h");
  });

  it("disables the controls on a read-only step and displays validation errors", () => {
    mount({ ...field, disabled: true, error: "Invalid label" });
    expect(screen.getByRole("button", { name: "Add link" })).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("Invalid label");
  });
});
