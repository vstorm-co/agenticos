import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import * as layout from "@/hooks/use-phone-layout";
import type { TableListItem } from "@/types/tables";

import { RecentTables } from "./recent-tables";

const orders: TableListItem = {
  id: "orders",
  name: "Orders",
  description: null,
  visibility: "private",
  owner_user_id: "u-1",
  schema_version: 1,
  archived_at: "2026-09-01T00:00:00Z",
  created_at: "2026-08-01T00:00:00Z",
  updated_at: null,
  can_edit: false,
  record_count: 3,
  column_count: 2,
  belongs_to: { kind: "person", id: null, name: null },
  view_kinds: ["table"],
  last_change: null,
};

it("keeps an archived table identifiable on phones after its owner leaves", ({
  onTestFinished,
}) => {
  const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
  onTestFinished(() => phone.mockRestore());
  const current: TableListItem = {
    ...orders,
    id: "leads",
    name: "Leads",
    archived_at: null,
    belongs_to: { kind: "person", id: "u-2", name: "Alex" },
  };
  render(<RecentTables tables={[orders, current]} />);
  const link = screen.getByRole("link", { name: "Open Orders" });
  expect(link).toHaveAttribute("href", "/tables/orders");
  expect(link).toHaveAccessibleDescription(/Someone/);
  expect(link).toHaveTextContent("Archived");
  const leads = screen.getByRole("link", { name: "Open Leads" });
  expect(leads).toHaveAccessibleDescription(/Alex/);
  expect(leads).not.toHaveTextContent("Archived");
});

it("keeps the group label when its name is unavailable", () => {
  const table: TableListItem = { ...orders, belongs_to: { kind: "group", id: null, name: null } };
  render(<RecentTables tables={[table]} />);
  expect(screen.getByTitle(/Group:/)).toHaveTextContent(/Group:/);
  expect(screen.getByRole("link", { name: "Open Orders" })).toHaveAttribute(
    "href",
    "/tables/orders",
  );
});

it("says which views a table has and what changed it last", () => {
  const { rerender } = render(
    <RecentTables
      tables={[
        {
          ...orders,
          view_kinds: ["table", "kanban", "table"],
          last_change: { source: "api", at: "2026-12-01T00:00:00Z" } as never,
        },
      ]}
    />,
  );
  expect(screen.getByRole("img", { name: "Table" })).toBeInTheDocument();
  expect(screen.getByText(/^· /)).toBeInTheDocument();
  rerender(<RecentTables tables={[{ ...orders, view_kinds: [] }]} />);
  expect(screen.queryByRole("img", { name: "Table" })).toBeNull();
});

it("holds the shape of the list while it loads", ({ onTestFinished }) => {
  const { rerender } = render(<RecentTables tables={[]} loading />);
  expect(screen.getByRole("list")).toHaveAttribute("aria-busy", "true");
  const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
  onTestFinished(() => phone.mockRestore());
  rerender(<RecentTables tables={[]} loading />);
  expect(screen.getByRole("list").children).toHaveLength(3);
});
