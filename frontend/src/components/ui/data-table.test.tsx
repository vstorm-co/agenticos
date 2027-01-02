import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it, vi } from "vitest";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import messages from "../../../messages/en.json";
import { DataTable, type Column } from "./data-table";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));

/**
 * The state this file exists for is **failed, not empty**.
 *
 * Every page in this product fans out to several queries and drew its empty state
 * when one of them failed, so "no runs yet" and "the request answered 502" were
 * the same pixels - a live defect on `/rag` (#32). A reassuring sentence in place
 * of an error is worse than no page at all, because nobody goes looking.
 */
interface Row {
  id: string;
  name: string;
}

function renderTable(props: Partial<Parameters<typeof DataTable<Row>>[0]> = {}) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <DataTable<Row>
        columns={[{ key: "name", header: "Name", cell: (row) => row.name }]}
        rows={[]}
        getRowKey={(row) => row.id}
        {...props}
      />
    </NextIntlClientProvider>,
  );
}

describe("DataTable phone rows", () => {
  const rows = [
    { id: "1", name: "Anna" },
    { id: "2", name: "Zoe" },
  ];
  const phoneRow = (row: Row) => <button type="button">View {row.name}</button>;
  const columns = [
    {
      key: "name",
      header: "Name",
      cell: (row: Row) => row.name,
      kind: "text" as const,
      sortable: true,
      value: (row: Row) => row.name,
    },
  ];

  afterEach(() => {
    vi.mocked(usePhoneLayout).mockReset();
  });

  it("shows a failed request in place of stale phone rows", () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    renderTable({ rows, phoneRow, columns, error: "Could not load members" });
    expect(screen.getByText("Could not load members")).toBeVisible();
    expect(screen.queryByText("View Anna")).toBeNull();
  });

  it("keeps summary rows with the table on phones", () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    renderTable({
      rows,
      phoneRow,
      columns: columns.map((col) => ({ ...col, footer: "2 people" })),
    });
    expect(screen.getByText("2 people")).toBeVisible();
    expect(screen.queryByText("View Anna")).toBeNull();
  });

  it("uses the same client sort and page boundaries on a phone", async () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    const user = userEvent.setup();
    renderTable({ rows, phoneRow, columns, pageSize: 1, clientPagination: true });
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("button", { name: "View Anna" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: messages.ui.nextPage }));
    expect(screen.queryByText("View Anna")).toBeNull();
    expect(screen.getByText("View Zoe")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Sort and filter" }));
    await user.click(screen.getByRole("menuitem", { name: "Name" }));
    await user.click(screen.getByRole("menuitemcheckbox", { name: "Z to A" }));
    expect(screen.getByText("View Zoe")).toBeVisible();
    expect(screen.getByRole("button", { name: messages.ui.nextPage })).toBeEnabled();
  });

  it("requests a server sort instead of reordering only the loaded page", async () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    const onSort = vi.fn();
    renderTable({ rows, phoneRow, columns, sort: { by: "name", dir: "desc" }, onSort });
    await userEvent.click(screen.getByRole("button", { name: "Sort and filter" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /^Name/ }));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "A to Z" }));
    expect(onSort).toHaveBeenCalledWith({ by: "name", dir: "asc" });
    expect(screen.getByText("View Anna")).toBeInTheDocument();
  });

  it("keeps the original table on larger screens", () => {
    renderTable({ rows, phoneRow, columns });
    expect(screen.getByRole("cell", { name: "Anna" })).toBeVisible();
    expect(screen.queryByText("View Anna")).toBeNull();
  });
});

