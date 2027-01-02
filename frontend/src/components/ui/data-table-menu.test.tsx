import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import messages from "../../../messages/en.json";
import { DataTable, type Column } from "./data-table";
import { PageHeader } from "@/components/dashboard/page-header";
import { ListCard } from "./list-card";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));

interface Source {
  id: string;
  name: string;
  status: string;
  kind: string | null;
  events: number;
  last: string | null;
}

const DAY = 86_400_000;
const ago = (days: number) => new Date(Date.now() - days * DAY).toISOString();
const sources: Source[] = [
  { id: "1", name: "Orders", status: "active", kind: "webhook", events: 5, last: ago(0) },
  { id: "2", name: "Billing", status: "failed", kind: "github", events: 9, last: ago(3) },
  { id: "3", name: "Archive", status: "active", kind: null, events: 1, last: ago(20) },
  { id: "4", name: "Orders EU", status: "paused", kind: "webhook", events: 2, last: null },
];
const word = (value: string) => value[0]!.toUpperCase() + value.slice(1);
const columns: Column<Source>[] = [
  { key: "name", header: "Name", kind: "text", value: (row) => row.name, cell: (row) => row.name },
  {
    key: "status",
    header: "Status",
    kind: "status",
    order: ["failed", "paused", "active"],
    value: (row) => row.status,
    optionLabel: word,
    cell: (row) => word(row.status),
  },
  {
    key: "kind",
    header: "Type",
    kind: "choice",
    value: (row) => row.kind,
    optionLabel: word,
    missingLabel: "No type",
    cell: (row) => row.kind ?? "-",
  },
  {
    key: "events",
    header: "Events",
    kind: "number",
    align: "right",
    value: (row) => row.events,
    total: (rows) => String(rows.reduce((sum, row) => sum + row.events, 0)),
    cell: (row) => row.events,
  },
  {
    key: "last",
    header: "Last event",
    kind: "date",
    value: (row) => row.last,
    missingLabel: "Never",
    cell: (row) => row.last ?? "-",
  },
];

function table(props: Partial<Parameters<typeof DataTable<Source>>[0]> = {}) {
  return (
    <NextIntlClientProvider locale="en" messages={messages}>
      <DataTable<Source> columns={columns} rows={sources} getRowKey={(row) => row.id} {...props} />
    </NextIntlClientProvider>
  );
}
/** Hidden ones too: an open menu takes the page behind it out of the accessibility tree. */
const names = () =>
  screen.queryAllByRole("row", { hidden: true }).flatMap((row) => {
    const cell = within(row).queryAllByRole("cell", { hidden: true })[0];
    return cell ? [cell.textContent] : [];
  });
const open = (user: ReturnType<typeof userEvent.setup>, heading: string) =>
  user.click(screen.getByRole("button", { name: heading }));
const tick = (user: ReturnType<typeof userEvent.setup>, name: string) =>
  user.click(screen.getByRole("menuitemcheckbox", { name }));

beforeEach(() => vi.mocked(usePhoneLayout).mockReturnValue(false));
afterEach(() => vi.clearAllMocks());

