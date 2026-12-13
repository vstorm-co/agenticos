import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { CalendarConfig, ColumnDef, TableViewRead } from "@/types/tables";

import { CalendarSettings } from "./calendar-settings";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn() } };
});

const column = (id: string, type: ColumnDef["type"], archived = false): ColumnDef => ({
  id,
  label: id,
  type,
  nullable: true,
  default: null,
  options: [],
  archived,
});
const COLUMNS = [
  column("name", "text"),
  column("due", "date"),
  column("ends", "date"),
  column("meets", "datetime"),
  column("stage", "single_select"),
  column("old", "date", true),
];
const CONFIG: CalendarConfig = {
  date_field: "due",
  end_field: null,
  title_field: null,
  color_by: null,
  mode: "month",
  layers: [],
};
const view = (id: string, name: string): TableViewRead => ({
  id,
  table_id: "t2",
  owner_user_id: "u1",
  name,
  kind: "calendar",
  visibility: "shared",
  config: {
    filters: [],
    search: null,
    sort: { by: "created_at", direction: "asc" },
    visible_columns: null,
    group_by: null,
  },
  can_manage: true,
  can_delete: true,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: null,
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function renderSettings(config: CalendarConfig = CONFIG) {
  const onChange = vi.fn();
  render(
    <CalendarSettings
      tableId="t1"
      columns={COLUMNS}
      config={config}
      layerNames={new Map([["view:v2", "Launches"]])}
      onChange={onChange}
    />,
    { wrapper },
  );
  return onChange;
}

describe("CalendarSettings", () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url === "/tables")
        return {
          items: [
            { id: "t1", name: "This table" },
            { id: "t2", name: "Launches" },
            { id: "t3", name: "Empty" },
          ],
          total: 3,
        };
      if (url === "/tables/t2/views")
        return { items: [view("v2", "Taken"), view("v3", "Releases")], total: 2 };
      return { items: [], total: 0 };
    });
  });

  it("offers live date columns as the start and resets the end on a new start", async () => {
    const onChange = renderSettings({ ...CONFIG, end_field: "ends" });
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Starts" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "due",
      "ends",
      "meets",
    ]);
    await user.click(screen.getByRole("option", { name: "meets" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, date_field: "meets", end_field: null });
  });

  it("offers as the end only other columns of the start's type, and None", async () => {
    const onChange = renderSettings({ ...CONFIG, end_field: "ends" });
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Ends" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "None",
      "ends",
    ]);
    await user.click(screen.getByRole("option", { name: "None" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, end_field: null });
  });

  it("titles by any live column and colours by a single-select", async () => {
    const onChange = renderSettings();
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Title" }));
    await user.click(screen.getByRole("option", { name: "name" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, title_field: "name" });
    await user.click(screen.getByRole("combobox", { name: "Colour by" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "None",
      "stage",
    ]);
    await user.click(screen.getByRole("option", { name: "stage" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, color_by: "stage" });
  });

  it("switches the built-in layers on and off", async () => {
    const onChange = renderSettings({ ...CONFIG, layers: [{ kind: "agent_runs" }] });
    const user = userEvent.setup();
    const [tasks, runs] = screen.getAllByRole("switch");
    expect(runs).toBeChecked();
    await user.click(tasks!);
    expect(onChange).toHaveBeenCalledWith({
      ...CONFIG,
      layers: [{ kind: "agent_runs" }, { kind: "my_tasks" }],
    });
    await user.click(runs!);
    expect(onChange).toHaveBeenLastCalledWith({ ...CONFIG, layers: [] });
  });

  it("lists view layers by name and removes one", async () => {
    const onChange = renderSettings({
      ...CONFIG,
      layers: [
        { kind: "view", view_id: "v2" },
        { kind: "view", view_id: "v9" },
        { kind: "my_tasks" },
      ],
    });
    expect(screen.getByText("Launches")).toBeInTheDocument();
    expect(screen.getByText("A calendar you can't see")).toBeInTheDocument();
    await userEvent.setup().click(screen.getAllByRole("button", { name: "Remove" })[0]!);
    expect(onChange).toHaveBeenCalledWith({
      ...CONFIG,
      layers: [{ kind: "view", view_id: "v9" }, { kind: "my_tasks" }],
    });
  });

  it("adds another table's calendar view it does not show yet", async () => {
    const onChange = renderSettings({ ...CONFIG, layers: [{ kind: "view", view_id: "v2" }] });
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Another table" }));
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(2));
    expect(screen.queryByRole("option", { name: "This table" })).toBeNull();
    await user.click(screen.getByRole("option", { name: "Launches" }));
    const pick = await screen.findByRole("combobox", { name: "Its calendar" });
    await waitFor(() => expect(pick).toBeEnabled());
    await user.click(pick);
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["Releases"]);
    await user.click(screen.getByRole("option", { name: "Releases" }));
    expect(onChange).toHaveBeenCalledWith({
      ...CONFIG,
      layers: [
        { kind: "view", view_id: "v2" },
        { kind: "view", view_id: "v3" },
      ],
    });
  });

  it("says when the other table has no calendar views", async () => {
    renderSettings();
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Another table" }));
    await user.click(await screen.findByRole("option", { name: "Empty" }));
    expect(await screen.findByText("No calendar views")).toBeInTheDocument();
  });

  it("sets the mode the calendar opens in", async () => {
    const onChange = renderSettings();
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Opens in" }));
    await user.click(screen.getByRole("option", { name: "Week" }));
    expect(onChange).toHaveBeenCalledWith({ ...CONFIG, mode: "week" });
  });
});