describe("DataTable", () => {
  it("reserves the configured row height while a virtual list is loading", () => {
    renderTable({ loading: true, skeletonRows: 3, rowHeight: 64, fillHeight: true });
    const body = screen.getByRole("table").querySelector("tbody");
    if (!body) throw new Error("The loading table must retain its row group");
    const rows = within(body).getAllByRole("row");
    expect(rows).toHaveLength(3);
    for (const row of rows) expect(row).toHaveStyle({ height: "64px" });
    expect(screen.getByRole("table")).toHaveAttribute("aria-busy", "true");
  });

  it("keeps table relationships and cell labels when stacked in a narrow container", () => {
    renderTable({ stackOnNarrow: true, rows: [{ id: "one", name: "Existing member" }] });
    expect(screen.getByRole("table")).toHaveAttribute("role", "table");
    expect(screen.getByRole("columnheader")).toHaveTextContent("Name");
    const cell = screen.getByRole("cell");
    expect(cell).toHaveAttribute("data-column", "name");
    expect(cell).toHaveTextContent("Name");
    expect(cell).toHaveTextContent("Existing member");
  });

  it("keeps stacked labels and an intrinsic placeholder width while loading", () => {
    renderTable({ stackOnNarrow: true, loading: true, skeletonRows: 2 });
    const cells = screen.getAllByRole("cell");
    expect(cells).toHaveLength(2);
    for (const cell of cells) {
      expect(cell).toHaveTextContent("Name");
      // A face and two lines, as tall as a real row; the lines never overflow the cell.
      expect(cell.querySelector(".animate-pulse.rounded-full")).not.toBeNull();
      expect(cell.querySelectorAll(".animate-pulse.max-w-full")).toHaveLength(2);
    }
  });

  it("keeps an add action immediately after the rows in the same table body", () => {
    renderTable({
      rows: [{ id: "one", name: "Existing row" }],
      afterRows: <button>Add row</button>,
    });
    const action = screen.getByRole("button", { name: "Add row" }).closest("tr");
    expect(action?.parentElement?.tagName).toBe("TBODY");
    expect(action?.previousElementSibling).toHaveTextContent("Existing row");
  });

  it("keeps layers inside the rows under the pinned header", () => {
    const view = renderTable({ fillHeight: true });
    expect(view.container.querySelector("thead")).toHaveClass("sticky", "z-10");
    expect(view.container.querySelector("tbody")).toHaveClass("isolate");
  });

  it("pins the add action and the figures to the bottom of a filling table", () => {
    const view = renderTable({
      fillHeight: true,
      columns: [{ key: "name", header: "Name", cell: (row) => row.name, footer: "1 name" }],
      rows: [{ id: "one", name: "Existing row" }],
      afterRows: <button>Add row</button>,
    });
    const foot = view.container.querySelector("tfoot");
    const action = screen.getByRole("button", { name: "Add row" }).closest("tr");
    expect(action?.parentElement).toBe(foot);
    expect(action?.nextElementSibling).toHaveTextContent("1 name");
    expect(foot).toHaveClass("sticky", "bottom-0");
    expect(screen.getByRole("table")).toHaveClass("h-full");
    const filler = view.container.querySelector('tbody > tr[data-slot="filler"]');
    expect(filler).toHaveClass("h-full");
    expect(filler?.previousElementSibling).toHaveTextContent("Existing row");
  });

  it("draws the rows it was given", () => {
    renderTable({ rows: [{ id: "1", name: "Billing clerk" }] });

    expect(screen.getByText("Billing clerk")).toBeInTheDocument();
  });

  it("says nothing is here when nothing is here", () => {
    renderTable({ rows: [], empty: "No runs yet" });

    expect(screen.getByText("No runs yet")).toBeInTheDocument();
  });

  it("draws no column headings over no rows", () => {
    const { container, rerender } = renderTable({ rows: [], empty: "No runs yet" });
    expect(container.querySelector("thead")).toHaveClass("hidden");

    rerender(
      <NextIntlClientProvider locale="en" messages={messages}>
        <DataTable<Row>
          columns={[{ key: "name", header: "Name", cell: (row) => row.name }]}
          rows={[{ id: "1", name: "Billing clerk" }]}
          getRowKey={(row) => row.id}
        />
      </NextIntlClientProvider>,
    );
    expect(container.querySelector("thead")).not.toHaveClass("hidden");
  });

  it("shows the failure instead of the empty state when the request failed", () => {
    renderTable({ rows: [], empty: "No runs yet", error: "Could not load runs" });

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load runs");
    expect(screen.queryByText("No runs yet")).not.toBeInTheDocument();
  });

  // A refetch that fails leaves the previous page in `rows`. Drawing those with no
  // warning tells a reader they are looking at current data.
  it("shows the failure even when rows arrived before it", () => {
    renderTable({ rows: [{ id: "1", name: "Billing clerk" }], error: "Could not load runs" });

    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  // The shape a failed query actually leaves behind: not an empty array but no
  // array at all, because the hook's `data` is null. `showEmpty` requires rows to
  // be one, so a caller who folded the refusal into `empty` rendered *neither* -
  // a header row over nothing at all, which is how the ratings page reported a
  // 502 and why this is a prop rather than something a caller remembers.
  it("shows the failure when the request left no rows behind at all", () => {
    renderTable({ rows: undefined, empty: "No ratings found", error: "Could not load ratings" });

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load ratings");
    expect(screen.queryByText("No ratings found")).not.toBeInTheDocument();
  });

  it("says neither while it is still loading", () => {
    renderTable({ rows: undefined, loading: true, empty: "No runs yet", error: "Failed" });

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText("No runs yet")).not.toBeInTheDocument();
  });

  it("falls back to its own wording when a caller names no empty state", () => {
    renderTable({ rows: [] });

    expect(screen.getByText(messages.ui.noResults)).toBeInTheDocument();
  });
});

interface Run {
  id: string;
  name: string;
  seconds: number | null;
}

const runColumns: Column<Run>[] = [
  {
    key: "name",
    header: "Name",
    cell: (row) => row.name,
    kind: "text",
    value: (row) => row.name,
  },
  {
    key: "seconds",
    header: "Took",
    cell: (row) => String(row.seconds),
    kind: "duration",
    value: (row) => row.seconds,
  },
];

const runs: Run[] = [
  { id: "1", name: "billing", seconds: 4 },
  { id: "2", name: "answers", seconds: 9 },
  { id: "3", name: "parked", seconds: null },
];

function rowNames() {
  const body = screen.getAllByRole("rowgroup")[1]!;
  return within(body)
    .getAllByRole("row")
    .map((row) => within(row).getAllByRole("cell")[0]!.textContent);
}

function renderRuns(props: Partial<Parameters<typeof DataTable<Run>>[0]> = {}) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <DataTable<Run> columns={runColumns} rows={runs} getRowKey={(row) => row.id} {...props} />
    </NextIntlClientProvider>,
  );
}

