import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps, ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TABLE_SYSTEM_COLUMNS } from "@/lib/table-system-columns";
import { TableDisplayContext } from "./table-display-context";
import { DEFAULT_TABLE_DISPLAY } from "@/lib/table-display";
import { TableGridView } from "./table-grid-view";
import { apiClient, ApiError } from "@/lib/api-client";
import { useTableViewStore } from "@/stores";
import type { ColumnDef, RecordRead } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { patch: vi.fn(), delete: vi.fn() } };
});
const deleteLater = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-deferred-delete", () => ({ useDeferredDelete: () => deleteLater }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Marks where a face would open a card; the card itself is `people/person-card-trigger`'s.
vi.mock("@/components/presence/presence", () => ({
  Presence: ({ children, card }: { children: ReactNode; card?: { name: string } }) => (
    <span data-card={card?.name}>{children}</span>
  ),
}));
vi.mock("@/hooks/use-table-principals", async () => ({
  ...(await vi.importActual<typeof import("@/hooks/use-table-principals")>(
    "@/hooks/use-table-principals",
  )),
  useTablePrincipals: () => ({
    items: [{ kind: "user", id: "u2", name: "Anna Nowak" }],
    isLoading: false,
    error: null,
  }),
}));

const columns: ColumnDef[] = [
  {
    id: "c1",
    label: "Name",
    type: "text",
    nullable: true,
    default: null,
    options: [],
    archived: false,
  },
  {
    id: "c2",
    label: "Tags",
    type: "multi_select",
    nullable: true,
    default: null,
    options: [{ id: "o1", label: "Rush", archived: false }],
    archived: false,
  },
];

const records: RecordRead[] = [
  {
    id: "r1",
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values: { c1: "Ada", c2: ["o1"] },
    revision: 1,
    created_at: "2026-09-23T00:00:00Z",
  },
];

const conflict409 = () =>
  new ApiError(409, "stale", {
    error: { code: "REVISION_CONFLICT", message: "stale", details: null },
  });

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

type GridProps = ComponentProps<typeof TableGridView>;

function gridProps(overrides: Partial<GridProps> = {}): GridProps {
  return {
    tableId: "t1",
    viewId: "all",
    columns,
    records,
    allRecordsLoaded: true,
    isLoading: false,
    sort: { by: "created_at", direction: "asc" },
    onSort: vi.fn(),
    onOpenRecord: vi.fn(),
    canEdit: true,
    ...overrides,
  };
}

function renderEditable(overrides: Partial<GridProps> = {}) {
  const props = gridProps(overrides);
  render(<TableGridView {...props} />, { wrapper });
  return props;
}

beforeEach(() => {
  vi.clearAllMocks();
  useTableViewStore.getState().reset();
  localStorage.clear();
});

