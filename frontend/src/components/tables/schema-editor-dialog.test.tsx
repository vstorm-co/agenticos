import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SchemaEditorDialog } from "./schema-editor-dialog";
import { ApiError } from "@/lib/api-client";
import type { ColumnInput, SchemaUpdate, TableRead, TypeChangePreview } from "@/types/tables";

const preview = vi.hoisted(() => ({
  columns: [] as TypeChangePreview[],
  asked: [] as (SchemaUpdate | null)[],
}));
vi.mock("@/hooks/use-schema-preview", () => ({
  useSchemaPreview: (_tableId: string, change: SchemaUpdate | null) => {
    preview.asked.push(change);
    return {
      data: change === null ? undefined : { columns: preview.columns },
      isFetching: false,
      isError: false,
    };
  },
}));

beforeEach(() => {
  preview.columns = [];
  preview.asked = [];
});

function table(overrides: Partial<TableRead> = {}): TableRead {
  return {
    id: "t1",
    name: "Orders",
    description: null,
    visibility: "private",
    owner_user_id: null,
    schema_version: 1,
    archived_at: null,
    created_at: "2026-09-23T00:00:00Z",
    updated_at: null,
    can_edit: true,
    can_restore: false,
    can_manage: true,
    columns: [
      {
        id: "c1",
        label: "Customer",
        type: "text",
        nullable: true,
        default: null,
        options: [],
        archived: false,
      },
      {
        id: "c2",
        label: "Status",
        type: "single_select",
        nullable: true,
        default: null,
        options: [{ id: "o1", label: "Open", archived: false }],
        archived: false,
      },
    ],
    ...overrides,
  };
}

