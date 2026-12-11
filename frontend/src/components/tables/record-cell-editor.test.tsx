import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RecordCellEditor } from "./record-cell-editor";

vi.mock("./link-cell", () => ({
  LinkCell: ({ value, links }: { value: string[]; links: { label: string }[] }) => (
    <span>{`link:${value.join(",")}:${links.map((linked) => linked.label).join(",")}`}</span>
  ),
}));
vi.mock("./principal-cell", () => ({
  PrincipalCell: ({ kind, multiple }: { kind: string; multiple: boolean }) => (
    <span>{`principal:${kind}:${String(multiple)}`}</span>
  ),
}));
import type { ColumnDef } from "@/types/tables";

function column(overrides: Partial<ColumnDef>): ColumnDef {
  return {
    id: "c1",
    label: "Column",
    type: "text",
    nullable: true,
    default: null,
    options: [],
    archived: false,
    ...overrides,
  };
}

describe("RecordCellEditor", () => {
  it.each([
    ["user", "principal:user:false"],
    ["multi_user", "principal:user:true"],
    ["agent", "principal:agent:false"],
    ["multi_agent", "principal:agent:true"],
  ] as const)("picks a %s from the people or agents it may name", (type, shown) => {
    render(<RecordCellEditor column={column({ type })} value={null} onChange={vi.fn()} />);
    expect(screen.getByText(shown)).toBeInTheDocument();
  });

  it("names a worked-out no in words", () => {
    render(
      <RecordCellEditor column={column({ type: "formula" })} value={false} onChange={vi.fn()} />,
    );
    expect(screen.getByText("False")).toBeInTheDocument();
  });

  it("shows an automatic number read-only, and says a new record gets one when saved", () => {
    const numbered = column({ type: "autonumber", prefix: "AOS" });
    const { rerender } = render(
      <RecordCellEditor column={numbered} value={431} onChange={vi.fn()} />,
    );
    expect(screen.getByText("AOS-431")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();

    rerender(<RecordCellEditor column={numbered} value={null} onChange={vi.fn()} />);
    expect(screen.getByText("Given when saved")).toBeInTheDocument();
  });

  it("renders a text control and reports the edited text on blur", () => {
    const onChange = vi.fn();
    render(<RecordCellEditor column={column({ type: "text" })} value="" onChange={onChange} />);
    const input = screen.getByRole("textbox");

    fireEvent.change(input, { target: { value: "hi" } });
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.blur(input);
    expect(onChange).toHaveBeenLastCalledWith("hi");
  });

  it("does not commit a text edit until the field is blurred, so mid-typing keystrokes never race a PATCH", () => {
    const onChange = vi.fn();
    render(<RecordCellEditor column={column({ type: "text" })} value="" onChange={onChange} />);
    const input = screen.getByRole("textbox");

    fireEvent.change(input, { target: { value: "h" } });
    fireEvent.change(input, { target: { value: "hi" } });
    fireEvent.change(input, { target: { value: "hi!" } });
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.blur(input);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenLastCalledWith("hi!");
  });

  it("does not recommit an unchanged text value on blur", () => {
    const onChange = vi.fn();
    render(<RecordCellEditor column={column({ type: "text" })} value="hi" onChange={onChange} />);
    const input = screen.getByRole("textbox");

    fireEvent.blur(input);

    expect(onChange).not.toHaveBeenCalled();
  });

  it("renders a text control with a non-string stored value as empty", () => {
    render(<RecordCellEditor column={column({ type: "text" })} value={null} onChange={vi.fn()} />);
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("renders a long_text control as a textarea and reports the edited text", () => {
    const onChange = vi.fn();
    render(
      <RecordCellEditor column={column({ type: "long_text" })} value="story" onChange={onChange} />,
    );
    const textarea = screen.getByRole("textbox");
    expect(textarea).toHaveValue("story");

    fireEvent.change(textarea, { target: { value: "a longer story" } });
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.blur(textarea);
    expect(onChange).toHaveBeenLastCalledWith("a longer story");
  });

  it("renders a long_text control with a non-string stored value as empty", () => {
    render(
      <RecordCellEditor column={column({ type: "long_text" })} value={null} onChange={vi.fn()} />,
    );
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("renders a number control and reports a parsed float, or null when cleared", () => {
    const onChange = vi.fn();
    render(
      <RecordCellEditor column={column({ type: "number" })} value={1.5} onChange={onChange} />,
    );
    const input = screen.getByRole("spinbutton");

    fireEvent.change(input, { target: { value: "3.25" } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(input);
    expect(onChange).toHaveBeenLastCalledWith(3.25);

    fireEvent.change(input, { target: { value: "" } });
    fireEvent.blur(input);
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("renders a number control with a non-number stored value as empty", () => {
    render(
      <RecordCellEditor column={column({ type: "number" })} value={null} onChange={vi.fn()} />,
    );
    expect(screen.getByRole("spinbutton")).toHaveValue(null);
  });

  it("renders an integer control and truncates a fractional entry", () => {
    const onChange = vi.fn();
    render(
      <RecordCellEditor column={column({ type: "integer" })} value={null} onChange={onChange} />,
    );
    const input = screen.getByRole("spinbutton");

    fireEvent.change(input, { target: { value: "7.9" } });
    fireEvent.blur(input);

    expect(onChange).toHaveBeenLastCalledWith(7);
  });

  it("renders an integer control with a stored number value", () => {
    render(<RecordCellEditor column={column({ type: "integer" })} value={4} onChange={vi.fn()} />);
    expect(screen.getByRole("spinbutton")).toHaveValue(4);
  });

  it("renders an integer control with a non-number stored value as empty", () => {
    render(
      <RecordCellEditor column={column({ type: "integer" })} value={null} onChange={vi.fn()} />,
    );
    expect(screen.getByRole("spinbutton")).toHaveValue(null);
  });

  it("renders a Switch for a non-nullable boolean column", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <RecordCellEditor
        column={column({ type: "boolean", nullable: false })}
        value={false}
        onChange={onChange}
      />,
    );

    await user.click(screen.getByRole("switch"));

    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("renders a tri-state Select for a nullable boolean column", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <RecordCellEditor
        column={column({ type: "boolean", nullable: true })}
        value={null}
        onChange={onChange}
      />,
    );

    await user.click(screen.getByRole("combobox"));
    await user.click(screen.getByText("True"));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("a nullable boolean stored as false selects the False option", () => {
    render(
      <RecordCellEditor
        column={column({ type: "boolean", nullable: true })}
        value={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("combobox")).toHaveTextContent("False");
  });

  it("clearing the nullable boolean select reports null", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <RecordCellEditor
        column={column({ type: "boolean", nullable: true })}
        value={true}
        onChange={onChange}
      />,
    );

    await user.click(screen.getByRole("combobox"));
    await user.click(screen.getByText("Not set"));
    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("renders a date control and reports an edited date", () => {
    const onChange = vi.fn();
    render(
      <RecordCellEditor column={column({ type: "date" })} value="2026-09-23" onChange={onChange} />,
    );
    const input = document.querySelector('input[type="date"]') as HTMLInputElement;
    expect(input).toHaveValue("2026-09-23");

    fireEvent.change(input, { target: { value: "2026-10-01" } });

    expect(onChange).toHaveBeenCalledWith("2026-10-01");
  });

  it("renders a date control with a non-string stored value as empty", () => {
    render(<RecordCellEditor column={column({ type: "date" })} value={5} onChange={vi.fn()} />);
    expect(document.querySelector('input[type="date"]')).toHaveValue("");
  });

  it("renders a datetime control and reports a converted value on blur", () => {
    const onChange = vi.fn();
    render(
      <RecordCellEditor
        column={column({ type: "datetime" })}
        value="2026-09-23T10:00:00Z"
        onChange={onChange}
      />,
    );
    const input = document.querySelector('input[type="datetime-local"]') as HTMLInputElement;
    expect(input).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "2026-09-23T11:00" } });
    fireEvent.blur(input);

    expect(onChange).toHaveBeenCalled();
  });

  it("renders a datetime control with a non-string stored value as empty", () => {
    render(<RecordCellEditor column={column({ type: "datetime" })} value={5} onChange={vi.fn()} />);
    expect(document.querySelector('input[type="datetime-local"]')).toHaveValue("");
  });

  it("renders single_select options, keyed on id, with archived ones struck through", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const col = column({
      type: "single_select",
      options: [
        { id: "o1", label: "Open", archived: false },
        { id: "o2", label: "Closed", archived: true },
      ],
    });
    // The record holds the archived option - it still renders, read-only in spirit.
    render(<RecordCellEditor column={col} value="o2" onChange={onChange} />);

    await user.click(screen.getByRole("combobox"));
    const listbox = screen.getByRole("listbox");
    expect(within(listbox).getByRole("option", { name: "Closed" })).toBeInTheDocument();
    await user.click(within(listbox).getByRole("option", { name: "Open" }));

    expect(onChange).toHaveBeenCalledWith("o1");
  });

  it("an archived option not currently held is not offered", async () => {
    const user = userEvent.setup();
    const col = column({
      type: "single_select",
      options: [
        { id: "o1", label: "Open", archived: false },
        { id: "o2", label: "Closed", archived: true },
      ],
    });
    render(<RecordCellEditor column={col} value="o1" onChange={vi.fn()} />);

    await user.click(screen.getByRole("combobox"));

    expect(screen.queryByText("Closed")).not.toBeInTheDocument();
  });

  it("a single_select with a non-string stored value shows Not set", () => {
    const col = column({
      type: "single_select",
      options: [{ id: "o1", label: "Open", archived: false }],
    });
    render(<RecordCellEditor column={col} value={null} onChange={vi.fn()} />);
    expect(screen.getByRole("combobox")).toHaveTextContent(/not set/i);
  });

  it("clearing single_select reports null", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const col = column({
      type: "single_select",
      options: [{ id: "o1", label: "Open", archived: false }],
    });
    render(<RecordCellEditor column={col} value="o1" onChange={onChange} />);

    await user.click(screen.getByRole("combobox"));
    await user.click(screen.getByText("Not set"));

    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("renders a multi_select control", () => {
    const col = column({
      type: "multi_select",
      options: [{ id: "o1", label: "Rush", archived: false }],
    });
    render(<RecordCellEditor column={col} value={["o1"]} onChange={vi.fn()} />);
    expect(screen.getByText("Rush")).toBeInTheDocument();
  });

  it("renders a multi_select control with a non-array stored value as none selected", () => {
    const col = column({
      type: "multi_select",
      options: [{ id: "o1", label: "Rush", archived: false }],
    });
    render(<RecordCellEditor column={col} value={null} onChange={vi.fn()} />);
    expect(screen.getByText(/none selected/i)).toBeInTheDocument();
  });

  it("shows an inline error beside the control", () => {
    render(
      <RecordCellEditor
        column={column({ type: "text" })}
        value=""
        onChange={vi.fn()}
        error="This column is required"
      />,
    );
    expect(screen.getByText("This column is required")).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toHaveAttribute("aria-invalid", "true");
  });

  it("disables the control when asked", () => {
    render(
      <RecordCellEditor column={column({ type: "text" })} value="" onChange={vi.fn()} disabled />,
    );
    expect(screen.getByRole("textbox")).toBeDisabled();
  });

  it.each([
    ["email", "email"],
    ["url", "url"],
    ["phone", "tel"],
  ] as const)(
    "types a %s column into a %s field, trimmed, and empty as no value",
    (type, input) => {
      const onChange = vi.fn();
      render(<RecordCellEditor column={column({ type })} value="old" onChange={onChange} />);
      const field = screen.getByDisplayValue("old");
      expect(field).toHaveAttribute("type", input);

      fireEvent.change(field, { target: { value: "  new  " } });
      fireEvent.blur(field);
      fireEvent.change(field, { target: { value: "   " } });
      fireEvent.blur(field);

      expect(onChange.mock.calls).toEqual([["new"], [null]]);
    },
  );

  it("shows a stored non-text value of a contact column as empty", () => {
    render(<RecordCellEditor column={column({ type: "email" })} value={5} onChange={vi.fn()} />);
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("rates with stars, and choosing the set star again clears an optional rating", async () => {
    const onChange = vi.fn();
    render(<RecordCellEditor column={column({ type: "rating" })} value={3} onChange={onChange} />);

    expect(screen.getByRole("button", { name: "3 stars of 5" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: "5 stars of 5" }));
    await userEvent.click(screen.getByRole("button", { name: "3 stars of 5" }));

    expect(onChange.mock.calls).toEqual([[5], [null]]);
  });

  it("keeps a required rating set when its star is chosen again", async () => {
    const onChange = vi.fn();
    render(
      <RecordCellEditor
        column={column({ type: "rating", nullable: false })}
        value={2}
        onChange={onChange}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "2 stars of 5" }));

    expect(onChange).toHaveBeenCalledWith(2);
  });

  it("shows an unrated column with no star pressed", () => {
    render(
      <RecordCellEditor column={column({ type: "rating" })} value={null} onChange={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: "1 star of 5" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("edits a link through its records, named as the record was read", () => {
    render(
      <RecordCellEditor
        column={column({ type: "link", link_table_id: "t1" })}
        value={["r1"]}
        links={[{ id: "r1", label: "Atlas" }]}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByText("link:r1:Atlas")).toBeVisible();
  });

  it("starts a link with no records when the value is not a list", () => {
    render(<RecordCellEditor column={column({ type: "link" })} value={null} onChange={vi.fn()} />);
    expect(screen.getByText("link::")).toBeVisible();
  });

  it("shows a worked-out column as what it read, with nothing to edit", () => {
    const { rerender } = render(
      <RecordCellEditor column={column({ type: "rollup" })} value={35.5} onChange={vi.fn()} />,
    );
    expect(screen.getByText("35.5")).toBeVisible();
    expect(screen.queryByRole("textbox")).toBeNull();

    rerender(
      <RecordCellEditor column={column({ type: "lookup" })} value={null} onChange={vi.fn()} />,
    );
    expect(screen.getByText("Worked out from other columns")).toBeVisible();

    rerender(
      <RecordCellEditor column={column({ type: "formula" })} value={true} onChange={vi.fn()} />,
    );
    expect(screen.getByText("True")).toBeVisible();
  });
});
