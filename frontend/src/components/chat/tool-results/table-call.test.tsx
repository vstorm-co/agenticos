import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { MediaSurfaceContext } from "@/lib/generated-media";
import type { ToolCall } from "@/types";
import type { ColumnDef, TableRead } from "@/types/tables";

import { TableCallReadout, TableToolResult } from "./table-call";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

const TABLE = "ed7b79b6-02bf-4303-a08c-9b95e37af56f";
const TITLE = "cd256dc5-db77-493b-9368-c42d53c58805";
const CONTENT = "4505056e-daa1-403d-87a3-b21a2ed7c3dd";
const STATUS = "e30bcc3d-2c44-4aae-86ff-cb149b75f8a1";
const PUBLISHED = "5a0e8b52-6c4f-4d55-9a3e-1b2c3d4e5f60";
const QUEUED = "8c6bb5b9-bbda-42b3-a4cd-4e120f1f2d4f";
const WORTH = "299ff8f2-b293-4198-be6c-e1ece853cc4a";

function column(overrides: Partial<ColumnDef>): ColumnDef {
  return {
    id: "c",
    label: "Column",
    type: "text",
    nullable: true,
    default: null,
    options: [],
    archived: false,
    ...overrides,
  };
}

const table: TableRead = {
  id: TABLE,
  name: "hacker_news_table",
  description: null,
  visibility: "private",
  owner_user_id: null,
  schema_version: 3,
  archived_at: null,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: null,
  can_edit: true,
  can_restore: false,
  can_manage: true,
  columns: [
    column({ id: TITLE, label: "Title" }),
    column({ id: CONTENT, label: "Content", type: "long_text" }),
    column({ id: PUBLISHED, label: "Published", type: "date" }),
    column({
      id: STATUS,
      label: "status",
      type: "single_select",
      options: [
        { id: QUEUED, label: "To be analyzed", archived: false },
        { id: WORTH, label: "Worth sharing", archived: false },
      ],
    }),
  ],
};

function row(id: string, title: string) {
  return {
    id,
    table_id: TABLE,
    values: { [TITLE]: title, [CONTENT]: "<html>…</html>", [STATUS]: QUEUED },
    revision: 1,
  };
}

function call(name: string, args: Record<string, unknown>, result?: unknown): ToolCall {
  return {
    id: "call",
    name,
    tool_id: name,
    args: { table_id: TABLE, ...args },
    result: result === undefined ? undefined : JSON.stringify(result),
    status: result === undefined ? "running" : "completed",
  } as ToolCall;
}

function show(node: ReactNode, surface: "session" | "hosted" = "session") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MediaSurfaceContext.Provider
        value={surface === "session" ? { kind: "session" } : { kind: "hosted", publicKey: "k" }}
      >
        {node}
      </MediaSurfaceContext.Provider>
    </QueryClientProvider>,
  );
}

function shown(toolCall: ToolCall, surface: "session" | "hosted" = "session") {
  return show(
    <TableToolResult toolCall={toolCall} toolName={toolCall.name} resultText="" />,
    surface,
  );
}

const queued = {
  query: {
    sort: { by: "created_at", direction: "asc" },
    limit: 20,
    filters: [{ op: "eq", value: QUEUED, column_id: STATUS }],
  },
};

/** Answer the table's own read, and each record read from `records` - else as missing. */
function serve(served: TableRead, records: Record<string, unknown> = {}) {
  vi.mocked(apiClient.get).mockImplementation((url: string) => {
    const record = /\/records\/([^/]+)$/.exec(url)?.[1];
    if (record === undefined) return Promise.resolve(served);
    return record in records
      ? Promise.resolve(records[record])
      : Promise.reject(new Error("Not found"));
  });
}