describe("the row a panel beside the table is showing", () => {
  it("marks it, so the list answers which of these is open", () => {
    // A detail panel with nothing selected in the list behind it leaves the
    // reader to find their own row again after every step.
    renderTable({
      rows: [
        { id: "1", name: "Billing clerk" },
        { id: "2", name: "Answers" },
      ],
      isRowActive: (row) => row.id === "2",
    });

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[0]).not.toHaveAttribute("aria-selected", "true");
    // Said in the accessibility tree as well as in the tint: a colour is not an
    // answer to a screen reader.
    expect(rows[1]).toHaveAttribute("aria-selected", "true");
  });

  it("marks nothing when no panel is open", () => {
    renderTable({ rows: [{ id: "1", name: "Billing clerk" }] });

    expect(screen.getAllByRole("row")[1]).not.toHaveAttribute("aria-selected");
  });
});

describe("rows ticked for a bulk action", () => {
  it("tints them apart from the open row, and says so to the accessibility tree", () => {
    renderTable({
      rows: [
        { id: "1", name: "Billing clerk" },
        { id: "2", name: "Answers" },
        { id: "3", name: "Triage" },
      ],
      isRowSelected: (row) => row.id !== "1",
      isRowActive: (row) => row.id === "3",
    });

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[0]).toHaveAttribute("aria-selected", "false");
    expect(rows[0]).not.toHaveAttribute("data-selected");
    expect(rows[1]).toHaveAttribute("aria-selected", "true");
    expect(rows[1]).toHaveAttribute("data-selected", "true");
    expect(rows[1]).toHaveClass("bg-primary/5");
    // The open row keeps its own mark when it is ticked too: which row a panel
    // shows is the answer that must not be lost under a selection.
    expect(rows[2]).toHaveClass("bg-control-active");
    expect(rows[2]).toHaveAttribute("data-open", "true");
    expect(rows[1]).not.toHaveAttribute("data-open");
    expect(rows[2]).not.toHaveClass("bg-primary/5");
  });
});

/** Opens a heading's menu and picks one line of it. */
async function sortFrom(user: ReturnType<typeof userEvent.setup>, heading: string, line: string) {
  await user.click(screen.getByRole("button", { name: heading }));
  await user.click(screen.getByRole("menuitemcheckbox", { name: line }));
}

