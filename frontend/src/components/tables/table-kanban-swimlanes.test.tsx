import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { cellKey, parseCellKey } from "./table-kanban-swimlanes";
import { TableKanbanView } from "./table-kanban-view";
import { ApiError, apiClient } from "@/lib/api-client";
import { useOrgStore, useTableViewStore } from "@/stores";
import type { ColumnDef, KanbanConfig, RecordRead } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function column(id: string, label: string, type: ColumnDef["type"], options = 0): ColumnDef {
  return {
    id,
    label,
    type,
    nullable: true,
    default: null,
    options: Array.from({ length: options }, (_, index) => ({
      id: `${id}${index + 1}`,
      label: `${label} ${index + 1}`,
      archived: false,
    })),
    archived: false,
  };
}

const TITLE = column("title", "Title", "text");
const STATUS: ColumnDef = {
  ...column("status", "Status", "single_select"),
  options: [
    { id: "todo", label: "To do", archived: false },
    { id: "doing", label: "Doing", archived: false },
  ],
};
const EPIC: ColumnDef = {
  ...column("epic", "Epic", "single_select"),
  options: [
    { id: "billing", label: "Billing", archived: false },
    { id: "search", label: "Search", archived: false },
  ],
};
const POINTS = column("points", "Points", "integer");
const AGENT = column("agent", "Agent", "agent");
const COLUMNS = [TITLE, STATUS, EPIC, POINTS, AGENT];

function item(id: string, values: Record<string, string | number | null>): RecordRead {
  return {
    id,
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values: { title: `Item ${id}`, ...values },
    revision: 1,
    created_at: "2026-12-01T00:00:00Z",
  };
}

const ITEMS = [
  item("a", { status: "todo", epic: "billing", points: 3 }),
  item("b", { status: "doing", epic: "billing", points: 5 }),
  item("c", { status: "doing", epic: "search", points: 8 }),
  item("d", { status: "doing", epic: null, points: 1 }),
];

const openRecord = vi.fn();

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function board(
  kanban: KanbanConfig,
  records = ITEMS,
  columns = COLUMNS,
  page?: (skip: number) => Promise<unknown>,
  get: (url: string) => Promise<unknown> = async () => ({ items: [], total: 0 }),
) {
  vi.mocked(apiClient.post).mockImplementation(async (url: string, body?: unknown) => {
    if (url.endsWith("/records/query") && page) return page((body as { skip: number }).skip);
    if (url.endsWith("/records/query")) {
      const { filters } = body as { filters: { column_id: string; value?: unknown }[] };
      const lane = filters.find((filter) => filter.column_id === "status");
      const items = lane
        ? records.filter((record) => (record.values.status ?? null) === (lane.value ?? null))
        : records;
      return { items, skip: 0, limit: 100, has_more: false };
    }
    return {};
  });
  vi.mocked(apiClient.get).mockImplementation(get);
  return render(
    <TableKanbanView
      tableId="t1"
      columns={columns}
      groupByColumnId="status"
      kanban={kanban}
      baseFilters={[]}
      sort={{ by: "created_at", direction: "asc" }}
      onOpenRecord={openRecord}
      canEdit
    />,
    { wrapper },
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useTableViewStore.getState().reset();
});

describe("a board's drop keys", () => {
  it("name a lane and a row, either of them empty", () => {
    expect(parseCellKey(cellKey("doing", "billing"))).toEqual({ lane: "doing", row: "billing" });
    expect(parseCellKey(cellKey(null, null))).toEqual({ lane: null, row: null });
  });
});

