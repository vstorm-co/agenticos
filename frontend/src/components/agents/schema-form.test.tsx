import { useState } from "react";
import { useCapabilityFieldCopy } from "./capability-field-copy";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { SchemaForm } from "./schema-form";
import type { JsonSchema } from "@/types/agents";

vi.mock("@/components/icons/custom-icons", async () => {
  const actual = await vi.importActual<typeof import("@/components/icons/custom-icons")>(
    "@/components/icons/custom-icons",
  );
  return { ...actual, useCustomIcons: () => new Set(["keenable"]) };
});

vi.mock("@/hooks", () => ({
  useModelProviders: () => ({ profiles: [{ id: "p-fast" }], profilesStatus: "ready" }),
}));

// The picker has its own tests; here it stands in as the value it shows and the
// two answers it can give - a profile, or back to the agent's own model.
vi.mock("@/components/agents/model-profile-picker", () => ({
  ModelProfilePicker: ({
    value,
    profiles,
    onChange,
  }: {
    value: string | null;
    profiles: { id: string }[];
    onChange: (id: string | null) => void;
  }) => (
    <div>
      <span>picked: {value ?? "none"}</span>
      <button type="button" onClick={() => onChange(profiles[0]!.id)}>
        choose
      </button>
      <button type="button" onClick={() => onChange(null)}>
        clear
      </button>
    </div>
  ),
}));

const SCHEMA: JsonSchema = {
  type: "object",
  properties: {
    default_top_k: {
      type: "integer",
      description: "Passages returned when the model does not ask for a number",
      default: 5,
      minimum: 1,
      maximum: 50,
    },
    tool_name: {
      // Pydantic renders an optional field this way, not as a plain type.
      anyOf: [{ type: "string" }, { type: "null" }],
      title: "Tool name",
      description: "Rename the search tool for the model",
      maxLength: 64,
    },
    verbose: { type: "boolean", default: false },
    effort: {
      // How Pydantic renders `Literal[...] | None` - the values live on a
      // branch, not on the property.
      anyOf: [{ type: "string", enum: ["low", "medium", "high"] }, { type: "null" }],
      title: "Effort",
      description: "How hard the model reasons before answering",
    },
  },
  required: ["default_top_k"],
};

function renderForm(value: Record<string, unknown> = {}, onChange = vi.fn()) {
  render(<SchemaForm schema={SCHEMA} value={value} onChange={onChange} idPrefix="knowledge" />);
  return onChange;
}

