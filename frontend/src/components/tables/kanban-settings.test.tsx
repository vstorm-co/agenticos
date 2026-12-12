import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { KanbanSettings } from "./kanban-settings";
import { apiClient } from "@/lib/api-client";
import type { ColumnDef } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn() } };
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function column(id: string, label: string, type: ColumnDef["type"]): ColumnDef {
  return { id, label, type, nullable: true, default: null, options: [], archived: false };
}

const STATUS: ColumnDef = {
  ...column("status", "Status", "single_select"),
  options: [
    { id: "todo", label: "To do", archived: false },
    { id: "gone", label: "Parked", archived: true },
  ],
};
const COLUMNS = [
  column("title", "Title", "text"),
  STATUS,
  column("epic", "Epic", "single_select"),
  column("owner", "Owner", "user"),
  column("points", "Points", "integer"),
];

describe("KanbanSettings", () => {
  it("offers rows by a choice, person or agent other than the lanes, and sums numbers", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={onChange} />,
      { wrapper },
    );

    await user.click(screen.getByRole("combobox", { name: "Rows" }));
    expect(screen.queryByRole("option", { name: "Status" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Title" })).toBeNull();
    expect(screen.getByRole("option", { name: "Owner" })).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Epic" }));
    expect(onChange).toHaveBeenLastCalledWith({ swimlane_by: "epic" });

    await user.click(screen.getByRole("combobox", { name: "Sum" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "None",
      "Points",
    ]);
  });

  it("keeps a limit per live lane, saved when the field is left, and drops an emptied one", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const { rerender } = render(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={onChange} />,
      { wrapper },
    );
    expect(screen.queryByLabelText("Parked")).toBeNull();

    await user.type(screen.getByLabelText("To do"), "4000");
    await user.tab();
    expect(onChange).toHaveBeenLastCalledWith({ column_limits: { todo: 999 } });

    rerender(
      <KanbanSettings
        columns={COLUMNS}
        groupColumn={STATUS}
        config={{ column_limits: { todo: 3 } }}
        onChange={onChange}
      />,
    );
    await user.clear(screen.getByLabelText("To do"));
    await user.tab();
    expect(onChange).toHaveBeenLastCalledWith({ column_limits: {} });
  });

  it("leaves an unchanged limit unsaved", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <KanbanSettings
        columns={COLUMNS}
        groupColumn={STATUS}
        config={{ column_limits: { todo: 3 } }}
        onChange={onChange}
      />,
      { wrapper },
    );
    await user.click(screen.getByLabelText("To do"));
    await user.tab();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("empties a limit's field when the saved limit is dropped", () => {
    const { rerender } = render(
      <KanbanSettings
        columns={COLUMNS}
        groupColumn={STATUS}
        config={{ column_limits: { todo: 3 } }}
        onChange={vi.fn()}
      />,
      { wrapper },
    );
    rerender(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={vi.fn()} />,
    );
    expect(screen.getByLabelText("To do")).toHaveDisplayValue("");
  });

  it("ticks no done lane on a board with none live, and drops a sprint link never saved", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const parked: ColumnDef = { ...STATUS, options: [STATUS.options[1]!] };
    vi.mocked(apiClient.get).mockResolvedValue({ id: "sprints", name: "Sprints", columns: [] });
    render(
      <KanbanSettings
        columns={[...COLUMNS, { ...column("sprint", "Sprint", "link"), link_table_id: "sprints" }]}
        groupColumn={parked}
        config={{}}
        onChange={onChange}
      />,
      { wrapper },
    );

    await user.click(screen.getByRole("combobox", { name: "Sprint column" }));
    await user.click(screen.getByRole("option", { name: "Sprint" }));
    expect(screen.queryByRole("checkbox")).toBeNull();
    await user.click(screen.getByRole("combobox", { name: "Sprint column" }));
    await user.click(screen.getByRole("option", { name: "None" }));

    expect(screen.queryByRole("combobox", { name: "Starts on" })).toBeNull();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("runs the board in sprints once the link, both dates and a done lane are chosen", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const sprintLink: ColumnDef = {
      ...column("sprint", "Sprint", "link"),
      link_table_id: "sprints",
    };
    vi.mocked(apiClient.get).mockResolvedValue({
      id: "sprints",
      name: "Sprints",
      columns: [
        column("name", "Name", "text"),
        column("starts", "Sprint start", "date"),
        column("ends", "Sprint end", "date"),
      ],
    });
    render(
      <KanbanSettings
        columns={[...COLUMNS, sprintLink]}
        groupColumn={STATUS}
        config={{}}
        onChange={onChange}
      />,
      { wrapper },
    );

    await user.click(screen.getByRole("combobox", { name: "Sprint column" }));
    await user.click(screen.getByRole("option", { name: "Sprint" }));
    expect(onChange).not.toHaveBeenCalled();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    await user.click(screen.getByRole("combobox", { name: "Starts on" }));
    await user.click(await screen.findByRole("option", { name: "Sprint start" }));
    await user.click(screen.getByRole("combobox", { name: "Ends on" }));
    await user.click(screen.getByRole("option", { name: "Sprint end" }));

    // The live lane furthest right is ticked as done to begin with.
    expect(onChange).toHaveBeenLastCalledWith({
      sprint: {
        link_field: "sprint",
        start_field: "starts",
        end_field: "ends",
        done_lanes: ["todo"],
        assignee_field: null,
      },
    });
  });

  it("saves a limit on Enter and sums the cards by a number", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={onChange} />,
      { wrapper },
    );
    await user.type(screen.getByLabelText("To do"), "5{Enter}");
    expect(onChange).toHaveBeenLastCalledWith({ column_limits: { todo: 5 } });
    await user.click(screen.getByRole("combobox", { name: "Sum" }));
    await user.click(screen.getByRole("option", { name: "Points" }));
    expect(onChange).toHaveBeenLastCalledWith({ card_sum_field: "points" });
  });

  it("changes a running sprint's done lanes and person, and stops running in sprints", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const DONE = {
      ...STATUS,
      options: [...STATUS.options, { id: "done", label: "Done", archived: false }],
    };
    const sprintLink: ColumnDef = {
      ...column("sprint", "Sprint", "link"),
      link_table_id: "sprints",
    };
    vi.mocked(apiClient.get).mockResolvedValue({
      id: "sprints",
      name: "Sprints",
      columns: [column("starts", "Sprint start", "date"), column("ends", "Sprint end", "date")],
    });
    const sprint = {
      link_field: "sprint",
      start_field: "starts",
      end_field: "ends",
      done_lanes: ["done"],
      assignee_field: null,
    };
    const settings = (config: Parameters<typeof KanbanSettings>[0]["config"]) => (
      <KanbanSettings
        columns={[...COLUMNS, sprintLink]}
        groupColumn={DONE}
        config={config}
        onChange={onChange}
      />
    );
    const { rerender } = render(settings({ sprint }), { wrapper });

    await user.click(screen.getByRole("checkbox", { name: "To do" }));
    expect(onChange).toHaveBeenLastCalledWith({
      sprint: { ...sprint, done_lanes: ["done", "todo"] },
    });
    await user.click(screen.getByRole("checkbox", { name: "Done" }));
    expect(onChange).toHaveBeenLastCalledWith({
      sprint: { ...sprint, done_lanes: ["done", "todo"].filter((lane) => lane !== "done") },
    });
    await user.click(screen.getByRole("combobox", { name: "Person" }));
    await user.click(screen.getByRole("option", { name: "Owner" }));
    expect(onChange.mock.lastCall?.[0].sprint.assignee_field).toBe("owner");

    // Saved elsewhere meanwhile, the settings follow what was saved.
    rerender(settings({ sprint: { ...sprint, done_lanes: [] } }));
    expect(screen.getByRole("checkbox", { name: "Done" })).not.toBeChecked();

    await user.click(screen.getByRole("combobox", { name: "Sprint column" }));
    await user.click(screen.getByRole("option", { name: "None" }));
    expect(onChange).toHaveBeenLastCalledWith({ sprint: null });
  });

  it("says a board needs a link to sprints before it can run in them", () => {
    render(
      <KanbanSettings columns={COLUMNS} groupColumn={STATUS} config={{}} onChange={vi.fn()} />,
      { wrapper },
    );
    expect(screen.getByText(/linking to a table of sprints/)).toBeInTheDocument();
  });
});
