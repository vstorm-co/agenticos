import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  DEBUG_ECHO,
  echo,
  edge,
  graph,
  makeCatalog,
  makeDefinition,
  node,
  port,
} from "@/components/workflows/validation/fixtures";
import type { Binding, NodeOutputRef } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { BindingField } from "./binding-field";

/** A text parameter: typed text and values from earlier steps in one box. */

const FORM = makeDefinition({
  id: "test.form",
  name: "Form",
  ports: [
    port("out", "output", {
      type: "object",
      properties: { payload: { type: "object", additionalProperties: true } },
    }),
  ],
});
const catalog = makeCatalog([DEBUG_ECHO, FORM]);
const chain = graph({
  entry: "A",
  nodes: [node("A", "test.form"), echo("B")],
  edges: [edge("e", "A", "out", "B", "in")],
});

function ref(...path: string[]): NodeOutputRef {
  return { kind: "node_output", node_id: "A", port: "out", field_path: path };
}

function templated(...parts: (string | NodeOutputRef)[]): Binding {
  return { target_node_id: "B", target_field: "message", source: { kind: "template", parts } };
}

const literal = (value: string): Binding => ({
  target_node_id: "B",
  target_field: "message",
  source: { kind: "literal", value },
});

function mount(
  bindings: Binding[] = [],
  schema: Record<string, unknown> = { type: "string", title: "Message" },
  extra: { disabled?: boolean; required?: boolean; error?: string } = {},
) {
  const onUpsert = vi.fn();
  const onRemove = vi.fn();
  render(
    <BindingField
      targetNodeId="B"
      targetField="message"
      name="message"
      schema={schema}
      required={extra.required ?? false}
      bindings={bindings}
      graph={chain}
      catalog={catalog}
      error={extra.error}
      disabled={extra.disabled}
      onUpsert={onUpsert}
      onRemove={onRemove}
    />,
  );
  return { onUpsert, onRemove };
}

function carrying(field: unknown) {
  return {
    dataTransfer: {
      types: ["application/x-agenticos-step-field"],
      getData: () => (field === null ? "" : JSON.stringify(field)),
    },
  };
}

afterEach(() => useWorkflowEditorStore.getState().teardown());

