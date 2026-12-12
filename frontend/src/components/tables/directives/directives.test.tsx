import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { apiClient, ApiError } from "@/lib/api-client";
import type { ColumnDef, RecordRead, TableRead } from "@/types/tables";
import { MarkdownInput } from "../markdown-input";
import { TableDirectiveFences } from "./directive-fences";
import { chartRows } from "./table-chart";

const push = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
// Recharts measures a DOM jsdom does not lay out; what the chart is handed is the contract.
vi.mock("@/components/chat/chart-message", () => ({
  ChartMessage: ({
    spec,
  }: {
    spec: { title: string; data: { group: string; value: number }[] };
  }) => (
    <div data-testid="chart">
      {spec.title}: {spec.data.map((row) => `${row.group}=${row.value}`).join(", ")}
    </div>
  ),
}));

const DEALS = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";
const NAME = "11111111-2222-4333-8444-555555555555";
const STAGE = "22222222-3333-4444-8555-666666666666";
const AMOUNT = "33333333-4444-4555-8666-777777777777";
const COMPANY = "44444444-5555-4666-8777-888888888888";
const HOST = "55555555-6666-4777-8888-999999999999";

const column = (
  id: string,
  label: string,
  type: ColumnDef["type"],
  extra: Partial<ColumnDef> = {},
) =>
  ({
    id,
    label,
    type,
    nullable: true,
    default: null,
    options: [],
    archived: false,
    ...extra,
  }) as ColumnDef;

const stage = column(STAGE, "Stage", "single_select", {
  options: [
    { id: "won", label: "Won", archived: false },
    { id: "lost", label: "Lost", archived: false },
  ],
});
const deals = {
  id: DEALS,
  name: "Deals",
  icon: null,
  columns: [
    column(NAME, "Name", "text"),
    stage,
    column(AMOUNT, "Amount", "number"),
    column(COMPANY, "Company", "link", { link_table_id: HOST }),
  ],
  can_edit: false,
  can_manage: false,
} as unknown as TableRead;

const deal = (id: string, name: string, stageId: string, amount: number): RecordRead => ({
  id,
  table_id: DEALS,
  external_id: null,
  schema_version: 1,
  values: { [NAME]: name, [STAGE]: stageId, [AMOUNT]: amount },
  revision: 1,
  created_at: "2026-12-01T00:00:00Z",
});
const records = [
  deal("d1", "Renewal", "won", 100),
  deal("d2", "Upsell", "won", 50),
  deal("d3", "Pilot", "lost", 20),
];

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function document(content: string) {
  return render(
    <TableDirectiveFences recordId="r1">
      <MarkdownContent content={content} />
    </TableDirectiveFences>,
    { wrapper },
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockImplementation(((url: string) => {
    if (url === `/tables/${DEALS}`) return Promise.resolve(deals);
    if (url === `/tables/${DEALS}/views`) return Promise.resolve({ items: [], total: 0 });
    if (url === "/tables") return Promise.resolve({ items: [deals], total: 1 });
    return Promise.reject(new Error(`unexpected GET ${url}`));
  }) as never);
  vi.mocked(apiClient.post).mockResolvedValue({
    items: records,
    skip: 0,
    limit: 10,
    has_more: false,
  });
});

