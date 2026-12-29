import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { DataTable } from "@/components/ui/data-table";
import { useRemovalStore } from "@/stores/removal-store";

import { UndoRow } from "./undo-row";

it("turns the row into Undo and gives it back", async () => {
  const send = vi.fn().mockResolvedValue(undefined);
  render(
    <UndoRow removalKey="a" name="Price list">
      <button onClick={() => useRemovalStore.getState().remove("a", send)}>Delete</button>
    </UndoRow>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  const undo = screen.getByRole("button", { name: /Price list deleted.*Undo/ });
  expect(undo.closest("[data-removal]")).toHaveAttribute("data-removal", "held");
  await userEvent.click(undo);
  expect(screen.queryByRole("button", { name: /Undo/ })).toBeNull();

  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  await act(async () => useRemovalStore.getState().flush());
  expect(send).toHaveBeenCalledOnce();
  expect(document.querySelector("[data-removal]")).toHaveAttribute("data-removal", "sent");
});

it("holds a table's row in place, unopened, and drops it once it is sent", async () => {
  const open = vi.fn();
  render(
    <DataTable
      columns={[
        { key: "name", header: "Name", cell: (row: { id: string }) => row.id },
        { key: "size", header: "Size", cell: () => "1 KB" },
      ]}
      rows={[{ id: "one" }, { id: "two" }]}
      getRowKey={(row) => row.id}
      onRowClick={open}
      removal={(row) => ({ key: `row:${row.id}`, name: row.id })}
    />,
  );
  act(() => useRemovalStore.getState().remove("row:one", async () => undefined));
  await userEvent.click(screen.getByRole("button", { name: /one deleted/ }));
  expect(open).not.toHaveBeenCalled();
  act(() => useRemovalStore.getState().remove("row:one", async () => undefined));
  await act(async () => useRemovalStore.getState().flush());
  expect(screen.queryByText("one")).toBeNull();
  await userEvent.click(screen.getByText("two"));
  expect(open).toHaveBeenCalledWith({ id: "two" });
});