describe("DataTable client-side sorting", () => {
  it("words the order by what the column holds, and puts the list's own order back", async () => {
    const user = userEvent.setup();
    renderRuns();
    await sortFrom(user, "Name", "Z to A");
    expect(rowNames()).toEqual(["parked", "billing", "answers"]);
    await sortFrom(user, "Name", "A to Z");
    expect(rowNames()).toEqual(["answers", "billing", "parked"]);
    await sortFrom(user, "Name", "A to Z");
    expect(rowNames()).toEqual(["billing", "answers", "parked"]);
  });

  it("sorts a row without a value last in both directions", async () => {
    const user = userEvent.setup();
    renderRuns({ defaultSort: { by: "seconds", dir: "desc" } });
    expect(rowNames()).toEqual(["answers", "billing", "parked"]);
    await sortFrom(user, "Took", "Shortest first");
    expect(rowNames()).toEqual(["billing", "answers", "parked"]);
  });

  it("marks the sorted column for a screen reader", () => {
    renderRuns({ defaultSort: { by: "name", dir: "asc" } });
    expect(screen.getAllByRole("columnheader")[0]!).toHaveAttribute("aria-sort", "ascending");
    expect(screen.getAllByRole("columnheader")[1]!).not.toHaveAttribute("aria-sort");
    expect(screen.getByRole("button", { name: "Name" })).toHaveAttribute("aria-haspopup", "menu");
  });

  it("renders a plain heading for a column with nothing to do", () => {
    renderRuns({
      columns: [{ key: "name", header: "Name", cell: (row) => row.name, kind: "text" }],
      defaultSort: { by: "name", dir: "asc" },
    });
    expect(screen.queryByRole("button", { name: "Name" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("columnheader")[0]!).not.toHaveAttribute("aria-sort");
  });
});

describe("DataTable server-side sorting", () => {
  const served: Column<Run>[] = runColumns.map(({ value: _value, ...column }) => ({
    ...column,
    sortable: true,
  }));

  it("asks the caller instead of touching the rows", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    renderRuns({ columns: served, onSort, sort: { by: "name", dir: "desc" } });
    await sortFrom(user, "Took", "Longest first");
    expect(onSort).toHaveBeenCalledWith({ by: "seconds", dir: "desc" });
    expect(rowNames()).toEqual(["billing", "answers", "parked"]);
  });

  it("does not ask again for the order already on screen", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    renderRuns({ columns: served, onSort, sort: { by: "name", dir: "desc" } });
    await sortFrom(user, "Name", "Z to A");
    expect(onSort).not.toHaveBeenCalled();
  });

  it("keeps a one-press heading where a column has no kind", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    renderRuns({
      columns: [{ key: "name", header: "Name", cell: (row) => row.name, sortable: true }],
      onSort,
      sort: { by: "name", dir: "desc" },
    });
    await user.click(screen.getByRole("button", { name: "Name" }));
    expect(onSort).toHaveBeenCalledWith({ by: "name", dir: "asc" });
  });
});

describe("DataTable with a fixed row height", () => {
  const many: Row[] = Array.from({ length: 100 }, (_, i) => ({ id: String(i), name: `Row ${i}` }));

  /** The scroll container, sized and scrolled as a browser would report it. */
  function scroll(container: HTMLElement, { top, height }: { top: number; height: number }) {
    const element = container.querySelector(".overflow-x-auto") as HTMLElement;
    Object.defineProperty(element, "clientHeight", { configurable: true, value: height });
    Object.defineProperty(element, "scrollHeight", { configurable: true, value: 100 * 40 });
    element.scrollTop = top;
    fireEvent.scroll(element);
  }

  it("draws only the rows in view, with space standing in for the rest", () => {
    const { container } = renderTable({ rows: many, rowHeight: 40, fillHeight: true });

    expect(screen.getByText("Row 0")).toBeInTheDocument();
    expect(screen.queryByText("Row 50")).not.toBeInTheDocument();

    scroll(container, { top: 2000, height: 400 });

    expect(screen.getByText("Row 50")).toBeInTheDocument();
    expect(screen.queryByText("Row 0")).not.toBeInTheDocument();
    const spacers = container.querySelectorAll('tr[aria-hidden="true"]');
    expect(spacers).toHaveLength(2);
  });

  it("asks for more as the scroll nears the end, and not before", () => {
    const onEndReached = vi.fn();
    const { container } = renderTable({
      rows: many,
      rowHeight: 40,
      fillHeight: true,
      onEndReached,
    });

    scroll(container, { top: 1000, height: 400 });
    expect(onEndReached).not.toHaveBeenCalled();

    scroll(container, { top: 3500, height: 400 });
    expect(onEndReached).toHaveBeenCalled();
  });

  it("asks for more at the end of a table that draws every row", () => {
    const onEndReached = vi.fn();
    const { container } = renderTable({ rows: many, onEndReached });

    scroll(container, { top: 3500, height: 400 });

    expect(onEndReached).toHaveBeenCalled();
    expect(screen.getByText("Row 0")).toBeInTheDocument();
  });
});