describe("TableKanbanView with rows", () => {
  it("splits the board into a row per value, each with its count and points", async () => {
    board({ swimlane_by: "epic", card_sum_field: "points" });

    const billing = await screen.findByRole("region", { name: "Billing" });
    expect(within(billing).getByText("Item a")).toBeInTheDocument();
    expect(within(billing).getByText("Item b")).toBeInTheDocument();
    expect(within(billing).getByText("8 Points")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Search" })).getByText("Item c"),
    ).toBeVisible();
    expect(
      within(screen.getByRole("region", { name: "No value" })).getByText("Item d"),
    ).toBeVisible();
    // The Doing lane's header totals every row: 5 + 8 + 1.
    expect(screen.getByText("14 Points")).toBeInTheDocument();
  });

  it("stops at a page that failed and offers the rest again", async () => {
    let failures = 1;
    const page = vi.fn(async (skip: number) => {
      if (skip === 0) return { items: ITEMS.slice(0, 2), skip: 0, limit: 100, has_more: true };
      if (failures-- > 0) throw new Error("boom");
      return { items: ITEMS.slice(2), skip, limit: 100, has_more: false };
    });
    board({ swimlane_by: "epic" }, ITEMS, COLUMNS, page);

    const alert = await screen.findByText("Showing 2 records: the rest could not be loaded.");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(page.mock.calls.filter(([skip]) => skip !== 0)).toHaveLength(1);

    await userEvent.click(within(alert.parentElement!).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Item d")).toBeInTheDocument();
    expect(
      screen.queryByText("Showing 2 records: the rest could not be loaded."),
    ).not.toBeInTheDocument();
  });

  it("counts each lane only as a floor when the board stopped short of the table", async () => {
    const page = vi.fn(async (skip: number) =>
      skip === 0
        ? { items: ITEMS, skip: 0, limit: 100, has_more: true }
        : { items: [], skip, limit: 100, has_more: true },
    );
    board({ swimlane_by: "epic", column_limits: { doing: 4 } }, ITEMS, COLUMNS, page);

    // Under its limit as loaded, the lane is not called within it.
    const doing = await screen.findByTitle("At least 3 cards, against a limit of 4", undefined, {
      timeout: 3000,
    });
    expect(doing).toHaveTextContent("3+");
    expect(screen.queryByTitle("3 cards of a limit of 4")).not.toBeInTheDocument();
  });

  it("moves a card to another lane and row in one write", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({ ...ITEMS[0], revision: 2 });
    const user = userEvent.setup();
    board({ swimlane_by: "epic" });

    const billing = await screen.findByRole("region", { name: "Billing" });
    // Item a is the row's first card.
    await user.click(within(billing).getAllByRole("button", { name: /move to/i })[0]!);
    await user.click(screen.getByRole("menuitem", { name: "Doing · Search" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 1,
        values: { status: "doing", epic: "search" },
      }),
    );
  });
});