describe("SchemaForm", () => {
  it("renders nothing when a capability has nothing to configure", () => {
    const { container } = render(
      <SchemaForm schema={{ type: "object" }} value={{}} onChange={vi.fn()} idPrefix="x" />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("uses the schema title when there is one", () => {
    renderForm();
    expect(screen.getByLabelText(/Tool name/)).toBeInTheDocument();
  });

  it("humanises a field name when the schema has no title", () => {
    renderForm();
    expect(screen.getByLabelText(/Default top k/)).toBeInTheDocument();
  });

  it("says a field in the catalog's words where the caller has them", () => {
    // A capability's settings carry their copy in each locale's catalog (#2098);
    // a field it has none for keeps the schema's own English.
    render(
      <SchemaForm
        schema={SCHEMA}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
        copyFor={(field) =>
          field === "tool_name"
            ? { title: "Nazwa narzędzia", description: "Zmień nazwę narzędzia dla modelu" }
            : null
        }
      />,
    );

    expect(screen.getByLabelText("Nazwa narzędzia")).toBeInTheDocument();
    expect(screen.getByText("Zmień nazwę narzędzia dla modelu")).toBeInTheDocument();
    expect(screen.queryByText("Rename the search tool for the model")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Default top k/)).toBeInTheDocument();
  });

  it("marks required fields", () => {
    renderForm();
    expect(screen.getByLabelText(/Default top k \*/)).toBeInTheDocument();
  });

  it("shows the description, which is the only guidance a builder gets", () => {
    renderForm();
    expect(
      screen.getByText("Passages returned when the model does not ask for a number"),
    ).toBeInTheDocument();
  });

  it("renders an optional string as a text input rather than falling through", () => {
    // Pydantic's anyOf: [string, null] is the shape every optional field takes.
    // Reading past the null branch is what keeps them from all becoming text
    // boxes by accident - and this one genuinely is a text box, so assert the
    // number field is what proves the branch works.
    renderForm();
    expect(screen.getByLabelText(/Default top k/)).toHaveAttribute("type", "number");
    expect(screen.getByLabelText(/Tool name/)).not.toHaveAttribute("type", "number");
  });

  it("carries the schema's bounds onto the input", () => {
    renderForm();
    const field = screen.getByLabelText(/Default top k/);
    expect(field).toHaveAttribute("min", "1");
    expect(field).toHaveAttribute("max", "50");
  });

  it("shows the default as the value, not as placeholder grey", () => {
    // A row of empty boxes under a capability that will happily run reads as
    // decisions still to make. Nothing is stored by showing it, so the field
    // keeps tracking the default if it changes in code.
    renderForm();
    expect(screen.getByLabelText(/Default top k/)).toHaveValue(5);
  });

  it("reports a number as a number, not a string", async () => {
    // Typed onto a stored value rather than into an empty box: the form is
    // controlled by its caller, which here is a spy rather than state, so the
    // field keeps showing what it was rendered with - and a field with a default
    // is never empty to begin with.
    const onChange = renderForm({ default_top_k: 1 });

    await userEvent.type(screen.getByLabelText(/Default top k/), "2");

    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ default_top_k: 12 }));
  });

  it("clearing a field unsets it rather than sending zero", async () => {
    // Zero and "unset" mean different things: unset falls back to the
    // capability's own default.
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={SCHEMA}
        value={{ default_top_k: 8 }}
        onChange={onChange}
        idPrefix="knowledge"
      />,
    );
    await userEvent.clear(screen.getByLabelText(/Default top k/));
    expect(onChange).toHaveBeenLastCalledWith({ default_top_k: undefined });
  });

  it("types into a text field one character at a time, keeping what is there", async () => {
    // The form is controlled by its caller and this one holds a spy rather than
    // state, so the assertion is about the first keystroke: a string field sends
    // the string, never a number and never `undefined`.
    const onChange = renderForm({ tool_name: "search" });

    await userEvent.type(screen.getByLabelText(/Tool name/), "!");

    expect(onChange).toHaveBeenLastCalledWith({ tool_name: "search!" });
  });

  it("clearing a text field unsets it too", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={SCHEMA}
        value={{ tool_name: "search_orders" }}
        onChange={onChange}
        idPrefix="knowledge"
      />,
    );
    await userEvent.clear(screen.getByLabelText(/Tool name/));
    expect(onChange).toHaveBeenLastCalledWith({ tool_name: undefined });
  });

  it("enforces the schema's max length on a string", () => {
    renderForm();
    expect(screen.getByLabelText(/Tool name/)).toHaveAttribute("maxlength", "64");
  });

  it("renders a boolean as a switch and reports the toggle", async () => {
    const onChange = renderForm();
    await userEvent.click(screen.getByRole("switch", { name: /Verbose/ }));
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ verbose: true }));
  });

  it("shows a switch whose default is on as on", () => {
    // The same rule as every other field: what is drawn is what will happen if
    // nobody touches it, and a switch drawn off over a capability that will run
    // with it on is the one shape of this that misleads silently.
    render(
      <SchemaForm
        schema={{ type: "object", properties: { verbose: { type: "boolean", default: true } } }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByRole("switch", { name: /Verbose/ })).toBeChecked();
  });

  it("shows a switch somebody turned off as off, over a default of on", () => {
    render(
      <SchemaForm
        schema={{ type: "object", properties: { verbose: { type: "boolean", default: true } } }}
        value={{ verbose: false }}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByRole("switch", { name: /Verbose/ })).not.toBeChecked();
  });

  it("gives a prompt the editor the agent's own instructions get", () => {
    // A prompt is paragraphs, and a one-line input for one is a field nobody can
    // see what they are editing in - and a plain textarea shows Markdown as
    // asterisks. The schema says which fields are prose, because Pydantic has no
    // notion of multiline.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            summary_prompt: {
              type: "string",
              default: "Summarise:\n{messages}",
              "x-multiline": true,
            },
            tool_name: { type: "string" },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByRole("textbox", { name: "Summary prompt" }).tagName).toBe("TEXTAREA");
    expect(screen.getByLabelText(/Tool name/).tagName).toBe("INPUT");
    // The editor's own toggle, which is what distinguishes it from a textarea,
    // on the label's row rather than one of its own under it.
    const preview = screen.getByRole("button", { name: /Preview/i });
    expect(preview).toBeVisible();
    expect(preview.parentElement).toContainElement(screen.getByText("Summary prompt"));
    expect(screen.getAllByText("Summary prompt")).toHaveLength(1);
  });

  it("points a refused prompt at the sentence explaining it", () => {
    // A generated form has to show a generated refusal, and a screen reader
    // reaches the paragraph under the field only if the control names it.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { summary_prompt: { type: "string", "x-multiline": true } },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
        errors={{ summary_prompt: "The summary prompt must contain {messages}" }}
      />,
    );

    const field = screen.getByRole("textbox", { name: "Summary prompt" });
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription(/must contain/);
  });

  it("leaves a multiline field with no default empty", () => {
    // Same rule as every other field: a shown value is the schema's default, and
    // inventing one for a field that has none reads as text the capability would
    // use.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { summary_prompt: { type: "string", "x-multiline": true } },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByRole("textbox", { name: "Summary prompt" })).toHaveValue("");
  });

  it("clears a multiline field back to unset rather than to an empty string", async () => {
    // Empty means "use the capability's own", which for a prompt is the library's
    // - storing "" would publish an agent that summarises with nothing.
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { summary_prompt: { type: "string", "x-multiline": true } },
        }}
        value={{ summary_prompt: "x" }}
        onChange={onChange}
        idPrefix="x"
      />,
    );

    await userEvent.clear(screen.getByRole("textbox", { name: "Summary prompt" }));

    expect(onChange).toHaveBeenLastCalledWith({ summary_prompt: undefined });
  });

  it("edits a multiline field the way it edits any other", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { summary_prompt: { type: "string", "x-multiline": true } },
        }}
        value={{ summary_prompt: "Summarise" }}
        onChange={onChange}
        idPrefix="x"
      />,
    );

    await userEvent.type(screen.getByRole("textbox", { name: "Summary prompt" }), "!");

    expect(onChange).toHaveBeenLastCalledWith({ summary_prompt: "Summarise!" });
  });

  it("draws a connector's plain multi-line field as a raw textarea, not the editor", () => {
    // `x-textarea` is a connector's plain config box: a textarea like the prompt
    // editor, but without the editor's Markdown toolbar - a raw config value is
    // not prose, so dressing it as Markdown would only mislead.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            manifest: { type: "string", "x-textarea": true, title: "Manifest" },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByLabelText(/Manifest/).tagName).toBe("TEXTAREA");
    expect(screen.queryByRole("button", { name: /Preview/i })).toBeNull();
  });

  it("prefers the Markdown editor when a field is marked both prose and textarea", () => {
    // The two are exclusive, and prose wins: nothing emits both, but the guard
    // that keeps a prompt in its editor rather than a bare textarea is worth
    // stating.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            summary_prompt: { type: "string", "x-multiline": true, "x-textarea": true },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByRole("button", { name: /Preview/i })).toBeVisible();
  });

  it("shows a line list's default array as its lines until somebody types", () => {
    // The backend applies the default to an omitted list, so a blank box would
    // tell the member the source is unfiltered when it is not.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            include: {
              type: "array",
              items: { type: "string" },
              "x-textarea": true,
              default: ["*.pdf", "*.md"],
              title: "Include patterns",
            },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByLabelText(/Include patterns/)).toHaveValue("*.pdf\n*.md");
  });

  it("sends an empty list when a list that has a default is cleared, and nothing otherwise", async () => {
    // Left omitted, the backend would apply the default again behind a blank box.
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            include: {
              type: "array",
              items: { type: "string" },
              "x-textarea": true,
              default: ["*.pdf"],
              title: "Include patterns",
            },
            exclude: {
              type: "array",
              items: { type: "string" },
              "x-textarea": true,
              title: "Exclude patterns",
            },
          },
        }}
        value={{ exclude: ["a"] }}
        onChange={onChange}
        idPrefix="x"
      />,
    );

    await userEvent.clear(screen.getByLabelText(/Include patterns/));
    expect(onChange).toHaveBeenLastCalledWith({ exclude: ["a"], include: [] });

    await userEvent.clear(screen.getByLabelText(/Exclude patterns/));
    expect(onChange).toHaveBeenLastCalledWith({ exclude: undefined });
  });

  it("shows a textarea's default as its value and leaves one with none empty", () => {
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            region_note: {
              type: "string",
              "x-textarea": true,
              default: "us-east-1",
              title: "Note",
            },
            manifest: { type: "string", "x-textarea": true, title: "Manifest" },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByLabelText(/Note/)).toHaveValue("us-east-1");
    expect(screen.getByLabelText(/Manifest/)).toHaveValue("");
  });

  it("clears a textarea back to unset and edits it like any other field", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { manifest: { type: "string", "x-textarea": true, title: "Manifest" } },
        }}
        value={{ manifest: "a" }}
        onChange={onChange}
        idPrefix="x"
      />,
    );

    await userEvent.type(screen.getByLabelText(/Manifest/), "b");
    expect(onChange).toHaveBeenLastCalledWith({ manifest: "ab" });

    await userEvent.clear(screen.getByLabelText(/Manifest/));
    expect(onChange).toHaveBeenLastCalledWith({ manifest: undefined });
  });

  it("points a refused textarea at the sentence explaining it", () => {
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { manifest: { type: "string", "x-textarea": true, title: "Manifest" } },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
        errors={{ manifest: "That manifest is not valid JSON" }}
      />,
    );

    const field = screen.getByLabelText(/Manifest/);
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription(/not valid JSON/);
  });

  it("shows an x-placeholder as a hint and never as the field's value", () => {
    // A connector default is a placeholder, not a value (its effective value is
    // resolved server-side), so it arrives on `x-placeholder` and the field
    // stays empty until somebody types.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            region: { type: "string", title: "Region", "x-placeholder": "us-east-1" },
            port: { type: "integer", title: "Port", "x-placeholder": "443" },
            manifest: {
              type: "string",
              "x-textarea": true,
              title: "Manifest",
              "x-placeholder": "one path per line",
            },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    const region = screen.getByLabelText(/Region/);
    expect(region).toHaveValue("");
    expect(region).toHaveAttribute("placeholder", "us-east-1");
    expect(screen.getByLabelText(/Port/)).toHaveAttribute("placeholder", "443");
    expect(screen.getByLabelText(/Manifest/)).toHaveAttribute("placeholder", "one path per line");
  });

  it("marks a refused boolean's switch, not only the sentence under it", () => {
    // A field-level refusal has to reach the control it is about: the sentence
    // renders for every kind, but assistive technology finds it through the
    // switch's own aria-invalid and aria-describedby.
    render(
      <SchemaForm
        schema={{ type: "object", properties: { verbose: { type: "boolean", title: "Verbose" } } }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
        errors={{ verbose: "Pick one" }}
      />,
    );

    const toggle = screen.getByRole("switch", { name: /Verbose/ });
    expect(toggle).toHaveAttribute("aria-invalid", "true");
    expect(toggle).toHaveAccessibleDescription(/Pick one/);
  });

  it("keeps the other fields when one changes", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={SCHEMA}
        value={{ tool_name: "search_orders" }}
        onChange={onChange}
        idPrefix="knowledge"
      />,
    );
    await userEvent.click(screen.getByRole("switch", { name: /Verbose/ }));
    expect(onChange).toHaveBeenLastCalledWith({ tool_name: "search_orders", verbose: true });
  });

  it("renders a closed set of values as a select, not a text box", () => {
    // A `Literal` is a string, so without the enum check first this would be a
    // field where anything can be typed and only the backend says no.
    renderForm();
    expect(screen.getByRole("combobox", { name: /Effort/ })).toBeInTheDocument();
  });

  it("shows a stored choice", () => {
    renderForm({ effort: "high" });
    expect(screen.getByRole("combobox", { name: /Effort/ })).toHaveTextContent("high");
  });

  it("labels a choice with what it does, when the schema says", async () => {
    // `clear_tool_results` in a dropdown is a decision somebody makes by
    // guessing, and the guess that costs money is the one that picks the
    // summarising strategy.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            strategy: {
              type: "string",
              default: "tiered",
              enum: ["tiered", "summarize"],
              "x-enum-labels": {
                tiered: "Tiered - clear tool results first",
                summarize: "Summarise older messages - one model call per run",
              },
            },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="compaction"
      />,
    );

    await userEvent.click(screen.getByRole("combobox", { name: /Strategy/ }));
    expect(
      screen.getByRole("option", { name: "Summarise older messages - one model call per run" }),
    ).toBeInTheDocument();
  });

  it("shows an unlabelled choice verbatim rather than prettifying it", () => {
    // Several of these are identifiers a person recognises - a tool id, an
    // effort level - and a picker that renamed one would be storing something
    // other than what it displayed.
    renderForm({ effort: "medium" });
    expect(screen.getByRole("combobox", { name: /Effort/ })).toHaveTextContent("medium");
  });

  it("preselects an enum's default rather than offering to leave it unset", () => {
    // With a default, "Not set" and the default are the same behaviour under two
    // names, and one of them tells the reader nothing about what will happen.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { strategy: { type: "string", default: "tiered", enum: ["tiered", "off"] } },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="compaction"
      />,
    );

    expect(screen.getByRole("combobox", { name: /Strategy/ })).toHaveTextContent("tiered");
  });

  it("shows an optional enum nobody has answered as unset", () => {
    // Not as the first option, which would claim a choice was made - and for
    // this field that choice is what turns thinking on.
    renderForm();
    expect(screen.getByRole("combobox", { name: /Effort/ })).toHaveTextContent("Not set");
  });

  it("records the choice that was picked from a closed set", async () => {
    const onChange = renderForm();

    await userEvent.click(screen.getByRole("combobox", { name: /Effort/ }));
    await userEvent.click(screen.getByRole("option", { name: "high" }));

    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ effort: "high" }));
  });

  it("unsets an enum by dropping the key, not by storing the word", async () => {
    // The same rule the rest of this form follows: an unanswered field defers to
    // the capability's own default, and "Not set" is not a value the backend
    // accepts.
    const onChange = renderForm({ effort: "high" });

    await userEvent.click(screen.getByRole("combobox", { name: /Effort/ }));
    await userEvent.click(screen.getByRole("option", { name: "Not set" }));

    expect(onChange).toHaveBeenLastCalledWith({});
  });

  it("leaves a field with no default empty rather than inventing one", async () => {
    // A shown value is the schema's default. Inventing one for a field that has
    // none would read as a value the capability would use.
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            retries: { type: "integer" },
            base_url: { type: "string", default: "https://api.acme.com" },
            // Pydantic writes this for every optional field, and it is the
            // absence of a default rather than one - rendered, it would put the
            // word `null` in the box.
            proxy: { anyOf: [{ type: "string" }, { type: "null" }], default: null },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="x"
      />,
    );

    expect(screen.getByLabelText(/Retries/)).toHaveValue(null);
    expect(screen.getByLabelText(/Base url/)).toHaveValue("https://api.acme.com");
    expect(screen.getByLabelText(/Proxy/)).toHaveValue("");
  });

  it("does not accept edits when the viewer cannot edit", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm schema={SCHEMA} value={{}} onChange={onChange} idPrefix="knowledge" disabled />,
    );
    await userEvent.type(screen.getByLabelText(/Tool name/), "x");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("shows what the server said about one field, beside that field", () => {
    render(
      <SchemaForm
        schema={SCHEMA}
        value={{}}
        onChange={vi.fn()}
        idPrefix="knowledge"
        errors={{ tool_name: "That name is already taken" }}
      />,
    );

    expect(screen.getByText("That name is already taken")).toBeInTheDocument();
    expect(screen.getByLabelText(/Tool name/)).toBeInvalid();
    // Only that one: marking every input would say the whole form is wrong.
    expect(screen.getByLabelText(/Default top k/)).not.toBeInvalid();
  });
});