it("opens a focused row with Enter or Space without hijacking its controls", async () => {
  const open = vi.fn();
  const action = vi.fn();
  renderTable({
    rows: [{ id: "1", name: "Billing clerk" }],
    onRowClick: open,
    columns: [
      { key: "name", header: "Name", cell: (row) => row.name },
      {
        key: "action",
        header: "Action",
        cell: () => (
          <button
            onClick={(event) => {
              event.stopPropagation();
              action();
            }}
          >
            Inspect
          </button>
        ),
      },
    ],
  });
  const user = userEvent.setup();
  await user.tab();
  expect(screen.getByRole("row", { name: "Billing clerk Inspect" })).toHaveFocus();
  await user.keyboard("{Enter} ");
  expect(open).toHaveBeenCalledTimes(2);
  await user.tab();
  expect(screen.getByRole("button", { name: "Inspect" })).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(action).toHaveBeenCalledOnce();
  expect(open).toHaveBeenCalledTimes(2);
});

it("leaves a read-only row out of the keyboard action order", () => {
  renderTable({ rows: [{ id: "1", name: "Billing clerk" }] });
  expect(screen.getByRole("row", { name: "Billing clerk" })).not.toHaveAttribute("tabindex");
});

it("keeps an empty or failed full-height table inside its row scrollport", () => {
  const view = renderTable({ fillHeight: true, rows: [], empty: "No ratings" });
  const scroller = view.container.querySelector('[data-slot="data-table"] > div');
  expect(scroller).toHaveClass("md:min-h-0", "md:flex-1", "md:overflow-y-auto");
  expect(scroller).toContainElement(screen.getByText("No ratings"));
  view.unmount();
  const failed = renderTable({ fillHeight: true, error: "Read failed" });
  expect(failed.container.querySelector('[data-slot="data-table"] > div')).toContainElement(
    screen.getByRole("alert"),
  );
});

it("lets a phone's page scroll a full-height list, but keeps a windowed table's own scroll", () => {
  const rows = [{ id: "one", name: "Existing row" }];
  const plain = renderTable({ fillHeight: true, rows });
  const scroller = () => document.querySelector('[data-slot="data-table"] > div');
  // Below md the table is as tall as its rows: no unprefixed scroll or stretch.
  expect(scroller()).not.toHaveClass("overflow-y-auto");
  expect(scroller()).not.toHaveClass("flex-1");
  expect(scroller()).toHaveClass("md:overflow-y-auto");
  plain.unmount();

  // A window of rows is measured against its own viewport at every width.
  renderTable({ fillHeight: true, rows, rowHeight: 40 });
  expect(scroller()).toHaveClass("min-h-0", "flex-1", "overflow-y-auto");
});

