import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SprintHeader } from "./sprint-header";
import { TableKanbanView } from "./table-kanban-view";
import { localToday } from "@/hooks/use-table-sprint";
import { apiClient } from "@/lib/api-client";
import { useTableViewStore } from "@/stores";
import type { ColumnDef, SprintRead } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } };
});
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));
vi.mock("@/hooks/use-table-principals", () => ({
  useTablePrincipals: () => ({ items: [{ kind: "user", id: "u1", name: "Ana" }] }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const RUNNING: SprintRead = {
  view_id: "v1",
  sprint: { record_id: "s1", name: "Sprint 7", start: "2026-12-01", end: "2026-12-10" },
  next_sprint: { record_id: "s2", name: "Sprint 8", start: "2026-12-11", end: "2026-12-20" },
  day: 5,
  days: 10,
  unit: "points",
  total: 8,
  done: 5,
  records: 2,
  open_records: [{ record_id: "r2", revision: 3 }],
  burndown: [
    { day: "2026-12-01", remaining: 8, ideal: 8 },
    { day: "2026-12-02", remaining: 3, ideal: 7.1 },
  ],
  assignees: [
    { user_id: "u1", total: 5, done: 5 },
    { user_id: null, total: 3, done: 0 },
  ],
  capped: false,
};

const retry = vi.fn();

function header(read: SprintRead | undefined, canEdit = true, failed = false) {
  return render(
    <SprintHeader
      tableId="t1"
      viewId="v1"
      read={read}
      failed={failed}
      onRetry={retry}
      canEdit={canEdit}
    />,
    { wrapper },
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useTableViewStore.getState().reset();
});

describe("localToday", () => {
  it("is the reader's own calendar day", () => {
    expect(localToday(new Date(2026, 0, 5, 23, 30))).toBe("2026-01-05");
  });
});

describe("SprintHeader", () => {
  it("shows the sprint's day, points, burndown and each person's share", () => {
    header(RUNNING);

    const sprint = screen.getByRole("region", { name: "Sprint" });
    expect(within(sprint).getByText("Sprint 7")).toBeInTheDocument();
    expect(within(sprint).getByText(/Day 5 of 10/)).toBeInTheDocument();
    expect(within(sprint).getByText("5 of 8 points done")).toBeInTheDocument();
    expect(within(sprint).getByRole("img", { name: "Burndown, 3 left" })).toBeInTheDocument();
    // 3 left against a plan of 7.1 on the last day reads as ahead of it.
    expect(within(sprint).getByText("3 left")).toBeInTheDocument();
    expect(within(sprint).getByText("4 ahead of plan")).toBeInTheDocument();
    const people = within(sprint).getByRole("list", { name: "Work by person" });
    expect(within(people).getByText("Ana")).toBeInTheDocument();
    expect(within(people).getByText("Unassigned")).toBeInTheDocument();
  });

  it("says how far behind the plan the sprint is, or that it is on it", () => {
    const behind = header({
      ...RUNNING,
      burndown: [{ day: "2026-12-01", remaining: 8, ideal: 5.6 }],
    });
    expect(screen.getByText("2 behind plan")).toBeInTheDocument();
    behind.unmount();
    header({ ...RUNNING, burndown: [{ day: "2026-12-01", remaining: 8, ideal: 8 }] });
    expect(screen.getByText("On plan")).toBeInTheDocument();
  });

  it("counts records in a sprint with no dates, no work yet and too many records to count", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ moved: [], failed: [] });
    header({
      ...RUNNING,
      next_sprint: null,
      day: null,
      days: null,
      unit: "records",
      total: 0,
      done: 0,
      burndown: [],
      assignees: [{ user_id: "u9", total: 0, done: 0 }],
      capped: true,
    });

    const sprint = screen.getByRole("region", { name: "Sprint" });
    expect(within(sprint).getByText(/Day 1 of 1/)).toBeInTheDocument();
    expect(within(sprint).getByText("0 of 0 records done")).toBeInTheDocument();
    expect(within(sprint).getByText(/records/, { selector: "span" })).toBeInTheDocument();
    expect(within(sprint).getByRole("img", { name: "Burndown, 0 left" })).toBeInTheDocument();
    expect(within(sprint).getByText("On plan")).toBeInTheDocument();
    // Someone no longer in the organization still has their share named.
    expect(within(sprint).getByText("A former member")).toBeInTheDocument();
    expect(within(sprint).getByText("Counts the first 500 records")).toBeInTheDocument();

    // With no next sprint, unfinished work goes back to the backlog.
    await userEvent.click(within(sprint).getByRole("button", { name: "Complete sprint" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("combobox")).toHaveTextContent("Backlog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Complete sprint" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/tables/t1/views/v1/sprint/complete",
        expect.objectContaining({ move_to: null }),
      ),
    );
  });

  it("says when no sprint runs, and when the next one starts", () => {
    header({ ...RUNNING, sprint: null, open_records: [], burndown: [], assignees: [] });

    expect(screen.getByText("No sprint is running today")).toBeInTheDocument();
    expect(screen.getByText(/Next: Sprint 8 starts/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Complete sprint" })).toBeNull();
  });

  it("gives a reader no way to complete the sprint, and says when it could not be read", () => {
    const { unmount } = header(RUNNING, false);
    expect(screen.queryByRole("button", { name: "Complete sprint" })).toBeNull();
    unmount();

    header(undefined, true, true);
    expect(screen.getByText(/could not be read/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it("moves unfinished work to the backlog and says what stayed", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      moved: [],
      failed: [{ record_id: "r2", code: "revision_conflict", message: "Changed" }],
    });
    const user = userEvent.setup();
    header(RUNNING);

    await user.click(screen.getByRole("button", { name: "Complete sprint" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/1 unfinished record moves/)).toBeInTheDocument();
    expect(within(dialog).getByRole("combobox")).toHaveTextContent("Sprint 8");
    await user.click(within(dialog).getByRole("combobox"));
    await user.click(screen.getByRole("option", { name: "Backlog" }));
    await user.click(within(dialog).getByRole("button", { name: "Complete sprint" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/views/v1/sprint/complete", {
        sprint_id: "s1",
        move_to: null,
        records: [{ record_id: "r2", expected_revision: 3 }],
      }),
    );
    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.warning).toHaveBeenCalledWith(expect.stringMatching(/^1 record changed/));
  });

  it("completes every unfinished record in calls of 500, and says why each stayed", async () => {
    // #3959 review: a record past the summary's first 500 was never offered, and
    // every refusal read as "changed since, complete again".
    const many = Array.from({ length: 501 }, (_, index) => ({
      record_id: `r${index}`,
      revision: 1,
    }));
    vi.mocked(apiClient.post)
      .mockResolvedValueOnce({
        moved: ["r0"],
        failed: [
          { record_id: "r1", code: "revision_conflict", message: "Changed" },
          { record_id: "r2", code: "not_in_sprint", message: "Out" },
          { record_id: "r3", code: "not_found", message: "Gone" },
        ],
      })
      .mockResolvedValueOnce({
        moved: [],
        failed: [{ record_id: "r500", code: "refused", message: "Title is required" }],
      });
    const user = userEvent.setup();
    header({ ...RUNNING, open_records: many, open_capped: true });
    expect(screen.getByText(/complete the sprint, then again for the rest/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Complete sprint" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Complete sprint" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(2));
    const sent = vi
      .mocked(apiClient.post)
      .mock.calls.map((call) => (call[1] as { records: unknown[] }).records.length);
    expect(sent).toEqual([500, 1]);
    expect(toast.success).toHaveBeenCalledWith("1 record moved");
    expect(toast.warning).toHaveBeenCalledWith(expect.stringMatching(/^1 record changed/));
    expect(toast.info).toHaveBeenCalledWith("1 record was already out of this sprint.");
    expect(toast.warning).toHaveBeenCalledWith(
      expect.stringMatching(/^1 record could not be found/),
    );
    expect(toast.error).toHaveBeenCalledWith("1 record could not be moved: Title is required");
  });

  it("says what moved, and why a refused completion moved nothing", async () => {
    vi.mocked(apiClient.post)
      .mockResolvedValueOnce({ moved: ["r2"], failed: [] })
      .mockRejectedValueOnce(new Error("The sprint changed"));
    const user = userEvent.setup();
    header(RUNNING);

    await user.click(screen.getByRole("button", { name: "Complete sprint" }));
    let dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Complete sprint" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(toast.warning).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Complete sprint" }));
    dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Complete sprint" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("The sprint changed"));
  });
});

describe("a board run in sprints", () => {
  const STATUS: ColumnDef = {
    id: "status",
    label: "Status",
    type: "single_select",
    nullable: true,
    default: null,
    options: [{ id: "done", label: "Done", archived: false }],
    archived: false,
  };
  const SPRINT: ColumnDef = { ...STATUS, id: "sprint", label: "Sprint", type: "link", options: [] };

  it("shows only the running sprint's records under its header", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(RUNNING);
    vi.mocked(apiClient.post).mockResolvedValue({ items: [], skip: 0, limit: 25, has_more: false });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[STATUS, SPRINT]}
        groupByColumnId="status"
        kanban={{
          sprint: {
            link_field: "sprint",
            start_field: "a",
            end_field: "b",
            done_lanes: ["done"],
          },
        }}
        viewId="v1"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    expect(await screen.findByText("Sprint 7")).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/views/v1/sprint", {
      params: { on: localToday(), time_zone: expect.any(String) },
      signal: expect.anything(),
    });
    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    for (const [, body] of vi.mocked(apiClient.post).mock.calls) {
      expect((body as { filters: unknown[] }).filters).toContainEqual({
        column_id: "sprint",
        op: "contains",
        value: "s1",
      });
    }
  });
});
