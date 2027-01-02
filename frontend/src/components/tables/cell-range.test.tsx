import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { ColumnDef, RecordRead } from "@/types/tables";
import { CellSumBar } from "./cell-sum-bar";
import { useCellRange } from "./use-cell-range";

const price = { id: "price", label: "Price", type: "number", options: [] } as unknown as ColumnDef;
const other = { ...price, id: "other" };
const row = (id: string, value: number | null) =>
  ({ id, values: { price: value, other: 1 } }) as unknown as RecordRead;
const ROWS = [row("a", 10), row("b", 20), row("c", null), row("d", 45)];

function Sheet({ records = ROWS }: { records?: RecordRead[] }) {
  const range = useCellRange(records);
  return (
    <>
      {range.picked && <CellSumBar {...range.picked} onClear={range.clear} />}
      {records.map((record) => (
        <div key={record.id}>
          {[price, other].map((column) => (
            <div
              key={column.id}
              {...range.cell(column, record)}
              data-testid={column.id + record.id}
            >
              <button
                onKeyDown={() => range.extend(column, record, ROWS[ROWS.indexOf(record) + 1]!)}
              >
                open
              </button>
            </div>
          ))}
        </div>
      ))}
    </>
  );
}
const cell = (id: string) => screen.getByTestId(id);
const press = (id: string, over = {}) =>
  fireEvent.pointerDown(cell(id), { button: 0, pointerType: "mouse", ...over });
const picked = () => document.querySelectorAll("[data-picked]").length;

it("adds up the cells a mouse is dragged over, and lets them go", () => {
  const { rerender } = render(<Sheet />);
  press("pricea");
  fireEvent.pointerEnter(cell("otherb"), { buttons: 1 });
  fireEvent.pointerEnter(cell("priced"), { buttons: 0 });
  expect(screen.queryByRole("toolbar")).toBeNull();
  fireEvent.pointerEnter(cell("priced"), { buttons: 1 });
  expect(screen.getByRole("toolbar")).toHaveTextContent("4 selected");
  expect(screen.getByRole("toolbar")).toHaveTextContent("Sum75Average25");
  expect(picked()).toBe(4);

  // The range keeps its rows, not its places; without one of its ends it is gone.
  rerender(<Sheet records={[...ROWS].reverse()} />);
  expect(picked()).toBe(4);
  rerender(<Sheet records={ROWS.slice(1)} />);
  expect(picked()).toBe(0);
  rerender(<Sheet />);
  fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
  expect(picked()).toBe(0);
});

it("reaches with Shift, by click and by key, and says when there is no number", () => {
  render(<Sheet />);
  press("priceb");
  fireEvent.click(cell("pricec").firstElementChild!, { shiftKey: true });
  expect(picked()).toBe(2);
  // In another column Shift is only a click, and a finger scrolls.
  fireEvent.click(cell("otherd").firstElementChild!, { shiftKey: true });
  press("pricea", { pointerType: "touch" });
  press("pricea", { shiftKey: true });
  expect(picked()).toBe(2);

  press("priced");
  expect(picked()).toBe(0);
  fireEvent.keyDown(cell("priceb").firstElementChild!, { key: "ArrowDown" });
  fireEvent.keyDown(cell("pricec").firstElementChild!, { key: "ArrowDown" });
  expect(picked()).toBe(3);
});

it("has no average where every cell is empty", () => {
  render(<CellSumBar column={price} records={[ROWS[2]!, ROWS[2]!]} onClear={() => undefined} />);
  expect(screen.getByRole("toolbar")).toHaveTextContent("Average—");
});