/**
 * What a Pydantic secret payload looks like in JSON Schema, and the two things
 * about it this form has to get right.
 */
describe("SchemaForm on a secret payload", () => {
  const SECRET: JsonSchema = {
    type: "object",
    properties: {
      // Every payload states its own discriminator this way.
      kind: { const: "azure_openai", default: "azure_openai", type: "string", title: "Kind" },
      api_key: { type: "string", format: "password", title: "Api Key" },
      azure_endpoint: { type: "string", title: "Azure Endpoint" },
    },
    required: ["api_key", "azure_endpoint"],
  };

  it("omits a field with exactly one legal value", () => {
    // The caller supplies the kind. A control for it could only ever be wrong,
    // and here it would be a text box next to the picker that already chose it.
    render(<SchemaForm schema={SECRET} value={{}} onChange={vi.fn()} idPrefix="secret" />);
    expect(screen.queryByLabelText(/^Kind/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Azure Endpoint/)).toBeInTheDocument();
  });

  it("masks a field the schema marks as a password", () => {
    render(<SchemaForm schema={SECRET} value={{}} onChange={vi.fn()} idPrefix="secret" />);
    expect(screen.getByLabelText(/Api Key/, { selector: "input" })).toHaveAttribute(
      "type",
      "password",
    );
    expect(screen.getByLabelText(/Azure Endpoint/)).not.toHaveAttribute("type", "password");
  });

  it("renders nothing for a schema whose only property is its discriminator", () => {
    // Not an empty card with a heading over it: a shape with no fields to fill
    // in has no form.
    const { container } = render(
      <SchemaForm
        schema={{ type: "object", properties: { kind: { const: "none", type: "string" } } }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="secret"
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

/** Two masked fields and one plain one, which is what an AWS pair looks like. */
const AWS_SCHEMA: JsonSchema = {
  type: "object",
  properties: {
    aws_access_key_id: { type: "string", title: "Aws Access Key Id" },
    aws_secret_access_key: { type: "string", format: "password", title: "Aws Secret Access Key" },
    aws_session_token: { type: "string", format: "password", title: "Aws Session Token" },
  },
  required: ["aws_access_key_id", "aws_secret_access_key"],
};

describe("SchemaForm · reading back what was pasted", () => {
  it("reveals one secret field without unmasking the others", async () => {
    // A key is pasted, never typed, and a paste that went wrong - a trailing
    // newline, half a value, the wrong clipboard entry - is invisible behind
    // dots. The vault never shows a stored secret again, so this is the only
    // moment the value can be checked at all.
    render(<SchemaForm schema={AWS_SCHEMA} value={{}} onChange={vi.fn()} idPrefix="secret" />);

    await userEvent.click(screen.getByRole("button", { name: "Show Aws Secret Access Key" }));

    expect(
      screen.getByLabelText(/Aws Secret Access Key/, { selector: "input" }),
    ).not.toHaveAttribute("type", "password");
    expect(screen.getByLabelText(/Aws Session Token/, { selector: "input" })).toHaveAttribute(
      "type",
      "password",
    );
  });

  it("hides it again", async () => {
    render(<SchemaForm schema={AWS_SCHEMA} value={{}} onChange={vi.fn()} idPrefix="secret" />);

    await userEvent.click(screen.getByRole("button", { name: "Show Aws Secret Access Key" }));
    await userEvent.click(screen.getByRole("button", { name: "Hide Aws Secret Access Key" }));

    expect(screen.getByLabelText(/Aws Secret Access Key/, { selector: "input" })).toHaveAttribute(
      "type",
      "password",
    );
  });

  it("offers nothing to reveal on a field that was never masked", () => {
    render(<SchemaForm schema={AWS_SCHEMA} value={{}} onChange={vi.fn()} idPrefix="secret" />);

    expect(screen.queryByRole("button", { name: /Aws Access Key Id/ })).toBeNull();
  });
});

const LIST_SCHEMA: JsonSchema = {
  type: "object",
  properties: {
    allowed_domains: {
      // How Pydantic renders `list[str] | None`: the `items` sit on the branch,
      // not on the property.
      anyOf: [{ type: "array", items: { type: "string" } }, { type: "null" }],
      title: "Allowed domains",
      description: "Bare hostnames the agent may fetch",
    },
    tags: { type: "array", items: { type: "string" }, title: "Tags" },
    rules: { type: "array", items: { type: "object" }, title: "Rules" },
  },
};

describe("SchemaForm · a list of strings", () => {
  it("stores what was typed as a list, not as the string it was typed in", async () => {
    // The whole of the bug: before this, `resolveKind` fell through to a text
    // box and typing a hostname stored a scalar the server then refused - so
    // leaving the field blank was the only publishable path through the form.
    const onChange = vi.fn();
    render(<SchemaForm schema={LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="fetch" />);

    await userEvent.type(screen.getByLabelText(/Allowed domains/), "docs.example.com");

    expect(onChange).toHaveBeenLastCalledWith({ allowed_domains: ["docs.example.com"] });
  });

  it("keeps the separator while a second entry is being typed", async () => {
    // The field holds its own text: rendering the array back would swallow the
    // comma the moment it was typed, leaving a list nobody can add to.
    render(<SchemaForm schema={LIST_SCHEMA} value={{}} onChange={vi.fn()} idPrefix="fetch" />);

    const field = screen.getByLabelText(/Allowed domains/);
    await userEvent.type(field, "a.example.com, b.example.com");

    expect(field).toHaveValue("a.example.com, b.example.com");
  });

  it("splits on commas and whitespace, which is how a host list gets pasted", async () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="fetch" />);

    await userEvent.type(screen.getByLabelText(/Allowed domains/), "a.example.com, b.example.com");

    expect(onChange).toHaveBeenLastCalledWith({
      allowed_domains: ["a.example.com", "b.example.com"],
    });
  });

  it("shows a stored list back", () => {
    render(
      <SchemaForm
        schema={LIST_SCHEMA}
        value={{ allowed_domains: ["a.example.com", "b.example.com"] }}
        onChange={vi.fn()}
        idPrefix="fetch"
      />,
    );

    expect(screen.getByLabelText(/Allowed domains/)).toHaveValue("a.example.com, b.example.com");
  });

  it("clearing it unsets the field rather than storing an empty list", async () => {
    // `null` and `[]` are not the same answer to the server: an absent allowlist
    // allows everything, an empty one allows nothing.
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={LIST_SCHEMA}
        value={{ allowed_domains: ["a.example.com"] }}
        onChange={onChange}
        idPrefix="fetch"
      />,
    );

    await userEvent.clear(screen.getByLabelText(/Allowed domains/));

    expect(onChange).toHaveBeenLastCalledWith({ allowed_domains: undefined });
  });

  it("renders a required list the same way, with no null branch to read past", async () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="fetch" />);

    await userEvent.type(screen.getByLabelText(/Tags/), "urgent");

    expect(onChange).toHaveBeenLastCalledWith({ tags: ["urgent"] });
  });

  it("leaves a list of anything else alone", () => {
    // A list of objects is the richer editor a capability should ship itself,
    // and claiming it here would be worse than the text box it falls back to.
    render(<SchemaForm schema={LIST_SCHEMA} value={{}} onChange={vi.fn()} idPrefix="fetch" />);

    expect(screen.getByLabelText(/Rules/)).not.toHaveAttribute("placeholder");
  });
});

describe("a choice that names a service", () => {
  it("draws the service's own mark beside its label", async () => {
    // A list of search providers is read by their logos before it is read at
    // all - and the choice is the one thing on these forms that is a product
    // rather than a setting.
    render(
      <SchemaForm
        idPrefix="web"
        schema={{
          type: "object",
          properties: {
            method: {
              type: "string",
              enum: ["duckduckgo", "brave"],
              "x-enum-labels": { duckduckgo: "DuckDuckGo", brave: "Brave" },
            },
          },
        }}
        value={{ method: "brave" }}
        onChange={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByLabelText("Method"));
    const option = await screen.findByRole("option", { name: "DuckDuckGo" });
    expect(option.querySelector("svg")).not.toBeNull();
  });

  it("wears the provider's mark for a provider:model choice", async () => {
    // The image capability's shape. The mark comes off the segment before the
    // colon, with the SDK's transport suffix trimmed - `openai-responses` is
    // OpenAI to a reader, and the provider table is keyed the way the model
    // catalog is.
    render(
      <SchemaForm
        idPrefix="img"
        schema={{
          type: "object",
          properties: {
            model: {
              type: "string",
              enum: ["openai-responses:gpt-5.4", "google:gemini-3-pro-image"],
              "x-enum-labels": {
                "openai-responses:gpt-5.4": "OpenAI · GPT-5.4 (Responses)",
                "google:gemini-3-pro-image": "Google · Nano Banana Pro",
              },
            },
          },
        }}
        value={{ model: "openai-responses:gpt-5.4" }}
        onChange={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByLabelText("Model"));
    const option = await screen.findByRole("option", { name: "Google · Nano Banana Pro" });
    expect(option.querySelector("svg")).not.toBeNull();
  });

  it("leaves a choice that names no service unmarked", async () => {
    render(
      <SchemaForm
        idPrefix="reduce"
        schema={{
          type: "object",
          properties: {
            strategy: {
              type: "string",
              enum: ["truncate", "summarize"],
              "x-enum-labels": { truncate: "Truncate", summarize: "Summarize" },
            },
          },
        }}
        value={{ strategy: "truncate" }}
        onChange={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByLabelText("Strategy"));
    const option = await screen.findByRole("option", { name: "Summarize" });
    expect(option.querySelector("svg")).toBeNull();
  });
});

describe("a masked multiline field", () => {
  it("renders a textarea rather than an input, so a pasted PEM keeps its lines", () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            private_key: {
              type: "string",
              title: "Private key",
              format: "password",
              "x-textarea": true,
            },
          },
        }}
        value={{}}
        onChange={onChange}
        idPrefix="secret"
      />,
    );

    const field = screen.getByLabelText("Private key");
    // A browser strips line breaks out of an <input> value, which is how the
    // PEM's header, body and footer collapsed into a key that would not sign.
    expect(field.tagName).toBe("TEXTAREA");

    fireEvent.change(field, { target: { value: "-----BEGIN-----\nbody\n-----END-----" } });
    expect(String(onChange.mock.calls.at(-1)?.[0].private_key)).toContain("\n");
  });

  it("masks it until the reveal is pressed, because a paste is checked once", async () => {
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            private_key: {
              type: "string",
              title: "Private key",
              format: "password",
              "x-textarea": true,
            },
          },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="secret"
      />,
    );

    const field = screen.getByLabelText("Private key");
    expect(field.className).toContain("text-security:disc");

    await userEvent.click(screen.getByRole("button", { name: /Private key/ }));
    expect(screen.getByLabelText("Private key").className).not.toContain("text-security:disc");
  });
});

