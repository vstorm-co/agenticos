import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TableKanbanView } from "./table-kanban-view";
import { apiClient, ApiError } from "@/lib/api-client";
import { useTableViewStore } from "@/stores";
import type { ColumnDef, RecordFilter, RecordRead } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("motion/react", async (original) => ({
  ...(await original<typeof import("motion/react")>()),
  useReducedMotion: vi.fn(() => false),
}));

const GROUP_BY: ColumnDef = {
  id: "status",
  label: "Status",
  type: "single_select",
  nullable: true,
  default: null,
  options: [
    { id: "o1", label: "Open", archived: false },
    { id: "o2", label: "Closed", archived: false },
    { id: "o3", label: "Retired", archived: true },
  ],
  archived: false,
};
const TITLE: ColumnDef = {
  id: "name",
  label: "Name",
  type: "text",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};
const PAID: ColumnDef = {
  id: "paid",
  label: "Paid",
  type: "boolean",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};
const COLUMNS = [TITLE, GROUP_BY];

function record(id: string, statusValue: string | null, revision = 1): RecordRead {
  return {
    id,
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values: { name: `Record ${id}`, status: statusValue },
    revision,
    created_at: "2026-09-23T00:00:00Z",
  };
}

function laneOf(filters: { column_id: string; op: string; value?: unknown }[]): string {
  const clause = filters.find((f) => f.column_id === "status");
  if (!clause) return "unfiltered";
  if (clause.op === "is_null") return "none";
  if (clause.op === "in") return "archived";
  return String(clause.value);
}

