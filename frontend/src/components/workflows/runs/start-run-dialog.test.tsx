import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { InputField } from "@/lib/workflows/input-fields";

import { type RunEntry, StartRunDialog } from "./start-run-dialog";

function mount(props: Partial<Parameters<typeof StartRunDialog>[0]> = {}) {
  const onStart = vi.fn();
  render(
    <StartRunDialog open onOpenChange={vi.fn()} canRunLive canTest onStart={onStart} {...props} />,
  );
  return onStart;
}

function field(patch: Partial<InputField>): InputField {
  return {
    name: "email",
    label: "Email",
    type: "text",
    required: true,
    description: null,
    options: [],
    from_link: "never",
    ...patch,
  };
}

const START = { name: "Start a run" };

describe("typed fields", () => {
  it("name each field's type, so a number field is known before typing letters into it", () => {
    mount({
      testFields: [
        field({ name: "dish", label: null, type: "text" }),
        field({ name: "servings", label: null, type: "integer" }),
      ],
    });
    expect(screen.getByLabelText(/dish/)).toBeInTheDocument();
    expect(screen.getByText("Text")).toBeInTheDocument();
    expect(screen.getByText("Integer")).toBeInTheDocument();
  });
});

describe("the JSON box", () => {
  it("says where the JSON is wrong", () => {
    mount({ sampleInput: {} });
    fireEvent.change(screen.getByLabelText("Input (JSON)"), {
      target: { value: "{'title': 'Weekly menu', servings: 4,}" },
    });
    expect(
      screen.getByText("Line 1, column 2: use double quotes, not single quotes."),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Start a run" })).toBeDisabled();
  });

  it("formats valid JSON and not invalid JSON", async () => {
    mount({ sampleInput: {} });
    const box = screen.getByLabelText("Input (JSON)");
    fireEvent.change(box, { target: { value: '{"a":1}' } });
    await userEvent.click(screen.getByRole("button", { name: "Format JSON" }));
    expect(box).toHaveValue('{\n  "a": 1\n}');
    fireEvent.change(box, { target: { value: '{"a":' } });
    expect(screen.getByRole("button", { name: "Format JSON" })).toBeDisabled();
  });

  it("keeps the older message for JSON that is not an object", () => {
    mount({ sampleInput: {} });
    fireEvent.change(screen.getByLabelText("Input (JSON)"), { target: { value: "[1]" } });
    expect(screen.getByText("The input has to be a JSON object.")).toBeTruthy();
  });

  it("points a manual trigger's author to input fields, in a test run only", async () => {
    mount({ testTriggerId: "trigger.manual" });
    expect(screen.getByText(/Add input fields to the trigger/)).toBeTruthy();
    await userEvent.click(screen.getByRole("combobox", { name: "Run" }));
    await userEvent.click(screen.getByRole("option", { name: "Published version" }));
    expect(screen.queryByText(/Add input fields to the trigger/)).toBeNull();
  });

  it("says nothing of input fields for a trigger that takes none", () => {
    mount({ testTriggerId: "trigger.webhook" });
    expect(screen.queryByText(/Add input fields to the trigger/)).toBeNull();
  });
});

describe("the input of the last test", () => {
  const FIELDS = [
    field({}),
    field({ name: "seats", label: "Seats", type: "integer" }),
    field({ name: "urgent", label: "Urgent", type: "boolean" }),
    field({ name: "contract", label: "Contract", type: "file", required: false }),
  ];

  it("fills each typed field from it, a file field never", () => {
    mount({
      testFields: FIELDS,
      uploads: true,
      lastInput: { email: "a@b.co", seats: 3, urgent: true, contract: { kind: "file" } },
    });
    expect(screen.getByLabelText("Email")).toHaveValue("a@b.co");
    expect(screen.getByLabelText("Seats")).toHaveValue(3);
    expect(screen.getByRole("switch", { name: "Urgent" })).toBeChecked();
    expect(screen.getByLabelText<HTMLInputElement>(/Contract/).files).toHaveLength(0);
  });

  it("starts with the prefilled values untouched", async () => {
    const onStart = mount({
      testFields: FIELDS.slice(0, 2),
      lastInput: { email: "a@b.co", seats: 3 },
    });
    await userEvent.click(screen.getByRole("button", START));
    expect(onStart).toHaveBeenCalledWith({ mode: "test", input: { email: "a@b.co", seats: 3 } });
  });

  it("seeds the JSON box with it in place of the sample", () => {
    mount({ sampleInput: { sample: true }, lastInput: { last: 1 } });
    expect(screen.getByLabelText("Input (JSON)")).toHaveValue('{\n  "last": 1\n}');
  });

  it("is per entry: each entry opens with its own last input", async () => {
    const entries: RunEntry[] = [
      { id: "a", name: "First", fields: [], sample: { s: 1 }, lastInput: { from: "a" } },
      { id: "b", name: "Second", fields: [], sample: { s: 2 }, lastInput: null },
    ];
    mount({ entries, lastInput: { wrong: true } });
    expect(screen.getByLabelText("Input (JSON)")).toHaveValue('{\n  "from": "a"\n}');
    await userEvent.click(screen.getByRole("combobox", { name: "Start from" }));
    await userEvent.click(screen.getByRole("option", { name: "Second" }));
    expect(screen.getByLabelText("Input (JSON)")).toHaveValue('{\n  "s": 2\n}');
  });

  it("never shows it in a real run", async () => {
    mount({ lastInput: { last: 1 }, sampleInput: { sample: true } });
    await userEvent.click(screen.getByRole("combobox", { name: "Run" }));
    await userEvent.click(screen.getByRole("option", { name: "Published version" }));
    expect(screen.getByLabelText("Input (JSON)")).toHaveValue("{}");
  });

  it("does not fill a dialog that offers only a real run", () => {
    mount({ canTest: false, lastInput: { last: 1 } });
    expect(screen.getByLabelText("Input (JSON)")).toHaveValue("{}");
  });
});

describe("keeping the input for test runs", () => {
  it("offers nothing unless the caller can keep it", () => {
    mount();
    expect(screen.queryByRole("checkbox", { name: "Keep this input for test runs" })).toBeNull();
  });

  it("is off by default and reports its state with the start", async () => {
    const onStart = mount({ offerKeep: true });
    const box = screen.getByRole("checkbox", { name: "Keep this input for test runs" });
    expect(box).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", START));
    expect(onStart).toHaveBeenLastCalledWith({ mode: "test", input: {}, keep: false });
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", START));
    expect(onStart).toHaveBeenLastCalledWith({ mode: "test", input: {}, keep: true });
  });

  it("starts ticked when told the input is already kept", () => {
    mount({ offerKeep: true, keepChecked: true });
    expect(screen.getByRole("checkbox", { name: "Keep this input for test runs" })).toBeChecked();
  });

  it("is never shown for a real run", async () => {
    mount({ offerKeep: true });
    await userEvent.click(screen.getByRole("combobox", { name: "Run" }));
    await userEvent.click(screen.getByRole("option", { name: "Published version" }));
    expect(screen.queryByRole("checkbox", { name: "Keep this input for test runs" })).toBeNull();
  });

  it("is disabled, with its reason, while a file field holds a file", async () => {
    const onStart = mount({
      offerKeep: true,
      keepChecked: true,
      uploads: true,
      testFields: [field({ name: "contract", label: "Contract", type: "file" })],
    });
    await userEvent.upload(
      screen.getByLabelText("Contract"),
      new File(["%PDF"], "c.pdf", { type: "application/pdf" }),
    );
    const box = screen.getByRole("checkbox", { name: "Keep this input for test runs" });
    expect(box).toBeDisabled();
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/files can.t be kept/);
    await userEvent.click(screen.getByRole("button", START));
    expect(onStart).toHaveBeenCalledWith(expect.objectContaining({ keep: false }));
  });

  it("does not start with a kept input too large to pin, until unticked or smaller", async () => {
    const big = JSON.stringify({ x: "y".repeat(64_000) });
    const onStart = mount({ offerKeep: true, sampleInput: {} });
    fireEvent.change(screen.getByLabelText("Input (JSON)"), { target: { value: big } });
    const box = screen.getByRole("checkbox", { name: "Keep this input for test runs" });
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", START));
    expect(onStart).not.toHaveBeenCalled();
    expect(screen.getByText("Test data may take at most 64000 bytes.")).toBeTruthy();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", START));
    expect(onStart).toHaveBeenCalledWith(expect.objectContaining({ keep: false }));
  });
});
