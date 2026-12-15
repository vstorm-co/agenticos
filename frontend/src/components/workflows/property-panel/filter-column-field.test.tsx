import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { FilterColumnField, SortColumnField } from "./filter-column-field";

const useWorkflowTableMock = vi.fn();

vi.mock("@/hooks", () => ({
  useWorkflowTable: (id: string | null) => useWorkflowTableMock(id),
}));

const EMAIL = { id: "c1", label: "Email", type: "text", archived: false };

beforeEach(() => {
  useWorkflowTableMock.mockReturnValue({
    table: {
      columns: [
        EMAIL,
        { id: "c2", label: "Total", type: "formula", archived: false },
        { id: "c3", label: "Retired", type: "text", archived: true },
      ],
    },
  });
});

it("names the chosen column rather than its id", () => {
  render(<FilterColumnField id="f" tableId="t1" value="c1" onPick={vi.fn()} />);
  expect(screen.getByRole("combobox", { name: "Column" })).toHaveTextContent("Email");
});

it("offers only live columns a filter can test, and hands back the whole column", async () => {
  const onPick = vi.fn();
  render(<FilterColumnField id="f" tableId="t1" value={undefined} onPick={onPick} />);

  await userEvent.click(screen.getByRole("combobox", { name: "Column" }));
  expect(screen.queryByRole("option", { name: "Total" })).toBeNull();
  expect(screen.queryByRole("option", { name: "Retired" })).toBeNull();
  await userEvent.click(screen.getByRole("option", { name: "Email" }));

  expect(onPick).toHaveBeenCalledWith(EMAIL);
});

it("asks for a table first, and is inert for a caller who may not edit", () => {
  const { rerender } = render(
    <FilterColumnField id="f" tableId={null} value={undefined} onPick={vi.fn()} />,
  );
  expect(screen.getByRole("combobox", { name: "Column" })).toHaveTextContent(
    "Choose a table first",
  );
  rerender(
    <FilterColumnField id="f" tableId="t1" value="c1" onPick={vi.fn()} disabled error="Gone" />,
  );
  expect(screen.getByRole("combobox", { name: "Column" })).toBeDisabled();
  expect(screen.getByRole("combobox", { name: "Column" })).toHaveAccessibleDescription("Gone");
});

it("offers nothing while the table's columns are still unknown", () => {
  useWorkflowTableMock.mockReturnValue({ table: null });
  render(<FilterColumnField id="f" tableId="t1" value={undefined} onPick={vi.fn()} />);
  const select = screen.getByRole("combobox", { name: "Column" });
  expect(select).toBeDisabled();
  expect(select).toHaveTextContent("Choose a column");
});

it.each([
  ["c3", "Retired"],
  ["c2", "Total"],
  ["missing", "missing"],
])("keeps an unavailable saved column %s visible until replaced", (value, label) => {
  render(<FilterColumnField id="f" tableId="t1" value={value} onPick={vi.fn()} />);
  expect(screen.getByRole("combobox", { name: "Column" })).toHaveTextContent(label);
});

it.each(["c1", " email "])("shows the live column saved as %s", async (value) => {
  const onChange = vi.fn();
  render(<SortColumnField tableId="recipes" value={value} onChange={onChange} />);
  const picker = screen.getByRole("combobox", { name: "Sort by" });
  expect(picker).toHaveTextContent("Email");
  await userEvent.click(picker);
  expect(screen.queryByRole("option", { name: "Total" })).toBeNull();
  expect(screen.queryByRole("option", { name: "Retired" })).toBeNull();
  await userEvent.click(screen.getByRole("option", { name: "Last updated" }));
  expect(onChange).toHaveBeenCalledWith("updated_at");
});

it("keeps a removed column visible with the server error until replaced", () => {
  render(
    <SortColumnField tableId="recipes" value="removed" onChange={vi.fn()} error="Column missing" />,
  );
  const picker = screen.getByRole("combobox", { name: "Sort by" });
  expect(picker).toHaveTextContent("removed");
  expect(picker).toHaveAccessibleDescription("Column missing");
});

it("offers timestamps while a table is unavailable", () => {
  useWorkflowTableMock.mockReturnValue({ table: null });
  render(
    <>
      <SortColumnField tableId={null} value="updated_at" onChange={vi.fn()} />
      <FilterColumnField id="filter" tableId={null} value={undefined} onPick={vi.fn()} />
    </>,
  );
  expect(screen.getByRole("combobox", { name: "Sort by" })).toHaveTextContent("Last updated");
  expect(screen.getByRole("combobox", { name: "Column" })).toBeDisabled();
});
