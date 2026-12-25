import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { PlatformObjects } from "@/components/chat/tool-results/platform-objects";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { useAuthStore } from "@/stores/auth-store";
import type { ToolCall } from "@/types";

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
  call("agenticos_update_virtual_table_record", {
    id: RECORD,
    table_id: TABLE,
    revision: 3,
    values: {},
  }),
  call("agenticos_add_virtual_table_record", {
    id: NEW,
    table_id: TABLE,
    revision: 1,
    values: {},
  }),
];

it("draws one card per table, with what each changed cell was and is", async () => {
  show(writes);
  expect(await screen.findByRole("region", { name: "Suppliers" })).toBeVisible();
  expect(await screen.findByText("Lumena")).toBeVisible();
  expect((await screen.findByText("18,400")).tagName).toBe("DEL");
  expect(screen.getByText("17,900").tagName).toBe("INS");
  expect(screen.getByText("1 changed, 1 added")).toBeVisible();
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

it("shows a visitor without a session names only, and asks the server nothing", () => {
  useAuthStore.setState({ user: null });
  show([call("agenticos_create_virtual_table", { id: TABLE, name: "Suppliers" })]);
  expect(screen.getByText("Suppliers")).toBeVisible();
  expect(apiClient.get).not.toHaveBeenCalled();
});