describe("TableGridView", () => {
  it("uses the first two visible fields after the badge for card metadata", () => {
    const notes: ColumnDef = { ...columns[0]!, id: "c3", type: "rich_text", label: "Notes" };
    const status: ColumnDef = { ...columns[0]!, id: "c4", label: "Status" };
    const extra: ColumnDef = { ...columns[0]!, id: "c5", label: "Extra" };
    const props = gridProps({
      cards: true,
      columns: [...columns, notes, status, extra],
      records: [
        {
          ...records[0]!,
          values: { ...records[0]!.values, c3: "# Proposal\nDetails", c4: "Sent", c5: "Hidden" },
        },
        { ...records[0]!, id: "r2", values: { c1: "Kim", c3: null, c4: "New" } },
      ],
    });
    render(
      <TableDisplayContext value={{ ...DEFAULT_TABLE_DISPLAY, wrap_text: true }}>
        <TableGridView {...props} />
      </TableDisplayContext>,
      { wrapper },
    );
    const ada = screen.getByRole("button", { name: /Open record.*Ada/ });
    expect(ada).toHaveAccessibleName(/Rush.*Notes\s*Proposal.*Status\s*Sent/);
    expect(within(ada).getByText("Proposal")).toHaveClass("whitespace-pre-wrap");
    expect(ada).not.toHaveTextContent(/Details|Hidden/);
    expect(screen.getByRole("button", { name: /Open record.*Kim/ })).toHaveAccessibleName(
      /Notes\s*—.*Status\s*New/,
    );
  });

  it("opens an unnamed card even when all columns are hidden", async () => {
    const props = renderEditable({
      cards: true,
      canEdit: false,
      columns: [],
      recordColumns: columns,
    });
    await userEvent.click(screen.getByRole("button", { name: /Open record.*Unnamed record/ }));
    expect(props.onOpenRecord).toHaveBeenCalledWith(records[0]);
    expect(screen.queryByText("Ada")).toBeNull();
  });

  it("selects records without opening a card and keeps the open action separate", async () => {
    const user = userEvent.setup();
    const props = renderEditable({ cards: true });
    expect(screen.getByText("Rush")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Select row" }));
    expect(screen.getByRole("toolbar", { name: "1 selected" })).toBeInTheDocument();
    expect(props.onOpenRecord).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByRole("toolbar")).not.toBeInTheDocument();
    await user.click(screen.getByText("Ada"));
    expect(props.onOpenRecord).toHaveBeenCalledWith(records[0]);
  });
  it("shows only visible fields and no bulk controls on read-only cards", async () => {
    const user = userEvent.setup();
    const props = renderEditable({
      cards: true,
      canEdit: false,
      columns: columns.slice(0, 1),
      recordColumns: columns,
    });
    expect(screen.queryByText("Rush")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Open record.*Ada/ }));
    expect(props.onOpenRecord).toHaveBeenCalledWith(records[0]);
  });
  it("shows system metadata without exposing a cell editor", () => {
    renderEditable({ columns: [...columns, ...TABLE_SYSTEM_COLUMNS] });
    expect(screen.getByRole("columnheader", { name: /^Created$/ })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Edit created_at" })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Last updated" })).toBeVisible();
  });

  it("opens a writer's card from Created by, but not from inside an editable person cell", () => {
    const owner: ColumnDef = {
      id: "c3",
      label: "Owner",
      type: "user",
      nullable: true,
      default: null,
      options: [],
      archived: false,
    };
    const written: RecordRead = {
      id: "r1",
      table_id: "t1",
      external_id: null,
      schema_version: 1,
      values: { c1: "Ada", c3: "u2" },
      revision: 1,
      created_at: "2026-09-23T00:00:00Z",
      created_by: "u1",
      created_source: { kind: "user", id: "u1", name: "Jordan" },
    };
    renderEditable({ columns: [...columns, owner, ...TABLE_SYSTEM_COLUMNS], records: [written] });

    const cards = [...document.querySelectorAll("[data-card]")];
    expect(cards.map((face) => face.getAttribute("data-card"))).toEqual(["Jordan"]);
    const cell = screen.getByRole("button", { name: "Edit Owner" });
    expect(cell).toHaveTextContent("Anna Nowak");
    expect(cell.querySelector("[data-card]")).toBeNull();
  });

  it("heads every column with its type's icon, system columns included", () => {
    renderEditable({ columns: [...columns, ...TABLE_SYSTEM_COLUMNS] });
    // A heading per column: the gutter's has a checkbox and no icon of its own.
    const headings = screen.getAllByRole("columnheader").slice(1);
    for (const heading of headings) expect(heading.querySelector("svg")).not.toBeNull();
  });

  it("opens a Markdown cell in the record panel instead of squeezing its editor into a row", async () => {
    const rich: ColumnDef = { ...columns[0]!, type: "rich_text", label: "Notes" };
    const props = renderEditable({ columns: [rich] });
    await userEvent.click(screen.getAllByRole("button", { name: "Edit Notes" })[0]!);
    expect(props.onOpenRecord).toHaveBeenCalledWith(records[0]);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("renders one column per live column and one row per record", () => {
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={columns}
        records={records}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );
    expect(screen.getByText("Ada")).toBeInTheDocument();
    expect(screen.getByText("Rush")).toBeInTheDocument();
  });

  it("numbers the rows of a read-only table, with nothing to tick", () => {
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={columns}
        records={[records[0] as RecordRead, { ...(records[0] as RecordRead), id: "r2" }]}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );
    expect(screen.getByRole("columnheader", { name: "Row" })).toBeInTheDocument();
    expect(screen.getByText("1")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("renders a boolean cell through the cells translations", () => {
    const boolColumn: ColumnDef = {
      id: "c3",
      label: "Paid",
      type: "boolean",
      nullable: true,
      default: null,
      options: [],
      archived: false,
    };
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={[boolColumn]}
        records={[{ ...records[0], values: { c3: true } } as RecordRead]}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );
    // Ticked, as a sheet shows a yes; the word is there for a screen reader.
    expect(screen.getByText("True")).toHaveClass("sr-only");
    expect(document.querySelector("svg.lucide-check")).not.toBeNull();
  });

  it("renders a false boolean cell", () => {
    const boolColumn: ColumnDef = {
      id: "c3",
      label: "Paid",
      type: "boolean",
      nullable: true,
      default: null,
      options: [],
      archived: false,
    };
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={[boolColumn]}
        records={[{ ...records[0], values: { c3: false } } as RecordRead]}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );
    expect(screen.getByText("False")).toHaveClass("sr-only");
    expect(document.querySelector("svg.lucide-check")).toBeNull();
  });

  it("shows an em dash for an empty cell", () => {
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={[columns[0] as ColumnDef]}
        records={[{ ...records[0], values: {} } as RecordRead]}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("marks a cell an agent filled beside its value, and no other", async () => {
    const onOpenRecord = vi.fn();
    renderEditable({
      onOpenRecord,
      records: [
        {
          ...(records[0] as RecordRead),
          cell_meta: {
            c1: {
              state: "needs_review",
              agent_id: "a1",
              run_id: "run1",
              fill_id: "f1",
              sources: [],
              note: "Two people of that name.",
              filled_at: "2026-12-09T10:00:00Z",
            },
          },
        },
      ],
    });
    // The value stays its own button to edit; the mark beside it opens on why.
    expect(screen.getByRole("button", { name: "Edit Name" })).toHaveTextContent("Ada");
    await userEvent.click(screen.getByRole("button", { name: "Needs review" }));
    expect(screen.getByText("Two people of that name.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Needs review" })).toHaveLength(1);
    expect(onOpenRecord).not.toHaveBeenCalled();
  });

  it("opens the record when a row is clicked", async () => {
    const onOpenRecord = vi.fn();
    const user = userEvent.setup();
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={columns}
        records={records}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={onOpenRecord}
      />,
      { wrapper },
    );

    await user.click(screen.getByText("Ada"));

    expect(onOpenRecord).toHaveBeenCalledWith(records[0]);
  });

  it("a text column is sortable and reports the flipped direction", async () => {
    const onSort = vi.fn();
    const user = userEvent.setup();
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={columns}
        records={records}
        isLoading={false}
        sort={{ by: "c1", direction: "asc" }}
        onSort={onSort}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );

    await user.click(screen.getByRole("button", { name: "Name" }));

    expect(onSort).toHaveBeenCalledWith({ by: "c1", direction: "desc" });
  });

  it("a multi_select column is not sortable", () => {
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={columns}
        records={records}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );

    expect(screen.queryByRole("button", { name: "Tags" })).not.toBeInTheDocument();
  });

  it("shows the empty state when there are no records", () => {
    render(
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        canEdit={false}
        columns={columns}
        records={[]}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
      />,
      { wrapper },
    );
    expect(screen.getByText(/no records yet/i)).toBeInTheDocument();
  });

  describe("editable", () => {
    const second: RecordRead = { ...(records[0] as RecordRead), id: "r2", values: { c1: "Bo" } };

    it("keeps the original sizing value out of the accessibility tree while picking a person", () => {
      const reviewer: ColumnDef = { ...columns[0]!, type: "user", label: "Reviewed by" };
      renderEditable({ columns: [reviewer], records: [{ ...records[0]!, values: {} }] });
      const button = screen.getByRole("button", { name: "Edit Reviewed by" });
      const cell = button.closest("td")!;
      fireEvent.click(button);
      const picker = within(cell).getByRole("combobox", { name: "Reviewed by" });
      expect(picker).toHaveFocus();
      expect(within(cell).getByText("Choose a person")).toHaveClass("truncate");
      expect(within(cell).getByText("—").closest('[aria-hidden="true"]')).toHaveClass("h-0");
      fireEvent.keyDown(picker, { key: "Escape" });
      expect(within(cell).getByRole("button", { name: "Edit Reviewed by" })).toBeVisible();
    });

    it("edits a text cell in place and commits it on Enter", async () => {
      vi.mocked(apiClient.patch).mockResolvedValueOnce({ ...records[0], revision: 2 });
      const props = renderEditable();

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      const input = screen.getByRole("textbox");
      expect(input).toHaveFocus();
      fireEvent.change(input, { target: { value: "Grace" } });
      fireEvent.keyDown(input, { key: "Enter" });

      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
          expected_revision: 1,
          values: { c1: "Grace" },
        }),
      );
      expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
      expect(props.onOpenRecord).not.toHaveBeenCalled();
    });

    it("reopens a refused value in its cell with the server's reason, not a toast", async () => {
      vi.mocked(apiClient.patch).mockRejectedValueOnce(
        new ApiError(422, "Name: refused", {
          error: {
            code: "INVALID_RECORD",
            message: "Name: refused",
            details: { fields: [{ field: "values.c1", message: 'A name cannot contain "#"' }] },
          },
        }),
      );
      renderEditable();

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      fireEvent.change(screen.getByRole("textbox"), { target: { value: "Gr#ce" } });
      fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter" });

      const reopened = await screen.findByRole("textbox");
      expect(reopened).toHaveValue("Gr#ce");
      expect(reopened).toHaveAccessibleDescription('A name cannot contain "#"');
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("tells the page which cell is being edited, and when it no longer is", () => {
      const onEditingChange = vi.fn();
      renderEditable({ onEditingChange });
      expect(onEditingChange).toHaveBeenLastCalledWith(null);

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      expect(onEditingChange).toHaveBeenLastCalledWith({ recordId: "r1", columnId: "c1" });
      fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });

      expect(onEditingChange).toHaveBeenLastCalledWith(null);
    });

    it("tells the page of the new cell when the edit moves to another", () => {
      const onEditingChange = vi.fn();
      const two = [records[0] as RecordRead, { ...(records[0] as RecordRead), id: "r2" }];
      renderEditable({ records: two, onEditingChange });
      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);

      expect(onEditingChange).toHaveBeenLastCalledWith({ recordId: "r2", columnId: "c1" });
    });

    it("says no cell is being edited once the grid goes, mid-edit", () => {
      const onEditingChange = vi.fn();
      const props = gridProps({ onEditingChange });
      const { unmount } = render(<TableGridView {...props} />, { wrapper });
      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      expect(onEditingChange).toHaveBeenLastCalledWith({ recordId: "r1", columnId: "c1" });

      unmount();

      expect(onEditingChange).toHaveBeenLastCalledWith(null);
    });

    // The compact grid draws only the rows near the viewport, so scrolling an edit
    // away unmounts its editor while the grid stays (Codex on #3945).
    it("says no cell is being edited while the edit is scrolled out of the grid", () => {
      const onEditingChange = vi.fn();
      const many = Array.from({ length: 40 }, (_, index) => ({
        ...(records[0] as RecordRead),
        id: `r${index + 1}`,
      }));
      const { container } = render(
        <TableGridView {...gridProps({ records: many, onEditingChange })} />,
        { wrapper },
      );
      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      expect(onEditingChange).toHaveBeenLastCalledWith({ recordId: "r1", columnId: "c1" });
      const scroller = container.querySelector<HTMLElement>(".overflow-x-auto");
      if (!scroller) throw new Error("no scrolling grid");

      scroller.scrollTop = 2000;
      fireEvent.scroll(scroller);
      expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
      expect(onEditingChange).toHaveBeenLastCalledWith(null);

      scroller.scrollTop = 0;
      fireEvent.scroll(scroller);
      expect(screen.getByRole("textbox")).toBeInTheDocument();
      expect(onEditingChange).toHaveBeenLastCalledWith({ recordId: "r1", columnId: "c1" });
    });

    it("Escape leaves a cell without writing what was typed", () => {
      renderEditable();

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      const input = screen.getByRole("textbox");
      fireEvent.change(input, { target: { value: "Grace" } });
      fireEvent.keyDown(input, { key: "Escape" });
      fireEvent.blur(input);

      expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
      expect(apiClient.patch).not.toHaveBeenCalled();
    });

    it("keeps editing while focus moves inside the cell, and stops when it leaves", () => {
      const notes: ColumnDef = {
        ...(columns[0] as ColumnDef),
        id: "c4",
        label: "Notes",
        type: "long_text",
      };
      renderEditable({ columns: [notes] });

      fireEvent.click(screen.getByRole("button", { name: "Edit Notes" }));
      const area = screen.getByRole("textbox");
      // A plain Enter in a long text is a new line, not the end of the edit.
      fireEvent.keyDown(area, { key: "Enter" });
      fireEvent.blur(area, { relatedTarget: area });
      expect(screen.getByRole("textbox")).toBeInTheDocument();

      fireEvent.blur(area, { relatedTarget: document.body });
      expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    });

    it("Ctrl+Enter commits a long text", async () => {
      vi.mocked(apiClient.patch).mockResolvedValueOnce({ ...records[0], revision: 2 });
      const notes: ColumnDef = {
        ...(columns[0] as ColumnDef),
        id: "c4",
        label: "Notes",
        type: "long_text",
      };
      renderEditable({ columns: [notes] });

      fireEvent.click(screen.getByRole("button", { name: "Edit Notes" }));
      const area = screen.getByRole("textbox");
      fireEvent.change(area, { target: { value: "line" } });
      fireEvent.keyDown(area, { key: "Enter", ctrlKey: true });

      await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    });

    it("keeps editing while focus is in the cell's own popup", () => {
      renderEditable();
      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      const popup = document.createElement("div");
      popup.setAttribute("role", "listbox");
      const item = document.createElement("button");
      popup.append(item);
      document.body.append(popup);

      fireEvent.blur(screen.getByRole("textbox"), { relatedTarget: item });

      expect(screen.getByRole("textbox")).toBeInTheDocument();
      popup.remove();
    });

    it("flips a yes/no that cannot be empty with one click", async () => {
      vi.mocked(apiClient.patch).mockResolvedValueOnce({ ...records[0], revision: 2 });
      const paid: ColumnDef = {
        ...(columns[0] as ColumnDef),
        id: "c5",
        label: "Paid",
        type: "boolean",
        nullable: false,
      };
      renderEditable({
        columns: [paid],
        records: [{ ...(records[0] as RecordRead), values: { c5: true } }],
      });

      fireEvent.click(screen.getByRole("button", { name: "Edit Paid" }));

      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
          expected_revision: 1,
          values: { c5: false },
        }),
      );
    });

    it("a single choice ends the edit as soon as it is made", async () => {
      vi.mocked(apiClient.patch).mockResolvedValueOnce({ ...records[0], revision: 2 });
      const paid: ColumnDef = {
        ...(columns[0] as ColumnDef),
        id: "c5",
        label: "Paid",
        type: "boolean",
        nullable: true,
      };
      renderEditable({ columns: [paid], records: [{ ...(records[0] as RecordRead), values: {} }] });

      fireEvent.click(screen.getByRole("button", { name: "Edit Paid" }));
      fireEvent.click(screen.getByRole("combobox"));
      fireEvent.click(await screen.findByRole("option", { name: "True" }));

      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
          expected_revision: 1,
          values: { c5: true },
        }),
      );
      await waitFor(() => expect(screen.queryByRole("combobox")).not.toBeInTheDocument());
    });

    it("opens the record with the refused value waiting when a cell write conflicts", async () => {
      vi.mocked(apiClient.patch).mockRejectedValueOnce(conflict409());
      const props = renderEditable();

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      const input = screen.getByRole("textbox");
      fireEvent.change(input, { target: { value: "Grace" } });
      fireEvent.blur(input);

      await waitFor(() => expect(props.onOpenRecord).toHaveBeenCalledWith(records[0]));
      expect(useTableViewStore.getState().conflicts.r1?.c1?.pendingValues).toEqual({ c1: "Grace" });
    });

    it("leaves any other failed cell write to the hook's toast", async () => {
      vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(500, "boom", null));
      const props = renderEditable();

      fireEvent.click(screen.getAllByRole("button", { name: "Edit Name" })[0] as HTMLElement);
      const input = screen.getByRole("textbox");
      fireEvent.change(input, { target: { value: "Grace" } });
      fireEvent.blur(input);

      await waitFor(() => expect(toast.error).toHaveBeenCalled());
      expect(props.onOpenRecord).not.toHaveBeenCalled();
      expect(useTableViewStore.getState().conflicts).toEqual({});
    });

    it("opens the record from its expand button, not from a row click", async () => {
      const user = userEvent.setup();
      const props = renderEditable();

      await user.click(screen.getByRole("button", { name: "Open record" }));

      expect(props.onOpenRecord).toHaveBeenCalledWith(records[0]);
    });

    it("selects rows one by one or all at once, and clears them", async () => {
      const user = userEvent.setup();
      renderEditable({ records: [records[0] as RecordRead, second] });

      await user.click(screen.getAllByRole("checkbox", { name: "Select row" })[0] as HTMLElement);
      expect(screen.getByText("1 selected")).toBeInTheDocument();
      expect(
        screen.getByRole("checkbox", { name: "Select every row on this page" }),
      ).toHaveAttribute("data-state", "indeterminate");

      await user.click(screen.getByRole("checkbox", { name: "Select every row on this page" }));
      expect(screen.getByText("2 selected")).toBeInTheDocument();

      await user.click(screen.getAllByRole("checkbox", { name: "Select row" })[1] as HTMLElement);
      expect(screen.getByText("1 selected")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Clear selection" }));
      expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
    });

    it("shows row numbers at rest, and every checkbox once a row is ticked", async () => {
      const user = userEvent.setup();
      renderEditable({ records: [records[0] as RecordRead, second] });
      const boxes = screen.getAllByRole("checkbox", { name: "Select row" });

      // At rest the gutter reads as numbers, each box waiting under the pointer.
      expect(screen.getByText("2")).not.toHaveClass("invisible");
      for (const box of boxes) expect(box).toHaveClass("opacity-0", "group-hover/row:opacity-100");

      await user.click(boxes[0] as HTMLElement);

      // Mid-selection every row shows its box, not just the one under the pointer.
      for (const box of screen.getAllByRole("checkbox", { name: "Select row" }))
        expect(box).not.toHaveClass("opacity-0");
      expect(screen.getByText("2")).toHaveClass("invisible");
      const rows = screen.getAllByRole("row").slice(1);
      expect(rows[0]).toHaveAttribute("data-selected", "true");
      expect(rows[0]).toHaveClass("bg-primary/5");
      expect(rows[1]).not.toHaveAttribute("data-selected");
    });

    it("unselects every row from the header when all are selected", async () => {
      const user = userEvent.setup();
      renderEditable();

      const all = screen.getByRole("checkbox", { name: "Select every row on this page" });
      await user.click(all);
      await user.click(all);

      expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
    });

    it("selects a run of cells down a column with Shift and the arrow keys", async () => {
      const user = userEvent.setup();
      renderEditable({ records: [records[0] as RecordRead, second] });
      const cells = screen.getAllByRole("button", { name: /^Edit / });
      cells[0]!.focus();
      await user.keyboard("{Shift>}{ArrowDown}{/Shift}");
      expect(cells[cells.length / 2]).toHaveFocus();
    });

    it("moves between cells with the arrow keys, and stays put at an edge", async () => {
      const user = userEvent.setup();
      renderEditable({ records: [records[0] as RecordRead, second] });
      const cells = screen.getAllByRole("button", { name: /^Edit / });
      const perRow = cells.length / 2;

      cells[0]!.focus();
      await user.keyboard("{ArrowRight}");
      expect(cells[1]).toHaveFocus();
      await user.keyboard("{ArrowDown}");
      expect(cells[perRow + 1]).toHaveFocus();
      await user.keyboard("{ArrowLeft}{ArrowUp}");
      expect(cells[0]).toHaveFocus();
      await user.keyboard("{ArrowUp}{ArrowLeft}");
      expect(cells[0]).toHaveFocus();
      await user.keyboard("a");
      expect(cells[0]).toHaveFocus();
    });

    it("hands the selected records to the undoable delete, and clears them", async () => {
      const user = userEvent.setup();
      renderEditable({ records: [records[0] as RecordRead, second] });

      await user.click(screen.getByRole("checkbox", { name: "Select every row on this page" }));
      await user.click(screen.getByRole("button", { name: "Delete" }));
      await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));

      expect(deleteLater).toHaveBeenCalledWith([records[0], second]);
      expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
      expect(apiClient.delete).not.toHaveBeenCalled();
    });

    it("puts a menu on each header in place of the sort button, and a + after the last", async () => {
      const onAddColumn = vi.fn();
      const user = userEvent.setup();
      renderEditable({
        columnActions: { onSort: vi.fn(), onRename: vi.fn(), onHide: vi.fn(), onArchive: vi.fn() },
        onAddColumn,
      });

      expect(screen.getByRole("button", { name: "Name column actions" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Name" })).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Add column" }));

      expect(onAddColumn).toHaveBeenCalled();
    });

    it("offers a new-record line under the rows, and none under an empty table", async () => {
      const onAddRecord = vi.fn();
      renderEditable({ onAddRecord });
      expect(screen.getByRole("textbox", { name: /^New record:/ })).toBeInTheDocument();
    });

    it("has no new-record line where records cannot be added", () => {
      renderEditable({ records: [], onAddRecord: vi.fn() });
      expect(screen.queryByRole("textbox", { name: /^New record:/ })).toBeNull();
    });

    it("offers to add a record from the empty state", async () => {
      const onAddRecord = vi.fn();
      const user = userEvent.setup();
      renderEditable({ records: [], onAddRecord });

      expect(
        screen.getByRole("checkbox", { name: "Select every row on this page" }),
      ).toBeDisabled();
      await user.click(screen.getByRole("button", { name: "Add record" }));

      expect(onAddRecord).toHaveBeenCalled();
    });
  });
});