describe("advanced settings (#2070)", () => {
  const schema: JsonSchema = {
    type: "object",
    properties: {
      mode: { type: "string", title: "Mode", default: "fast" },
      max_results: { type: "integer", title: "Max results", default: 5, "x-advanced": true },
    },
  };

  const fold = (value: Record<string, unknown>, errors?: Record<string, string>) => {
    render(
      <SchemaForm schema={schema} value={value} onChange={vi.fn()} idPrefix="t" errors={errors} />,
    );
    return screen.getByText("Advanced settings").closest("details");
  };

  it("folds a field marked advanced and keeps the others in view", () => {
    const details = fold({});

    expect(details).not.toHaveAttribute("open");
    expect(details).toContainElement(screen.getByLabelText("Max results"));
    expect(details).not.toContainElement(screen.getByLabelText("Mode"));
  });

  it("opens where an advanced field was set", () => {
    expect(fold({ max_results: 8 })).toHaveAttribute("open");
  });

  it("opens where an advanced field was refused", () => {
    expect(fold({}, { max_results: "Too many" })).toHaveAttribute("open");
  });

  it("draws a model profile picker for a field that names one", async () => {
    const schema: JsonSchema = {
      type: "object",
      properties: {
        step_model_profile_id: {
          title: "Model for each browse step",
          anyOf: [{ type: "string", format: "uuid" }, { type: "null" }],
          "x-widget": "model-profile",
        },
      },
    };
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={schema}
        value={{ step_model_profile_id: "p-old" }}
        onChange={onChange}
        idPrefix="browser_use"
      />,
    );

    expect(screen.getByText("picked: p-old")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "choose" }));
    expect(onChange).toHaveBeenLastCalledWith({ step_model_profile_id: "p-fast" });
    await userEvent.click(screen.getByRole("button", { name: "clear" }));
    expect(onChange).toHaveBeenLastCalledWith({});
  });

  it("shows no profile picked where the field is unset", () => {
    const schema: JsonSchema = {
      type: "object",
      properties: { step_model_profile_id: { "x-widget": "model-profile" } },
    };
    render(<SchemaForm schema={schema} value={{}} onChange={vi.fn()} idPrefix="b" />);

    expect(screen.getByText("picked: none")).toBeInTheDocument();
  });
});

