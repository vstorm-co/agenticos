import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ChangeTypeDialog } from "./change-type-dialog";
import type { ColumnDef, SchemaUpdate, TableRead, TypeChangePreview } from "@/types/tables";

const state = vi.hoisted(() => ({
  preview: null as TypeChangePreview | null,
  loading: false,
  asked: [] as (SchemaUpdate | null)[],
}));
vi.mock("@/hooks/use-schema-preview", () => ({
  useSchemaPreview: (_tableId: string, change: SchemaUpdate | null) => {
    state.asked.push(change);
    return {
      data: change === null || state.preview === null ? undefined : { columns: [state.preview] },
      isFetching: change !== null && state.loading,
      isError: false,
      error: null,
    };
  },
}));

const placed: ColumnDef = {
  id: "c1",
  label: "Placed",
  type: "datetime",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};
const note: ColumnDef = { ...placed, id: "c2", label: "Note", type: "text" };

const table: TableRead = {
  id: "t1",
  name: "Orders",
  description: null,
  visibility: "private",
  owner_user_id: null,
  schema_version: 4,
  archived_at: null,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: null,
  can_edit: true,
  can_restore: false,
  can_manage: true,
  columns: [placed, note],
};

function previewOf(overrides: Partial<TypeChangePreview>): TypeChangePreview {
  return {
    column_id: "c1",
    label: "Placed",
    from_type: "datetime",
    to_type: "date",
    unchanged: 0,
    rewritten: 1,
    unconvertible: 0,
    can_clear: true,
    losses: "none",
    examples: [{ before: "2026-12-09T23:30:00+00:00", after: "2026-12-10" }],
    ...overrides,
  };
}

beforeEach(() => {
  state.preview = null;
  state.loading = false;
  state.asked = [];
});

function open(onChange = vi.fn(), column: ColumnDef | null = placed) {
  render(
    <ChangeTypeDialog
      table={table}
      column={column}
      onOpenChange={vi.fn()}
      onChange={onChange}
      isSaving={false}
      error={null}
    />,
  );
  return onChange;
}

describe("ChangeTypeDialog", () => {
  it("offers only the types the values read as, and previews the chosen one", async () => {
    const user = userEvent.setup();
    state.preview = previewOf({});
    const onChange = open();
    expect(state.asked.at(-1)).toBeNull();
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();

    await user.click(screen.getByRole("combobox", { name: "New type" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Text",
      "Long text",
      "Date",
    ]);
    await user.click(screen.getByRole("option", { name: "Date" }));

    const asked = state.asked.at(-1) as SchemaUpdate;
    expect(asked.expected_version).toBe(4);
    expect(asked.columns.map((column) => column.type)).toEqual(["date", "text"]);
    expect(asked.time_zone).toBeTruthy();
    expect(screen.getByText("1 value is rewritten, none stays as it is.")).toBeInTheDocument();
    expect(screen.getByText("2026-12-10")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Change type" }));
    expect(onChange).toHaveBeenCalledWith({
      ...asked,
      clear_unconvertible: [],
      expected_losses: {},
    });
  });

  it("waits for the person to agree before emptying values that do not convert", async () => {
    const user = userEvent.setup();
    state.preview = previewOf({
      column_id: "c2",
      label: "Note",
      from_type: "text",
      to_type: "integer",
      rewritten: 0,
      unconvertible: 3,
      losses: "lots-x3",
      examples: [{ before: "lots", after: null }],
    });
    const onChange = open(vi.fn(), note);

    await user.click(screen.getByRole("combobox", { name: "New type" }));
    await user.click(screen.getByRole("option", { name: "Integer" }));
    expect(screen.getByText("3 values do not read as Integer.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();

    await user.click(screen.getByRole("checkbox", { name: /Empty these 3 cells/ }));
    await user.click(screen.getByRole("button", { name: "Change type" }));

    expect(onChange.mock.calls[0]?.[0]).toMatchObject({
      clear_unconvertible: ["c2"],
      expected_losses: { c2: "lots-x3" },
    });
  });

  it("lets an agreement lapse when the preview shows other values to empty", async () => {
    // #3959 review: the tick survived a new preview, and the save emptied values
    // written after the person agreed.
    const user = userEvent.setup();
    state.preview = previewOf({
      column_id: "c2",
      from_type: "text",
      to_type: "integer",
      unconvertible: 1,
      losses: "first",
      examples: [{ before: "lots", after: null }],
    });
    const onChange = vi.fn();
    const dialog = () => (
      <ChangeTypeDialog
        table={table}
        column={note}
        onOpenChange={vi.fn()}
        onChange={onChange}
        isSaving={false}
        error={null}
      />
    );
    const { rerender } = render(dialog());
    await user.click(screen.getByRole("combobox", { name: "New type" }));
    await user.click(screen.getByRole("option", { name: "Integer" }));
    await user.click(screen.getByRole("checkbox", { name: /Empty this cell/ }));
    expect(screen.getByRole("button", { name: "Change type" })).toBeEnabled();

    state.preview = { ...state.preview, losses: "second" };
    rerender(dialog());

    expect(screen.getByRole("checkbox", { name: /Empty this cell/ })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();
    state.loading = true;
    rerender(dialog());
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("says when the values are still being read, and shows a refused change", async () => {
    const user = userEvent.setup();
    state.loading = true;
    const refused = new Error("Somebody changed the columns first");
    render(
      <ChangeTypeDialog
        table={table}
        column={placed}
        onOpenChange={vi.fn()}
        onChange={vi.fn()}
        isSaving={false}
        error={refused}
      />,
    );
    await user.click(screen.getByRole("combobox", { name: "New type" }));
    await user.click(screen.getByRole("option", { name: "Text" }));

    expect(screen.getByText("Reading the values…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();
    expect(screen.getByText("Somebody changed the columns first")).toBeInTheDocument();
  });

  it("starts over for another column, sends nothing before a type and closes on Cancel", async () => {
    const user = userEvent.setup();
    state.preview = previewOf({});
    const onChange = vi.fn();
    const onOpenChange = vi.fn();
    const dialog = (column: ColumnDef) => (
      <ChangeTypeDialog
        table={table}
        column={column}
        onOpenChange={onOpenChange}
        onChange={onChange}
        isSaving={false}
        error={null}
      />
    );
    const { rerender } = render(dialog(placed));
    // Enter in the form before a type is chosen sends nothing.
    fireEvent.submit(screen.getByRole("combobox", { name: "New type" }).closest("form")!);
    expect(onChange).not.toHaveBeenCalled();
    await user.click(screen.getByRole("combobox", { name: "New type" }));
    await user.click(screen.getByRole("option", { name: "Date" }));
    expect(state.asked.at(-1)).not.toBeNull();

    rerender(dialog(note));
    expect(state.asked.at(-1)).toBeNull();
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("stays closed without a column", () => {
    open(vi.fn(), null);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
