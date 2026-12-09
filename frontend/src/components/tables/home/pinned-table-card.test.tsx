import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PinnedTableCard } from "./pinned-table-card";
import { dayKey } from "@/lib/calendar-dates";
import type { ColumnDef, RecordRead, TableListItem, TableViewRead } from "@/types/tables";

const state: {
  views: Partial<TableViewRead>[];
  columns: ColumnDef[];
  records: Partial<RecordRead>[];
  calendar: unknown;
} = { views: [], columns: [], records: [], calendar: undefined };

vi.mock("@/hooks/use-tables", () => ({
  useTable: () => ({ table: { columns: state.columns } }),
}));
vi.mock("@/hooks/use-table-views", () => ({ useTableViews: () => ({ views: state.views }) }));
vi.mock("@/hooks/use-table-records", () => ({
  useTableRecords: () => ({ records: state.records }),
}));
vi.mock("@/hooks/use-table-calendar", () => ({
  useTableCalendar: () => ({ data: state.calendar }),
}));

function column(id: string, overrides: Partial<ColumnDef> = {}): ColumnDef {
  return {
    id,
    label: id,
    type: "text",
    nullable: true,
    default: null,
    options: [],
    archived: false,
    ...overrides,
  } as ColumnDef;
}

const TABLE = {
  id: "t-1",
  name: "Tasks",
  default_view_id: "v-1",
  record_count: 13,
} as TableListItem;

function record(id: string, values: Record<string, string>): Partial<RecordRead> {
  return { id, values, created_at: new Date().toISOString(), updated_at: null };
}

beforeEach(() => {
  state.views = [];
  state.columns = [column("title")];
  state.records = [];
  state.calendar = undefined;
});

describe("a pinned table's preview", () => {
  it("draws a board's first lanes with their counts and cards", () => {
    state.columns = [
      column("title"),
      column("status", {
        type: "single_select",
        options: [
          { id: "todo", label: "To do", archived: false },
          { id: "doing", label: "Doing", archived: false },
          { id: "old", label: "Old", archived: true },
        ],
      }),
    ];
    state.views = [{ id: "v-1", kind: "kanban", config: { group_by: "status" } as never }];
    state.records = [
      record("r1", { title: "Calendar view", status: "todo" }),
      record("r2", { title: "Reply to the pilot", status: "todo" }),
      record("r3", { title: "Pricing page", status: "doing" }),
    ];
    render(<PinnedTableCard table={TABLE} onUnpin={vi.fn()} />);

    expect(screen.getByText("To do").parentElement).toHaveTextContent("To do2");
    expect(screen.getByText("Pricing page")).toBeInTheDocument();
    expect(screen.queryByText("Old")).not.toBeInTheDocument();
    expect(screen.getByText("13 records")).toBeInTheDocument();
  });

  it("draws this week's days with the records on each", () => {
    const today = dayKey(new Date());
    state.views = [{ id: "v-1", kind: "calendar", config: {} as never }];
    state.calendar = {
      records: [{ id: "r1", title: "Budget review", start: today, end: null, color: "blue" }],
    };
    render(<PinnedTableCard table={TABLE} onUnpin={vi.fn()} />);

    const week = screen.getByLabelText("This week");
    expect(within(week).getByText("Budget review")).toBeInTheDocument();
    expect(within(week).getByText(String(new Date().getDate()))).toHaveClass("bg-foreground");
  });

  it("lists the latest records for any other default view, and unpins", async () => {
    const onUnpin = vi.fn();
    state.records = [record("r1", { title: "Ideas for the inbox" }), record("r2", { title: "" })];
    render(<PinnedTableCard table={TABLE} onUnpin={onUnpin} />);

    expect(screen.getByText("Ideas for the inbox")).toBeInTheDocument();
    expect(screen.getByText("Untitled")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Tasks" })).toHaveAttribute("href", "/tables/t-1");

    await userEvent.click(screen.getByRole("button", { name: "Unpin Tasks" }));
    expect(onUnpin).toHaveBeenCalledOnce();
  });

  it("says so when the table holds nothing yet", () => {
    render(<PinnedTableCard table={TABLE} onUnpin={vi.fn()} />);
    expect(screen.getByText("No records yet")).toBeInTheDocument();
  });
});