describe("a field shown only for some choices (#2130)", () => {
  const schema: JsonSchema = {
    type: "object",
    properties: {
      connection: {
        type: "string",
        title: "Connection",
        enum: ["built_in", "proxy"],
        default: "built_in",
      },
      proxy_url: {
        type: "string",
        title: "Proxy address",
        "x-visible-when": { field: "connection", equals: ["proxy"] },
      },
    },
  };

  it("is hidden while the deciding field holds its default", () => {
    render(<SchemaForm schema={schema} value={{}} onChange={vi.fn()} idPrefix="v" />);
    expect(screen.queryByLabelText("Proxy address")).toBeNull();
  });

  it("appears for the choice that needs it", () => {
    render(
      <SchemaForm
        schema={schema}
        value={{ connection: "proxy" }}
        onChange={vi.fn()}
        idPrefix="v"
      />,
    );
    expect(screen.getByLabelText("Proxy address")).toBeInTheDocument();
  });
});

/** Choices that depend on another field: the coding agent's models follow its harness. */
describe("x-enum-when", () => {
  const CODER: JsonSchema = {
    type: "object",
    properties: {
      harness: {
        type: "string",
        enum: ["claude_code", "codex"],
        default: "claude_code",
        title: "Coding agent",
      },
      model: {
        title: "Model",
        default: null,
        anyOf: [{ type: "string", enum: ["anthropic:a", "openai:b"] }, { type: "null" }],
        "x-enum-when": {
          field: "harness",
          choices: { claude_code: ["anthropic:a"], codex: ["openai:b"] },
        },
      },
    },
  };

  it("offers only the choices the other field allows, read with its default", async () => {
    render(<SchemaForm schema={CODER} value={{}} onChange={vi.fn()} idPrefix="coder" />);

    await userEvent.click(screen.getByLabelText("Model"));
    expect(screen.getByRole("option", { name: "anthropic:a" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "openai:b" })).toBeNull();
  });

  it("clears a choice the other field no longer allows, and keeps one it does", async () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <SchemaForm
        schema={CODER}
        value={{ harness: "claude_code", model: "anthropic:a" }}
        onChange={onChange}
        idPrefix="coder"
      />,
    );

    await userEvent.click(screen.getByLabelText("Coding agent"));
    await userEvent.click(screen.getByRole("option", { name: "codex" }));
    expect(onChange).toHaveBeenLastCalledWith({ harness: "codex", model: undefined });

    rerender(
      <SchemaForm
        schema={{
          ...CODER,
          properties: {
            ...CODER.properties,
            model: {
              ...CODER.properties!.model!,
              "x-enum-when": {
                field: "harness",
                choices: { claude_code: ["anthropic:a"], codex: ["anthropic:a", "openai:b"] },
              },
            },
          },
        }}
        value={{ harness: "claude_code", model: "anthropic:a" }}
        onChange={onChange}
        idPrefix="coder"
      />,
    );
    await userEvent.click(screen.getByLabelText("Coding agent"));
    await userEvent.click(screen.getByRole("option", { name: "codex" }));
    expect(onChange).toHaveBeenLastCalledWith({ harness: "codex", model: "anthropic:a" });
  });

  it("restores a remembered model after the save response omits the inactive choice", async () => {
    const onChange = vi.fn();
    const form = (value: Record<string, unknown>) => (
      <SchemaForm
        schema={CODER}
        value={value}
        onChange={onChange}
        idPrefix="coder"
        rememberConditionalValues
      />
    );
    const original = { harness: "claude_code", model: "anthropic:a" };
    const { rerender } = render(form(original));
    const user = userEvent.setup();

    await user.click(screen.getByLabelText("Coding agent"));
    await user.click(screen.getByRole("option", { name: "codex" }));
    expect(onChange).toHaveBeenLastCalledWith({ harness: "codex", model: undefined });

    rerender(form({ harness: "codex" }));
    await user.click(screen.getByLabelText("Coding agent"));
    await user.click(screen.getByRole("option", { name: "claude_code" }));
    expect(onChange).toHaveBeenLastCalledWith(original);
  });

  it("offers nothing for a value the map does not name", async () => {
    render(
      <SchemaForm
        schema={CODER}
        value={{ harness: "other" }}
        onChange={vi.fn()}
        idPrefix="coder"
      />,
    );
    await userEvent.click(screen.getByLabelText("Model"));
    expect(screen.queryByRole("option", { name: /anthropic|openai/ })).toBeNull();
  });
});