describe("a heading's menu", () => {
  it("filters by the values the column holds, several at once, and says so in a line", async () => {
    const user = userEvent.setup();
    render(table());
    expect(screen.queryByRole("button", { name: "Clear: Status" })).not.toBeInTheDocument();
    await open(user, "Status");
    const ticks = screen.getAllByRole("menuitemcheckbox").map((item) => item.textContent);
    expect(ticks.slice(0, 4)).toEqual(["Needs attention first", "Failed", "Paused", "Active"]);
    await tick(user, "Failed");
    expect(names()).toEqual(["Billing"]);
    await tick(user, "Paused");
    expect(names()).toEqual(["Billing", "Orders EU"]);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Clear: Status" }));
    expect(names()).toHaveLength(4);
    expect(screen.queryByRole("button", { name: "Clear: Status" })).not.toBeInTheDocument();
  });

  it("offers the rows without a value under their own name", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Type");
    await tick(user, "No type");
    expect(names()).toEqual(["Archive"]);
  });

  it("puts what needs attention first", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Status");
    await tick(user, "Needs attention first");
    expect(names()).toEqual(["Billing", "Orders EU", "Orders", "Archive"]);
  });

  it("narrows a date to one range at a time, or to the rows without one", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Last event");
    await tick(user, "Last 7 days");
    expect(names()).toEqual(["Orders", "Billing"]);
    await tick(user, "Last 30 days");
    expect(names()).toEqual(["Orders", "Billing", "Archive"]);
    await tick(user, "Never");
    expect(names()).toEqual(["Orders EU"]);
  });

  it("looks for text, and offers the way back when nothing matches", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Name");
    await user.type(screen.getByRole("textbox", { name: "Name: contains" }), "ORDERS");
    expect(names()).toEqual(["Orders", "Orders EU"]);
    await user.type(screen.getByRole("textbox", { name: "Name: contains" }), "x");
    expect(names()).toEqual([]);
    await user.keyboard("{Escape}");
    expect(screen.getByText("Nothing matches")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(names()).toHaveLength(4);
  });

  it("groups under headings, hides the column they repeat, and stops", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Status");
    await tick(user, "Group by this");
    expect(screen.getAllByRole("rowheader").map((head) => head.textContent)).toEqual([
      "Failed",
      "Paused",
      "Active",
    ]);
    expect(screen.queryByRole("columnheader", { name: "Status" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Stop grouping" }));
    expect(screen.queryAllByRole("rowheader")).toHaveLength(0);
  });

  it("sums the rows that match", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Status");
    await tick(user, "Active");
    await user.keyboard("{Escape}");
    await open(user, "Events");
    expect(screen.getByRole("menu")).toHaveTextContent("Total6");
  });

  it("hides a column with its filter, brings it back from the columns menu, and resets", async () => {
    const user = userEvent.setup();
    render(table());
    await open(user, "Status");
    await tick(user, "Failed");
    await user.click(screen.getByRole("menuitem", { name: "Hide column" }));
    expect(screen.queryByRole("columnheader", { name: "Status" })).not.toBeInTheDocument();
    expect(names()).toHaveLength(4);
    await open(user, "Columns");
    expect(screen.queryByRole("menuitemcheckbox", { name: "Name" })).not.toBeInTheDocument();
    await tick(user, "Status");
    await tick(user, "Type");
    await user.click(screen.getByRole("menuitem", { name: "Reset table" }));
    expect(screen.getByRole("columnheader", { name: "Status" })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: "Type" })).toBeVisible();
  });

  it("leaves out a column nobody has a value in until it is asked for", async () => {
    const user = userEvent.setup();
    render(
      table({
        rows: sources.map((row) => ({ ...row, last: null })),
        columns: columns.map((column) => ({ ...column, missingLabel: undefined })),
      }),
    );
    expect(screen.queryByRole("columnheader", { name: "Last event" })).not.toBeInTheDocument();
    await open(user, "Columns");
    await tick(user, "Last event");
    await user.keyboard("{Escape}");
    expect(screen.getByRole("columnheader", { name: "Last event" })).toBeVisible();
  });

  it("keeps an empty column whose absence has a name", () => {
    render(table({ rows: sources.map((row) => ({ ...row, last: null })) }));
    expect(screen.getByRole("columnheader", { name: "Last event" })).toBeVisible();
  });

  it("opens and picks with the keyboard, and gives the heading its focus back", async () => {
    const user = userEvent.setup();
    render(table());
    screen.getByRole("button", { name: "Name" }).focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("menuitemcheckbox", { name: "A to Z" })).toHaveFocus();
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(screen.getByRole("textbox")).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(screen.getByRole("menuitemcheckbox", { name: "Z to A" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Name" })).toHaveFocus();
  });
});

it("hands a server filter to its caller and leaves the page of rows alone", async () => {
  const user = userEvent.setup();
  const onChange = vi.fn();
  const { value: _value, ...status } = columns[1]!;
  render(
    table({
      columns: [
        columns[0]!,
        {
          ...status,
          filter: {
            options: [
              { value: "failed", label: "Failed" },
              { value: "cancelled", label: "Cancelled" },
            ],
            value: ["failed"],
            onChange,
          },
        },
      ],
    }),
  );
  expect(names()).toHaveLength(4);
  await open(user, "Status");
  await tick(user, "Cancelled");
  expect(onChange).toHaveBeenLastCalledWith(["cancelled"]);
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: "Clear: Status" }));
  expect(onChange).toHaveBeenLastCalledWith([]);
});