describe("chartRows", () => {
  const label = (value: unknown) => (Array.isArray(value) ? String(value[0]) : String(value ?? ""));

  it("counts records per group, the largest first", () => {
    expect(chartRows(records, stage, null, label, "Other")).toEqual([
      { group: "won", value: 2 },
      { group: "lost", value: 1 },
    ]);
  });

  it("sums a record without the number as nothing", () => {
    const blank = { ...deal("d4", "Lead", "won", 0), values: { [NAME]: "Lead", [STAGE]: "won" } };
    expect(
      chartRows([records[0]!, blank], stage, column(AMOUNT, "Amount", "number"), label, "Other"),
    ).toEqual([{ group: "won", value: 100 }]);
  });

  it("sums a number column per group and counts a multi-select under each option", () => {
    const tagged = { ...records[0]!, values: { [STAGE]: ["won", "lost"], [AMOUNT]: 7 } };
    const amount = column(AMOUNT, "Amount", "number");
    expect(chartRows([tagged], stage, amount, label, "Other")).toEqual([
      { group: "won", value: 7 },
      { group: "lost", value: 7 },
    ]);
  });

  it("folds the tail past twelve groups into one", () => {
    const many = Array.from({ length: 15 }, (_, index) =>
      deal(`d${index}`, "x", `s${String(index).padStart(2, "0")}`, index),
    );
    const rows = chartRows(many, stage, null, label, "Other");
    expect(rows).toHaveLength(12);
    expect(rows.at(-1)).toEqual({ group: "Other", value: 4 });
  });

  it("orders localized date labels by the dates under them, the empty group last", () => {
    // Codex on #3959: "Feb 1, 2026" sorts before "Jan 10, 2026" as text.
    const due = column(STAGE, "Due", "date");
    const shown = (value: unknown) =>
      typeof value === "string"
        ? new Date(`${value}T00:00:00Z`).toLocaleDateString("en-US", {
            month: "short",
            day: "numeric",
            timeZone: "UTC",
          })
        : "No date";
    const dated = ["2026-02-01", "2026-01-10", null, "2026-01-02"].map((day, index) => ({
      ...deal(`d${index}`, "x", "won", 1),
      values: { [STAGE]: day },
    }));
    expect(chartRows(dated, due, null, shown, "Other").map((row) => row.group)).toEqual([
      "Jan 2",
      "Jan 10",
      "Feb 1",
      "No date",
    ]);
  });

  it("orders dates by their own order", () => {
    const due = column(STAGE, "Due", "date");
    const dated = ["2026-03-01", "2026-01-01", "2026-03-01"].map((day, index) => ({
      ...deal(`d${index}`, "x", "won", 1),
      values: { [STAGE]: day },
    }));
    expect(chartRows(dated, due, null, label, "Other").map((row) => row.group)).toEqual([
      "2026-01-01",
      "2026-03-01",
    ]);
  });
});

