import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { describe, expect, it, vi } from "vitest";

import { DataView } from "./data-view";

vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

describe("DataView", () => {
  it("reports a refused clipboard write without showing a successful copy", async () => {
    const user = userEvent.setup();
    const write = vi
      .spyOn(navigator.clipboard, "writeText")
      .mockRejectedValueOnce(new Error("blocked"));
    render(<DataView value={{ name: "Ada" }} source="A" />);
    const button = screen.getByRole("button", { name: "Copy reference {{A.name}}" });
    await user.click(button);
    expect(toast.error).toHaveBeenCalledOnce();
    expect(button).toHaveAccessibleName("Copy reference {{A.name}}");
    write.mockRestore();
  });

  it("shows the data as a table, as JSON and as its fields", async () => {
    render(<DataView value={{ values: { name: "Ada" } }} />);

    expect(screen.getByRole("columnheader", { name: "values.name" })).toBeTruthy();
    expect(screen.getByRole("cell", { name: "Ada" })).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "JSON" }));
    expect(screen.getByRole("button", { name: "JSON" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("name:")).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Fields" }));
    expect(screen.getByText("values.name")).toBeTruthy();
    expect(screen.getByText("text")).toBeTruthy();
  });

  it("shows the first rows, and every row once asked", async () => {
    const records = Array.from({ length: 53 }, (_, id) => ({ id, note: `note ${id}` }));
    render(<DataView value={{ records }} />);
    expect(screen.getAllByRole("row")).toHaveLength(51);
    expect(screen.getByRole("cell", { name: "note 0" })).toHaveAttribute("title", "note 0");

    await userEvent.click(screen.getByRole("button", { name: "Show 3 more rows" }));
    expect(screen.getAllByRole("row")).toHaveLength(54);
    await userEvent.click(screen.getByRole("button", { name: "Show the first 50 only" }));
    expect(screen.getAllByRole("row")).toHaveLength(51);
  });

  it("says when there is nothing in it", async () => {
    render(<DataView value={{}} />);
    expect(screen.getByText("Nothing in it")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Fields" }));
    expect(screen.getByText("Nothing in it")).toBeTruthy();
  });
});

describe("dragging a field out of the data", () => {
  function dragFrom(element: HTMLElement) {
    const setData = vi.fn();
    fireEvent.dragStart(element, { dataTransfer: { setData, effectAllowed: "none" } });
    return setData.mock.calls
      .filter(([kind]) => kind !== "text/plain")
      .map(([, value]) => JSON.parse(value as string));
  }

  it("carries a column or a field of the step it came from, with its type", async () => {
    render(
      <DataView
        value={{ values: { name: "Ada" }, list: [{ a: 1 }], more: [{ b: 2 }] }}
        source="s"
      />,
    );
    const header = screen.getByRole("columnheader", { name: "values.name" });
    expect(header).toHaveAttribute("draggable", "true");
    expect(dragFrom(header)).toEqual([{ nodeId: "s", path: ["values", "name"], type: "string" }]);

    await userEvent.click(screen.getByRole("button", { name: "Fields" }));
    expect(dragFrom(screen.getByText("values").closest("li") as HTMLElement)).toEqual([
      { nodeId: "s", path: ["values"], type: "object" },
    ]);
    expect(screen.getByText("list.0.a").closest("li")).toHaveAttribute("draggable", "true");
  });

  it("reveals draggable paths in later records, including folded fields", () => {
    render(<DataView value={{ records: [{}, {}, { fields: { reorder_level: 5 } }] }} source="s" />);
    const search = screen.getByRole("searchbox");
    const path = "records.2.fields.reorder_level";
    fireEvent.change(search, { target: { value: "REORDER" } });
    expect(dragFrom(screen.getByText(path))).toEqual([
      { nodeId: "s", path: path.split("."), type: "number" },
    ]);
    fireEvent.change(search, { target: { value: path } });
    expect(screen.getByText(path)).toBeTruthy();
    fireEvent.change(search, { target: { value: "missing" } });
    expect(screen.getByText("No matching fields")).toBeTruthy();
    fireEvent.change(search, { target: { value: "" } });
    expect(screen.getByRole("table")).toBeTruthy();
  });

  it("pages through full record values and drags their original paths", () => {
    const long = "instructions".repeat(90);
    render(
      <DataView
        value={{ records: [{ fields: { name: "first" } }, { fields: { name: long } }] }}
        source="s"
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Record" }));
    expect(screen.getByRole("button", { name: "Previous record" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next record" }));
    expect(screen.queryByText("first")).toBeNull();
    expect(dragFrom(screen.getByText(long))).toEqual([
      { nodeId: "s", path: ["records", "1", "fields", "name"], type: "string" },
    ]);
    expect(screen.getByRole("button", { name: "Next record" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Previous record" }));
    expect(screen.getByText("first")).toBeTruthy();
  });

  it("carries nothing when it is not a step's input", () => {
    render(<DataView value={{ name: "Ada" }} />);
    expect(screen.getByRole("columnheader", { name: "name" })).toHaveAttribute(
      "draggable",
      "false",
    );
  });
});