it("wraps full cell text and dates using view preferences without writing cells", () => {
  const source = "First line\nSecond line that stays visible";
  render(
    <TableDisplayContext
      value={{
        ...DEFAULT_TABLE_DISPLAY,
        wrap_text: true,
        date_format: "iso",
        time_format: "hidden",
      }}
    >
      <TableGridView
        tableId="t1"
        viewId="all"
        allRecordsLoaded
        columns={[columns[0]!, ...TABLE_SYSTEM_COLUMNS]}
        records={[{ ...records[0]!, values: { c1: source } }]}
        isLoading={false}
        sort={{ by: "created_at", direction: "asc" }}
        onSort={vi.fn()}
        onOpenRecord={vi.fn()}
        canEdit={false}
      />
    </TableDisplayContext>,
    { wrapper },
  );
  expect(screen.getByText(/First line/)).toHaveClass("whitespace-pre-wrap");
  expect(screen.getAllByText("2026-09-23")).toHaveLength(2);
  expect(apiClient.patch).not.toHaveBeenCalled();
});

describe("footer aggregates", () => {
  const amount: ColumnDef = {
    id: "c3",
    label: "Amount",
    type: "number",
    nullable: true,
    default: null,
    options: [],
    archived: false,
  };
  const done: ColumnDef = { ...amount, id: "c4", label: "Done", type: "boolean" };
  const priced: RecordRead[] = [
    { ...records[0]!, id: "a", values: { c1: "Ada", c3: 1250.5, c4: true } },
    { ...records[0]!, id: "b", values: { c1: "Bo", c3: 2000, c4: false } },
    { ...records[0]!, id: "c", values: { c1: "", c3: null } },
  ];
  const footer = { columns: [columns[0]!, amount, done], records: priced, viewId: "v1" };

  async function pick(user: ReturnType<typeof userEvent.setup>, trigger: string, kind: string) {
    await user.click(screen.getByRole("button", { name: trigger }));
    await user.click(await screen.findByRole("menuitemradio", { name: kind }));
  }

  it("reads Calculate until a choice, then the figure, and keeps it for the view", async () => {
    const user = userEvent.setup();
    const first = render(<TableGridView {...gridProps(footer)} />, { wrapper });

    const calculate = screen.getByRole("button", { name: "Calculate for Amount" });
    expect(calculate).toHaveTextContent("Calculate");
    expect(calculate).not.toHaveAttribute("title");
    await pick(user, "Calculate for Amount", "Sum");

    const sum = screen.getByRole("button", { name: "Amount: Sum 3,250.5" });
    expect(sum).not.toHaveAttribute("title");
    expect(JSON.parse(localStorage.getItem("agenticos:table-aggregates:t1:v1") ?? "")).toEqual({
      c3: "sum",
    });

    first.unmount();
    const again = render(<TableGridView {...gridProps(footer)} />, { wrapper });
    expect(screen.getByRole("button", { name: "Amount: Sum 3,250.5" })).toBeInTheDocument();
    again.unmount();

    render(<TableGridView {...gridProps({ ...footer, viewId: "v2" })} />, { wrapper });
    expect(screen.getByRole("button", { name: "Calculate for Amount" })).toBeInTheDocument();
  });

  it("offers each column what its cells can answer, and None puts Calculate back", async () => {
    const user = userEvent.setup();
    render(<TableGridView {...gridProps(footer)} />, { wrapper });

    await user.click(screen.getByRole("button", { name: "Calculate for Name" }));
    expect(screen.queryByRole("menuitemradio", { name: "Sum" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("menuitemradio", { name: "Empty" }));
    expect(screen.getByRole("button", { name: "Name: Empty 1" })).toBeInTheDocument();

    await pick(user, "Calculate for Done", "Checked");
    expect(screen.getByRole("button", { name: "Done: Checked 1" })).toBeInTheDocument();

    await pick(user, "Name: Empty 1", "None");
    expect(screen.getByRole("button", { name: "Calculate for Name" })).toBeInTheDocument();
  });

  it("has no average of nothing, and drops a stored choice its column no longer offers", async () => {
    localStorage.setItem("agenticos:table-aggregates:t1:v1", JSON.stringify({ c1: "sum" }));
    const user = userEvent.setup();
    render(
      <TableGridView
        {...gridProps({
          ...footer,
          columns: [columns[0]!, amount, ...TABLE_SYSTEM_COLUMNS],
          records: [{ ...records[0]!, values: { c1: "Ada" } }],
        })}
      />,
      { wrapper },
    );

    expect(screen.getByRole("button", { name: "Calculate for Name" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Calculate for Created" })).toBeInTheDocument();
    await pick(user, "Calculate for Amount", "Average");
    expect(screen.getByRole("button", { name: "Amount: Average —" })).toBeInTheDocument();
  });

  it("says a figure covers only the records loaded while more remain", async () => {
    const user = userEvent.setup();
    render(<TableGridView {...gridProps({ ...footer, allRecordsLoaded: false })} />, { wrapper });
    const note = "Over the 3 records loaded so far, not every matching one";

    await user.click(screen.getByRole("button", { name: "Calculate for Amount" }));
    expect(await screen.findByText(note)).toBeInTheDocument();
    await user.click(screen.getByRole("menuitemradio", { name: "Max" }));

    expect(screen.getByRole("button", { name: "Amount: Max 2,000" })).toHaveAttribute(
      "title",
      note,
    );
  });

  it("draws no footer under an empty table", () => {
    render(<TableGridView {...gridProps({ ...footer, records: [] })} />, { wrapper });
    expect(screen.queryByRole("button", { name: /^Calculate for/ })).not.toBeInTheDocument();
  });
});

describe("selection bar", () => {
  const second: RecordRead = { ...records[0]!, id: "r2", values: { c1: "Bo" } };
  const two = { records: [records[0]!, second] };

  async function selectAll(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole("checkbox", { name: "Select every row on this page" }));
    return screen.getByRole("toolbar", { name: "2 selected" });
  }

  it("floats the count, a clear control and the actions, and Escape clears it", async () => {
    const user = userEvent.setup();
    render(<TableGridView {...gridProps(two)} />, { wrapper });

    const bar = await selectAll(user);
    expect(bar).toHaveTextContent("2 selected");
    expect(within(bar).getByRole("button", { name: "Clear selection" })).toHaveAttribute(
      "aria-keyshortcuts",
      "Escape",
    );
    expect(within(bar).getByRole("button", { name: "Delete" })).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("toolbar")).not.toBeInTheDocument();
  });

  it("leaves Escape to a field being typed in", async () => {
    const user = userEvent.setup();
    render(
      <>
        <input aria-label="Elsewhere" />
        <TableGridView {...gridProps(two)} />
      </>,
      { wrapper },
    );
    await selectAll(user);

    fireEvent.keyDown(screen.getByRole("textbox", { name: "Elsewhere" }), { key: "Escape" });
    expect(screen.getByRole("toolbar", { name: "2 selected" })).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "Enter" });
    expect(screen.getByRole("toolbar", { name: "2 selected" })).toBeInTheDocument();
  });

  it("lets an open menu take the Escape that closes it", async () => {
    const user = userEvent.setup();
    render(<TableGridView {...gridProps(two)} />, { wrapper });
    await selectAll(user);

    await user.click(screen.getByRole("button", { name: "Calculate for Name" }));
    expect(await screen.findByRole("menu")).toBeInTheDocument();
    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
    expect(screen.getByRole("toolbar", { name: "2 selected" })).toBeInTheDocument();
  });

  it("moves a column by dropping its header on another's", () => {
    const onMoveColumn = vi.fn();
    renderEditable({ onMoveColumn, columnActions: { onSort: vi.fn(), onHide: vi.fn() } });
    const header = (key: string) => document.querySelector(`[data-column-drag="${key}"]`)!;

    fireEvent.dragStart(header("c2"), { dataTransfer: { setData: vi.fn(), effectAllowed: "" } });
    fireEvent.dragOver(header("c1"), { dataTransfer: { dropEffect: "" } });
    fireEvent.drop(header("c1"));

    expect(onMoveColumn).toHaveBeenCalledWith("c2", "c1");
  });

  it("takes no drop it did not start, and lets a drag that left or ended go", () => {
    const onMoveColumn = vi.fn();
    renderEditable({ onMoveColumn, columnActions: { onSort: vi.fn(), onHide: vi.fn() } });
    const header = (key: string) => document.querySelector(`[data-column-drag="${key}"]`)!;

    // Something dragged in from elsewhere - a file, another tab's text - is no column.
    fireEvent.dragOver(header("c1"), { dataTransfer: { dropEffect: "" } });
    expect(header("c1")).not.toHaveClass("bg-accent");

    fireEvent.dragStart(header("c2"), { dataTransfer: { setData: vi.fn(), effectAllowed: "" } });
    fireEvent.dragOver(header("c1"), { dataTransfer: { dropEffect: "" } });
    expect(header("c1")).toHaveClass("bg-accent");
    fireEvent.dragLeave(header("c2"));
    expect(header("c1")).toHaveClass("bg-accent");
    fireEvent.dragLeave(header("c1"));
    expect(header("c1")).not.toHaveClass("bg-accent");

    fireEvent.dragEnd(header("c2"));
    expect(header("c2")).not.toHaveClass("opacity-50");
    fireEvent.drop(header("c1"));
    expect(onMoveColumn).not.toHaveBeenCalled();
  });

  it("moves a column one place from its menu, and not past either end", async () => {
    const user = userEvent.setup();
    const onMoveColumn = vi.fn();
    renderEditable({ onMoveColumn, columnActions: { onSort: vi.fn(), onHide: vi.fn() } });

    await user.click(screen.getByRole("button", { name: "Name column actions" }));
    expect(screen.getByRole("menuitem", { name: "Move left" })).toHaveAttribute("data-disabled");
    await user.click(screen.getByRole("menuitem", { name: "Move right" }));

    expect(onMoveColumn).toHaveBeenCalledWith("c1", "c2");
  });

  it("makes no header draggable where the order cannot change", () => {
    renderEditable({ columnActions: { onSort: vi.fn(), onHide: vi.fn() } });

    expect(document.querySelector("[data-column-drag]")).toBeNull();
  });
});