describe("a field of per-tool budgets", () => {
  const BUDGETS: JsonSchema = {
    type: "object",
    properties: {
      per_tool: {
        type: "object",
        title: "Most calls per tool",
        additionalProperties: { type: "integer" },
        "x-widget": "tool-budgets",
      },
    },
  };
  const CHOICES = [{ id: "email.send", label: "Email · send" }];

  it("is the budget editor rather than a text box", () => {
    render(
      <SchemaForm
        idPrefix="run_limits"
        schema={BUDGETS}
        value={{ per_tool: { "email.send": 3 } }}
        onChange={vi.fn()}
        toolChoices={CHOICES}
      />,
    );

    expect(screen.getByText("Email · send")).toBeVisible();
    expect(screen.getByRole("spinbutton")).toHaveValue(3);
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("writes the edited budgets back under the field, by tool id", () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        idPrefix="run_limits"
        schema={BUDGETS}
        value={{ per_tool: { "email.send": 3 } }}
        onChange={onChange}
        toolChoices={CHOICES}
      />,
    );

    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "9" } });

    expect(onChange).toHaveBeenLastCalledWith({ per_tool: { "email.send": 9 } });
  });

  it("drops the field when the last budget is removed", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        idPrefix="run_limits"
        schema={BUDGETS}
        value={{ per_tool: { "email.send": 3 } }}
        onChange={onChange}
        toolChoices={CHOICES}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Remove limit/ }));

    expect(onChange.mock.lastCall?.[0]).toEqual({ per_tool: undefined });
  });
});