describe("SchemaEditorDialog", () => {
  it("saves a choice color and default together", async () => {
    const status = table().columns[1]!;
    const onSave = vi.fn();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({ columns: [status] })}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "1 option" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Color for Open" }));
    await userEvent.click(screen.getByRole("option", { name: "Green" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Default value" }));
    await userEvent.click(screen.getByRole("option", { name: "Open" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({
          default: "o1",
          options: [expect.objectContaining({ id: "o1", color: "green" })],
        }),
      ],
      expect.objectContaining({ clear_unconvertible: [] }),
    );
  });

  it("saves a customized rich-text template as the shared column default", async () => {
    const onSave = vi.fn();
    const existing = table();
    const first = existing.columns[0]!;
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({ columns: [{ ...first, type: "rich_text", default: "# Original" }] })}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );
    await userEvent.click(screen.getByRole("combobox", { name: "Choose a starting template" }));
    await userEvent.click(screen.getByRole("option", { name: "Meeting notes" }));
    expect(screen.getByRole("textbox", { name: "Default document template" })).toHaveValue(
      "# Meeting notes\n\n## Agenda\n\n- \n\n## Decisions\n\n- \n\n## Action items\n\n- \n",
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Default document template" }), {
      target: { value: "# My template" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith(
      [expect.objectContaining({ id: first.id, type: "rich_text", default: "# My template" })],
      expect.objectContaining({ clear_unconvertible: [] }),
    );
  });

  it("seeds one row per existing column", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    expect(screen.getByDisplayValue("Customer")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Status")).toBeInTheDocument();
  });

  it("offers a saved column only the types its values convert to, and says what saving does", async () => {
    const onSave = vi.fn();
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({
          columns: [{ ...table().columns[0]!, default: "n/a" }, table().columns[1]!],
        })}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );
    const [customer, status] = screen.getAllByRole("combobox", { name: "Column type" });
    await user.click(customer as HTMLElement);
    // Text can become a number, not a list of choices.
    expect(screen.getByRole("option", { name: "Integer" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Multi select" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Integer" }));
    expect(screen.getByText(/Saving turns every value from Text into Integer/)).toBeInTheDocument();

    await user.click(status as HTMLElement);
    await user.click(screen.getByRole("option", { name: "Text" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    const [savedCustomer, savedStatus] = onSave.mock.calls[0]?.[0] as ColumnInput[];
    // The old type's default goes, and a choice turned text keeps no options.
    expect(savedCustomer).toMatchObject({ type: "integer", default: null });
    expect(savedStatus).toMatchObject({ type: "text", options: [] });
  });

  it("previews only the type changes, and saves a lossy one once its cells may be emptied", async () => {
    const onSave = vi.fn();
    const user = userEvent.setup();
    preview.columns = [
      {
        column_id: "c1",
        label: "Customer",
        from_type: "text",
        to_type: "integer",
        unchanged: 0,
        rewritten: 2,
        unconvertible: 1,
        can_clear: true,
        losses: "lots",
        examples: [
          { before: "3", after: "3" },
          { before: "lots", after: null },
        ],
      },
    ];
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );
    expect(preview.asked.at(-1)).toBeNull();

    const [customer] = screen.getAllByRole("combobox", { name: "Column type" });
    await user.click(customer as HTMLElement);
    await user.click(screen.getByRole("option", { name: "Integer" }));
    await user.type(screen.getAllByRole("textbox", { name: "Column label" })[0]!, " name");

    // A label being typed does not change what is previewed.
    const asked = preview.asked.at(-1) as SchemaUpdate;
    expect(asked.columns.map((column) => [column.label, column.type])).toEqual([
      ["Customer", "integer"],
      ["Status", "single_select"],
    ]);
    expect(asked.time_zone).toBeTruthy();
    expect(screen.getByText("1 value does not read as Integer.")).toBeInTheDocument();
    expect(screen.getByText("does not convert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    // Ticked and unticked again, the cells are kept and the save waits once more.
    await user.click(screen.getByRole("checkbox", { name: /Empty this cell/ }));
    await user.click(screen.getByRole("checkbox", { name: /Empty this cell/ }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /Empty this cell/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave.mock.calls[0]?.[1]).toMatchObject({
      clear_unconvertible: ["c1"],
      expected_losses: { c1: "lots" },
    });
  });

  it("holds the save while a required column holds values that do not convert", async () => {
    const user = userEvent.setup();
    preview.columns = [
      {
        column_id: "c1",
        label: "Customer",
        from_type: "text",
        to_type: "integer",
        unchanged: 0,
        rewritten: 0,
        unconvertible: 2,
        can_clear: false,
        losses: "two",
        examples: [],
      },
    ];
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    const [customer] = screen.getAllByRole("combobox", { name: "Column type" });
    await user.click(customer as HTMLElement);
    await user.click(screen.getByRole("option", { name: "Integer" }));

    expect(screen.getByText(/A required column cannot be emptied/)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("says text becoming a choice takes its values as the choices", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getAllByRole("combobox", { name: "Column type" })[0] as HTMLElement);
    await user.click(screen.getByRole("option", { name: "Single select" }));
    expect(screen.getByText(/each different value becomes one of its choices/)).toBeInTheDocument();
  });

  it("editing a column's label updates the row", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    const label = screen.getByDisplayValue("Customer");

    await user.clear(label);
    await user.type(label, "Client");

    expect(screen.getByDisplayValue("Client")).toBeInTheDocument();
  });

  it("archives an existing column into the Archived section, and restores it", async () => {
    const onSave = vi.fn();
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Archive Customer" }));
    expect(screen.getAllByLabelText("Column label")).toHaveLength(1);
    expect(screen.getByText(/^Archived columns/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave.mock.calls[0]?.[0][0]).toMatchObject({ label: "Customer", archived: true });

    await user.click(screen.getByRole("button", { name: "Restore" }));
    expect(screen.getAllByLabelText("Column label")).toHaveLength(2);
    expect(screen.queryByText(/^Archived columns/)).not.toBeInTheDocument();
  });

  it("adds a new blank column with a removable row, and removes it", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );

    await user.click(screen.getByRole("button", { name: /add column/i }));
    expect(screen.getAllByLabelText("Column label")).toHaveLength(3);

    await user.click(screen.getByRole("button", { name: /remove column/i }));
    expect(screen.getAllByLabelText("Column label")).toHaveLength(2);
  });

  it("a new column has no archive button, since nothing exists yet to archive", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({ columns: [] })}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    expect(screen.queryByRole("button", { name: /^Archive/ })).not.toBeInTheDocument();
  });

  it("makes a column required with its switch, and optional again", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    const required = screen.getAllByRole("switch", { name: "Required" });
    expect(required[0]).not.toBeChecked();

    await user.click(required[0] as HTMLElement);
    expect(required[0]).toBeChecked();
    await user.click(required[0] as HTMLElement);
    expect(required[0]).not.toBeChecked();
  });

  it("shows option rows for a single_select column, each archived and restored in place", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: "1 option" }));
    expect(screen.getByDisplayValue("Open")).toBeEnabled();

    await user.click(screen.getByRole("button", { name: "Archive Open" }));
    expect(screen.getByDisplayValue("Open")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Restore Open" }));
    expect(screen.getByDisplayValue("Open")).toBeEnabled();
  });

  it("adds and renames an option on a select column", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: "1 option" }));

    await user.click(screen.getByRole("button", { name: /add option/i }));
    const optionInputs = screen.getAllByLabelText("Option label");
    expect(optionInputs).toHaveLength(2);

    await user.type(optionInputs[1] as HTMLElement, "Closed");

    expect(screen.getByDisplayValue("Closed")).toBeInTheDocument();
  });

  it("keeps a multi-select default on a new option when the option is renamed", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({ columns: [] })}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: /add column/i }));
    fireEvent.change(screen.getByLabelText("Column label"), { target: { value: "Tags" } });
    await user.click(screen.getByRole("combobox", { name: "Column type" }));
    await user.click(screen.getByRole("option", { name: "Multi select" }));
    await user.click(screen.getByRole("button", { name: /add option/i }));
    await user.type(screen.getByLabelText("Option label"), "Open");
    await user.click(screen.getByRole("button", { name: "Default value" }));
    await user.click(screen.getByRole("checkbox", { name: "Open" }));
    await user.keyboard("{Escape}");
    await user.type(screen.getByLabelText("Option label"), "ed");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave.mock.calls[0]?.[0][0]).toMatchObject({
      label: "Tags",
      options: [expect.objectContaining({ label: "Opened" })],
    });
    expect(onSave.mock.calls[0]?.[0][0].default).toEqual(["Opened"]);
  });

  it("a newly added option can be removed, since it has no id yet to archive", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: "1 option" }));

    await user.click(screen.getByRole("button", { name: /add option/i }));
    expect(screen.getAllByLabelText("Option label")).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: /remove option/i }));

    expect(screen.getAllByLabelText("Option label")).toHaveLength(1);
  });

  it("an existing option has no remove control, only archive", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    expect(screen.queryByRole("button", { name: /remove option/i })).not.toBeInTheDocument();
  });

  it("a new column's own type select is not locked and can pick single_select to reveal option controls", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({ columns: [] })}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: /add column/i }));

    const typeSelect = screen.getByRole("combobox", { name: "Column type" });
    expect(typeSelect).toBeEnabled();
    await user.click(typeSelect);
    await user.click(screen.getByRole("option", { name: "Single select" }));

    expect(screen.getByRole("button", { name: /add option/i })).toBeInTheDocument();
  });

  it("gives a new autonumber column the prefix typed for it", async () => {
    const onSave = vi.fn();
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({ columns: [] })}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: /add column/i }));
    await user.type(screen.getByRole("textbox", { name: "Column label" }), "Ticket");
    await user.click(screen.getByRole("combobox", { name: "Column type" }));
    await user.click(screen.getByRole("option", { name: "Automatic number" }));
    await user.type(screen.getByRole("textbox", { name: "Prefix" }), "TK");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave.mock.calls[0]?.[0][0]).toMatchObject({ type: "autonumber", prefix: "TK" });
  });

  it("shows field-level errors from the server beside the offending row", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={
          new ApiError(422, "invalid", {
            error: {
              code: "INVALID_SCHEMA",
              message: "invalid",
              details: {
                fields: [
                  { field: "columns.0.type", message: "Type cannot change" },
                  { field: "columns.0.default", message: "Default does not fit" },
                  { field: "columns.0.nullable", message: "Cannot become required" },
                  { field: "columns.1.options", message: "Too many options" },
                ],
              },
            },
          })
        }
      />,
    );
    expect(screen.getByText("Type cannot change")).toBeInTheDocument();
    expect(screen.getByText("Default does not fit")).toBeInTheDocument();
    expect(screen.getByText("Cannot become required")).toBeInTheDocument();
    expect(screen.getByText("Too many options")).toBeInTheDocument();
  });

  it("shows a field-level error for a blank or cleared column label", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={
          new ApiError(422, "invalid", {
            error: {
              code: "VALIDATION_ERROR",
              message: "invalid",
              details: { fields: [{ field: "columns.0.label", message: "Cannot be blank" }] },
            },
          })
        }
      />,
    );
    expect(screen.getByText("Cannot be blank")).toBeInTheDocument();
  });

  it("shows a dialog-level message for a failure the server named no field for", () => {
    // A schema-version conflict (`current_version`) or a dependency refusal
    // (`dependents`) is not a field problem - `details.fields` is absent, so
    // without a fallback, Save would appear to do nothing.
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={
          new ApiError(409, "The schema changed since you opened it.", {
            error: {
              code: "SCHEMA_VERSION_CONFLICT",
              message: "The schema changed since you opened it.",
              details: { expected_version: 1, current_version: 2 },
            },
          })
        }
      />,
    );
    expect(screen.getByText("The schema changed since you opened it.")).toBeInTheDocument();
  });

  it("lists what still uses a removed column instead of a bare refusal", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={
          new ApiError(409, "Other resources depend on this and must be changed first", {
            error: {
              code: "SCHEMA_DEPENDENCY",
              message: "Other resources depend on this and must be changed first",
              details: { dependents: [{ kind: "table_view", id: "v1", name: "Board" }] },
            },
          })
        }
      />,
    );
    expect(screen.getByText("Board")).toBeInTheDocument();
    expect(
      screen.queryByText("Other resources depend on this and must be changed first"),
    ).not.toBeInTheDocument();
  });

  it("shows no dialog-level message when every problem already landed on a row", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={
          new ApiError(422, "invalid", {
            error: {
              code: "INVALID_SCHEMA",
              message: "invalid",
              details: { fields: [{ field: "columns.0.type", message: "Type cannot change" }] },
            },
          })
        }
      />,
    );
    expect(screen.getByText("Type cannot change")).toBeInTheDocument();
    expect(screen.queryByText("invalid")).not.toBeInTheDocument();
  });

  it("submits the rows without their local key", async () => {
    const onSave = vi.fn();
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );

    await user.click(screen.getByRole("button", { name: /^save$/i }));

    expect(onSave).toHaveBeenCalledTimes(1);
    const [submitted] = onSave.mock.calls[0] as [Array<Record<string, unknown>>];
    expect(submitted).toHaveLength(2);
    expect(submitted[0]).not.toHaveProperty("key");
    expect(submitted[0]?.label).toBe("Customer");
  });

  it("disables save while saving", () => {
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={true}
        error={null}
      />,
    );
    expect(screen.getByRole("button", { name: /^save$/i })).toBeDisabled();
  });

  it("cancel closes the dialog without saving", async () => {
    const onOpenChange = vi.fn();
    const onSave = vi.fn();
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={onOpenChange}
        table={table()}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );

    await user.click(screen.getByRole("button", { name: /cancel/i }));

    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("re-seeds its rows when reopened on a new schema version", () => {
    const { rerender } = render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );

    rerender(
      <SchemaEditorDialog
        open={false}
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    rerender(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({
          schema_version: 2,
          columns: [
            {
              id: "c3",
              label: "New column",
              type: "text",
              nullable: true,
              default: null,
              options: [],
              archived: false,
            },
          ],
        })}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );

    expect(screen.getByDisplayValue("New column")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("Customer")).not.toBeInTheDocument();
  });

  it("does not re-seed rows while the dialog stays open and the schema version is unchanged", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    const label = screen.getByDisplayValue("Customer");
    await user.clear(label);
    await user.type(label, "Edited");

    rerender(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );

    expect(screen.getByDisplayValue("Edited")).toBeInTheDocument();
  });

  it("edits a formula column's formula, and keeps a link's table and a lookup's reading", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn();
    const base = table().columns[0]!;
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({
          columns: [
            { ...base, id: "c-price", label: "Price", type: "number" },
            { ...base, id: "c-items", label: "Items", type: "link", link_table_id: "t2" },
            {
              ...base,
              id: "c-names",
              label: "Names",
              type: "lookup",
              link_column_id: "c-items",
              target_column_id: "p1",
            },
            { ...base, id: "c-total", label: "Total", type: "formula", formula: "{Price} * 2" },
          ],
        })}
        onSave={onSave}
        isSaving={false}
        error={null}
      />,
    );

    // A worked-out column has nothing to require of a record.
    expect(screen.getAllByRole("switch")).toHaveLength(2);
    const formula = screen.getByLabelText("Formula");
    await user.clear(formula);
    await user.type(formula, "{{Price} * 3");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const saved = onSave.mock.calls[0]?.[0] as ColumnInput[];
    expect(saved.find((column) => column.id === "c-total")?.formula).toBe("{Price} * 3");
    expect(saved.find((column) => column.id === "c-items")).toMatchObject({
      link_table_id: "t2",
      formula: null,
    });
    expect(saved.find((column) => column.id === "c-names")).toMatchObject({
      link_column_id: "c-items",
      target_column_id: "p1",
    });
  });

  it("says why a formula was refused in the reader's words, under that formula", () => {
    const base = table().columns[0]!;
    const refused = new ApiError(422, "That is not something a formula can contain", {
      error: {
        code: "INVALID_SCHEMA",
        message:
          "Write decimals with a dot, such as 1.23: a comma separates a function's arguments",
        details: {
          fields: [{ field: "columns.1.formula", message: "Write decimals with a dot…" }],
          formula: { reason: "decimal_comma", params: {} },
        },
      },
    });
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table({
          columns: [
            { ...base, id: "c-price", label: "Price", type: "number" },
            { ...base, id: "c-gross", label: "Gross", type: "formula", formula: "{Price} * 1,23" },
          ],
        })}
        onSave={vi.fn()}
        isSaving={false}
        error={refused}
      />,
    );

    expect(
      screen.getByText(
        "Write decimals with a dot, such as 1.23. A comma separates a function's arguments.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Formula")).toHaveAttribute("aria-invalid", "true");
  });

  it("offers a new row every type but those that read through a link", async () => {
    const user = userEvent.setup();
    render(
      <SchemaEditorDialog
        open
        onOpenChange={vi.fn()}
        table={table()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Add column" }));
    const types = screen.getAllByRole("combobox", { name: "Column type" });
    await user.click(types[types.length - 1]!);

    expect(screen.getByRole("option", { name: "Formula" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Lookup" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Link" })).toBeNull();
  });
});