describe("a text parameter", () => {
  it("stores typed text as it is, as it is typed, and nothing once emptied", () => {
    const { onUpsert, onRemove } = mount([literal("x")]);
    const box = screen.getByLabelText("Message");
    expect(box).toHaveValue("x");

    fireEvent.change(box, { target: { value: "Hello" } });
    expect(onUpsert).toHaveBeenLastCalledWith(literal("Hello"));
    fireEvent.change(box, { target: { value: "" } });
    expect(onRemove).toHaveBeenCalledWith("B", "message");
  });

  it("writes nothing for an empty box that held nothing", () => {
    const { onRemove } = mount();
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "a" } });
    fireEvent.change(box, { target: { value: "" } });
    // Nothing is saved for the field, so emptying the box has nothing to remove.
    expect(onRemove).not.toHaveBeenCalled();
  });

  it("turns text with a placeholder into a template, each placeholder a reference", () => {
    const { onUpsert } = mount([templated("x")]);
    const box = screen.getByLabelText("Message");
    expect(box).toHaveValue("x");

    fireEvent.change(box, { target: { value: "Hi {{Form.payload.name}}!" } });
    expect(onUpsert).toHaveBeenLastCalledWith(templated("Hi ", ref("payload", "name"), "!"));
  });

  it("says which placeholder names nothing it can read once left, and writes nothing", () => {
    const { onUpsert } = mount([templated("x")]);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "Hi {{Nobody.name}}" } });
    expect(screen.queryByText(/names nothing this step can read/)).toBeNull();
    fireEvent.blur(box);
    expect(screen.getByText("{{Nobody.name}} names nothing this step can read.")).toBeTruthy();
    expect(onUpsert).not.toHaveBeenCalled();

    // Fixed, the message goes.
    fireEvent.change(box, { target: { value: "Hi" } });
    expect(screen.queryByText(/names nothing this step can read/)).toBeNull();
  });

  it("inserts a value picked from Data, or dropped from the Input pane, at the end", async () => {
    const { onUpsert } = mount([literal("Hi ")]);
    await userEvent.click(
      screen.getByRole("button", { name: "Insert data from an earlier step into Message" }),
    );
    await userEvent.click(screen.getByRole("option", { name: "Form" }));
    await userEvent.click(screen.getByRole("option", { name: /^payload/ }));
    expect(onUpsert).toHaveBeenLastCalledWith(templated("Hi ", ref("payload")));

    const box = screen.getByLabelText("Message");
    fireEvent.drop(box, carrying({ nodeId: "A", path: ["payload", "email"], type: "string" }));
    expect(onUpsert).toHaveBeenLastCalledWith(
      templated("Hi ", ref("payload"), ref("payload", "email")),
    );
  });

  it("opens the steps the text already names in the Data picker", async () => {
    mount([templated("Hi ", ref("payload", "name"))]);
    await userEvent.click(
      screen.getByRole("button", { name: "Insert data from an earlier step into Message" }),
    );
    expect(screen.getByRole("option", { name: "Form" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("option", { name: /^payload/ })).toBeInTheDocument();
  });

  it("inserts at the cursor while it is being typed in", () => {
    const { onUpsert } = mount([literal("Hi !")]);
    const box = screen.getByLabelText("Message") as HTMLInputElement;
    box.focus();
    box.setSelectionRange(3, 3);
    fireEvent.drop(box, carrying({ nodeId: "A", path: ["payload"], type: "object" }));
    expect(onUpsert).toHaveBeenLastCalledWith(templated("Hi ", ref("payload"), "!"));
  });

  it("shows a drop caret on the text layer and inserts at the pointed position", () => {
    const { onUpsert } = mount([literal("Hi !")]);
    const box = screen.getByLabelText<HTMLInputElement>("Message");
    const layer = box.parentElement?.querySelector("[data-template-backdrop] span span");
    const range = document.createRange();
    range.setStart(layer?.firstChild as Text, 3);
    const previous = Object.getOwnPropertyDescriptor(document, "caretRangeFromPoint");
    Object.defineProperty(document, "caretRangeFromPoint", {
      configurable: true,
      value: () => range,
    });
    try {
      const field = carrying({ nodeId: "A", path: ["payload"], type: "object" });
      fireEvent.dragOver(box, field);
      expect(box).toHaveFocus();
      expect(box.selectionStart).toBe(3);
      fireEvent.drop(box, field);
      expect(onUpsert).toHaveBeenLastCalledWith(templated("Hi ", ref("payload"), "!"));
      expect(box.selectionStart).toBe("Hi {{Form.payload}}".length);
    } finally {
      if (previous) Object.defineProperty(document, "caretRangeFromPoint", previous);
      else Reflect.deleteProperty(document, "caretRangeFromPoint");
    }
  });

  it("remembers a blurred cursor for Data and for a drop without coordinates", async () => {
    const { onUpsert } = mount([literal("Hi !")]);
    const box = screen.getByLabelText<HTMLInputElement>("Message");
    box.focus();
    box.setSelectionRange(3, 3);
    box.blur();
    fireEvent.drop(box, carrying({ nodeId: "A", path: ["payload"], type: "object" }));
    expect(onUpsert).toHaveBeenLastCalledWith(templated("Hi ", ref("payload"), "!"));
    await userEvent.click(
      screen.getByRole("button", { name: "Insert data from an earlier step into Message" }),
    );
    await userEvent.click(screen.getByRole("option", { name: "Form" }));
    await userEvent.click(screen.getByRole("option", { name: /^payload/ }));
    expect(onUpsert).toHaveBeenLastCalledWith(
      templated("Hi ", ref("payload"), ref("payload"), "!"),
    );
  });

  it("ignores unrelated drags and keeps the last cursor when a drop lands on the label", () => {
    const { onUpsert } = mount([literal("Hi !")]);
    const box = screen.getByLabelText<HTMLInputElement>("Message");
    box.focus();
    box.setSelectionRange(3, 3);
    box.blur();
    onUpsert.mockClear();
    fireEvent.dragOver(box, { dataTransfer: { types: ["text/plain"] } });
    const field = carrying({ nodeId: "A", path: ["payload"], type: "object" });
    fireEvent.dragOver(box, field);
    expect(box).not.toHaveFocus();
    expect(onUpsert).not.toHaveBeenCalled();
    fireEvent.drop(screen.getByText("Message"), field);
    expect(onUpsert).toHaveBeenLastCalledWith(templated("Hi ", ref("payload"), "!"));
  });

  it("keeps local edits when the parent confirms the same value", () => {
    const { rerender } = render(<Mounted bindings={[literal("one")]} />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "two" } });
    rerender(<Mounted bindings={[literal("two")]} />);
    expect(box).toHaveValue("two");
  });

  it("refuses a dropped field it cannot read, and ignores anything else dropped", () => {
    const { onUpsert } = mount([literal("Hi ")]);
    const box = screen.getByLabelText("Message");
    fireEvent.drop(box, carrying({ nodeId: "B", path: ["echoed"], type: "string" }));
    expect(screen.getByText("{{Echo.echoed}} names nothing this step can read.")).toBeTruthy();
    fireEvent.drop(box, carrying(null));
    expect(onUpsert).not.toHaveBeenCalled();
  });

  it("shows what was written elsewhere, such as an undo", () => {
    const { rerender } = render(<Mounted bindings={[literal("one")]} />);
    expect(screen.getByLabelText("Message")).toHaveValue("one");
    rerender(<Mounted bindings={[literal("two")]} />);
    expect(screen.getByLabelText("Message")).toHaveValue("two");
  });

  it("previews the text with what the last test runs saw", () => {
    useWorkflowEditorStore
      .getState()
      .mergeStepData({ A: { output: { payload: { name: "Ada" } }, error: null, runId: "r" } });
    mount([templated("Hi ", ref("payload", "name"))]);
    expect(screen.getByText("Hi Ada")).toBeTruthy();
  });

  describe("a long preview", () => {
    const seen = (name: string) =>
      useWorkflowEditorStore
        .getState()
        .mergeStepData({ A: { output: { payload: { name } }, error: null, runId: "r" } });

    it("keeps the line breaks the text has", () => {
      seen("Ada\nLovelace");
      mount([templated("Hi ", ref("payload", "name"))]);
      const preview = screen.getByText(/Ada/);
      expect(preview).toHaveClass("whitespace-pre-wrap", "break-words");
      expect(preview.textContent).toContain("Ada\nLovelace");
    });

    it("clamps text of more lines than that, and offers the rest", async () => {
      seen("1\n2\n3\n4\n5\n6");
      mount([templated("Hi ", ref("payload", "name"))]);
      const preview = screen.getByText(/1/);
      expect(preview).toHaveClass("line-clamp-4");
      await userEvent.click(screen.getByRole("button", { name: "Show more" }));
      expect(preview).not.toHaveClass("line-clamp-4");
      await userEvent.click(screen.getByRole("button", { name: "Show less" }));
      expect(preview).toHaveClass("line-clamp-4");
    });

    it("offers nothing for text that fits", () => {
      seen("Ada\nLovelace");
      mount([templated("Hi ", ref("payload", "name"))]);
      expect(screen.queryByRole("button", { name: /Show (more|less)/ })).toBeNull();
    });
  });

  it("shows no preview before a run has anything for it", () => {
    mount([templated("Hi ", ref("payload", "name"))]);
    expect(screen.queryByText("Preview")).toBeNull();
  });

  it("is several lines tall for a long text, says what it is for, and marks what is required", () => {
    mount(
      [],
      { type: "string", title: "Message", description: "What to say.", "x-multiline": true },
      { required: true, error: "Required." },
    );
    expect(screen.getByRole("textbox", { name: /^Message/ }).tagName).toBe("TEXTAREA");
    expect(screen.getByText("What to say.")).toBeTruthy();
    expect(screen.getByText("*")).toBeTruthy();
    expect(screen.getByText("Required.")).toBeTruthy();
  });

  it("offers an earlier step's values once {{ is typed, and draws the step by its whole name", async () => {
    // A name with a dot in it: only the graph's step names tell it from a path.
    const named = graph({
      entry: "A",
      nodes: [{ ...node("A", "test.form"), label: "Form v1.2" }, echo("B")],
      edges: [edge("e", "A", "out", "B", "in")],
    });
    const { container } = render(
      <BindingField
        targetNodeId="B"
        targetField="message"
        name="message"
        schema={{ type: "string", title: "Message" }}
        required={false}
        bindings={[]}
        graph={named}
        catalog={catalog}
        onUpsert={vi.fn()}
        onRemove={vi.fn()}
      />,
    );
    const box = screen.getByLabelText("Message");
    await userEvent.type(box, "{{{{pay");
    await userEvent.click(screen.getByRole("option", { name: /^Form v1\.2\.payload/ }));

    expect(box).toHaveValue("{{Form v1.2.payload}}");
    const drawn = (part: string) => container.querySelector(`[data-part="${part}"]`);
    expect(drawn("step")).toHaveTextContent("Form v1.2");
    expect(drawn("path")).toHaveTextContent(/^\.payload$/);
  });

  it("offers no data to insert when it cannot be edited", () => {
    const { onUpsert } = mount([literal("x")], undefined, { disabled: true });
    fireEvent.drop(
      screen.getByLabelText("Message"),
      carrying({ nodeId: "A", path: ["payload"], type: "object" }),
    );
    expect(onUpsert).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /Insert data/ })).toBeNull();
    expect(screen.getByLabelText("Message")).toBeDisabled();
  });
});

function Mounted({ bindings }: { bindings: Binding[] }) {
  return (
    <BindingField
      targetNodeId="B"
      targetField="message"
      name="message"
      schema={{ type: "string", title: "Message" }}
      required={false}
      bindings={bindings}
      graph={chain}
      catalog={catalog}
      onUpsert={vi.fn()}
      onRemove={vi.fn()}
    />
  );
}
