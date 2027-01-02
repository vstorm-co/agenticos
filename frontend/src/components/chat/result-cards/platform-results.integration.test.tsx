import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PlatformObjects } from "@/components/chat/tool-results/platform-objects";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import type { ToolCall } from "@/types";
import { ResultGate } from "./result-gate";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const TABLE = "20000000-0000-4000-8000-000000000002";
const RECORD = "10000000-0000-4000-8000-000000000001";
const NEW = "10000000-0000-4000-8000-000000000003";
const column = (id: string, label: string, type: string) => ({
  id,
  label,
  type,
  archived: false,
  options: [],
});
const table = {
  id: TABLE,
  name: "Suppliers",
  can_edit: true,
  can_manage: true,
  visibility: "private",
  columns: [column("name", "Company", "text"), column("sum", "Amount", "number")],
};
const record = (id: string, name: string, sum: number, revision: number) => ({
  id,
  table_id: TABLE,
  revision,
  values: { name, sum },
});

let answers: Record<string, unknown>;

function call(name: string, value: unknown, args = {}): ToolCall {
  return { id: name, name, args, status: "completed", result: JSON.stringify(value) };
}

function show(calls: ToolCall[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PlatformObjects calls={calls} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: { id: "me", email: "me@example.com" } as never });
  answers = {
    [`/tables/${TABLE}`]: table,
    [`/tables/${TABLE}/records/${RECORD}`]: record(RECORD, "Lumena", 17900, 3),
    [`/tables/${TABLE}/records/${NEW}`]: record(NEW, "Papirus", 9200, 1),
    [`/tables/${TABLE}/records/${RECORD}/revisions`]: {
      items: [{ revision: 3, before: { sum: 18400 }, after: { sum: 17900 } }],
      total: 1,
    },
  };
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    const path = url.split("?")[0] ?? url;
    if (path in answers) return answers[path] as never;
    throw new ApiError(404, "Not found");
  });
});
afterEach(() => useAuthStore.setState({ user: null }));

const writes = [
  call(
    "agenticos_update_virtual_table_record",
    { id: RECORD, table_id: TABLE, revision: 3, values: {} },
    { update: { expected_revision: 2, values: {} } },
  ),
  call("agenticos_add_virtual_table_record", {
    id: NEW,
    table_id: TABLE,
    revision: 1,
    values: {},
  }),
];

it("draws one card per table, with what each changed cell was and is", async () => {
  show(writes);
  // Changes and new rows together are one line, opened on request.
  fireEvent.click(await screen.findByRole("button", { name: "Show rows" }));
  expect(await screen.findByText("Lumena")).toBeVisible();
  expect((await screen.findByText("18,400")).tagName).toBe("DEL");
  expect(screen.getByText("17,900").tagName).toBe("INS");
  expect(screen.getByText(/1 changed, 1 added/)).toBeVisible();
});

it("undoes the changed record only, from the revision the turn left", async () => {
  vi.mocked(apiClient.post).mockResolvedValue(record(RECORD, "Lumena", 18400, 4) as never);
  show(writes);
  fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(1));
  const [url, body] = vi.mocked(apiClient.post).mock.calls[0] ?? [];
  expect(url).toContain(`/records/${RECORD}/`);
  expect(JSON.stringify([url, body])).toContain("3");
  await waitFor(() => expect(screen.queryByRole("button", { name: "Undo" })).toBeNull());
});

it("finds the turn's change under everything written since", async () => {
  answers[`/tables/${TABLE}/records/${RECORD}`] = record(RECORD, "Lumena", 1, 80);
  show(writes);
  fireEvent.click(await screen.findByRole("button", { name: "Show rows" }));
  expect((await screen.findByText("18,400")).tagName).toBe("DEL");
  const history = vi
    .mocked(apiClient.get)
    .mock.calls.map(([url]) => url)
    .filter((url) => url.includes("/revisions"));
  expect(history).toEqual([`/tables/${TABLE}/records/${RECORD}/revisions?skip=77&limit=100`]);
});