describe("TableKanbanView rows, by agent and when reads fail", () => {
  it("names a row by its agent, or by the id of one the reader cannot list", async () => {
    useOrgStore.setState({ activeOrgId: "org1" });
    board(
      { swimlane_by: "agent" },
      [item("a", { status: "todo", agent: "ag1" }), item("b", { status: null, agent: "ag2" })],
      COLUMNS,
      undefined,
      async (url: string) =>
        url === "/agents"
          ? {
              items: [{ id: "ag1", name: "Builder", slug: "builder", status: "published" }],
              total: 1,
            }
          : { items: [], total: 0 },
    );
    const builder = await screen.findByRole("region", { name: "Builder" });
    expect(within(builder).getByText("Item a")).toBeInTheDocument();
    // A card with no status sits in the board's no-value lane, in its own agent's row.
    expect(
      within(await screen.findByRole("region", { name: "ag2" })).getByText("Item b"),
    ).toBeInTheDocument();
  });

  it("says why the board could not be read, and reads it again", async () => {
    let fail = true;
    board({ swimlane_by: "epic" }, ITEMS, COLUMNS, async () => {
      if (fail) throw new ApiError(500, "Records unavailable", {});
      return { items: ITEMS, skip: 0, limit: 100, has_more: false };
    });
    expect(await screen.findByText("Records unavailable")).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Item a")).toBeInTheDocument();
  });

  it("offers to reload and reapply a move someone else's change beat", async () => {
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    const user = userEvent.setup();
    board({ swimlane_by: "epic" });
    const billing = await screen.findByRole("region", { name: "Billing" });
    await user.click(within(billing).getAllByRole("button", { name: /move to/i })[0]!);
    await user.click(screen.getByRole("menuitem", { name: "Doing · Search" }));
    expect(await screen.findByText(/someone else changed this record/i)).toBeInTheDocument();

    vi.mocked(apiClient.get).mockResolvedValue({ ...ITEMS[0], revision: 4 });
    vi.mocked(apiClient.patch).mockResolvedValue({ ...ITEMS[0], revision: 5 });
    await user.click(screen.getByRole("button", { name: "Reload and reapply" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith(
        "/tables/t1/records/a",
        expect.objectContaining({ expected_revision: 4 }),
      ),
    );
  });
});

describe("a card in a row", () => {
  it("opens on a click, and a beaten move can be discarded", async () => {
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    const user = userEvent.setup();
    board({ swimlane_by: "epic" });
    const billing = await screen.findByRole("region", { name: "Billing" });
    await user.click(within(billing).getAllByRole("button", { name: /move to/i })[0]!);
    await user.click(screen.getByRole("menuitem", { name: "Doing · Search" }));
    await user.click(await screen.findByRole("button", { name: "Discard" }));
    expect(screen.queryByText(/someone else changed this record/i)).toBeNull();

    await user.click(screen.getByText("Item c"));
    expect(openRecord).toHaveBeenCalledWith(expect.objectContaining({ id: "c" }));
  });
});

describe("TableKanbanView rows and archived options", () => {
  it("keeps a card holding an archived option, in a lane nothing can be dropped into", async () => {
    // Codex on #3959: with rows on, such a card had no lane to show in.
    const retired: ColumnDef = {
      ...STATUS,
      options: [...STATUS.options, { id: "old", label: "Old", archived: true }],
    };
    board(
      { swimlane_by: "epic" },
      [...ITEMS, item("e", { status: "old", epic: "billing" })],
      [TITLE, retired, EPIC, POINTS, AGENT],
    );

    const billing = await screen.findByRole("region", { name: "Billing" });
    expect(within(billing).getByText("Item e")).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
    const archivedCells = document.querySelectorAll("[data-kanban-archived]");
    expect(archivedCells.length).toBeGreaterThan(0);
    expect(within(billing).getByText("Item e").closest("[data-kanban-archived]")).not.toBeNull();
  });

  it("moves nothing new into the row of an archived option, but lets its cards change lane", async () => {
    // Codex on #3959: the server refuses an archived option on a write, so a move
    // into its row could only fail.
    const retired: ColumnDef = {
      ...EPIC,
      options: [...EPIC.options, { id: "legacy", label: "Legacy", archived: true }],
    };
    const user = userEvent.setup();
    board(
      { swimlane_by: "epic" },
      [...ITEMS, item("f", { status: "todo", epic: "legacy" })],
      [TITLE, STATUS, retired, POINTS, AGENT],
    );

    const legacy = await screen.findByRole("region", { name: "Legacy" });
    expect(within(legacy).getByText("Item f")).toBeInTheDocument();
    expect(
      legacy.parentElement?.querySelector('[data-kanban-row="legacy"] [data-kanban-accepts]'),
    ).toBeNull();
    const billing = screen.getByRole("region", { name: "Billing" });
    await user.click(within(billing).getAllByRole("button", { name: /move to/i })[0]!);
    expect(screen.queryByRole("menuitem", { name: /· Legacy$/ })).toBeNull();
    await user.keyboard("{Escape}");
    await user.click(within(legacy).getByRole("button", { name: /move to/i }));
    expect(screen.getByRole("menuitem", { name: "Doing · Legacy" })).toBeInTheDocument();
  });

  it("shows no archived lane while no card holds an archived option", async () => {
    board({ swimlane_by: "epic" });
    await screen.findByRole("region", { name: "Billing" });
    expect(screen.queryByText("Archived")).toBeNull();
  });
});

describe("TableKanbanView limits and sums", () => {
  it("marks a lane past its limit and totals each lane", async () => {
    board({ column_limits: { doing: 2, todo: 5 }, card_sum_field: "points" });

    await screen.findByText("Item a");
    const over = await screen.findByText("3/2");
    expect(over).toHaveAttribute("data-over-limit", "true");
    expect(over).toHaveAttribute("title", "3 cards, over the limit of 2");
    expect(screen.getByText("1/5")).not.toHaveAttribute("data-over-limit");
    expect(screen.getByText("14 Points")).toBeInTheDocument();
    expect(screen.getByText("3 Points")).toBeInTheDocument();
  });
});

describe("TableKanbanView agents at work", () => {
  it("shows what an assigned agent is doing on its card", async () => {
    useOrgStore.setState({ activeOrgId: "org1" });
    vi.mocked(apiClient.get).mockImplementation(async (url: string) =>
      url === "/agents/presence"
        ? {
            total: 1,
            items: [
              {
                agent_id: "ag1",
                name: "Builder",
                slug: "builder",
                has_avatar: false,
                avatar_color: null,
                pinned: false,
                state: "waiting",
                runs: [
                  {
                    run_id: "r1",
                    state: "waiting",
                    waiting_for: "approval",
                    step: null,
                    step_started_at: null,
                    started_at: "2026-12-09T10:00:00Z",
                    ended_at: null,
                    place: "api",
                    place_label: null,
                    conversation_id: null,
                    trigger_id: null,
                    for_agent_id: null,
                  },
                ],
              },
            ],
          }
        : { items: [], total: 0 },
    );
    vi.mocked(apiClient.post).mockResolvedValue({
      items: [item("z", { status: "todo", agent: "ag1" })],
      skip: 0,
      limit: 25,
      has_more: false,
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

    expect(await screen.findAllByText("· Needs your approval")).not.toHaveLength(0);
  });
});