function mockLanes(byLane: Record<string, RecordRead[]>) {
  vi.mocked(apiClient.post).mockImplementation(async (url: string, body?: unknown) => {
    if (url.endsWith("/records/query")) {
      const { filters } = body as { filters: { column_id: string; op: string; value?: unknown }[] };
      const lane = laneOf(filters);
      const items = byLane[lane] ?? [];
      return { items, skip: 0, limit: 25, has_more: false };
    }
    return { id: "unused" };
  });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** jsdom's `dragstart` carries no `dataTransfer`; a browser's always does. */
function dragStart(element: HTMLElement) {
  fireEvent.dragStart(element, { dataTransfer: { setData: vi.fn(), effectAllowed: "none" } });
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const conflict409 = () =>
  new ApiError(409, "stale", {
    error: { code: "REVISION_CONFLICT", message: "stale", details: null },
  });

function renderBoard() {
  return render(
    <TableKanbanView
      tableId="t1"
      columns={COLUMNS}
      groupByColumnId="status"
      baseFilters={[]}
      sort={{ by: "created_at", direction: "asc" }}
      onOpenRecord={vi.fn()}
      canEdit
    />,
    { wrapper },
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useTableViewStore.getState().reset();
});

describe("TableKanbanView", () => {
  it("reads no records while the running sprint is unknown, and offers the lookup again", async () => {
    mockLanes({ o1: [record("r1", "o1")] });
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.endsWith("/sprint")) throw new Error("down");
      return { items: [], total: 0 };
    });
    render(
      <TableKanbanView
        tableId="t1"
        viewId="v1"
        columns={COLUMNS}
        groupByColumnId="status"
        kanban={{
          sprint: { link_field: "sprint", start_field: "s", end_field: "e", done_lanes: [] },
        }}
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    expect(await screen.findByText(/could not be read/)).toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(screen.queryByText("Record r1")).not.toBeInTheDocument();

    vi.mocked(apiClient.get).mockResolvedValue({
      view_id: "v1",
      sprint: null,
      next_sprint: null,
      day: null,
      days: null,
      unit: "records",
      total: 0,
      done: 0,
      records: 0,
      open_records: [],
      burndown: [],
      assignees: [],
      capped: false,
    });
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
  });

  it("lists a card's other fields under its title, the empty ones left out", async () => {
    const NOTE: ColumnDef = { ...TITLE, id: "note", label: "Note" };
    const extra = (n: number): ColumnDef => ({ ...TITLE, id: `x${n}`, label: `Extra ${n}` });
    const columns = [TITLE, GROUP_BY, NOTE, PAID, extra(1), extra(2), extra(3)];
    mockLanes({
      o1: [
        {
          ...record("a", "o1"),
          values: {
            name: "Ada",
            status: "o1",
            note: "",
            paid: true,
            x1: "one",
            x2: "two",
            x3: "three",
          },
        },
      ],
    });
    const { unmount } = render(
      <TableKanbanView
        tableId="t1"
        columns={columns}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    expect(await screen.findByText("Ada")).toBeInTheDocument();
    // Not the title or the lane's own column, not an empty note, and at most
    // four: values without a column of labels, a ticked box by its name.
    expect(screen.getByText("Paid")).toBeInTheDocument();
    expect(screen.getByText("three")).toBeInTheDocument();
    expect(screen.getByTitle("Extra 3")).toHaveTextContent("Extra 3: three");
    expect(screen.queryByText(/Note/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Status/)).not.toBeInTheDocument();
    unmount();

    // A column the screen hides is not on the card either.
    render(
      <TableKanbanView
        tableId="t1"
        columns={columns}
        shownColumns={[TITLE, GROUP_BY, PAID]}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    expect(await screen.findByText("Ada")).toBeInTheDocument();
    expect(screen.getByText("Paid")).toBeInTheDocument();
    expect(screen.queryByText("one")).not.toBeInTheDocument();
  });

  it("keeps the key and title in a numbered card's reduced-motion drag preview", async ({
    onTestFinished,
  }) => {
    vi.mocked(useReducedMotion).mockReturnValue(true);
    onTestFinished(() => {
      vi.mocked(useReducedMotion).mockReset();
    });
    const KEY: ColumnDef = {
      ...TITLE,
      id: "key",
      label: "Key",
      type: "autonumber",
      prefix: "TASK",
    };
    const POINTS: ColumnDef = { ...TITLE, id: "points", label: "Points", type: "number" };
    mockLanes({
      o1: [
        {
          ...record("a", "o1"),
          values: { key: 5, status: "o1", name: "Ship the board", points: 5 },
        },
      ],
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[KEY, GROUP_BY, TITLE, POINTS]}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const title = await screen.findByRole("button", { name: "Ship the board" });
    expect(screen.getByText("TASK-5")).toBeInTheDocument();
    expect(screen.getByTitle("Points")).toHaveTextContent("Points: 5Points");
    fireEvent.pointerDown(title, { pointerId: 1, button: 0, clientX: 120, clientY: 80 });
    fireEvent.pointerMove(title, { pointerId: 1, clientX: 140, clientY: 130 });
    const preview = document.querySelector<HTMLElement>("[data-kanban-drag-preview]");
    expect(preview).toHaveTextContent("TASK-5");
    expect(preview).toHaveTextContent("Ship the board");
    expect(preview?.style.transform).toContain("translate3d");
    expect(preview?.style.transform).not.toMatch(/rotate|scale/);
    fireEvent.pointerCancel(title, { pointerId: 1 });
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("totals a rating field for each lane", async () => {
    const rating: ColumnDef = { ...TITLE, id: "rating", label: "Stars", type: "rating" };
    mockLanes({
      o1: [3, 5].map((score) => {
        const row = record(String(score), "o1");
        return { ...row, values: { ...row.values, rating: score } };
      }),
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[...COLUMNS, rating]}
        kanban={{ card_sum_field: "rating" }}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    expect(await screen.findByText("8 Stars")).toBeVisible();
  });

  it("shows a fallback message when the grouping column is not a single_select", () => {
    render(
      <TableKanbanView
        tableId="t1"
        columns={[TITLE]}
        groupByColumnId="missing"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    expect(screen.getByText(/needs a single-select grouping column/i)).toBeInTheDocument();
  });

  it("keeps long and empty lanes in one content-sized row inside the scrolling board", async () => {
    const cards = Array.from({ length: 25 }, (_, i) => record("task-" + i, "o1"));
    mockLanes({ o1: cards, o2: [], none: [], archived: [] });
    const { container } = render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const last = await screen.findByText("Record task-24");
    const board = container.querySelector("[data-kanban-board]");
    expect(board).toHaveClass("grid", "grid-flow-col", "items-stretch", "overflow-auto");
    const lanes = container.querySelectorAll("[data-kanban-lane]");
    expect(lanes).toHaveLength(4);
    expect(lanes[0]).toContainElement(last);
    for (const lane of lanes) {
      expect(lane.parentElement).toBe(board);
      expect(lane).not.toHaveClass("min-h-full");
      expect(lane.children[1]).toHaveClass("grow");
    }
    expect(await screen.findAllByText("No records")).toHaveLength(3);
  });

  it("scrolls on the body of a card and drags from its touch handle", async () => {
    mockLanes({ o1: [record("r1", "o1")] });
    const { container } = render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const title = await screen.findByRole("button", { name: "Record r1" });
    const grip = container.querySelector("[data-kanban-handle]");
    if (!(grip instanceof HTMLElement)) throw new Error("Missing drag handle");
    expect(grip).toHaveClass("touch-none");
    for (const target of [title, grip]) {
      fireEvent.pointerDown(target, {
        pointerType: "touch",
        pointerId: 6,
        button: 0,
        clientX: 32,
        clientY: 120,
      });
      fireEvent.pointerMove(target, {
        pointerType: "touch",
        pointerId: 6,
        clientX: 124,
        clientY: 160,
      });
      expect(!!document.querySelector("[data-kanban-drag-preview]")).toBe(target === grip);
      fireEvent.pointerCancel(target, { pointerId: 6 });
      expect(document.querySelector("[data-kanban-drag-preview]")).toBeNull();
    }
  });

  it("drags the full card fields at their original width and pointer grab position", async () => {
    const note: ColumnDef = { ...TITLE, id: "note", label: "Note" };
    const hidden: ColumnDef = { ...TITLE, id: "hidden", label: "Hidden column" };
    mockLanes({
      o1: [
        {
          ...record("r1", "o1"),
          values: {
            name: "Record r1",
            status: "o1",
            paid: true,
            note: "Keep this card detail",
            hidden: "Hidden value",
          },
        },
      ],
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[...COLUMNS, PAID, note, hidden]}
        shownColumns={[...COLUMNS, PAID, note]}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const title = await screen.findByRole("button", { name: "Record r1" });
    const card = title.closest("div[draggable]");
    if (!(card instanceof HTMLDivElement)) throw new Error("missing draggable card");
    const bounds = vi
      .spyOn(card, "getBoundingClientRect")
      .mockReturnValue(new DOMRect(80, 80, 296, 160));
    const pointer = (type: string, x: number, y: number) => {
      const event = new MouseEvent(type, { bubbles: true, button: 0, clientX: x, clientY: y });
      Object.defineProperty(event, "pointerId", { value: 1 });
      fireEvent(card, event);
    };
    try {
      pointer("pointerdown", 100, 100);
      pointer("pointermove", 140, 150);
      const preview = document.querySelector("[data-kanban-drag-preview]");
      expect(preview).toBeInTheDocument();
      expect(preview).toHaveAttribute("inert");
      expect(preview).toHaveAttribute("aria-hidden", "true");
      expect(preview).toHaveStyle({
        left: "120px",
        top: "130px",
        width: "296px",
        minHeight: "160px",
      });
      expect(preview).toHaveTextContent("Record r1");
      expect(preview).toHaveTextContent("Paid");
      expect(preview).toHaveTextContent("Note");
      expect(preview).toHaveTextContent("Keep this card detail");
      expect(preview).not.toHaveTextContent("Hidden column");
      expect(preview).not.toHaveTextContent("Hidden value");
      expect(preview?.querySelector("button")).toBeNull();
      fireEvent.keyDown(document, { key: "Escape" });
      expect(document.querySelector("[data-kanban-drag-preview]")).toBeNull();
      expect(apiClient.patch).not.toHaveBeenCalled();
    } finally {
      bounds.mockRestore();
    }
  });

  it("renders one lane per live option, plus no-value and archived", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    expect(await screen.findByText("Record r1")).toBeInTheDocument();
    expect(screen.getByText("Open")).toBeInTheDocument();
    expect(screen.getByText("Closed")).toBeInTheDocument();
    expect(screen.getByText("No value")).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
  });

  it("opens a record when its card title is clicked", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    const onOpenRecord = vi.fn();
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={onOpenRecord}
        canEdit
      />,
      { wrapper },
    );

    const card = await screen.findByRole("button", { name: "Record r1" });
    expect(card.closest("div[draggable]")).toHaveClass("relative");
    await user.click(card);
    expect(onOpenRecord).toHaveBeenCalledExactlyOnceWith(record("r1", "o1"));

    onOpenRecord.mockClear();
    card.focus();
    await user.keyboard("{Enter}");
    expect(onOpenRecord).toHaveBeenCalledExactlyOnceWith(record("r1", "o1"));
  });

  it("moves a card via the keyboard-reachable Move to menu", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockResolvedValue({ id: "r1", revision: 2 });
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");

    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
        expected_revision: 1,
        values: { status: "o2" },
      }),
    );
  });

  it("gives a read-only caller no Move to menu and no draggable card - absent, not merely refused", async () => {
    // The backend already refuses the write; this is the repository's own
    // rule that an unauthorized control is not rendered at all, not rendered
    // and then 403 (.claude/rules/frontend.md's Permissions section).
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit={false}
      />,
      { wrapper },
    );
    const card = await screen.findByText("Record r1");

    expect(screen.queryByRole("button", { name: /move to/i })).not.toBeInTheDocument();
    const cardRoot = card.closest("div[draggable]");
    expect(cardRoot).toHaveAttribute("draggable", "false");
  });

  it("the Move to menu excludes the lane the card is already in", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");

    await user.click(screen.getByRole("button", { name: /move to/i }));

    expect(screen.queryByRole("menuitem", { name: "Open" })).not.toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Closed" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "No value" })).toBeInTheDocument();
  });

  it("shows a conflict banner on a stale move, offering reload-and-reapply and discard", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");

    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));

    expect(await screen.findByText(/someone else changed this record/i)).toBeInTheDocument();

    // Discard clears the banner without another write.
    vi.mocked(apiClient.patch).mockClear();
    await user.click(screen.getByRole("button", { name: /discard/i }));
    expect(screen.queryByText(/someone else changed this record/i)).not.toBeInTheDocument();
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("does not show a conflict banner for a conflict on this record about a different field", async () => {
    // The conflict store holds one entry per record, shared with the record
    // detail sheet - a stale edit to some other column of this same record
    // (fieldId "name", say) sets a conflict here too. That conflict is not
    // about the grouping column, so the kanban card must stay quiet about it;
    // showing it (or worse, offering "reload and reapply") would let the
    // board attempt to move the record into the "no value" lane over an edit
    // it never made.
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");

    useTableViewStore.getState().setConflict({
      recordId: "r1",
      pendingValues: { name: "Renamed" },
      fieldId: "name",
    });

    expect(screen.queryByText(/someone else changed this record/i)).not.toBeInTheDocument();
  });

  it("discard refetches every lane, rather than only clearing the local banner", async () => {
    // No optimistic move was ever applied client-side, so a discard's own job
    // is bringing the lanes back in line with the row a conflict just proved
    // had changed server-side - not merely hiding the banner.
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");
    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));
    await screen.findByText(/someone else changed this record/i);

    vi.mocked(apiClient.post).mockClear();
    await user.click(screen.getByRole("button", { name: /discard/i }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/query", expect.anything()),
    );
  });

  it("a failed reload does not clear the pending move - there would be no way back to it", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    vi.mocked(apiClient.get).mockRejectedValue(new Error("network down"));
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");
    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));
    await screen.findByText(/someone else changed this record/i);

    await user.click(screen.getByRole("button", { name: /reload and reapply/i }));

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1"));
    expect(screen.getByText(/someone else changed this record/i)).toBeInTheDocument();
    // ...and says why, rather than doing nothing every time it is pressed.
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("reload-and-reapply refetches the record and retries against its fresh revision", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    vi.mocked(apiClient.get).mockResolvedValue(record("r1", "o1", 5));
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");
    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));
    await screen.findByText(/someone else changed this record/i);

    vi.mocked(apiClient.patch).mockResolvedValueOnce({ id: "r1", revision: 6 });
    await user.click(screen.getByRole("button", { name: /reload and reapply/i }));

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1"));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
        expected_revision: 5,
        values: { status: "o2" },
      }),
    );
  });

  it("keeps the conflict banner when the retry move itself fails, not only when the refetch does", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    vi.mocked(apiClient.get).mockResolvedValue(record("r1", "o1", 5));
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");
    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));
    await screen.findByText(/someone else changed this record/i);

    vi.mocked(apiClient.patch).mockRejectedValueOnce(new Error("network down"));
    await user.click(screen.getByRole("button", { name: /reload and reapply/i }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/r1", {
        expected_revision: 5,
        values: { status: "o2" },
      }),
    );
    expect(screen.getByText(/someone else changed this record/i)).toBeInTheDocument();
  });

  it("formats a boolean title column through the cells translations", async () => {
    mockLanes({
      o1: [{ ...record("r1", "o1"), values: { paid: true, status: "o1" } }],
      o2: [],
      none: [],
      archived: [],
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[PAID, GROUP_BY]}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    expect(await screen.findByRole("button", { name: "True" })).toBeInTheDocument();
  });

  it("formats a false boolean title column as 'False', not empty", async () => {
    mockLanes({
      o1: [{ ...record("r1", "o1"), values: { paid: false, status: "o1" } }],
      o2: [],
      none: [],
      archived: [],
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[PAID, GROUP_BY]}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    expect(await screen.findByRole("button", { name: "False" })).toBeInTheDocument();
  });

  it("falls back to the record id when the title column has no stored value", async () => {
    mockLanes({
      o1: [{ ...record("r1", "o1"), values: { status: "o1" } }],
      o2: [],
      none: [],
      archived: [],
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    expect(await screen.findByRole("button", { name: "r1" })).toBeInTheDocument();
  });

  it("dragging a card into another lane writes the same move a Move-to click would", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockResolvedValue({ id: "r1", revision: 2 });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const card = await screen.findByText("Record r1");
    const cardRoot = card.closest("div[draggable]") as HTMLElement;
    const closedLabel = screen.getByText("Closed");
    const laneRoot = closedLabel.closest("[data-kanban-lane]") as HTMLElement;

    dragStart(cardRoot);
    fireEvent.dragOver(laneRoot);
    fireEvent.drop(laneRoot);

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
        expected_revision: 1,
        values: { status: "o2" },
      }),
    );
  });

  it("a non-conflict move failure sets no conflict banner", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(422, "invalid"));
    const user = userEvent.setup();
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    await screen.findByText("Record r1");

    await user.click(screen.getByRole("button", { name: /move to/i }));
    await user.click(screen.getByRole("menuitem", { name: "Closed" }));

    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    expect(screen.queryByText(/someone else changed this record/i)).not.toBeInTheDocument();
  });

  it("dropping on the archived lane is refused client-side, firing no write", async () => {
    mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const card = await screen.findByText("Record r1");
    const cardRoot = card.closest("div[draggable]") as HTMLElement;
    const archivedLabel = screen.getByText("Archived");
    const laneRoot = archivedLabel.closest("[data-kanban-lane]") as HTMLElement;

    dragStart(cardRoot);
    fireEvent.dragOver(laneRoot);
    fireEvent.drop(laneRoot);

    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("an archived card's disabled drag handlers are inert no-ops", async () => {
    mockLanes({ o1: [], o2: [], none: [], archived: [record("r1", "o3")] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );
    const card = await screen.findByText("Record r1");
    const cardRoot = card.closest("div[draggable]") as HTMLElement;

    // `draggable=false` only stops the browser from starting a drag - it does
    // not stop these handlers from being dispatched, so both must be true
    // no-ops rather than rely on the browser never calling them.
    expect(() => {
      fireEvent.dragStart(cardRoot);
      fireEvent.dragEnd(cardRoot);
    }).not.toThrow();
  });

  it("the archived lane's cards are not draggable, and dropping on it is refused before any write", async () => {
    mockLanes({ o1: [], o2: [], none: [], archived: [record("r1", "o3")] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    const card = await screen.findByText("Record r1");
    const cardRoot = card.closest("div[draggable]");
    expect(cardRoot).toHaveAttribute("draggable", "false");
  });

  it("skips fetching the archived lane entirely when no option is archived", async () => {
    const noArchivedOptions: ColumnDef = { ...GROUP_BY, options: GROUP_BY.options.slice(0, 2) };
    mockLanes({ o1: [], o2: [], none: [] });
    render(
      <TableKanbanView
        tableId="t1"
        columns={[TITLE, noArchivedOptions]}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    await waitFor(() => expect(screen.getAllByText(/no records/i).length).toBeGreaterThan(0));
    const archivedCalls = vi.mocked(apiClient.post).mock.calls.filter(([url, body]) => {
      if (!url.endsWith("/records/query")) return false;
      const { filters } = body as { filters: { op: string }[] };
      return filters.some((f) => f.op === "in");
    });
    expect(archivedCalls).toHaveLength(0);
  });

  it("sends the required boolean operand on the no-value lane's is_null filter", async () => {
    // The regression this guards: the backend rejects an `is_null` filter with
    // no `value` (422, `is_null takes true or false`), and a record-query error
    // renders as an empty lane - so records without a grouping value silently
    // vanished from the board instead of showing up in "No value".
    const filtersSeen: { column_id: string; op: string; value?: unknown }[][] = [];
    vi.mocked(apiClient.post).mockImplementation(async (url: string, body?: unknown) => {
      if (url.endsWith("/records/query")) {
        const { filters } = body as {
          filters: { column_id: string; op: string; value?: unknown }[];
        };
        filtersSeen.push(filters);
        return { items: [], skip: 0, limit: 25, has_more: false };
      }
      return { id: "unused" };
    });
    render(
      <TableKanbanView
        tableId="t1"
        columns={COLUMNS}
        groupByColumnId="status"
        baseFilters={[]}
        sort={{ by: "created_at", direction: "asc" }}
        onOpenRecord={vi.fn()}
        canEdit
      />,
      { wrapper },
    );

    await waitFor(() => expect(filtersSeen.length).toBeGreaterThan(0));
    const noValueClause = filtersSeen
      .flat()
      .find((clause) => clause.column_id === "status" && clause.op === "is_null");
    expect(noValueClause).toEqual({ column_id: "status", op: "is_null", value: true });
  });

  it("loads the next lane page while retaining its existing cards", async () => {
    vi.mocked(apiClient.post).mockImplementation(async (_url: string, body?: unknown) => {
      const { filters, skip } = body as { filters: RecordFilter[]; skip: number };
      if (laneOf(filters) !== "o1") return { items: [], skip: 0, limit: 25, has_more: false };
      return { items: [record(skip ? "r26" : "r1", "o1")], skip, limit: 25, has_more: !skip };
    });
    renderBoard();
    expect(await screen.findByText("Record r1")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByText("Record r26")).toBeInTheDocument();
    expect(screen.getByText("Record r1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("retries a failed next page without discarding the first page", async () => {
    let failed = false;
    vi.mocked(apiClient.post).mockImplementation(async (_url: string, body?: unknown) => {
      const { filters, skip } = body as { filters: RecordFilter[]; skip: number };
      if (laneOf(filters) !== "o1") return { items: [], skip: 0, limit: 25, has_more: false };
      if (skip && !failed) {
        failed = true;
        throw new ApiError(503, "Page unavailable");
      }
      return { items: [record(skip ? "r26" : "r1", "o1")], skip, limit: 25, has_more: !skip };
    });
    renderBoard();
    await userEvent.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByText("Page unavailable")).toBeInTheDocument();
    expect(screen.getByText("Record r1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Record r26")).toBeInTheDocument();
    expect(screen.queryByText("Page unavailable")).not.toBeInTheDocument();
  });

  it("retries a failed initial lane request", async () => {
    let failed = false;
    vi.mocked(apiClient.post).mockImplementation(async (_url: string, body?: unknown) => {
      const { filters } = body as { filters: RecordFilter[] };
      if (laneOf(filters) !== "o1") return { items: [], skip: 0, limit: 25, has_more: false };
      if (!failed) {
        failed = true;
        throw new ApiError(503, "Lane unavailable");
      }
      return { items: [record("r1", "o1")], skip: 0, limit: 25, has_more: false };
    });
    renderBoard();
    expect(await screen.findByRole("alert")).toHaveTextContent("Lane unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Record r1")).toBeInTheDocument();
  });

  it("disables the next-page control while its request is pending", async () => {
    const next = deferred<{
      items: RecordRead[];
      skip: number;
      limit: number;
      has_more: boolean;
    }>();
    vi.mocked(apiClient.post).mockImplementation(async (_url: string, body?: unknown) => {
      const { filters, skip } = body as { filters: RecordFilter[]; skip: number };
      if (laneOf(filters) !== "o1") return { items: [], skip: 0, limit: 25, has_more: false };
      if (skip) return next.promise;
      return { items: [record("r1", "o1")], skip: 0, limit: 25, has_more: true };
    });
    renderBoard();
    await userEvent.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByRole("button", { name: /loading/i })).toBeDisabled();
    next.resolve({ items: [record("r26", "o1")], skip: 25, limit: 25, has_more: false });
    expect(await screen.findByText("Record r26")).toBeInTheDocument();
  });

  it("does not request an offset past the server's pagination ceiling", async () => {
    vi.mocked(apiClient.post).mockImplementation(async (_url: string, body?: unknown) => {
      const { filters } = body as { filters: RecordFilter[] };
      if (laneOf(filters) !== "o1") return { items: [], skip: 0, limit: 25, has_more: false };
      return { items: [record("last", "o1")], skip: 10_000, limit: 25, has_more: true };
    });
    renderBoard();
    expect(await screen.findByText(/more records available/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  describe("serialized moves and surfaced reloads", () => {
    async function moveVia(cardTitle: string, lane: string) {
      const user = userEvent.setup();
      const card = (await screen.findByText(cardTitle)).closest("div[draggable]") as HTMLElement;
      await user.click(within(card).getByRole("button", { name: /move to/i }));
      await user.click(screen.getByRole("menuitem", { name: lane }));
    }

    it("shows the first card's conflict when a second card's move started before it answered", async () => {
      // One shared mutation observer used to drop the first call's callbacks
      // the moment the second started, so the first card's 409 raised no banner.
      mockLanes({ o1: [record("r1", "o1"), record("r2", "o1")], o2: [], none: [], archived: [] });
      const first = deferred<RecordRead>();
      const second = deferred<RecordRead>();
      vi.mocked(apiClient.patch)
        .mockReturnValueOnce(first.promise)
        .mockReturnValueOnce(second.promise);
      renderBoard();

      await moveVia("Record r1", "Closed");
      await moveVia("Record r2", "Closed");
      await waitFor(() => expect(apiClient.patch).toHaveBeenCalledTimes(2));
      second.resolve(record("r2", "o2", 2));
      first.reject(conflict409());

      expect(await screen.findByText(/someone else changed this record/i)).toBeInTheDocument();
    });

    it("chains two quick moves of one card, the second against the first's new revision", async () => {
      mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
      const first = deferred<RecordRead>();
      vi.mocked(apiClient.patch)
        .mockReturnValueOnce(first.promise)
        .mockResolvedValueOnce(record("r1", null, 3));
      renderBoard();

      await moveVia("Record r1", "Closed");
      await moveVia("Record r1", "No value");
      expect(apiClient.patch).toHaveBeenCalledTimes(1);
      first.resolve(record("r1", "o2", 2));

      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/r1", {
          expected_revision: 2,
          values: { status: null },
        }),
      );
      expect(screen.queryByText(/someone else changed this record/i)).not.toBeInTheDocument();
    });

    it("a card dropped back on its own lane writes nothing", async () => {
      mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
      renderBoard();
      const cardRoot = (await screen.findByText("Record r1")).closest(
        "div[draggable]",
      ) as HTMLElement;
      const ownLane = screen.getByText("Open").closest("[data-kanban-lane]") as HTMLElement;

      vi.mocked(apiClient.patch).mockResolvedValue(record("r1", "o2", 2));
      dragStart(cardRoot);
      fireEvent.dragOver(ownLane);
      fireEvent.drop(ownLane);
      // A write is asynchronous, so "none yet" proves nothing: drop once more,
      // on another lane, and the only write sent is that second one.
      const otherLane = screen.getByText("Closed").closest("[data-kanban-lane]") as HTMLElement;
      dragStart(cardRoot);
      fireEvent.dragOver(otherLane);
      fireEvent.drop(otherLane);

      await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
      expect(apiClient.patch).toHaveBeenCalledTimes(1);
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
        expected_revision: 1,
        values: { status: "o2" },
      });
    });

    it("a reload that finds the record deleted says so and drops the pending move", async () => {
      mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
      vi.mocked(apiClient.patch).mockRejectedValueOnce(conflict409());
      vi.mocked(apiClient.get).mockRejectedValue(new ApiError(404, "Record not found"));
      renderBoard();
      await moveVia("Record r1", "Closed");
      await screen.findByText(/someone else changed this record/i);

      await userEvent.click(screen.getByRole("button", { name: /reload and reapply/i }));

      await waitFor(() =>
        expect(screen.queryByText(/someone else changed this record/i)).not.toBeInTheDocument(),
      );
      expect(toast.error).toHaveBeenCalledWith("Record not found");
      expect(apiClient.patch).toHaveBeenCalledTimes(1);
    });

    it("does not retry a drop into No value after another editor cleared the field", async () => {
      mockLanes({ o1: [record("r1", "o1")] });
      vi.mocked(apiClient.patch).mockRejectedValueOnce(conflict409());
      vi.mocked(apiClient.get).mockResolvedValue({
        ...record("r1", null, 2),
        values: { name: "Record r1" },
      });
      renderBoard();
      const card = (await screen.findByText("Record r1")).closest("div[draggable]");
      const lane = screen.getByText("No value").closest("[data-kanban-lane]");
      if (!(card instanceof HTMLElement) || !lane) throw new Error("Missing card or lane");
      dragStart(card);
      fireEvent.drop(lane);
      await screen.findByText(/someone else changed this record/i);
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
        expected_revision: 1,
        values: { status: null },
      });

      await userEvent.click(screen.getByRole("button", { name: /reload and reapply/i }));
      await waitFor(() =>
        expect(screen.queryByText(/someone else changed this record/i)).toBeNull(),
      );
      expect(apiClient.patch).toHaveBeenCalledTimes(1);
    });

    it("moves an older record with no saved status out of the unassigned lane", async () => {
      mockLanes({ none: [{ ...record("r1", null), values: { name: "Record r1" } }] });
      vi.mocked(apiClient.patch).mockResolvedValue(record("r1", "o1", 2));
      renderBoard();
      await moveVia("Record r1", "Open");
      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenCalledExactlyOnceWith("/tables/t1/records/r1", {
          expected_revision: 1,
          values: { status: "o1" },
        }),
      );
    });

    it("a reload that finds the card already in the pending lane needs no retry", async () => {
      mockLanes({ o1: [record("r1", "o1")], o2: [], none: [], archived: [] });
      vi.mocked(apiClient.patch).mockRejectedValueOnce(conflict409());
      vi.mocked(apiClient.get).mockResolvedValue(record("r1", "o2", 4));
      renderBoard();
      await moveVia("Record r1", "Closed");
      await screen.findByText(/someone else changed this record/i);

      await userEvent.click(screen.getByRole("button", { name: /reload and reapply/i }));

      await waitFor(() =>
        expect(screen.queryByText(/someone else changed this record/i)).not.toBeInTheDocument(),
      );
      expect(apiClient.patch).toHaveBeenCalledTimes(1);
    });
  });
});