describe("on a phone", () => {
  it("keeps one button in the list's own line, and its sheet steps into a column", async () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    const user = userEvent.setup();
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <ListCard title="Sources" namedByPage>
          <DataTable<Source>
            columns={columns}
            rows={sources}
            getRowKey={(row) => row.id}
            phoneRow={(row) => <p data-testid="row">{row.name}</p>}
          />
        </ListCard>
      </NextIntlClientProvider>,
    );
    const button = screen.getByRole("button", { name: "Sort and filter" });
    expect(button.closest("[data-list-toolbar]")).not.toBeNull();
    await user.click(button);
    await user.click(screen.getByRole("menuitem", { name: "Status" }));
    await tick(user, "Failed");
    await user.click(screen.getByRole("menuitem", { name: "All columns" }));
    expect(screen.getByRole("menuitem", { name: /Status/ })).toHaveTextContent("Failed");
    await user.keyboard("{Escape}");
    expect(screen.getAllByTestId("row").map((row) => row.textContent)).toEqual(["Billing"]);
    expect(screen.getByRole("button", { name: "Clear: Status" })).toBeVisible();
  });
});

it("puts a page's one list's button on a phone among the page's actions", () => {
  vi.mocked(usePhoneLayout).mockReturnValue(true);
  const { container } = render(
    <>
      <NextIntlClientProvider locale="en" messages={messages}>
        <PageHeader title="Sources" />
      </NextIntlClientProvider>
      {table({ pageList: true, phoneRow: (row) => <p>{row.name}</p> })}
    </>,
  );
  const button = screen.getByRole("button", { name: "Sort and filter" });
  expect(container.querySelector("[data-page-heading]")).toContainElement(button);
});

it("offers no second button where a phone still shows the headings", () => {
  vi.mocked(usePhoneLayout).mockReturnValue(true);
  render(table());
  expect(screen.getByRole("button", { name: "Status" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Sort and filter" })).not.toBeInTheDocument();
});

it("ends every date range with today, so a coming date is in none of them", async () => {
  const user = userEvent.setup();
  const rows = [...sources, { ...sources[0]!, id: "5", name: "Later", last: ago(-40) }];
  render(table({ rows }));
  await open(user, "Last event");
  await tick(user, "Today");
  expect(names()).toEqual(["Orders"]);
  await tick(user, "Last 30 days");
  expect(names()).toEqual(["Orders", "Billing", "Archive"]);
});

it("keeps one heading per value when the column's order does not know the values", async () => {
  const user = userEvent.setup();
  const custom = (id: string, status: string): Source => ({ ...sources[0]!, id, name: id, status });
  render(
    table({
      rows: [custom("a", "red"), custom("b", "blue"), custom("c", "red"), custom("d", "red")],
    }),
  );
  await open(user, "Status");
  await tick(user, "Group by this");
  expect(screen.getAllByRole("rowheader").map((heading) => heading.textContent)).toEqual([
    "Red",
    "Blue",
  ]);
  expect(names().filter(Boolean)).toEqual(["a", "c", "d", "b"]);
});

it("asks the server for its own order again when the table is reset", async () => {
  const user = userEvent.setup();
  const onSort = vi.fn();
  const defaultSort = { by: "last", dir: "desc" } as const;
  render(table({ sort: { by: "events", dir: "desc" }, defaultSort, onSort }));
  await open(user, "Columns");
  await user.click(screen.getByRole("menuitem", { name: "Reset table" }));
  expect(onSort).toHaveBeenCalledWith(defaultSort);
});

it("starts at the first page when the caller searches for something else", async () => {
  const user = userEvent.setup();
  const props = { clientPagination: true, pageSize: 1 };
  const { rerender } = render(table({ ...props, query: "" }));
  await user.click(screen.getByRole("button", { name: /next/i }));
  expect(names()).toEqual(["Billing"]);
  rerender(table({ ...props, query: "e", rows: sources.slice(0, 3) }));
  expect(names()).toEqual(["Orders"]);
});

it("keeps the columns menu on a phone where the last column gives way", () => {
  vi.mocked(usePhoneLayout).mockReturnValue(true);
  const link: Column<Source> = { key: "link", header: "Open", hideBelow: "sm", cell: () => "Open" };
  render(table({ columns: [...columns, link] }));
  const heading = screen.getByRole("button", { name: "Columns" }).closest("th");
  expect(heading).not.toHaveClass("hidden");
  expect(heading).not.toHaveTextContent("Open");
});