describe("a hint on hover", () => {
  it("puts an x-hint on the label, for a pointer and a screen reader, not under the field", () => {
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: { zone: { type: "string", title: "Timezone", "x-hint": "An IANA timezone" } },
        }}
        value={{}}
        onChange={vi.fn()}
        idPrefix="hint"
      />,
    );
    expect(screen.getByText("Timezone").closest("label")).toHaveAttribute(
      "title",
      "An IANA timezone",
    );
    expect(screen.getByLabelText("Timezone. An IANA timezone")).toBeInTheDocument();
  });

  it("ticks each choice of a list of choices, named by its label", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            events: {
              type: "array",
              title: "Starts when a record is",
              items: { type: "string", enum: ["created", "updated", "deleted"] },
              default: ["created"],
              "x-enum-labels": { created: "Added", updated: "Changed", deleted: "Deleted" },
            },
          },
        }}
        value={{}}
        onChange={onChange}
        idPrefix="t"
      />,
    );

    expect(screen.getByRole("group", { name: "Starts when a record is" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Added" })).toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "Changed" }));
    expect(onChange).toHaveBeenLastCalledWith({ events: ["created", "updated"] });
    await userEvent.click(screen.getByRole("checkbox", { name: "Added" }));
    expect(onChange).toHaveBeenLastCalledWith({ events: undefined });
  });
});

/** A field that suggests the usual answers and accepts any other. */
const OPEN_SCHEMA: JsonSchema = {
  type: "object",
  properties: {
    model: {
      type: "string",
      title: "Model",
      description: "The model that decides",
      default: "jev-latest",
      "x-suggestions": ["jev-latest", "jev-preview"],
      "x-enum-labels": { "jev-latest": "Jev (latest)", "jev-preview": "Jev (preview)" },
      "x-placeholder": "jev-latest",
    },
  },
};

describe("a field that suggests rather than restricts", () => {
  function renderOpen(value: Record<string, unknown> = {}) {
    const onChange = vi.fn();
    const { container } = render(
      <SchemaForm schema={OPEN_SCHEMA} value={value} onChange={onChange} idPrefix="decide" />,
    );
    return { onChange, container };
  }

  it("is an input somebody can type into, not a closed select", () => {
    // An `<input list=...>` reports `combobox`; what matters is that it takes
    // free text, where `enum` would have rendered a select and forbidden the
    // pinned build this field exists to allow.
    renderOpen();
    const field = screen.getByRole("combobox");
    expect(field.tagName).toBe("INPUT");
    expect(field).toHaveAttribute("list", "decide-model-suggestions");
  });

  it("offers the catalog through a datalist, labelled the way a select labels its options", () => {
    const { container } = renderOpen();

    const list = container.querySelector("datalist");
    expect([...(list?.querySelectorAll("option") ?? [])].map((o) => o.value)).toEqual([
      "jev-latest",
      "jev-preview",
    ]);
    expect(list?.textContent).toContain("Jev (latest)");
  });

  it("shows the default until somebody types, and accepts a value the catalog lacks", () => {
    const { onChange } = renderOpen();
    expect(screen.getByRole("combobox")).toHaveValue("jev-latest");

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "jev-1.13.0" } });

    expect(onChange).toHaveBeenLastCalledWith({ model: "jev-1.13.0" });
  });

  it("clearing it means unset rather than an empty string", () => {
    const { onChange } = renderOpen({ model: "jev-preview" });

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "" } });

    expect(onChange).toHaveBeenLastCalledWith({});
  });
});

it("offers explicit environment cards without rewriting a legacy automatic value", async () => {
  const changed = vi.fn();
  function Environment() {
    const copyFor = useCapabilityFieldCopy("computer_use");
    const [value, setValue] = useState<Record<string, unknown>>({});
    return (
      <SchemaForm
        idPrefix="computer"
        copyFor={copyFor}
        schema={{
          properties: {
            desktop: {
              type: "string",
              default: "auto",
              enum: ["auto", "e2b", "sandbox", "local", "daemon"],
              title: "Environment",
              "x-widget": "computer-environment",
            },
          },
        }}
        value={value}
        onChange={(next) => {
          changed(next);
          setValue(next);
        }}
      />
    );
  }
  render(<Environment />);
  const group = screen.getByRole("radiogroup", { name: "Environment" });
  expect(changed).not.toHaveBeenCalled();
  expect(within(group).queryByRole("radio", { name: "Automatic" })).toBeNull();
  expect(
    within(group)
      .getAllByRole("radio")
      .map((option) => option.getAttribute("aria-label")),
  ).toEqual(["E2B", "Docker / Sandbox", "Local", "Remote computer"]);
  expect(
    within(group)
      .getAllByRole("radio")
      .every((option) => option.getAttribute("aria-checked") === "false"),
  ).toBe(true);
  await userEvent.click(within(group).getByRole("radio", { name: "E2B" }));
  expect(changed).toHaveBeenLastCalledWith({ desktop: "e2b" });
  expect(within(group).getByRole("radio", { name: "E2B" })).toHaveAttribute("aria-checked", "true");
  expect(screen.getByText(/no Sandbox connection is needed/)).toBeVisible();
});

it("shows schema option help when no localized choices are available", () => {
  render(
    <SchemaForm
      idPrefix="fallback"
      schema={{
        properties: {
          backend: {
            anyOf: [
              {
                type: "string",
                enum: ["local"],
                "x-enum-labels": { local: "Local" },
                "x-enum-descriptions": { local: "Use the approved computer" },
              },
              { type: "null" },
            ],
            default: "local",
          },
        },
      }}
      value={{}}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByRole("combobox")).toHaveAccessibleDescription("Use the approved computer");
});

it("presents browser connections as one icon card choice and writes the selected transport", async () => {
  const change = vi.fn();
  render(
    <SchemaForm
      schema={{
        type: "object",
        properties: {
          connection: {
            type: "string",
            title: "Browser",
            enum: ["built_in", "proxy", "hosted", "local"],
            default: "built_in",
            "x-widget": "browser-connection",
          },
        },
      }}
      value={{}}
      idPrefix="browser-choice"
      onChange={change}
    />,
  );
  const choices = screen.getAllByRole("radio");
  expect(choices).toHaveLength(4);
  expect(choices[0]).toHaveAttribute("aria-checked", "true");
  for (const choice of choices) expect(choice.querySelector("svg")).not.toBeNull();
  await userEvent.click(choices[3]!);
  expect(change).toHaveBeenCalledWith(expect.objectContaining({ connection: "local" }));
});

it("shows the default sandbox and describes parallel coding in cloud and desktop modes", () => {
  function CodingModes() {
    const copyFor = useCapabilityFieldCopy("coding_agent");
    return (
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            runs_on: {
              type: "string",
              enum: ["sandbox", "personal_sandbox", "this_computer"],
              default: "sandbox",
              "x-widget": "coding-environment",
            },
          },
        }}
        copyFor={copyFor}
        value={{}}
        onChange={vi.fn()}
        idPrefix="coding-modes"
      />
    );
  }
  render(<CodingModes />);
  const sandbox = screen.getByRole("radio", { name: "In the agent's sandbox", checked: true });
  expect(sandbox).toHaveAccessibleDescription(/workspace.*organization/);
  expect(
    screen.getByRole("radio", { name: "Private cloud task with my account" }),
  ).toHaveAccessibleDescription(/Claude Code and Codex in parallel in separate containers/);
  expect(screen.getByRole("radio", { name: "On this computer" })).toHaveAccessibleDescription(
    /Claude Code and Codex in parallel in separate sessions/,
  );
});