it("shows no cells when the turn's first change is no longer kept", async () => {
  show([
    call(
      "agenticos_update_virtual_table_record",
      { id: RECORD, table_id: TABLE, revision: 2, values: {} },
      { update: { expected_revision: 1, values: {} } },
    ),
    ...writes.slice(0, 1),
  ]);
  await waitFor(() =>
    expect(vi.mocked(apiClient.get).mock.calls.some(([url]) => url.includes("/revisions"))).toBe(
      true,
    ),
  );
  expect(await screen.findByRole("link", { name: "Lumena" })).toBeVisible();
  expect(screen.queryByText("18,400")).toBeNull();
});

it("offers no undo to someone who may only read the table", async () => {
  answers[`/tables/${TABLE}`] = { ...table, can_edit: false };
  show(writes);
  await screen.findByRole("region", { name: "Suppliers" });
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

it("says the object is gone rather than showing what the call recorded", async () => {
  answers = {};
  show([call("agenticos_create_virtual_table", { id: TABLE, name: "Suppliers" })]);
  expect(
    await screen.findByText("Suppliers was removed, or you no longer have access to it."),
  ).toBeVisible();
});

it("says a base's files could not be read, not that it has none, and reads them again", async () => {
  const id = "30000000-0000-4000-8000-000000000001";
  answers[`/kb/${id}`] = { id, name: "Contracts", used_by: [] };
  show([call("agenticos_create_knowledge_base", { id, name: "Contracts" })]);
  expect(await screen.findByText("Could not load these files")).toBeVisible();
  expect(screen.queryByText(/0 files/)).toBeNull();
  answers[`/kb/${id}/documents`] = {
    items: [{ id: "f1", filename: "lease.pdf", status: "done" }],
    total: 1,
  };
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("lease.pdf")).toBeVisible();
  expect(screen.queryByText("Could not load these files")).toBeNull();
});

it("says a new table's records could not be read, not that it is empty", async () => {
  vi.mocked(apiClient.post).mockRejectedValue(new ApiError(500, "down"));
  show([call("agenticos_create_virtual_table", { id: TABLE, name: "Suppliers" })]);
  const again = await screen.findByRole("button", { name: "Try again" });
  expect(screen.getByText("Suppliers could not be loaded.")).toBeVisible();
  expect(screen.queryByText("No records yet")).toBeNull();
  vi.mocked(apiClient.post).mockResolvedValue({
    items: [record(RECORD, "Lumena", 17900, 3)],
    has_more: false,
  } as never);
  fireEvent.click(again);
  expect(await screen.findByText("Lumena")).toBeVisible();
});

it("shows a visitor without a session names only, and asks the server nothing", () => {
  useAuthStore.setState({ user: null });
  show([call("agenticos_create_virtual_table", { id: TABLE, name: "Suppliers" })]);
  expect(screen.getByText("Suppliers")).toBeVisible();
  expect(apiClient.get).not.toHaveBeenCalled();
});

const second = "10000000-0000-4000-8000-000000000005";
const update = (id: string) => ({
  ...call(
    "agenticos_update_virtual_table_record",
    { id, table_id: TABLE, revision: 2, values: {} },
    { update: { expected_revision: 1, values: {} } },
  ),
  id,
});

it("shows cells the turn filled in as the piece of table they are in", async () => {
  for (const [id, name, sum] of [
    [RECORD, "Lumena", 17900],
    [second, "Papirus", 9200],
  ] as const) {
    answers[`/tables/${TABLE}/records/${id}`] = record(id, name, sum, 2);
    answers[`/tables/${TABLE}/records/${id}/revisions`] = {
      items: [{ revision: 2, before: { sum: null }, after: { sum } }],
      total: 1,
    };
  }
  show([update(RECORD), update(second)]);
  // A table, not a list of what was and is: these cells had nothing before.
  expect(await screen.findByRole("columnheader", { name: "Amount" })).toBeVisible();
  expect(screen.getByRole("cell", { name: "17,900" })).toBeVisible();
  expect(screen.queryByText("New")).toBeNull();
});

it("puts a new row between the rows that were already there", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({
    items: [
      record(NEW, "Papirus", 9200, 1),
      record("a", "Aster", 1, 1),
      record("b", "Borel", 2, 1),
    ],
    total: 3,
  } as never);
  show(writes.slice(1));
  await screen.findByText("Borel");
  const rows = screen.getAllByRole("row").slice(1);
  expect(rows.map((row) => row.textContent?.slice(0, 5))).toEqual(["Aster", "Papir", "Borel"]);
  expect(rows[1]).toHaveAttribute("data-row-added");
});

