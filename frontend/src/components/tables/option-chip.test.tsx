import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { ColumnDef } from "@/types/tables";
import { OptionChip, selectChips } from "./option-chip";
// Presence reads the server through the query layer, which this test does not mount;
// what each dot shows is covered in `components/presence/presence.test.tsx`.
vi.mock("@/components/presence/presence", () => ({
  Presence: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/hooks/use-table-principals", () => ({
  useTablePrincipals: () => ({
    items: [
      { kind: "user", id: "ada", name: "Ada" },
      { kind: "agent", id: "writer", name: "Writer" },
    ],
    isLoading: false,
    error: null,
  }),
}));
const base: ColumnDef = {
  id: "status",
  label: "Status",
  type: "single_select",
  nullable: true,
  default: null,
  archived: false,
  options: [{ id: "open", label: "Open", color: "blue", archived: true }],
};
it("retains configured colors and visibly retires archived choices", () => {
  render(<OptionChip column={base} optionId="open" />);
  expect(screen.getByText("Open")).toHaveClass("line-through", "text-table-blue-foreground");
});
it("leads with a dot in the option's colour, hidden from assistive technology", () => {
  render(<OptionChip column={base} optionId="open" />);
  const dot = screen.getByText("Open").firstElementChild;
  expect(dot).toHaveClass("rounded-full", "bg-current");
  expect(dot).toHaveAttribute("aria-hidden", "true");
});
it("renders unknown and multi-select values without inventing an option", () => {
  render(<>{selectChips({ ...base, type: "multi_select" }, ["open", 4, "unknown"])}</>);
  expect(screen.getByText("unknown")).toBeVisible();
  expect(screen.queryByText("4")).toBeNull();
  expect(selectChips({ ...base, type: "text" }, "open")).toBeNull();
});
it.each(["user", "multi_user", "agent", "multi_agent"] as const)(
  "renders %s identities as names",
  (type) => {
    const value = type.includes("user") ? "ada" : "writer";
    render(<>{selectChips({ ...base, type }, type.startsWith("multi") ? [value] : value)}</>);
    expect(screen.getByText(value === "ada" ? "Ada" : "Writer")).toBeVisible();
  },
);
it("reads a select value kept in history in the shape its column had then", () => {
  // Codex on #3959: after a single select became a multi select (or back), a
  // record's earlier revisions hold the other shape and read as empty.
  const { unmount } = render(<>{selectChips({ ...base, type: "multi_select" }, "open")}</>);
  expect(screen.getByText("Open")).toBeVisible();
  unmount();
  render(<>{selectChips(base, ["open"])}</>);
  expect(screen.getByText("Open")).toBeVisible();
  expect(selectChips(base, [])).toBeNull();
  expect(selectChips(base, 4)).toBeNull();
});