describe("table tool results", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    serve(table);
  });

  it("reads a query's conditions and its page in the table's own labels", async () => {
    const records = Array.from({ length: 12 }, (_, index) => row(`r${index}`, `Story ${index}`));
    shown(
      call("agenticos_query_virtual_table", queued, {
        items: records,
        has_more: true,
      }),
    );

    expect(await screen.findByRole("link", { name: "hacker_news_table" })).toHaveAttribute(
      "href",
      `/tables/${TABLE}`,
    );
    expect(apiClient.get).toHaveBeenCalledWith(`/tables/${TABLE}`);
    expect(screen.getByText("To be analyzed", { selector: "li span" })).toBeInTheDocument();
    expect(screen.getByText("is")).toBeInTheDocument();
    expect(screen.getByText("Sorted by Created, ascending · At most 20 records")).toBeVisible();
    expect(screen.getByText("12 records found · more on the next page")).toBeVisible();
    // The title and the column it filtered on - never the article body.
    expect(screen.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "Title",
      "status",
    ]);
    expect(screen.getAllByRole("row")).toHaveLength(11);
    expect(screen.getByText("and 2 more records")).toBeVisible();
    expect(screen.queryByText(STATUS)).not.toBeInTheDocument();
  });

  it("names each kind of condition and a sort on a column", async () => {
    shown(
      call(
        "agenticos_query_virtual_table",
        {
          query: {
            sort: { by: TITLE, direction: "desc" },
            search: "agents",
            filters: [
              { op: "in", value: [QUEUED, WORTH], column_id: STATUS },
              { op: "is_null", value: false, column_id: TITLE },
              { op: "lt", value: "2026-11-01", column_id: PUBLISHED },
              { op: "eq", value: "x", column_id: "gone" },
            ],
          },
        },
        { items: [], has_more: false },
      ),
    );

    expect(await screen.findByText("To be analyzed, Worth sharing")).toBeVisible();
    expect(screen.getByText("is any of")).toBeVisible();
    expect(screen.getByText("is not empty")).toBeVisible();
    expect(screen.getByText("before")).toBeVisible();
    expect(screen.getByText("gone")).toHaveClass("font-mono");
    expect(screen.getByText("Matching “agents”")).toBeVisible();
    expect(screen.getByText("Sorted by Title, descending")).toBeVisible();
    expect(screen.getByText("No records found")).toBeVisible();
  });

  it("reads a page of a table with no text column, and cells a record left empty", async () => {
    const flag = column({ id: "flag", label: "Shared", type: "boolean" });
    serve({
      ...table,
      columns: [table.columns[2]!, table.columns[3]!, flag],
    });
    shown(
      call(
        "agenticos_query_virtual_table",
        {
          query: {
            limit: 1,
            filters: [
              { op: "eq", value: "2026-11-01", column_id: PUBLISHED },
              { op: "eq", value: true, column_id: "flag" },
              { op: "in", value: ["a", "b"], column_id: "gone" },
            ],
          },
        },
        { items: [{ id: "r1", table_id: TABLE, values: { flag: true }, revision: 1 }] },
      ),
    );

    expect(await screen.findByText("At most 1 record")).toBeVisible();
    expect(screen.getAllByText("is")).toHaveLength(2);
    expect(screen.getByText("a, b")).toBeVisible();
    expect(screen.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "Published",
      "Shared",
    ]);
    expect(screen.getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["", "True"]);
  });

  it("says a query with no conditions reads every record, and a sort it cannot name", async () => {
    shown(call("agenticos_query_virtual_table", { query: { sort: { by: "gone" } } }));
    expect(await screen.findByText("All records")).toBeVisible();
    expect(screen.getByText("Sorted by gone, ascending")).toBeVisible();
  });

  it("reads the cells a write sends, and the record it answered with", async () => {
    serve(table, { r1: row("r1", "Agents in prod") });
    shown(
      call(
        "agenticos_update_virtual_table_record",
        { record_id: "r1", update: { expected_revision: 1, values: { [STATUS]: WORTH } } },
        { ...row("r1", "Agents in prod"), revision: 2 },
      ),
    );
    expect(await screen.findByText("Worth sharing")).toBeVisible();
    // The record it changes is named by its title once read.
    expect(await screen.findByText("Agents in prod", { selector: "dd" })).toBeVisible();
    // Each part says what it is: the table, the record, then the column and its value.
    expect(
      screen.getAllByRole("term").map((term) => [term.textContent, term.nextSibling?.textContent]),
    ).toEqual([
      ["Table", "hacker_news_table"],
      ["Record", "Agents in prod"],
      ["Column", "status"],
      ["Value", "Worth sharing"],
    ]);
    expect(screen.getByText("Record “Agents in prod” · revision 2")).toBeVisible();
  });

  it("answers an upsert, an existence check and a deletion in words", async () => {
    const untitled = { id: "r2", table_id: TABLE, values: { [STATUS]: QUEUED }, revision: 1 };
    const { unmount } = shown(
      call(
        "agenticos_upsert_virtual_table_record",
        { external_id: "hn-1", record: { values: { [STATUS]: QUEUED, unknown: 3 } } },
        untitled,
      ),
    );
    expect(await screen.findByText("External ID: hn-1")).toBeVisible();
    expect(screen.getByText("Record · revision 1")).toBeVisible();
    expect(screen.getByText("unknown")).toHaveClass("font-mono");
    unmount();

    const exists = shown(
      call("agenticos_virtual_table_record_exists", { external_id: "hn-1" }, { exists: true }),
    );
    expect(await screen.findByText("A record with this external ID exists")).toBeVisible();
    exists.unmount();

    const missing = shown(
      call("agenticos_virtual_table_record_exists", { external_id: "hn-2" }, { exists: false }),
    );
    expect(await screen.findByText("No record has this external ID")).toBeVisible();
    missing.unmount();

    shown(
      call(
        "agenticos_delete_virtual_table_record",
        { record_id: "r1", expected_revision: 2 },
        { deleted: true },
      ),
    );
    expect(await screen.findByText("Record deleted")).toBeVisible();
  });

  it("counts an import's rows and says what it created, updated and refused", async () => {
    const { unmount } = shown(
      call(
        "agenticos_import_virtual_table_records",
        { records: [{ values: {} }, { values: {} }, { values: {} }], update_existing: true },
        { created: 1, updated: 1, failed: [{ index: 2, code: "VALIDATION", message: "Bad date" }] },
      ),
    );
    expect(await screen.findByText("3 rows, updating matches by external ID")).toBeVisible();
    expect(screen.getByText("Created: 1 · updated: 1")).toBeVisible();
    expect(screen.getByText("Row 3 refused: Bad date")).toBeVisible();
    unmount();

    shown(
      call(
        "agenticos_import_virtual_table_records",
        { records: [{ values: {} }] },
        { created: 1, updated: 0, failed: [] },
      ),
    );
    expect(await screen.findByText("1 row")).toBeVisible();
    expect(screen.getByText("Created: 1 · updated: 0")).toBeVisible();
    expect(screen.queryByText(/refused/)).toBeNull();
  });

  it("titles a record only from a text column the table has", async () => {
    serve({ ...table, columns: [table.columns[3]!] });
    shown(call("agenticos_get_virtual_table_record", { record_id: "r1" }, row("r1", "x")));
    expect(await screen.findByText("Record · revision 1")).toBeVisible();
  });

  it("shows the call as sent when the table cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("Forbidden"));
    shown(call("agenticos_query_virtual_table", queued, { items: [], has_more: false }));
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(screen.getByText("Input")).toBeVisible();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("names a pending deletion's record by its id when the record cannot be read", async () => {
    shown(call("agenticos_delete_virtual_table_record", { record_id: "r9", expected_revision: 2 }));
    expect(await screen.findByRole("link", { name: "hacker_news_table" })).toBeVisible();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith(`/tables/${TABLE}/records/r9`));
    expect(screen.getByText("r9")).toHaveClass("font-mono");
  });

  it("shows the columns a query projected to, and none for metadata only", async () => {
    const page = { items: [row("r1", "Agents in prod")], has_more: false };
    const { unmount } = shown(
      call("agenticos_query_virtual_table", { query: { columns: [STATUS, "gone"] } }, page),
    );
    expect(await screen.findByRole("columnheader", { name: "status" })).toBeVisible();
    expect(screen.getAllByRole("columnheader")).toHaveLength(1);
    unmount();

    shown(call("agenticos_query_virtual_table", { query: { columns: [] } }, page));
    expect(await screen.findByText("1 record found")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("names a contains operand on a list column, and linked records by their labels", async () => {
    const tags = column({
      id: "tags",
      label: "Tags",
      type: "multi_select",
      options: [{ id: "o1", label: "Agents", archived: false }],
    });
    const related = column({ id: "rel", label: "Related", type: "link" });
    serve({ ...table, columns: [...table.columns, tags, related] });
    shown(
      call(
        "agenticos_query_virtual_table",
        {
          query: {
            filters: [
              { op: "contains", value: "o1", column_id: "tags" },
              { op: "is_null", value: false, column_id: "rel" },
            ],
          },
        },
        {
          items: [
            {
              ...row("r1", "Agents in prod"),
              links: { rel: [{ id: "r2", label: "Evals at scale" }] },
            },
          ],
        },
      ),
    );
    expect(await screen.findByText("Agents", { selector: "li span" })).toBeVisible();
    expect(screen.getByRole("cell", { name: "Evals at scale" })).toBeVisible();
  });

  it("shows a value sent before its column became a select as it was sent", async () => {
    // The status column was text when this write was parked; it holds options now,
    // and "Not worth sharing" is no option id - the value must not read as empty.
    shown(
      call("agenticos_update_virtual_table_record", {
        record_id: "r1",
        update: { expected_revision: 1, values: { [STATUS]: "Not worth sharing" } },
      }),
    );
    expect(await screen.findByText("Not worth sharing", { selector: "dd" })).toBeVisible();
  });

  it("bounds a long written value, which the raw arguments keep whole", async () => {
    shown(call("agenticos_add_virtual_table_record", { values: { [CONTENT]: "x".repeat(5000) } }));
    const value = await screen.findByText(/^x+…$/);
    expect(value.textContent).toHaveLength(280);
    expect(value).toHaveClass("line-clamp-4");
  });

  it("keeps a failed call in the generic view, with its failure", async () => {
    const ok = call("agenticos_query_virtual_table", queued, { items: [] });
    const failed = {
      ...call("agenticos_query_virtual_table", queued),
      status: "error",
    } as ToolCall;
    show(
      <>
        <TableToolResult toolCall={ok} toolName={ok.name} resultText="" />
        <TableToolResult toolCall={failed} toolName={failed.name} resultText="" />
      </>,
    );
    // The table is read - the call beside it names it - and the failure still wins.
    expect(await screen.findByRole("link", { name: "hacker_news_table" })).toBeVisible();
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByText("Tool failed.")).toBeVisible();
  });

  it("reads no table on a hosted page, whose visitor has no session", () => {
    shown(call("agenticos_query_virtual_table", queued, { items: [] }), "hosted");
    expect(apiClient.get).not.toHaveBeenCalled();
    expect(screen.getByText("Input")).toBeVisible();
  });

  it("keeps a refusal in the generic view, which shows it whole", async () => {
    shown(call("agenticos_query_virtual_table", queued, { error: { message: "No access" } }));
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("table call readout", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    serve(table);
  });

  it("names a parked write's table and cells", async () => {
    show(
      <TableCallReadout
        toolName="agenticos_add_virtual_table_record"
        args={{ table_id: TABLE, values: { [TITLE]: "New story", [STATUS]: QUEUED } }}
      />,
    );
    expect(await screen.findByRole("link", { name: "hacker_news_table" })).toBeVisible();
    expect(screen.getByText("New story")).toBeVisible();
    expect(screen.getByText("To be analyzed")).toBeVisible();
  });

  it("adds what the call answered when it has finished", async () => {
    show(
      <TableCallReadout
        toolName="agenticos_query_virtual_table"
        args={{ table_id: TABLE, ...queued }}
        result={JSON.stringify({ items: [row("r1", "Agents in prod")], has_more: false })}
      />,
    );
    expect(await screen.findByText("1 record found")).toBeVisible();
    expect(screen.getByRole("cell", { name: "Agents in prod" })).toBeVisible();
  });

  it("shows its fallback while the table cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("Forbidden"));
    show(
      <TableCallReadout
        toolName="agenticos_delete_virtual_table_record"
        args={{ table_id: TABLE, record_id: "r1" }}
        fallback={<p>{TABLE}</p>}
      />,
    );
    expect(screen.getByText(TABLE)).toBeVisible();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(screen.getByText(TABLE)).toBeVisible();
  });

  it("reads nothing for any other tool", () => {
    const { container } = show(
      <TableCallReadout toolName="agenticos_create_routine" args={{ table_id: TABLE }} />,
    );
    expect(container).toBeEmptyDOMElement();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("stays empty until the table is read", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    const { container } = show(
      <TableCallReadout
        toolName="agenticos_delete_virtual_table_record"
        args={{ table_id: TABLE, record_id: "r1" }}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