describe("the tasks of a turn", () => {
  const TASK = "40000000-0000-4000-8000-000000000004";
  const task = (over = {}) => ({
    id: TASK,
    table_id: TABLE,
    board_id: "50000000-0000-4000-8000-000000000005",
    title: "Call the supplier",
    description: "",
    status: "planned",
    revision: 1,
    ...over,
  });
  const written = [call("agenticos_create_task", task())];
  beforeEach(() => useOrgStore.setState({ activeOrgId: "org" }));
  afterEach(() => useOrgStore.setState({ activeOrgId: null }));

  it("reads a task the board's first page leaves out by itself", async () => {
    answers["/tasks"] = { items: [task({ id: "other", title: "Another" })], total: 80 };
    answers[`/tasks/${TASK}`] = task({ status: "done", revision: 2 });
    show(written);
    expect(await screen.findByText("Done")).toBeVisible();
  });

  it("asks for no single task the board's page already holds", async () => {
    answers["/tasks"] = { items: [task({ status: "blocked", revision: 2 })], total: 1 };
    show(written);
    expect(await screen.findByText("Blocked")).toBeVisible();
    expect(vi.mocked(apiClient.get).mock.calls.map(([url]) => url)).not.toContain(`/tasks/${TASK}`);
  });
});

it("lays tasks out by status, and dropping one moves it", async () => {
  useOrgStore.setState({ activeOrgId: "org" });
  const task = (id: string, status: string) => ({
    id: `40000000-0000-4000-8000-00000000000${id}`,
    table_id: TABLE,
    board_id: "50000000-0000-4000-8000-000000000005",
    title: `Task ${id}`,
    description: "",
    status,
    revision: 1,
  });
  const tasks = [task("1", "planned"), task("2", "in_progress"), task("3", "done")];
  answers["/tasks"] = { items: tasks, total: 3 };
  answers["/tasks/boards"] = [{ table_id: TABLE, can_edit: true, scope_name: "Sales" }];
  vi.mocked(apiClient.put).mockResolvedValue({ ...tasks[0], status: "done" } as never);
  show(tasks.map((item) => ({ ...call("agenticos_create_task", item), id: item.id })));
  const done = await screen.findByRole("group", { name: "Done" });
  const card = within(screen.getByRole("group", { name: "Planned" })).getByRole("listitem");
  await waitFor(() => expect(card).toHaveAttribute("draggable", "true"));
  fireEvent.dragStart(card, { dataTransfer: {} });
  fireEvent.dragOver(done);
  expect(done).toHaveAttribute("data-over");
  fireEvent.drop(done);
  await waitFor(() => expect(apiClient.put).toHaveBeenCalledTimes(1));
  expect(JSON.stringify(vi.mocked(apiClient.put).mock.calls[0])).toContain('"status":"done"');
  useOrgStore.setState({ activeOrgId: null });
});

describe("ResultGate", () => {
  const gate = (error: unknown) =>
    render(
      <ResultGate data="Salaries" isLoading={false} error={error} retry={vi.fn()} title="Payroll">
        {(data) => <p>{data}</p>}
      </ResultGate>,
    );

  it("hides what was read before access was lost", () => {
    gate(new ApiError(403, "Forbidden"));
    expect(screen.queryByText("Salaries")).toBeNull();
    expect(screen.getByText(/Payroll was removed/)).toBeVisible();
  });

  it("keeps what was read when only a refresh failed", () => {
    gate(new ApiError(502, "Bad gateway"));
    expect(screen.getByText("Salaries")).toBeVisible();
  });
});