describe("a record document's blocks", () => {
  it("draws a linked view's rows, narrowed to the records linking to this page", async () => {
    document(`Before\n\n\`\`\`table-view\ntable: ${DEALS}\nlinks-here: ${COMPANY}\n\`\`\`\n`);
    expect(await screen.findByText("Renewal")).toBeTruthy();
    expect(screen.getByText("Deals")).toBeTruthy();
    expect(apiClient.post).toHaveBeenCalledWith(`/tables/${DEALS}/records/query`, {
      filters: [{ column_id: COMPANY, op: "contains", value: "r1" }],
      sort: { by: "created_at", direction: "asc" },
      search: null,
      limit: 10,
    });
  });

  it("opens a record from its title or anywhere on its row", async () => {
    document(`\`\`\`table-view\ntable: ${DEALS}\n\`\`\`\n`);
    await userEvent.click(await screen.findByRole("button", { name: "Renewal" }));
    expect(push).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenLastCalledWith(expect.stringContaining(`${DEALS}/records/d1`));
    await userEvent.click(screen.getByText("Pilot").closest("tr")!.lastElementChild!);
    expect(push).toHaveBeenLastCalledWith(expect.stringContaining(`${DEALS}/records/d3`));
  });

  it("names a yes/no cell in words, and shows why the table could not be read", async () => {
    const done = column(HOST, "Done", "boolean");
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === `/tables/${DEALS}`
        ? Promise.resolve({ ...deals, columns: [done, ...deals.columns] })
        : Promise.resolve({ items: [], total: 0 })) as never);
    vi.mocked(apiClient.post).mockResolvedValue({
      items: [{ ...records[0]!, values: { [HOST]: true, [NAME]: "Renewal" } }],
      skip: 0,
      limit: 10,
      has_more: false,
    });
    const shown = document(`\`\`\`table-view\ntable: ${DEALS}\n\`\`\`\n`);
    expect(await screen.findByRole("button", { name: "True" })).toBeTruthy();
    shown.unmount();

    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "Tables are down", {}));
    document(`\`\`\`table-view\ntable: ${DEALS}\n\`\`\`\n`);
    expect(await screen.findByText("Tables are down")).toBeTruthy();
  });

  it("lists a narrowed calendar's rows, since the calendar itself cannot be narrowed", async () => {
    // Codex on #3959: the calendar read every record of its view, not those linking here.
    const VIEW = "66666666-7777-4888-8999-aaaaaaaaaaaa";
    const calendarView = {
      id: VIEW,
      name: "Due",
      kind: "calendar",
      config: { filters: [], calendar: { start_field: NAME, mode: "month" } },
    };
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === `/tables/${DEALS}`) return Promise.resolve(deals);
      if (url === `/tables/${DEALS}/views`)
        return Promise.resolve({ items: [calendarView], total: 1 });
      return Promise.reject(new Error(`unexpected GET ${url}`));
    }) as never);
    document(
      `\`\`\`table-view\ntable: ${DEALS}\nview: ${VIEW}\nlayout: calendar\nlinks-here: ${COMPANY}\n\`\`\`\n`,
    );
    expect(await screen.findByText("Renewal")).toBeTruthy();
    expect(screen.getByText("Deals · Due")).toBeTruthy();
    expect(apiClient.post).toHaveBeenCalledWith(
      `/tables/${DEALS}/records/query`,
      expect.objectContaining({
        filters: [{ column_id: COMPANY, op: "contains", value: "r1" }],
      }),
    );
  });

  it("draws a saved board with the view's lane limits, as opening the view does", async () => {
    // Codex on #3959: the embed dropped the view's kanban block - sprint, swimlanes, limits.
    const VIEW = "77777777-7777-4888-8999-aaaaaaaaaaaa";
    const boardView = {
      id: VIEW,
      name: "Pipeline",
      kind: "kanban",
      config: { filters: [], group_by: STAGE, kanban: { column_limits: { won: 1 } } },
    };
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === `/tables/${DEALS}`) return Promise.resolve(deals);
      if (url === `/tables/${DEALS}/views`)
        return Promise.resolve({ items: [boardView], total: 1 });
      return Promise.reject(new Error(`unexpected GET ${url}`));
    }) as never);
    document(`\`\`\`table-view\ntable: ${DEALS}\nview: ${VIEW}\nlayout: board\n\`\`\`\n`);
    expect(await screen.findByText("Deals · Pipeline")).toBeTruthy();
    await waitFor(() => expect(window.document.querySelector("[data-over-limit]")).not.toBeNull());
  });

  it("reads no rows until the view it names is known, and offers the read again", async () => {
    // Codex on #3959: a failed views read let a filtered view show every row.
    const VIEW = "88888888-7777-4888-8999-aaaaaaaaaaaa";
    const narrowed = {
      id: VIEW,
      name: "Won",
      kind: "table",
      config: { filters: [{ column_id: STAGE, op: "eq", value: "won" }], sort: [] },
    };
    let down = true;
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === `/tables/${DEALS}`) return Promise.resolve(deals);
      if (url === `/tables/${DEALS}/views`)
        return down
          ? Promise.reject(new Error("Views are down"))
          : Promise.resolve({ items: [narrowed], total: 1 });
      return Promise.reject(new Error(`unexpected GET ${url}`));
    }) as never);
    document(`\`\`\`table-view\ntable: ${DEALS}\nview: ${VIEW}\nlayout: table\n\`\`\`\n`);

    expect(await screen.findByText("Views are down")).toBeTruthy();
    expect(apiClient.post).not.toHaveBeenCalled();

    down = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Deals · Won")).toBeTruthy();
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        `/tables/${DEALS}/records/query`,
        expect.objectContaining({ filters: narrowed.config.filters }),
      ),
    );
  });

  it("names an untitled row and a no cell, says rows are capped, and why rows failed", async () => {
    const done = column(HOST, "Done", "boolean");
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === `/tables/${DEALS}`
        ? Promise.resolve({ ...deals, columns: [deals.columns[0], done] })
        : Promise.resolve({ items: [], total: 0 })) as never);
    vi.mocked(apiClient.post).mockResolvedValue({
      items: [{ ...records[0]!, values: { [HOST]: false } }],
      skip: 0,
      limit: 1,
      has_more: true,
    });
    const shown = document(`\`\`\`table-view\ntable: ${DEALS}\nlimit: 1\n\`\`\`\n`);
    expect(await screen.findByRole("button", { name: "Untitled" })).toBeTruthy();
    expect(screen.getByText("False")).toBeTruthy();
    expect(screen.getByText(/The first 1 record/)).toBeTruthy();
    shown.unmount();

    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(500, "Records unavailable", {}));
    document(`\`\`\`table-view\ntable: ${DEALS}\n\`\`\`\n`);
    expect(await screen.findByText("Records unavailable")).toBeTruthy();
  });

  it("draws a board grouped by the table's own select when no view is named", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      items: records,
      skip: 0,
      limit: 100,
      has_more: false,
    });
    document(`\`\`\`table-view\ntable: ${DEALS}\nlayout: board\n\`\`\`\n`);
    expect(await screen.findByText("Deals")).toBeTruthy();
    expect(await screen.findByText("Won")).toBeTruthy();
  });

  it("reads a board's lanes again on the list's beat while the page stays open", async () => {
    // Codex on #3959: only the list polled, so a board kept its first records.
    const timers: Array<() => void> = [];
    const every = vi.spyOn(window, "setInterval").mockImplementation(((tick: () => void) => {
      timers.push(tick);
      return 0;
    }) as never);
    try {
      document(`\`\`\`table-view\ntable: ${DEALS}\nlayout: board\n\`\`\`\n`);
      expect(await screen.findByText("Won")).toBeTruthy();
      await waitFor(() => expect(timers.length).toBeGreaterThan(0));
      const before = vi.mocked(apiClient.post).mock.calls.length;
      act(() => timers.forEach((tick) => tick()));
      await waitFor(() =>
        expect(vi.mocked(apiClient.post).mock.calls.length).toBeGreaterThan(before),
      );
    } finally {
      every.mockRestore();
    }
  });

  it("draws a saved calendar, and lists the rows of a calendar view that has no dates set", async () => {
    const VIEW = "99999999-7777-4888-8999-aaaaaaaaaaaa";
    const BARE = "aaaaaaaa-7777-4888-8999-aaaaaaaaaaaa";
    const calendarView = {
      id: VIEW,
      name: "Due",
      kind: "calendar",
      config: { filters: [], calendar: { start_field: NAME, mode: "month" } },
    };
    const bare = { id: BARE, name: "Bare", kind: "calendar", config: { filters: [] } };
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === `/tables/${DEALS}`) return Promise.resolve(deals);
      if (url === `/tables/${DEALS}/views`)
        return Promise.resolve({ items: [calendarView, bare], total: 2 });
      if (url.endsWith("/calendar"))
        return Promise.resolve({
          view_id: VIEW,
          date_field: "due",
          end_field: null,
          records: [],
          capped: false,
          undated: 0,
          layers: [],
        });
      return Promise.reject(new Error(`unexpected GET ${url}`));
    }) as never);
    const shown = document(
      `\`\`\`table-view\ntable: ${DEALS}\nview: ${VIEW}\nlayout: calendar\n\`\`\`\n`,
    );
    expect(await screen.findByText("Deals · Due")).toBeTruthy();
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(
        `/tables/${DEALS}/views/${VIEW}/calendar`,
        expect.anything(),
      ),
    );
    expect(apiClient.post).not.toHaveBeenCalled();
    shown.unmount();

    document(`\`\`\`table-view\ntable: ${DEALS}\nview: ${BARE}\nlayout: calendar\n\`\`\`\n`);
    expect(await screen.findByText("Deals · Bare")).toBeTruthy();
    expect(await screen.findByText("Renewal")).toBeTruthy();
  });

  it("reads nothing for a view the reader cannot see, rather than the whole table", async () => {
    // Codex on #3959: another person's private view is left out of a successful read.
    const VIEW = "bbbbbbbb-7777-4888-8999-aaaaaaaaaaaa";
    document(`\`\`\`table-view\ntable: ${DEALS}\nview: ${VIEW}\n\`\`\`\n`);
    expect(await screen.findByText("A saved view you cannot open is shown here.")).toBeTruthy();
    expect(screen.queryByText("Renewal")).toBeNull();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("shows a placeholder, not the table, to a reader who may not open it", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(404, "Table not found", {}));
    document(`\`\`\`table-view\ntable: ${DEALS}\n\`\`\`\n`);
    expect(await screen.findByText(/a table you cannot open/i)).toBeTruthy();
    expect(screen.queryByText("Deals")).toBeNull();
  });

  it("draws a chart of the table's records", async () => {
    document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${STAGE}\nvalue: ${AMOUNT}\n\`\`\`\n`);
    expect((await screen.findByTestId("chart")).textContent).toBe(
      "Amount by Stage: Won=150, Lost=20",
    );
    expect(apiClient.post).toHaveBeenCalledWith(`/tables/${DEALS}/records/query`, {
      columns: [STAGE, AMOUNT],
      skip: 0,
      limit: 100,
    });
  });

  it("counts records under its own title, skipping a sum it cannot read, from the first 500", async () => {
    const odd = { ...deal("d4", "Odd", "lost", 0), values: { [STAGE]: "lost", [AMOUNT]: "n/a" } };
    vi.mocked(apiClient.post).mockResolvedValue({
      items: [...records, odd],
      skip: 0,
      limit: 100,
      has_more: true,
    });
    document(
      `\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${STAGE}\nvalue: ${AMOUNT}\ntitle: Pipeline\n\`\`\`\n`,
    );
    expect((await screen.findByTestId("chart")).textContent).toBe("Pipeline: Won=750, Lost=100");
    expect(screen.getByText("Drawn from the first 500 records.")).toBeTruthy();
    expect(apiClient.post).toHaveBeenCalledTimes(5);
  });

  it("names a yes/no group in words", async () => {
    const won = column(HOST, "Won", "boolean");
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === `/tables/${DEALS}`
        ? Promise.resolve({ ...deals, columns: [...deals.columns, won] })
        : Promise.resolve({ items: [], total: 0 })) as never);
    vi.mocked(apiClient.post).mockResolvedValue({
      items: [
        { ...records[0]!, values: { [HOST]: true } },
        { ...records[1]!, values: { [HOST]: false } },
      ],
      skip: 0,
      limit: 100,
      has_more: false,
    });
    document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${HOST}\n\`\`\`\n`);
    expect((await screen.findByTestId("chart")).textContent).toBe(
      "Records by Won: True=1, False=1",
    );
  });

  it("says when its column is gone, when nothing is there, and when a read failed", async () => {
    const gone = document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${HOST}\n\`\`\`\n`);
    expect(await screen.findByText("A column this chart reads is gone or archived.")).toBeTruthy();
    gone.unmount();

    vi.mocked(apiClient.post).mockResolvedValueOnce({
      items: [],
      skip: 0,
      limit: 100,
      has_more: false,
    });
    const empty = document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${STAGE}\n\`\`\`\n`);
    expect(await screen.findByText("No records to show")).toBeTruthy();
    empty.unmount();

    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(500, "Records unavailable", {}));
    const failed = document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${STAGE}\n\`\`\`\n`);
    expect(await screen.findByText("Records unavailable")).toBeTruthy();
    failed.unmount();

    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(404, "Table not found", {}));
    const hidden = document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${STAGE}\n\`\`\`\n`);
    expect(await screen.findByText(/a table you cannot open/i)).toBeTruthy();
    hidden.unmount();

    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "Tables are down", {}));
    document(`\`\`\`table-chart\ntable: ${DEALS}\ngroup: ${STAGE}\n\`\`\`\n`);
    expect(await screen.findByText("Tables are down")).toBeTruthy();
  });

  it("leaves an unknown or malformed block as the code it was written as", async () => {
    document("```table-board\ntable: x\n```\n\n```table-view\nlayout: list\n```\n");
    expect(await screen.findByText(/table: x/)).toBeTruthy();
    expect(screen.getByText(/layout: list/)).toBeTruthy();
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("the / menu's live blocks", () => {
  function Editor() {
    const [value, setValue] = useState("");
    return (
      <>
        <MarkdownInput
          id="doc"
          aria-label="Document"
          tableId={HOST}
          value={value}
          onValueChange={setValue}
          onImageInserted={setValue}
        />
        <output data-testid="value">{value}</output>
      </>
    );
  }

  it("writes a linked view described in its picker", async () => {
    render(<Editor />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "/linked");
    await userEvent.click(screen.getByRole("button", { name: "Linked view of a table" }));
    await userEvent.selectOptions(await screen.findByLabelText("Table"), DEALS);
    await userEvent.selectOptions(screen.getByLabelText("Show as"), "board");
    await userEvent.click(await screen.findByLabelText(/only records whose company links/i));
    await userEvent.click(screen.getByRole("button", { name: "Insert" }));
    await waitFor(() =>
      expect(screen.getByTestId("value").textContent).toBe(
        `\`\`\`table-view\ntable: ${DEALS}\nlayout: board\nlinks-here: ${COMPANY}\n\`\`\`\n`,
      ),
    );
  });

  it("mentions a record found by search, inline", async () => {
    render(<Editor />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "/mention");
    await userEvent.click(screen.getByRole("button", { name: "Mention a record" }));
    await userEvent.selectOptions(await screen.findByLabelText("Table"), DEALS);
    await userEvent.click(await screen.findByRole("button", { name: "Upsell" }));
    await waitFor(() =>
      expect(screen.getByTestId("value").textContent).toBe(`[Upsell](/tables/${DEALS}/records/d2)`),
    );
  });

  it("writes a chart that sums a number column", async () => {
    render(<Editor />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "/chart");
    await userEvent.click(screen.getByRole("button", { name: "Chart from a table" }));
    await userEvent.selectOptions(await screen.findByLabelText("Table"), DEALS);
    await userEvent.selectOptions(await screen.findByLabelText("Group by"), STAGE);
    await userEvent.selectOptions(screen.getByLabelText("Measure"), AMOUNT);
    await userEvent.click(screen.getByRole("button", { name: "Insert" }));
    await waitFor(() =>
      expect(screen.getByTestId("value").textContent).toBe(
        `\`\`\`table-chart\ntable: ${DEALS}\ntype: bar\ngroup: ${STAGE}\nvalue: ${AMOUNT}\n\`\`\`\n`,
      ),
    );
  });
});

describe("the / menu's pickers, choice by choice", () => {
  function Editor() {
    const [value, setValue] = useState("");
    return (
      <>
        <MarkdownInput
          id="doc"
          aria-label="Document"
          tableId={HOST}
          value={value}
          onValueChange={setValue}
          onImageInserted={setValue}
        />
        <output data-testid="value">{value}</output>
      </>
    );
  }
  const open = async (command: string, title: string) => {
    render(<Editor />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), command);
    await userEvent.click(screen.getByRole("button", { name: title }));
    await userEvent.selectOptions(await screen.findByLabelText("Table"), DEALS);
  };

  it("writes a saved view's block", async () => {
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === `/tables/${DEALS}`) return Promise.resolve(deals);
      if (url === `/tables/${DEALS}/views`)
        return Promise.resolve({
          items: [{ id: "v1", name: "Open deals", layout: "table", config: {} }],
          total: 1,
        });
      return Promise.resolve({ items: [deals], total: 1 });
    }) as never);
    await open("/linked", "Linked view of a table");
    await userEvent.selectOptions(await screen.findByLabelText("Saved view"), "v1");
    await userEvent.click(screen.getByRole("button", { name: "Insert" }));
    await waitFor(() => expect(screen.getByTestId("value").textContent).toContain(`view: v1`));
  });

  it("writes a titled pie chart", async () => {
    await open("/chart", "Chart from a table");
    await userEvent.selectOptions(screen.getByLabelText("Chart"), "pie");
    await userEvent.type(screen.getByLabelText("Title (optional)"), "Pipeline");
    await userEvent.click(screen.getByRole("button", { name: "Insert" }));
    await waitFor(() => expect(screen.getByTestId("value").textContent).toContain("type: pie"));
    expect(screen.getByTestId("value").textContent).toContain("title: Pipeline");
  });

  it("closes on Escape, writing nothing and taking back what opened it", async () => {
    await open("/chart", "Chart from a table");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByTestId("value").textContent).toBe("");
  });

  it("searches records to mention, naming one by a yes/no first column", async () => {
    const done = column(NAME, "Done", "boolean");
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === `/tables/${DEALS}`
        ? Promise.resolve({ ...deals, columns: [done, stage] })
        : Promise.resolve({ items: [deals], total: 1 })) as never);
    vi.mocked(apiClient.post).mockResolvedValue({
      items: [{ ...records[0]!, values: { [NAME]: true } }],
      skip: 0,
      limit: 10,
      has_more: false,
    });
    await open("/mention", "Mention a record");
    await userEvent.type(await screen.findByPlaceholderText("Search records"), "ren");
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenLastCalledWith(`/tables/${DEALS}/records/query`, {
        search: "ren",
        limit: 10,
      }),
    );
    expect(await screen.findByRole("button", { name: "True" })).toBeTruthy();
  });
});