it("offers local Codex read-only and clears it when returning to a sandbox", async () => {
  const schema: JsonSchema = {
    type: "object",
    properties: {
      harness: { type: "string", default: "codex" },
      runs_on: {
        type: "string",
        enum: ["sandbox", "this_computer"],
        title: "Where it runs",
        "x-widget": "coding-environment",
        default: "sandbox",
      },
      access: {
        type: "string",
        enum: ["edit", "read_only"],
        title: "Access",
        "x-enum-when": {
          field: "harness",
          choices: { codex: ["edit"] },
          unless: { field: "runs_on", equals: ["this_computer"] },
        },
      },
    },
  };
  const onChange = vi.fn();
  render(
    <SchemaForm
      schema={schema}
      value={{ runs_on: "this_computer", access: "read_only" }}
      onChange={onChange}
      idPrefix="local"
    />,
  );
  await userEvent.click(screen.getByLabelText("Access"));
  expect(screen.getByRole("option", { name: "read_only" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("radiogroup", { name: "Where it runs" })).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: "this_computer" })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await userEvent.click(screen.getByRole("radio", { name: "sandbox" }));
  expect(onChange).toHaveBeenLastCalledWith({ runs_on: "sandbox", access: undefined });
});

it("clears a sandbox model when switching to this computer", async () => {
  const onChange = vi.fn();
  render(
    <SchemaForm
      idPrefix="coding"
      schema={{
        type: "object",
        properties: {
          runs_on: {
            type: "string",
            enum: ["sandbox", "this_computer"],
            default: "sandbox",
            "x-widget": "coding-environment",
          },
          model: {
            type: "string",
            enum: ["anthropic:claude-sonnet-4-6"],
            "x-visible-when": { field: "runs_on", equals: ["sandbox"] },
          },
        },
      }}
      value={{ runs_on: "sandbox", model: "anthropic:claude-sonnet-4-6" }}
      onChange={onChange}
    />,
  );
  await userEvent.click(screen.getByRole("radio", { name: "this_computer" }));
  expect(onChange).toHaveBeenLastCalledWith({ runs_on: "this_computer", model: undefined });
});

it("renders the catalog logo for Keenable in a search-engine choice", () => {
  const { container } = render(
    <SchemaForm
      schema={{
        type: "object",
        properties: {
          method: {
            type: "string",
            enum: ["duckduckgo", "keenable"],
            title: "Search engine",
            "x-enum-labels": { duckduckgo: "DuckDuckGo", keenable: "Keenable" },
          },
        },
      }}
      value={{ method: "keenable" }}
      onChange={vi.fn()}
      idPrefix="search"
    />,
  );
  const mark = container.querySelector<HTMLElement>('[style*="mask-image"]');
  expect(mark?.style.maskImage).toBe('url("/api/catalog/icons/keenable")');
  expect(mark?.style.backgroundColor).toBe("currentcolor");
  expect(screen.getByRole("combobox")).toHaveTextContent("Keenable");
});

it.each(["", "https://approved.example"])(
  "keeps managed CDP optional without hiding its explicit editor (%s)",
  async (endpoint) => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={{
          type: "object",
          properties: {
            cdp_url: {
              type: "string",
              title: "DevTools endpoint",
              "x-advanced": true,
              "x-managed-browser": true,
            },
          },
        }}
        value={{ cdp_url: endpoint }}
        onChange={onChange}
        idPrefix="managed"
      />,
    );
    const disclosure = screen.getByText("Advanced settings").closest("details");
    expect(disclosure?.hasAttribute("open")).toBe(Boolean(endpoint));
    expect(screen.getByLabelText("DevTools endpoint")).toHaveValue(endpoint);
    if (!endpoint) await userEvent.click(screen.getByText("Advanced settings"));
    expect(screen.getByLabelText("DevTools endpoint")).toBeVisible();
  },
);

const LINE_LIST_SCHEMA: JsonSchema = {
  type: "object",
  properties: {
    folders: {
      anyOf: [{ type: "array", items: { type: "string" } }, { type: "null" }],
      title: "Folders",
      "x-textarea": true,
    },
    tags: { type: "array", items: { type: "string" }, title: "Tags" },
  },
};

describe("SchemaForm · a text-area list of strings", () => {
  it("keeps a folder name with a space as one entry", async () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={LINE_LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="s" />);

    await userEvent.type(screen.getByLabelText(/Folders/), "/Team Docs");

    expect(onChange).toHaveBeenLastCalledWith({ folders: ["/Team Docs"] });
  });

  it("keeps a comma inside an entry", async () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={LINE_LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="s" />);

    await userEvent.type(screen.getByLabelText(/Folders/), "/Reports, 2026");

    expect(onChange).toHaveBeenLastCalledWith({ folders: ["/Reports, 2026"] });
  });

  it("starts a new entry on Enter and shows a stored list one per line", async () => {
    const onChange = vi.fn();
    render(
      <SchemaForm
        schema={LINE_LIST_SCHEMA}
        value={{ folders: ["/a"] }}
        onChange={onChange}
        idPrefix="s"
      />,
    );

    const field = screen.getByLabelText(/Folders/);
    expect(field).toHaveValue("/a");
    await userEvent.type(field, "{Enter}/b");

    expect(field).toHaveValue("/a\n/b");
    expect(onChange).toHaveBeenLastCalledWith({ folders: ["/a", "/b"] });
  });

  it("drops blank lines and stores nothing for a blank field", async () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={LINE_LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="s" />);

    const field = screen.getByLabelText(/Folders/);
    await userEvent.type(field, "/a{Enter}{Enter}  /b  ");
    expect(onChange).toHaveBeenLastCalledWith({ folders: ["/a", "/b"] });

    await userEvent.clear(field);
    expect(onChange).toHaveBeenLastCalledWith({ folders: undefined });
  });

  it("leaves a list field without the flag splitting on commas", async () => {
    const onChange = vi.fn();
    render(<SchemaForm schema={LINE_LIST_SCHEMA} value={{}} onChange={onChange} idPrefix="s" />);

    await userEvent.type(screen.getByLabelText(/Tags/), "a, b");

    expect(onChange).toHaveBeenLastCalledWith({ tags: ["a", "b"] });
  });
});
