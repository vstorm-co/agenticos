import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type PropsWithChildren } from "react";
import { toast } from "sonner";
import { afterEach, expect, it, vi } from "vitest";
import { LinkData, useAppValues, ValueList } from "./app-values";

const table = "65d73578-78ba-43e0-8d4a-5e1bcd66cea8";
const record = "5819c72c-cf7e-41a6-aec7-06061ecffe76";
const column = "d5e0accc-9a9e-4567-b43d-da49275a93d2";
const token = "{{table:" + table + ":" + record + ":" + column + "}}";
const catalog = {
  id: table,
  name: "Accounts",
  columns: [
    { id: column, label: "Balance" },
    { id: "sys", label: "Owner", system: true },
  ],
};
const row = { id: record, table_id: table, external_id: "Q4", values: { [column]: 0 } };
const read = vi.fn<(tableId: string, recordId: string) => Promise<typeof row>>(async () => row);
const query = vi.fn(async (_tableId: string, _options: unknown) => ({
  items: [
    row,
    { ...row, id: "unlabeled", external_id: null, values: { name: "Other" } },
    { ...row, id: "empty", external_id: null, values: {} },
  ],
}));

vi.mock("@/hooks/use-tables", () => ({
  useAllTables: () => ({ tables: [catalog] }),
  useTable: (id: string | null) => ({ table: id ? catalog : null }),
}));
vi.mock("@/lib/tables-api", () => ({
  getTable: () => Promise.resolve(catalog),
  getRecord: (...args: [string, string]) => read(...args),
  queryRecords: (...args: [string, unknown]) => query(...args),
}));
function wrapper({ children }: PropsWithChildren) {
  return (
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}
    >
      {children}
    </QueryClientProvider>
  );
}
const insert = vi.fn(),
  freeze = vi.fn();
function Linked({ text = token, slide = false }: { text?: string; slide?: boolean }) {
  const current = useAppValues(text, null);
  return (
    <>
      <output>{current.resolve(text)}</output>
      <LinkData current={current} insert={insert} freeze={freeze} slide={slide} />
    </>
  );
}
afterEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

it("fetches each row once, labels it and freezes zero without treating it as missing", async () => {
  const user = userEvent.setup();
  render(<Linked text={token + " / " + token} />, { wrapper });
  expect(await screen.findByText("Accounts · Q4 · Balance")).toBeVisible();
  expect(screen.getByText("0 / 0")).toBeVisible();
  expect(read).toHaveBeenCalledTimes(1);
  expect(read).toHaveBeenCalledWith(table, record);
  await user.click(screen.getByRole("button", { name: "Freeze values" }));
  expect(freeze).toHaveBeenCalledOnce();
});

it("resolves labels on a frozen snapshot without a live value observer", async () => {
  render(<ValueList values={new Map([[token, "saved"]])} />, { wrapper });
  expect(await screen.findByText("Accounts · Q4 · Balance")).toBeVisible();
  expect(screen.getByText("saved")).toBeVisible();
  expect(read).toHaveBeenCalledWith(table, record);
});

it("searches records, skips system fields and inserts or copies a reference without its contents", async () => {
  const user = userEvent.setup();
  const copied = vi.spyOn(toast, "success");
  const failed = vi.spyOn(toast, "error");
  render(<Linked text="" />, { wrapper });
  await user.selectOptions(screen.getByRole("combobox", { name: "Table" }), table);
  await user.type(screen.getByRole("textbox", { name: "Record" }), "Q");
  await screen.findByRole("option", { name: "Q4" });
  expect(query).toHaveBeenLastCalledWith(table, { limit: 50, search: "Q" });
  expect(screen.getByRole("option", { name: "Other" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "empty" })).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: "Owner" })).toBeNull();
  await user.selectOptions(screen.getByRole("combobox", { name: "Record" }), record);
  await user.selectOptions(screen.getByRole("combobox", { name: "Column" }), column);
  await user.click(screen.getByRole("button", { name: "Insert" }));
  expect(insert).toHaveBeenCalledWith(token);
  const copy = screen.getByRole("button", { name: "Copy" });
  await user.click(copy);
  expect(await navigator.clipboard.readText()).toBe(token);
  expect(copied).toHaveBeenCalledOnce();
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(new Error("denied"));
  await user.click(copy);
  await waitFor(() => expect(failed).toHaveBeenCalledOnce());
  await user.selectOptions(screen.getByRole("combobox", { name: "Table" }), "");
  expect(screen.queryByRole("button", { name: "Insert" })).toBeNull();
});

it("only lets a slide copy references to available cells, including zero", async () => {
  const user = userEvent.setup();
  render(<Linked text="" slide />, { wrapper });
  await user.selectOptions(screen.getByRole("combobox", { name: "Table" }), table);
  await screen.findByRole("option", { name: "empty" });
  const records = screen.getByRole("combobox", { name: "Record" });
  await user.selectOptions(records, "empty");
  await user.selectOptions(screen.getByRole("combobox", { name: "Column" }), column);
  expect(screen.getByRole("alert")).toHaveTextContent("Some values could not be loaded.");
  expect(screen.queryByRole("button", { name: "Insert" })).toBeNull();
  const copy = screen.getByRole("button", { name: "Copy" });
  expect(copy).toBeDisabled();
  await user.selectOptions(records, record);
  expect(screen.queryByRole("alert")).toBeNull();
  await user.click(copy);
  expect(await navigator.clipboard.readText()).toBe(token);
  expect(insert).not.toHaveBeenCalled();
});

it("keeps a failed or excessive reference set unpublishable without reading beyond the limit", async () => {
  read.mockRejectedValueOnce(new Error("unavailable"));
  const { rerender } = render(<Linked slide />, { wrapper });
  await screen.findByRole("alert");
  expect(screen.getByRole("button", { name: "Freeze values" })).toBeDisabled();
  const many = Array.from({ length: 21 }, (_, i) =>
    token.replace(record, record.slice(0, -2) + String(i).padStart(2, "0")),
  ).join(" ");
  rerender(<Linked text={many} />);
  expect(screen.getByRole("alert")).toBeVisible();
  expect(read).toHaveBeenCalledTimes(1);
  rerender(<ValueList values={new Map([["invalid", "Missing label"]])} />);
  expect(screen.getByText("Missing label")).toBeVisible();
  expect(read).toHaveBeenCalledTimes(1);
});