describe("asking an agent to write into a record", () => {
  const draftTarget = { tableId: HOST, recordId: "r1", onAccept: vi.fn() };
  function Editor({ draft }: { draft?: typeof draftTarget }) {
    const [value, setValue] = useState("Intro\n");
    return (
      <>
        <MarkdownInput
          id="doc"
          aria-label="Document"
          tableId={HOST}
          draft={draft}
          value={value}
          onValueChange={setValue}
          onImageInserted={setValue}
        />
        <output data-testid="value">{value}</output>
      </>
    );
  }

  function answering(run: Record<string, unknown>) {
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === "/agents")
        return Promise.resolve({
          items: [
            { id: "a1", name: "Scout", status: "published", kind: "agent", can_run: true },
            { id: "a2", name: "Unpublished", status: "draft", kind: "agent", can_run: true },
            { id: "a3", name: "Judge", status: "published", kind: "eval_judge", can_run: true },
          ],
          total: 3,
        });
      if (url === "/run-requests/q1") return Promise.resolve({ id: "q1", ...run });
      return Promise.reject(new Error(`unexpected GET ${url}`));
    }) as never);
    vi.mocked(apiClient.post).mockResolvedValue({ id: "q1", status: "queued" });
  }

  it("is offered only where a record is being edited", async () => {
    render(<Editor />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "/ask");
    expect(screen.queryByRole("button", { name: "Ask an agent to write here" })).toBeNull();
  });

  it("shows the agent's suggestion and inserts it only when accepted, naming the run", async () => {
    answering({
      status: "completed",
      result: { run_id: "run1", output: "- [ ] Call Acme\n", status: "completed" },
    });
    render(<Editor draft={draftTarget} />, { wrapper });
    const textbox = screen.getByRole("textbox", { name: "Document" });
    await userEvent.type(textbox, "{End}/ask");
    await userEvent.click(screen.getByRole("button", { name: "Ask an agent to write here" }));
    const agent = await screen.findByLabelText("Agent");
    await waitFor(() =>
      expect([...agent.querySelectorAll("option")].map((option) => option.textContent)).toEqual([
        "Scout",
      ]),
    );
    await userEvent.type(screen.getByLabelText("What should it write?"), "Next steps");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(apiClient.post).toHaveBeenCalledWith(`/tables/${HOST}/records/r1/drafts`, {
      agent_id: "a1",
      instruction: "Next steps",
    });
    expect(await screen.findByText("Call Acme")).toBeInTheDocument();
    expect(screen.getByTestId("value").textContent).toBe("Intro\n/ask");
    await userEvent.click(screen.getByRole("button", { name: "Insert" }));
    await waitFor(() =>
      expect(screen.getByTestId("value").textContent).toBe("Intro\n- [ ] Call Acme\n"),
    );
    expect(draftTarget.onAccept).toHaveBeenCalledWith("Intro\n- [ ] Call Acme\n", "run1");
  });

  it("says why a run failed and lets the person ask again", async () => {
    answering({ status: "failed", error: "The budget is spent" });
    render(<Editor draft={draftTarget} />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "{End}/ask");
    await userEvent.click(screen.getByRole("button", { name: "Ask an agent to write here" }));
    await userEvent.type(await screen.findByLabelText("What should it write?"), "Go");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The budget is spent");
    expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.getByTestId("value").textContent).toBe("Intro\n");
    expect(draftTarget.onAccept).not.toHaveBeenCalled();
  });

  it("says when the run's status cannot be read and reads it again, not asking twice", async () => {
    answering({
      status: "completed",
      result: { run_id: "run1", output: "- [ ] Call Acme\n", status: "completed" },
    });
    const answered = vi.mocked(apiClient.get).getMockImplementation()!;
    let unreadable = true;
    vi.mocked(apiClient.get).mockImplementation(((url: string, ...rest: unknown[]) =>
      url === "/run-requests/q1" && unreadable
        ? Promise.reject(new Error("Not found"))
        : (answered as (...args: unknown[]) => unknown)(url, ...rest)) as never);
    render(<Editor draft={draftTarget} />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "{End}/ask");
    await userEvent.click(screen.getByRole("button", { name: "Ask an agent to write here" }));
    await userEvent.type(await screen.findByLabelText("What should it write?"), "Go");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("button", { name: "Ask" })).toBeNull();

    unreadable = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Call Acme")).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledOnce();
  });

  it("offers nothing to insert from a run its budget stopped", async () => {
    answering({
      status: "completed",
      result: { run_id: "run1", output: "Half an answer", status: "budget_exceeded" },
    });
    render(<Editor draft={draftTarget} />, { wrapper });
    await userEvent.type(screen.getByRole("textbox", { name: "Document" }), "{End}/ask");
    await userEvent.click(screen.getByRole("button", { name: "Ask an agent to write here" }));
    await userEvent.type(await screen.findByLabelText("What should it write?"), "Go");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The agent could not write a suggestion.",
    );
    expect(screen.queryByRole("button", { name: "Insert" })).toBeNull();
  });
});