describe("DataTable client pagination", () => {
  const rows = Array.from({ length: 53 }, (_, index) => ({
    id: String(index),
    name: `Record ${String(index).padStart(2, "0")}`,
  }));
  it("pages the complete sorted collection and keeps both bounds disabled", async () => {
    const user = userEvent.setup();
    renderTable({
      clientPagination: true,
      fillHeight: true,
      rows,
      columns: [
        {
          key: "name",
          header: "Name",
          cell: (row) => row.name,
          kind: "text",
          value: (row) => row.name,
        },
      ],
    });
    expect(screen.getByText("Record 00")).toBeInTheDocument();
    expect(screen.queryByText("Record 52")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: messages.ui.nextPage }));
    expect(screen.getByText("Record 52")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: messages.ui.nextPage })).toBeDisabled();
    await sortFrom(user, "Name", "Z to A");
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
    expect(screen.getByText("Record 52")).toBeInTheDocument();
    expect(screen.queryByText("Record 00")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: messages.ui.previousPage })).toBeDisabled();
  });
  it("clamps when filtering removes later pages, and drops the pager for one page", async () => {
    const user = userEvent.setup();
    const view = renderTable({ clientPagination: true, rows });
    await user.click(screen.getByRole("button", { name: messages.ui.nextPage }));
    view.rerender(
      <NextIntlClientProvider locale="en" messages={messages}>
        <DataTable
          columns={[{ key: "name", header: "Name", cell: (row: Row) => row.name }]}
          rows={rows.slice(0, 3)}
          clientPagination
          getRowKey={(row) => row.id}
        />
      </NextIntlClientProvider>,
    );
    expect(screen.getByText("Record 00")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: messages.ui.nextPage })).not.toBeInTheDocument();
    expect(screen.queryByText("1 / 1")).not.toBeInTheDocument();
  });
  it("does not slice embedded or server-paged tables by default", () => {
    renderTable({ rows });
    expect(screen.getByText("Record 52")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: messages.ui.nextPage })).not.toBeInTheDocument();
  });
});

it("paginates tall account rows with an explicit page size", async () => {
  renderTable({
    clientPagination: true,
    pageSize: 2,
    rows: [
      { id: "a", name: "Account A" },
      { id: "b", name: "Account B" },
      { id: "c", name: "Account C" },
    ],
  });
  expect(screen.queryByText("Account C")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: messages.ui.nextPage }));
  expect(screen.getByText("Account C")).toBeVisible();
  expect(screen.queryByText("Account A")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: messages.ui.previousPage }));
  expect(screen.getByText("Account A")).toBeVisible();
});

it("centers a full-height empty catalog inside the scroll body without moving its footer", () => {
  const view = renderTable({
    fillHeight: true,
    empty: <div>Empty catalog</div>,
    clientPagination: true,
  });
  const scroller = view.container.querySelector('[data-slot="data-table"] > div');
  const message = screen.getByText("Empty catalog").parentElement;
  expect(scroller).toHaveClass("flex", "flex-col", "md:overflow-y-auto");
  expect(message).toHaveClass("flex-1", "flex-col", "justify-center");
  expect(screen.queryByRole("button", { name: "Next page" })).not.toBeInTheDocument();
});

it("does not stretch inline empty tables or center populated catalog rows", () => {
  const inline = renderTable({ empty: <div>Inline absence</div> });
  expect(screen.getByText("Inline absence").parentElement).not.toHaveClass("flex-1");
  inline.unmount();
  const populated = renderTable({ fillHeight: true, rows: [{ id: "one", name: "Existing row" }] });
  expect(populated.container.querySelector('[data-slot="data-table"] > div')).not.toHaveClass(
    "flex-col",
  );
  expect(screen.getByRole("cell")).toHaveTextContent("Existing row");
});

it("pins a footer row under the records, cell by column, and draws none without records", () => {
  const columns: Column<Row>[] = [
    { key: "name", header: "Name", cell: (row) => row.name, footer: "2 names" },
    { key: "id", header: "Id", cell: (row) => row.id, align: "right", hideBelow: "sm" },
  ];
  const rows = [
    { id: "a", name: "Ada" },
    { id: "b", name: "Bo" },
  ];
  const view = renderTable({ columns, rows, fillHeight: true, stackOnNarrow: true });
  const foot = view.container.querySelector("tfoot");
  if (!foot) throw new Error("A column with a footer draws the footer row");
  expect(foot).toHaveClass("sticky", "bottom-0");
  const cells = within(foot).getAllByRole("cell");
  expect(cells[0]).toHaveTextContent("2 names");
  expect(cells[1]).toHaveClass("text-right", "hidden", "sm:table-cell");
  view.unmount();

  for (const props of [{ rows: [] }, { rows, loading: true }, { rows, error: "Failed" }]) {
    const other = renderTable({ columns, ...props });
    expect(other.container.querySelector("tfoot")).toBeNull();
    other.unmount();
  }
  const unpinned = renderTable({ columns, rows });
  expect(unpinned.container.querySelector("tfoot")).not.toHaveClass("sticky");
  unpinned.unmount();
  renderTable({ rows });
  expect(screen.getByRole("table").querySelector("tfoot")).toBeNull();
});
