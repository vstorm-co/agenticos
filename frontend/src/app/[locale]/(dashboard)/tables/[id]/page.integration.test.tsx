import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { qk } from "@/lib/query-keys";
import { DEFAULT_TABLE_DISPLAY } from "@/lib/table-display";
import TableDetailPage from "./page";
import { TableDetail } from "@/components/tables/table-detail";
import type { TaskBoard } from "@/lib/tasks-api";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { apiClient, ApiError } from "@/lib/api-client";
import { toast } from "sonner";
import { PAGE_SIZE } from "@/components/ui";
import type {
  RecordRead,
  RecordFilter,
  TableRead,
  TableViewList,
  TableViewCreate,
} from "@/types/tables";

/**
 * The table detail page: tab/URL wiring, the `can_edit` gate on the columns
 * and view-management controls, and the kanban tab's "no grouped view yet"
 * refusal. Each view (grid, kanban, list), the schema editor, the record
 * sheet and the sharing panel all have their own suites, so they are stubbed
 * here - this page's own job is composing and gating them correctly, per
 * `.claude/rules/frontend.md`'s "prove a gated control is absent, not
 * disabled".
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(), put: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

let params = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useSearchParams: () => params,
  usePathname: () => "/tables/t1",
}));

vi.mock("@/components/tables/table-grid-view", () => ({
  TableGridView: ({
    cards,
    columns,
    sort,
    onSort,
    onOpenRecord,
    canEdit,
    onAddRecord,
    columnActions,
    onAddColumn,
    records,
    onEndReached,
    onMoveColumn,
  }: {
    cards?: boolean;
    columns: { id: string; label: string }[];
    sort: { by: string; direction: string };
    onSort: (sort: { by: string; direction: string }) => void;
    onOpenRecord: (r: RecordRead) => void;
    canEdit: boolean;
    onAddRecord?: (initial?: Record<string, unknown>) => void;
    columnActions?: Record<"onSort" | "onHide", (arg: unknown) => void> &
      Partial<Record<"onRename" | "onArchive" | "onChangeType" | "onFill", (arg: unknown) => void>>;
    onAddColumn?: () => void;
    records: RecordRead[];
    onEndReached: () => void;
    onMoveColumn?: (key: string, toKey: string) => void;
  }) => (
    <div
      data-testid="grid-view"
      data-cards={String(cards)}
      data-record-count={records.length}
      data-column-ids={columns.map((c) => c.id).join(",")}
      data-sort={`${sort.by}:${sort.direction}`}
      data-can-edit={String(canEdit)}
    >
      <button onClick={() => onOpenRecord({ ...RECORD })}>open-record-from-grid</button>
      <button onClick={() => onSort({ by: "name", direction: "desc" })}>resort-by-name</button>
      {onAddRecord && <button onClick={() => onAddRecord()}>add-from-empty-grid</button>}
      {onAddRecord && (
        <button onClick={() => onAddRecord({ name: "Ada" })}>add-from-new-line</button>
      )}
      {onAddColumn && <button onClick={onAddColumn}>add-column</button>}
      <button onClick={onEndReached}>scroll-to-end</button>
      {onMoveColumn && (
        <>
          <button onClick={() => onMoveColumn("c2", "c1")}>move-c2-before-c1</button>
          <button onClick={() => onMoveColumn("c2", "gone")}>move-c2-nowhere</button>
        </>
      )}
      {columnActions &&
        columns.map((column) => (
          <span key={column.id}>
            {columnActions.onRename && (
              <button onClick={() => columnActions.onRename?.(column)}>rename-{column.id}</button>
            )}
            <button onClick={() => columnActions.onHide(column)}>hide-{column.id}</button>
            {columnActions.onArchive && (
              <button onClick={() => columnActions.onArchive?.(column)}>archive-{column.id}</button>
            )}
            {columnActions.onChangeType && (
              <button onClick={() => columnActions.onChangeType?.(column)}>
                retype-{column.id}
              </button>
            )}
            {columnActions.onFill && (
              <button onClick={() => columnActions.onFill?.(column)}>fill-{column.id}</button>
            )}
          </span>
        ))}
    </div>
  ),
}));
const exportRecords = vi.fn();
vi.mock("@/lib/tables-api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/tables-api")>("@/lib/tables-api");
  return { ...actual, exportRecords: (...args: unknown[]) => exportRecords(...args) };
});
vi.mock("@/components/tables/import-csv-dialog", () => ({
  ImportCsvDialog: ({ open }: { open: boolean }) =>
    open ? <div role="dialog" aria-label="import-dialog" /> : null,
}));
vi.mock("@/components/tables/new-record-dialog", () => ({
  NewRecordDialog: ({
    open,
    onOpenChange,
    initial,
  }: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    initial?: Record<string, unknown>;
  }) =>
    open ? (
      <div role="dialog" aria-label="new-record-dialog" data-initial={JSON.stringify(initial)}>
        <button onClick={() => onOpenChange(false)}>close-new-record</button>
      </div>
    ) : null,
}));
vi.mock("@/components/tables/table-list-view", () => ({
  TableListView: ({ onAddRecord }: { onAddRecord?: () => void }) => (
    <div data-testid="list-view">
      {onAddRecord && <button onClick={onAddRecord}>add-from-list</button>}
    </div>
  ),
}));
vi.mock("@/components/tables/table-kanban-view", () => ({
  TableKanbanView: ({
    groupByColumnId,
    baseFilters,
    search,
  }: {
    groupByColumnId: string;
    baseFilters: unknown[];
    search: string | null;
  }) => (
    <div
      data-testid="kanban-view"
      data-group-by={groupByColumnId}
      data-filters={JSON.stringify(baseFilters)}
      data-search={String(search)}
    />
  ),
}));
vi.mock("@/components/tables/calendar/table-calendar-view", () => ({
  TableCalendarView: ({
    viewId,
    config,
    onModeChange,
    onAddRecord,
    onLayerNames,
  }: {
    viewId: string;
    config: { mode: string };
    onModeChange: (mode: string) => void;
    onAddRecord?: (initial: Record<string, unknown>) => void;
    onLayerNames: (names: ReadonlyMap<string, string>) => void;
  }) => (
    <div data-testid="calendar-view" data-view-id={viewId} data-mode={config.mode}>
      <button onClick={() => onModeChange("week")}>to-week</button>
      {onAddRecord && <button onClick={() => onAddRecord({ c4: "2026-12-15" })}>add-on-day</button>}
      <button onClick={() => onLayerNames(new Map([["view:v9", "Launches"]]))}>name-layers</button>
    </div>
  ),
}));
vi.mock("@/components/tables/kanban-settings", () => ({
  KanbanSettings: ({ config, onChange }: { config: object; onChange: (next: object) => void }) => (
    <div data-testid="kanban-settings" data-config={JSON.stringify(config)}>
      <button onClick={() => onChange({ ...config, hide_empty_lanes: true })}>
        hide-empty-lanes
      </button>
    </div>
  ),
}));
vi.mock("@/components/tables/change-type-dialog", () => ({
  ChangeTypeDialog: ({
    column,
    onChange,
    onOpenChange,
  }: {
    column: { id: string } | null;
    onChange: (change: object) => void;
    onOpenChange: (open: boolean) => void;
  }) =>
    column ? (
      <div role="dialog" aria-label="change-type-dialog" data-column={column.id}>
        <button onClick={() => onChange({ expected_version: 1, columns: [] })}>change-type</button>
        <button onClick={() => onOpenChange(false)}>close-change-type</button>
      </div>
    ) : null,
}));
vi.mock("@/components/tables/column-fill-dialog", () => ({
  ColumnFillDialog: ({
    column,
    onSave,
    onOpenChange,
  }: {
    column: { id: string; fill?: object } | null;
    onSave: (column: object, fill: object | null) => void;
    onOpenChange: (open: boolean) => void;
  }) =>
    column ? (
      <div
        role="dialog"
        aria-label="fill-dialog"
        data-column={column.id}
        data-fill={JSON.stringify(column.fill ?? null)}
      >
        <button onClick={() => onSave(column, { agent_id: "a1", instruction: "Size it" })}>
          save-fill
        </button>
        <button onClick={() => onSave(column, null)}>clear-fill</button>
        <button onClick={() => onOpenChange(false)}>close-fill</button>
      </div>
    ) : null,
}));
vi.mock("@/components/tables/column-fill-strip", () => ({
  ColumnFillStrip: ({ column }: { column: { id: string } }) => (
    <div data-testid={`fill-strip-${column.id}`} />
  ),
}));
vi.mock("@/components/tables/calendar/calendar-settings", () => ({
  CalendarSettings: ({
    layerNames,
    onChange,
    config,
  }: {
    layerNames: ReadonlyMap<string, string>;
    config: object;
    onChange: (next: object) => void;
  }) => (
    <div data-testid="calendar-settings" data-layer={layerNames.get("view:v9") ?? ""}>
      <button onClick={() => onChange({ ...config, color_by: "c2" })}>colour-by-status</button>
    </div>
  ),
}));
vi.mock("@/components/tables/timeline/table-timeline-view", () => ({
  TableTimelineView: ({
    viewId,
    config,
    onScaleChange,
  }: {
    viewId: string;
    config: { scale: string };
    onScaleChange: (scale: string) => void;
  }) => (
    <div data-testid="timeline-view" data-view-id={viewId} data-scale={config.scale}>
      <button onClick={() => onScaleChange("quarter")}>to-quarter</button>
    </div>
  ),
}));
vi.mock("@/components/tables/timeline/timeline-settings", async () => {
  const actual = await vi.importActual<
    typeof import("@/components/tables/timeline/timeline-settings")
  >("@/components/tables/timeline/timeline-settings");
  return {
    ...actual,
    TimelineSettings: ({
      onChange,
      config,
    }: {
      config: object;
      onChange: (next: object) => void;
    }) => (
      <div data-testid="timeline-settings">
        <button onClick={() => onChange({ ...config, status_field: "c2" })}>status-by-c2</button>
        <button onClick={() => onChange({ ...config, owner_field: "c3" })}>owner-by-c3</button>
      </div>
    ),
  };
});
const COMPLETE: RecordFilter = { column_id: "c1", op: "contains", value: "ad" };
const DRAFT = { column_id: "c1", op: "contains", value: null };
vi.mock("@/components/tables/record-filters-popover", () => ({
  RecordFiltersPopover: ({
    columns,
    onChange,
  }: {
    columns: { id: string }[];
    onChange: (filters: unknown[]) => void;
  }) => (
    <div data-testid="filters" data-column-ids={columns.map((c) => c.id).join(",")}>
      <button onClick={() => onChange([COMPLETE, DRAFT])}>set-filters</button>
    </div>
  ),
}));
vi.mock("@/components/tables/schema-editor-dialog", () => ({
  SchemaEditorDialog: ({
    open,
    error,
    onSave,
    onOpenChange,
  }: {
    open: boolean;
    error: unknown;
    onSave: (columns: unknown[]) => void;
    onOpenChange: (open: boolean) => void;
  }) =>
    open ? (
      <div role="dialog" aria-label="schema-dialog" data-error={error ? "shown" : "none"}>
        <button onClick={() => onSave([])}>save-schema</button>
        <button onClick={() => onOpenChange(false)}>close-schema</button>
      </div>
    ) : null,
}));
interface SheetStubProps {
  record: RecordRead | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRecordUpdated: (record: RecordRead) => void;
}
/** The props the page last rendered the sheet with - reachable after it closes. */
let sheetProps: SheetStubProps | null = null;
vi.mock("@/components/tables/record-detail-sheet", () => ({
  RecordDetailSheet: (props: SheetStubProps) => {
    sheetProps = props;
    return props.open ? (
      <div
        role="dialog"
        aria-label="record-sheet"
        data-record-id={props.record?.id}
        data-revision={props.record?.revision}
      />
    ) : null;
  },
}));
interface ReviewStubProps {
  column: { id: string } | null;
  onOpenChange: (open: boolean) => void;
  onOpenRecord: (recordId: string) => void;
}
let reviewProps: ReviewStubProps | null = null;
vi.mock("@/components/tables/cell-review-sheet", () => ({
  CellReviewSheet: (props: ReviewStubProps) => {
    reviewProps = props;
    return props.column ? (
      <div role="dialog" aria-label="review-sheet" data-column-id={props.column.id} />
    ) : null;
  },
}));
vi.mock("@/components/tables/triggers/table-triggers-panel", () => ({
  TableTriggersPanel: ({
    tableId,
    columns,
    canEdit,
  }: {
    tableId: string;
    columns: unknown[];
    canEdit: boolean;
  }) => (
    <div
      data-testid="triggers-panel"
      data-table={tableId}
      data-columns={columns.length}
      data-can-edit={String(canEdit)}
    />
  ),
}));
vi.mock("@/components/sharing/sharing-panel", () => ({
  SharingPanel: ({
    resourceType,
    resourceId,
    canManage,
  }: {
    resourceType: string;
    resourceId: string;
    canManage: boolean;
  }) => (
    <div
      data-testid="sharing-panel"
      data-resource={`${resourceType}:${resourceId}`}
      data-can-manage={String(canManage)}
    />
  ),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}

const RECORD: RecordRead = {
  id: "r1",
  table_id: "t1",
  external_id: null,
  schema_version: 1,
  values: { c1: "Ada" },
  revision: 1,
  created_at: "2026-09-01T00:00:00Z",
};

function table(overrides: Partial<TableRead> = {}): TableRead {
  return {
    id: "t1",
    name: "Orders",
    description: "Customer orders",
    visibility: "team",
    owner_user_id: "u1",
    schema_version: 1,
    archived_at: null,
    created_at: "2026-08-01T00:00:00Z",
    updated_at: null,
    can_edit: true,
    can_restore: false,
    can_manage: true,
    columns: [
      {
        id: "c1",
        label: "Customer",
        type: "text",
        nullable: true,
        default: null,
        options: [],
        archived: false,
      },
      {
        id: "c2",
        label: "Status",
        type: "single_select",
        nullable: true,
        default: null,
        options: [{ id: "o1", label: "Open", archived: false }],
        archived: false,
      },
      {
        id: "c3",
        label: "Retired",
        type: "text",
        nullable: true,
        default: null,
        options: [],
        archived: true,
      },
    ],
    ...overrides,
  };
}

const emptyConfig = {
  display: DEFAULT_TABLE_DISPLAY,
  filters: [],
  search: null,
  sort: { by: "created_at", direction: "asc" as const },
  visible_columns: null,
  group_by: null,
};

function views(overrides: Partial<TableViewList> = {}): TableViewList {
  return {
    items: [
      {
        id: "v-kanban",
        table_id: "t1",
        owner_user_id: "u1",
        name: "By status",
        kind: "kanban",
        visibility: "private",
        config: { ...emptyConfig, group_by: "c2" },
        can_manage: true,
        can_delete: true,
        created_at: "2026-08-01T00:00:00Z",
        updated_at: null,
      },
      {
        id: "v-table",
        table_id: "t1",
        owner_user_id: "u1",
        name: "By customer",
        kind: "table",
        visibility: "private",
        config: { ...emptyConfig, sort: { by: "c1", direction: "desc" } },
        can_manage: true,
        can_delete: true,
        created_at: "2026-08-01T00:00:00Z",
        updated_at: null,
      },
    ],
    total: 2,
    ...overrides,
  };
}

const NO_IMPORTS = {
  imports: [],
  records: 1,
  record_limit: 100_000,
  max_bytes: 5_368_709_120,
  part_bytes: 8_388_608,
};

/** Arrive at the page with this query string, as a pasted link would. */
function arriveAt(query: string) {
  params = new URLSearchParams(query);
  window.history.replaceState({}, "", `/tables/t1${query ? `?${query}` : ""}`);
}

function serve({
  tableFixture = table(),
  viewsFixture = views(),
}: { tableFixture?: TableRead; viewsFixture?: TableViewList } = {}) {
  vi.mocked(apiClient.get).mockImplementation((path: string) => {
    if (path === "/tables/t1") return Promise.resolve(tableFixture);
    if (path === "/tables/t1/views") return Promise.resolve(viewsFixture);
    if (path === "/tables/t1/records/r1") return Promise.resolve({ ...RECORD, revision: 2 });
    if (path === "/tables/t1/imports") return Promise.resolve(NO_IMPORTS);
    return Promise.resolve({ items: [], total: 0 });
  });
  vi.mocked(apiClient.post).mockImplementation((path: string) => {
    if (path === "/tables/t1/records/query")
      return Promise.resolve({ items: [RECORD], skip: 0, limit: 100, has_more: false });
    if (path === "/tables/t1/records/count") return Promise.resolve({ count: 1, capped: false });
    return Promise.resolve({});
  });
}

const PARAMS = Promise.resolve({ id: "t1" });

function renderPage() {
  return render(<TableDetailPage params={PARAMS} />, { wrapper });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post).mockReset();
  vi.mocked(apiClient.put).mockReset();
  arriveAt("");
});

describe("the table detail page", () => {
  it("defaults to cards on a phone and keeps the full grid and compact list available", async () => {
    const media = window.matchMedia.bind(window);
    vi.stubGlobal("matchMedia", (query: string) => ({
      ...media(query),
      matches: query === PHONE_QUERY || query === "(max-width: 639px)",
    }));
    try {
      serve();
      const user = userEvent.setup();
      await act(async () => {
        renderPage();
      });
      expect(await screen.findByTestId("grid-view")).toHaveAttribute("data-cards", "true");
      expect(screen.queryByPlaceholderText("Search records")).toBeNull();
      const toggle = screen.getByRole("button", { name: "Search records" });
      await user.click(toggle);
      expect(screen.getByPlaceholderText("Search records")).toHaveFocus();
      await user.click(toggle);
      expect(screen.queryByPlaceholderText("Search records")).toBeNull();
      await user.click(screen.getByRole("button", { name: "Table" }));
      expect(screen.getByTestId("grid-view")).toHaveAttribute("data-cards", "false");
      await user.click(screen.getByRole("button", { name: "Cards" }));
      expect(screen.getByTestId("grid-view")).toHaveAttribute("data-cards", "true");
      await user.click(screen.getByRole("combobox", { name: "Format" }));
      await user.click(screen.getByRole("option", { name: "List" }));
      expect(await screen.findByTestId("list-view")).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
  it("switches format through the phone select and keeps it in the URL", async () => {
    serve();
    await act(async () => {
      renderPage();
    });
    await screen.findByTestId("grid-view");
    await userEvent.click(screen.getByRole("combobox", { name: "Format" }));
    await userEvent.click(screen.getByRole("option", { name: "List" }));
    expect(await screen.findByTestId("list-view")).toBeInTheDocument();
    expect(new URLSearchParams(window.location.search).get("view")).toBe("list");
  });

  it("shows a loading state before the table arrives", async () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));

    // `use(params)` suspends the page for one microtask before the table
    // query's own `isLoading` placeholder can mount; flushing it inside `act`
    // (rather than polling with `findByRole`) is what lets React's Suspense
    // retry - which fires outside of Testing Library's own act tracking -
    // land before the assertion.
    await act(async () => {
      renderPage();
    });

    expect(screen.getByRole("status")).toBeInTheDocument();
  });

  it("shows an error state when the table fails to load", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("boom"));
    vi.mocked(apiClient.post).mockReturnValue(new Promise(() => {}));
    renderPage();

    expect(await screen.findByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("boom");
    const before = vi.mocked(apiClient.get).mock.calls.length;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(vi.mocked(apiClient.get).mock.calls.length).toBeGreaterThan(before));
  });

  it.each(["table", "list"])("offers retry when records fail in the %s view", async (view) => {
    serve();
    arriveAt(`view=${view}`);
    vi.mocked(apiClient.post).mockImplementation((path: string) =>
      path.endsWith("/count")
        ? Promise.resolve({ count: 1, capped: false })
        : Promise.reject(new Error("offline")),
    );
    renderPage();
    expect(await screen.findByText("Something went wrong")).toBeVisible();
    expect(
      screen.queryByTestId(`${view === "table" ? "grid" : "list"}-view`),
    ).not.toBeInTheDocument();
    serve();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId(`${view === "table" ? "grid" : "list"}-view`)).toBeVisible();
  });

  it("shows the table's name, description and visibility", async () => {
    serve();
    renderPage();

    expect(await screen.findByRole("heading", { name: "Orders" })).toBeInTheDocument();
    expect(screen.getByText("Customer orders")).toBeInTheDocument();
    // Who the table is for is marked on its icon, read out by its label.
    expect(screen.getByLabelText("Team")).toBeInTheDocument();
  });

  it("shows the grid view by default, with archived columns filtered out", async () => {
    serve();
    renderPage();

    const grid = await screen.findByTestId("grid-view");
    expect(grid).toHaveAttribute(
      "data-column-ids",
      "c1,c2,__created_at,__updated_at,__created_by,__updated_by",
    );
  });

  it("seeds the grid's sort from the active view, then still honours a header click", async () => {
    // The regression this guards: `effectiveSort` used to read straight from
    // the active view's stored config, so clicking a sortable header updated
    // state nothing downstream ever looked at again - a saved view made
    // every column header a dead click.
    serve();
    arriveAt("viewId=v-table");
    const user = userEvent.setup();
    renderPage();

    const grid = await screen.findByTestId("grid-view");
    expect(grid).toHaveAttribute("data-sort", "c1:desc");

    await user.click(screen.getByRole("button", { name: "resort-by-name" }));

    await waitFor(() =>
      expect(screen.getByTestId("grid-view")).toHaveAttribute("data-sort", "name:desc"),
    );
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/tables/t1/records/query",
        expect.objectContaining({ sort: { by: "name", direction: "desc" } }),
      ),
    );
  });

  it("sorts through the toolbar and saves it with the view's existing presentation", async () => {
    serve();
    arriveAt("viewId=v-table");
    vi.mocked(apiClient.patch).mockResolvedValueOnce({});
    const user = userEvent.setup();
    renderPage();
    const grid = await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("button", { name: /^Sort:/ }));
    await user.click(screen.getByRole("combobox", { name: "Sort by" }));
    await user.click(screen.getByRole("option", { name: "Last updated" }));
    await user.click(screen.getByRole("combobox", { name: "Direction" }));
    await user.click(screen.getByRole("option", { name: "Ascending" }));
    await user.keyboard("{Escape}");
    expect(grid).toHaveAttribute("data-sort", "updated_at:asc");
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/tables/t1/records/query",
        expect.objectContaining({ sort: { by: "updated_at", direction: "asc" } }),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Save view" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-table", {
        config: { ...emptyConfig, sort: { by: "updated_at", direction: "asc" } },
      }),
    );
  });

  it("re-seeds the grid's sort when switching to a different saved view", async () => {
    serve();
    arriveAt("viewId=v-table");
    const user = userEvent.setup();
    renderPage();
    const grid = await screen.findByTestId("grid-view");
    expect(grid).toHaveAttribute("data-sort", "c1:desc");

    // Override it with a header click, then switch away to the unsaved
    // view - the override must not leak into the next view's own sort.
    await user.click(screen.getByRole("button", { name: "resort-by-name" }));
    await waitFor(() => expect(grid).toHaveAttribute("data-sort", "name:desc"));

    await user.click(screen.getByRole("combobox", { name: /select a table view/i }));
    await user.click(screen.getByRole("option", { name: "All records" }));

    await waitFor(() => expect(grid).toHaveAttribute("data-sort", "created_at:asc"));
  });

  it("shows the Columns control and lets an editor open the schema dialog", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: /columns/i }));

    expect(screen.getByRole("dialog", { name: "schema-dialog" })).toBeInTheDocument();
  });

  it("hides the Columns control and the schema dialog entirely for a viewer without can_edit", async () => {
    serve({ tableFixture: table({ can_edit: false }) });
    renderPage();
    await screen.findByTestId("grid-view");

    expect(screen.queryByRole("button", { name: /columns/i })).not.toBeInTheDocument();
    // Absent, not merely unopened - there is no dialog to open at all.
    expect(screen.queryByRole("dialog", { name: "schema-dialog" })).not.toBeInTheDocument();
  });

  it("lets an editor add a record from the header or the empty grid", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    const grid = await screen.findByTestId("grid-view");
    expect(grid).toHaveAttribute("data-can-edit", "true");

    await user.click(screen.getByRole("button", { name: /add record/i }));
    expect(screen.getByRole("dialog", { name: "new-record-dialog" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "close-new-record" }));
    expect(screen.queryByRole("dialog", { name: "new-record-dialog" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "add-from-empty-grid" }));
    expect(screen.getByRole("dialog", { name: "new-record-dialog" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "close-new-record" }));

    // A line that needs more than it holds opens the form with what was typed.
    await user.click(screen.getByRole("button", { name: "add-from-new-line" }));
    expect(screen.getByRole("dialog", { name: "new-record-dialog" })).toHaveAttribute(
      "data-initial",
      JSON.stringify({ name: "Ada" }),
    );
  });

  it("offers a viewer without can_edit no way to add a record", async () => {
    serve({ tableFixture: table({ can_edit: false }) });
    renderPage();
    const grid = await screen.findByTestId("grid-view");

    expect(grid).toHaveAttribute("data-can-edit", "false");
    expect(screen.queryByRole("button", { name: /add record/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "add-from-empty-grid" })).not.toBeInTheDocument();
  });

  describe("narrowing the records", () => {
    const lastQuery = () =>
      vi
        .mocked(apiClient.post)
        .mock.calls.filter(([path]) => path === "/tables/t1/records/query")
        .at(-1)?.[1] as { filters: unknown[]; search: string | null };

    it("sends the search once typing settles, and only the complete conditions", async () => {
      serve();
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");
      expect(screen.getByTestId("filters")).toHaveAttribute("data-column-ids", "c1,c2");

      await user.type(screen.getByPlaceholderText("Search records"), "  ada ");
      await waitFor(() => expect(lastQuery().search).toBe("ada"));

      await user.click(screen.getByRole("button", { name: "set-filters" }));
      await waitFor(() => expect(lastQuery().filters).toEqual([COMPLETE]));
    });

    it("narrows every kanban lane the same way", async () => {
      serve();
      arriveAt("view=kanban&viewId=v-kanban");
      const user = userEvent.setup();
      renderPage();
      const board = await screen.findByTestId("kanban-view");

      await user.click(screen.getByRole("button", { name: "set-filters" }));

      expect(board).toHaveAttribute("data-filters", JSON.stringify([COMPLETE]));
      expect(board).toHaveAttribute("data-search", "null");
    });

    it("offers to save a changed view to whoever manages it, and saves into it", async () => {
      serve();
      arriveAt("viewId=v-table");
      vi.mocked(apiClient.patch).mockResolvedValueOnce({});
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");
      expect(screen.queryByRole("button", { name: "Save view" })).not.toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "set-filters" }));
      await user.click(screen.getByRole("button", { name: "Save view" }));

      await waitFor(() => expect(toast.success).toHaveBeenCalledWith("View saved."));
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-table", {
        config: {
          ...emptyConfig,
          sort: { by: "c1", direction: "desc" },
          filters: [COMPLETE],
          search: null,
        },
      });
    });

    it("saves a changed Kanban grouping into the active view", async () => {
      const fixture = views();
      fixture.items = fixture.items.map((view) => ({
        ...view,
        config: { ...view.config, group_by: null },
      }));
      serve({ viewsFixture: fixture });
      arriveAt("view=kanban&viewId=v-kanban");
      vi.mocked(apiClient.patch).mockResolvedValueOnce({});
      const user = userEvent.setup();
      renderPage();
      expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
      await user.click(screen.getByRole("button", { name: "Save view" }));
      await waitFor(() =>
        expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-kanban", {
          config: { ...emptyConfig, group_by: "c2" },
        }),
      );
    });

    it("says so when saving the view is refused", async () => {
      serve();
      arriveAt("viewId=v-table");
      vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(404, "View not found"));
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "set-filters" }));
      await user.click(screen.getByRole("button", { name: "Save view" }));

      await waitFor(() => expect(toast.error).toHaveBeenCalledWith("View not found"));
    });

    it("offers no save of a view the caller cannot manage", async () => {
      const readOnly = views();
      readOnly.items = readOnly.items.map((view) => ({ ...view, can_manage: false }));
      serve({ viewsFixture: readOnly });
      arriveAt("viewId=v-table");
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "set-filters" }));

      expect(screen.queryByRole("button", { name: "Save view" })).not.toBeInTheDocument();
    });

    it("keeps what the screen is narrowed by in a new view", async () => {
      serve();
      vi.mocked(apiClient.post).mockImplementation((path: string) => {
        if (path === "/tables/t1/records/query")
          return Promise.resolve({ items: [RECORD], has_more: false });
        return Promise.resolve({ ...views().items[1], id: "v-new" });
      });
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "set-filters" }));
      await user.click(screen.getByRole("button", { name: "Views" }));
      await user.click(screen.getByRole("menuitem", { name: "Save as a new view" }));
      await user.type(screen.getByRole("textbox", { name: "View name" }), "Ada's");
      await user.click(screen.getByRole("button", { name: "Save" }));

      await waitFor(() =>
        expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/views", {
          name: "Ada's",
          kind: "table",
          visibility: "private",
          config: { ...emptyConfig, filters: [COMPLETE] },
        }),
      );
    });
  });

  describe("records in and out as CSV", () => {
    it("exports what the screen shows, and says why when it cannot", async () => {
      serve();
      exportRecords
        .mockResolvedValueOnce(undefined)
        .mockRejectedValueOnce(new ApiError(413, "Too many"));
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "More actions" }));
      await user.click(screen.getByRole("menuitem", { name: "Export" }));
      await waitFor(() =>
        expect(exportRecords).toHaveBeenCalledWith("t1", {
          filters: [],
          search: null,
          sort: { by: "created_at", direction: "asc" },
          include_metadata: true,
          columns: ["c1", "c2"],
        }),
      );
      await user.click(screen.getByRole("button", { name: "More actions" }));
      await waitFor(() =>
        expect(screen.getByRole("menuitem", { name: "Export" })).not.toHaveAttribute(
          "data-disabled",
        ),
      );
      await user.click(screen.getByRole("menuitem", { name: "Export" }));
      await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Too many"));
    });

    it("offers the import to an editor only", async () => {
      serve();
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "More actions" }));
      await user.click(screen.getByRole("menuitem", { name: "Import" }));
      expect(screen.getByRole("dialog", { name: "import-dialog" })).toBeInTheDocument();
    });

    it("hides the import from a reader, who can still export", async () => {
      serve({ tableFixture: table({ can_edit: false }) });
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: "Import" })).not.toBeInTheDocument();
      expect(screen.getByRole("menuitem", { name: "Export" })).toBeInTheDocument();
    });
  });

  describe("a large table", () => {
    it("says how many records match", async () => {
      serve();
      renderPage();

      // The count rides the view picker, beside the view's name.
      const picker = await screen.findByRole("combobox", { name: /select a table view/i });
      await waitFor(() => expect(picker).toHaveTextContent("All records1"));
      const counted = vi
        .mocked(apiClient.post)
        .mock.calls.find(([path]) => path === "/tables/t1/records/count");
      expect(counted?.[1]).toEqual({ filters: [], search: null });
    });

    it("says when more match than the service counts", async () => {
      serve();
      const fallback = vi.mocked(apiClient.post).getMockImplementation()!;
      vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) =>
        path === "/tables/t1/records/count"
          ? Promise.resolve({ count: 100000, capped: true })
          : fallback(path, body),
      );
      renderPage();

      const picker = await screen.findByRole("combobox", { name: /select a table view/i });
      await waitFor(() => expect(picker).toHaveTextContent("100,000+"));
    });

    it("loads the next hundred records as the grid nears its end, then stops at the last", async () => {
      serve();
      const bodies: { skip: number }[] = [];
      let releaseSecond!: () => void;
      vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) => {
        if (path === "/tables/t1/records/count")
          return Promise.resolve({ count: 2, capped: false });
        const { skip } = body as { skip: number };
        bodies.push({ skip });
        if (skip === 0)
          return Promise.resolve({ items: [RECORD], skip, limit: 100, has_more: true });
        return new Promise((resolve) => {
          releaseSecond = () =>
            resolve({ items: [{ ...RECORD, id: "r2" }], skip, limit: 100, has_more: false });
        });
      });
      const user = userEvent.setup();
      renderPage();
      const grid = await screen.findByTestId("grid-view");
      await waitFor(() => expect(grid).toHaveAttribute("data-record-count", "1"));

      await user.click(screen.getByRole("button", { name: "scroll-to-end" }));
      expect(await screen.findByText("Loading more records…")).toBeInTheDocument();
      // A second nudge while a page is loading asks for nothing more.
      await user.click(screen.getByRole("button", { name: "scroll-to-end" }));
      act(() => releaseSecond());

      await waitFor(() => expect(grid).toHaveAttribute("data-record-count", "2"));
      await user.click(screen.getByRole("button", { name: "scroll-to-end" }));
      expect(bodies.map((body) => body.skip)).toEqual([0, 100]);
    });

    it("says where scrolling ends when the service can skip no further", async () => {
      serve();
      vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) => {
        if (path === "/tables/t1/records/count")
          return Promise.resolve({ count: 100000, capped: true });
        const { skip } = body as { skip: number };
        return Promise.resolve({ items: [RECORD], skip: 10_000, limit: 100, has_more: skip >= 0 });
      });
      renderPage();

      expect(
        await screen.findByText(
          "The grid scrolls through the first 10,000 records. Filter or search to reach the rest.",
        ),
      ).toBeInTheDocument();
    });
  });

  describe("managing columns from the grid", () => {
    const savedWith = () =>
      vi.mocked(apiClient.put).mock.calls.at(-1)?.[1] as {
        expected_version: number;
        columns: { id?: string; label: string; archived?: boolean }[];
      };

    it("offers a task board's member hiding columns but no change to the board", async () => {
      serve({ tableFixture: table({ can_manage: false }) });
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      expect(screen.getByRole("button", { name: "hide-c1" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "rename-c1" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "archive-c1" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "add-column" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /columns/i })).not.toBeInTheDocument();
      expect(screen.getByRole("button", { name: /add record/i })).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "View settings" }));
      expect(screen.queryByRole("button", { name: "Set as default" })).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "View settings" }));
      await user.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: "Archive table" })).not.toBeInTheDocument();
    });

    it("offers a reader no column actions", async () => {
      serve({ tableFixture: table({ can_edit: false }) });
      renderPage();
      await screen.findByTestId("grid-view");

      expect(screen.queryByRole("button", { name: "rename-c1" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "add-column" })).not.toBeInTheDocument();
    });

    it("renames a column as one schema version of every column", async () => {
      serve();
      vi.mocked(apiClient.put).mockResolvedValueOnce(table());
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "rename-c1" }));
      const name = screen.getByLabelText("Name");
      await user.clear(name);
      await user.type(name, "Client");
      await user.click(screen.getByRole("button", { name: "Save" }));

      await waitFor(() => expect(apiClient.put).toHaveBeenCalled());
      expect(savedWith().expected_version).toBe(1);
      expect(savedWith().columns.map((column) => [column.id, column.label])).toEqual([
        ["c1", "Client"],
        ["c2", "Status"],
        ["c3", "Retired"],
      ]);
      await waitFor(() => expect(screen.queryByLabelText("Name")).not.toBeInTheDocument());
    });

    it("archives a column after asking, and says why when it is refused", async () => {
      serve();
      vi.mocked(apiClient.put).mockRejectedValueOnce(
        new ApiError(409, "The view Open orders filters on this column"),
      );
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "archive-c2" }));
      expect(screen.getByText("Archive Status?")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Archive column" }));

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("The view Open orders filters on this column"),
      );
      expect(savedWith().columns.find((column) => column.id === "c2")?.archived).toBe(true);

      vi.mocked(apiClient.put).mockResolvedValueOnce(table());
      await user.click(screen.getByRole("button", { name: "Archive column" }));
      await waitFor(() => expect(screen.queryByText("Archive Status?")).not.toBeInTheDocument());
      await user.click(screen.getByRole("button", { name: "archive-c1" }));
      await user.click(screen.getByRole("button", { name: "Cancel" }));
      expect(screen.queryByText("Archive Customer?")).not.toBeInTheDocument();
    });

    it("lists what still uses a column in the archive dialog, not in a toast", async () => {
      serve();
      vi.mocked(apiClient.put).mockRejectedValueOnce(
        new ApiError(409, "Other resources depend on this and must be changed first", {
          error: {
            code: "SCHEMA_DEPENDENCY",
            message: "Other resources depend on this and must be changed first",
            details: {
              dependents: [
                { kind: "workflow", id: "w1", name: "Nightly sync" },
                { kind: "table_view", id: "v1", name: "Open orders" },
              ],
            },
          },
        }),
      );
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "archive-c2" }));
      await user.click(screen.getByRole("button", { name: "Archive column" }));

      expect(await screen.findByRole("link", { name: "Nightly sync" })).toHaveAttribute(
        "href",
        "/workflows/w1",
      );
      expect(screen.getByText("Open orders")).toBeInTheDocument();
      expect(toast.error).not.toHaveBeenCalled();

      // Reopened on another column, the last column's refusal is gone.
      await user.click(screen.getByRole("button", { name: "Cancel" }));
      await user.click(screen.getByRole("button", { name: "archive-c1" }));
      expect(screen.getByText("Archive Customer?")).toBeInTheDocument();
      expect(screen.queryByText("Nightly sync")).not.toBeInTheDocument();
    });

    it("hides a column on this screen, shows it back, and adds one that shows", async () => {
      serve();
      const withRegion = table();
      withRegion.columns = [
        ...withRegion.columns,
        { ...withRegion.columns[0]!, id: "c4", label: "Region" },
      ];
      vi.mocked(apiClient.put).mockResolvedValueOnce(withRegion);
      const user = userEvent.setup();
      renderPage();
      const grid = await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "hide-c2" }));
      expect(grid).toHaveAttribute(
        "data-column-ids",
        "c1,__created_at,__updated_at,__created_by,__updated_by",
      );
      await user.click(screen.getByRole("button", { name: "1 hidden" }));
      await user.click(screen.getByRole("button", { name: "Status" }));
      expect(grid).toHaveAttribute(
        "data-column-ids",
        "c1,c2,__created_at,__updated_at,__created_by,__updated_by",
      );

      await user.click(screen.getByRole("button", { name: "hide-c2" }));
      await user.click(screen.getByRole("button", { name: "hide-c1" }));
      expect(grid).toHaveAttribute(
        "data-column-ids",
        "__created_at,__updated_at,__created_by,__updated_by",
      );
      await user.click(screen.getByRole("button", { name: "add-column" }));
      await user.type(screen.getByLabelText("Name"), "Region");
      // The table read again after the save has the new column.
      serve({ tableFixture: withRegion });
      await user.click(screen.getByRole("button", { name: "Add column" }));

      await waitFor(() =>
        expect(grid).toHaveAttribute(
          "data-column-ids",
          "c4,__created_at,__updated_at,__created_by,__updated_by",
        ),
      );
      expect(savedWith().columns.at(-1)).toEqual({
        label: "Region",
        type: "text",
        nullable: true,
        options: [],
      });
      await user.click(screen.getByRole("button", { name: "2 hidden" }));
      await user.click(screen.getByRole("button", { name: "Show all columns" }));
      expect(grid).toHaveAttribute(
        "data-column-ids",
        "c1,c2,c4,__created_at,__updated_at,__created_by,__updated_by",
      );
    });

    it("adds a column to a screen that shows every one without narrowing it", async () => {
      serve();
      vi.mocked(apiClient.put).mockResolvedValueOnce(table());
      const user = userEvent.setup();
      renderPage();
      const grid = await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "add-column" }));
      await user.type(screen.getByLabelText("Name"), "Region");
      await user.click(screen.getByRole("button", { name: "Add column" }));

      await waitFor(() => expect(apiClient.put).toHaveBeenCalled());
      expect(grid).toHaveAttribute(
        "data-column-ids",
        "c1,c2,__created_at,__updated_at,__created_by,__updated_by",
      );
    });
  });

  it("opens the sharing panel scoped to this table, with can_edit as can_manage", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.click(screen.getByRole("menuitem", { name: /share/i }));

    const panel = screen.getByTestId("sharing-panel");
    expect(panel).toHaveAttribute("data-resource", "table:t1");
    expect(panel).toHaveAttribute("data-can-manage", "true");
  });

  it("opens the table's triggers in a sheet, with every column and can_edit, and closes it", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: /triggers/i }));

    const panel = screen.getByTestId("triggers-panel");
    expect(panel).toHaveAttribute("data-table", "t1");
    expect(panel).toHaveAttribute("data-can-edit", "true");
    expect(
      screen.getByRole("heading", { name: "When a record is added, changed or deleted" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /close/i }));
    expect(screen.queryByTestId("triggers-panel")).not.toBeInTheDocument();
  });

  it("switches to the list view and writes the tab to the URL", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("tab", { name: "List" }));

    expect(await screen.findByTestId("list-view")).toBeInTheDocument();
    expect(new URL(window.location.href).searchParams.get("view")).toBe("list");
  });

  it("uses the only grouping column without asking the user to pick it", async () => {
    serve({ viewsFixture: views({ items: [] }) });
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
    expect(screen.queryByRole("combobox", { name: "Group by" })).not.toBeInTheDocument();
  });

  it("asks which column makes the lanes when several columns can group records", async () => {
    const fixture = table();
    const status = fixture.columns.find((column) => column.type === "single_select")!;
    const saved = views({ items: [] });
    serve({
      viewsFixture: saved,
      tableFixture: {
        ...fixture,
        columns: [...fixture.columns, { ...status, id: "c3", label: "Priority" }],
      },
    });
    const post = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path, body) => {
      if (path !== "/tables/t1/views") return post(path, body);
      const input = body as TableViewCreate;
      const created = {
        ...views().items[0]!,
        ...input,
        id: "v-created",
        config: { ...emptyConfig, ...input.config },
      };
      saved.items.push(created);
      return Promise.resolve(created);
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(await screen.findByText("Which column makes the lanes?")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "Group by" }));
    await user.click(screen.getByRole("option", { name: "Status" }));
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
  });

  it("says a board needs a single-select column when the table has none", async () => {
    const plain = table();
    serve({
      viewsFixture: views({ items: [] }),
      tableFixture: {
        ...plain,
        columns: plain.columns.filter((column) => column.type !== "single_select"),
      },
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(await screen.findByText(/This table has none yet/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Add a column" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("opens the saved default Kanban without a URL override", async () => {
    serve({ tableFixture: table({ default_view_id: "v-kanban" }) });
    renderPage();
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    expect(screen.getByRole("button", { name: "Default view" })).toBeDisabled();
    // A board's rows, limits and sum are set beside its grouping.
    expect(screen.getByTestId("kanban-settings")).toHaveAttribute("data-config", "{}");
  });

  it("uses the default Kanban for an explicit format URL, including after reload", async () => {
    serve({ tableFixture: table({ default_view_id: "v-kanban" }) });
    arriveAt("view=kanban");
    const page = renderPage();
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
    await userEvent.click(screen.getByRole("combobox", { name: "Select a kanban view" }));
    await userEvent.click(screen.getByRole("option", { name: "All records" }));
    expect(screen.getByRole("combobox", { name: "Select a kanban view" })).toHaveTextContent(
      "All records",
    );
    await userEvent.click(screen.getByRole("tab", { name: "List" }));
    await screen.findByTestId("list-view");
    await userEvent.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(screen.getByRole("combobox", { name: "Select a kanban view" })).toHaveTextContent(
      "All records",
    );
    const query = window.location.search.slice(1);
    expect(new URLSearchParams(query).get("viewId")).toBe("all");
    page.unmount();
    arriveAt(query);
    renderPage();
    expect(await screen.findByRole("combobox", { name: "Select a kanban view" })).toHaveTextContent(
      "All records",
    );
  });

  it("restores Kanban through the phone format selector without changing its saved view", async () => {
    serve({ tableFixture: table({ default_view_id: "v-kanban" }) });
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("combobox", { name: "Format" }));
    await userEvent.click(screen.getByRole("option", { name: "List" }));
    await screen.findByTestId("list-view");
    await userEvent.click(screen.getByRole("combobox", { name: "Format" }));
    await userEvent.click(screen.getByRole("option", { name: "Kanban" }));
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it.each(["List", "Table"])(
    "restores the default Kanban after switching to %s",
    async (format) => {
      const extra = { ...table().columns[1]!, id: "c4", label: "Priority" };
      serve({
        tableFixture: table({ default_view_id: "v-kanban", columns: [...table().columns, extra] }),
      });
      await act(async () => {
        renderPage();
      });
      expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
      await userEvent.click(screen.getByRole("tab", { name: format }));
      await userEvent.click(screen.getByRole("tab", { name: "Kanban" }));
      expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
      expect(apiClient.patch).not.toHaveBeenCalled();
    },
  );

  it("restores each format's selected saved view instead of losing Kanban grouping", async () => {
    const fixture = views();
    fixture.items.push({
      ...fixture.items[1]!,
      id: "v-list",
      kind: "list",
      name: "List by customer",
    });
    const extra = { ...table().columns[1]!, id: "c4", label: "Priority" };
    serve({ tableFixture: table({ columns: [...table().columns, extra] }), viewsFixture: fixture });
    arriveAt("view=kanban&viewId=v-kanban");
    await act(async () => {
      renderPage();
    });
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("tab", { name: "List" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Select a list view" }));
    await userEvent.click(screen.getByRole("option", { name: "List by customer" }));
    await userEvent.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
    expect(new URLSearchParams(window.location.search).get("viewId")).toBe("v-kanban");
    await userEvent.click(screen.getByRole("tab", { name: "List" }));
    expect(screen.getByRole("combobox", { name: "Select a list view" })).toHaveTextContent(
      "List by customer",
    );
    expect(new URLSearchParams(window.location.search).get("viewId")).toBe("v-list");
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("remembers a nondefault Kanban when the saved-view picker switches formats directly", async () => {
    const fixture = views();
    fixture.items.push({ ...fixture.items[0]!, id: "v-other", name: "Other board" });
    serve({ tableFixture: table({ default_view_id: "v-kanban" }), viewsFixture: fixture });
    arriveAt("view=kanban&viewId=v-other");
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("combobox", { name: "Select a kanban view" }));
    await userEvent.click(screen.getByRole("option", { name: "By customer" }));
    await screen.findByTestId("grid-view");
    await userEvent.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(await screen.findByRole("combobox", { name: "Select a kanban view" })).toHaveTextContent(
      "Other board",
    );
    expect(new URLSearchParams(window.location.search).get("viewId")).toBe("v-other");
  });

  it("sets the current Kanban and its grouping as the default", async () => {
    serve();
    arriveAt("view=kanban&viewId=v-kanban");
    vi.mocked(apiClient.patch).mockImplementation((path) =>
      Promise.resolve(path.endsWith("/v-kanban") ? views().items[0] : table()),
    );
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    await userEvent.click(screen.getByRole("button", { name: "Set as default" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1", {
        default_view_id: "v-kanban",
      }),
    );
    expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-kanban", {
      visibility: "shared",
      config: expect.objectContaining({ group_by: "c2" }),
    });
  });

  it("saves a grouping change and restores it after reopening the saved board", async () => {
    const fixture = views();
    const board = fixture.items[0]!;
    const extra = { ...table().columns[1]!, id: "c4", label: "Priority" };
    const tableFixture = table({ columns: [...table().columns, extra] });
    serve({ tableFixture, viewsFixture: fixture });
    arriveAt("view=kanban&viewId=v-kanban");
    vi.mocked(apiClient.patch).mockImplementation((_path, body) => {
      Object.assign(board, body);
      return Promise.resolve(board);
    });
    const page = renderPage();
    await screen.findByTestId("kanban-view");
    // Grouping lives in View settings, not as a second control on the toolbar.
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    const grouping = screen.getByRole("combobox", { name: "Group by" });
    expect(grouping.closest("[data-table-view-toolbar]")).toBeNull();
    expect(grouping.closest("[data-table-view-content]")).toBeNull();
    await userEvent.click(grouping);
    await userEvent.click(screen.getByRole("option", { name: "Priority" }));
    await waitFor(() =>
      expect(screen.getByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4"),
    );
    expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-kanban", {
      config: { ...emptyConfig, group_by: "c4" },
    });
    page.unmount();
    renderPage();
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4");
  });

  it("holds a grouping change as the board's config while it saves", async () => {
    // #3959 review: grouping wrote its own full config beside the settings queue,
    // so a setting changed meanwhile was built on, and saved, the old grouping.
    const fixture = views();
    const board = fixture.items[0]!;
    const extra = { ...table().columns[1]!, id: "c4", label: "Priority" };
    serve({ tableFixture: table({ columns: [...table().columns, extra] }), viewsFixture: fixture });
    arriveAt("view=kanban&viewId=v-kanban");
    let release: () => void = () => undefined;
    vi.mocked(apiClient.patch).mockImplementation(
      (_path, body) =>
        new Promise((resolve) => {
          release = () => resolve(Object.assign(board, body));
        }),
    );
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Group by" }));
    await userEvent.click(screen.getByRole("option", { name: "Priority" }));

    // Still saving, and already what any other setting is built on.
    await waitFor(() =>
      expect(screen.getByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4"),
    );
    release();
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalledTimes(1));
  });

  it("creates a private saved Kanban for a grouping picked without an active view", async () => {
    const fixture = views({ items: [], total: 0 });
    serve({
      tableFixture: table({
        columns: [
          ...table().columns,
          {
            ...table().columns[1]!,
            id: "c4",
            label: "Priority",
          },
        ],
      }),
      viewsFixture: fixture,
    });
    const post = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path, body) => {
      if (path !== "/tables/t1/views") return post(path, body);
      const input = body as TableViewCreate;
      const created = {
        ...views().items[0]!,
        ...input,
        id: "v-created",
        config: { ...emptyConfig, ...input.config },
      };
      fixture.items.push(created);
      return Promise.resolve(created);
    });
    arriveAt("view=kanban");
    const page = renderPage();
    // No board yet: the page asks which column makes the lanes.
    await userEvent.click(await screen.findByRole("combobox", { name: "Group by" }));
    await userEvent.click(screen.getByRole("option", { name: "Priority" }));
    await waitFor(() =>
      expect(screen.getByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4"),
    );
    expect(apiClient.post).toHaveBeenCalledWith(
      "/tables/t1/views",
      expect.objectContaining({
        kind: "kanban",
        visibility: "private",
        config: expect.objectContaining({ group_by: "c4" }),
      }),
    );
    const query = window.location.search.slice(1);
    expect(new URLSearchParams(query).get("viewId")).toBe("v-created");
    page.unmount();
    arriveAt(query);
    renderPage();
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4");
  });

  it("lets a reader change grouping temporarily without writing a view or default", async () => {
    serve({
      tableFixture: table({
        can_edit: false,
        columns: [
          ...table().columns,
          {
            ...table().columns[1]!,
            id: "c4",
            label: "Priority",
          },
        ],
      }),
    });
    arriveAt("view=kanban&viewId=v-kanban");
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Group by" }));
    await userEvent.click(screen.getByRole("option", { name: "Priority" }));
    expect(screen.getByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4");
    await userEvent.click(screen.getByRole("tab", { name: "List" }));
    await screen.findByTestId("list-view");
    await userEvent.click(screen.getByRole("tab", { name: "Kanban" }));
    expect(await screen.findByTestId("kanban-view")).toHaveAttribute("data-group-by", "c4");
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Set as default" })).not.toBeInTheDocument();
  });

  it("keeps the previous grouping when saving is refused", async () => {
    serve({
      tableFixture: table({
        columns: [
          ...table().columns,
          {
            ...table().columns[1]!,
            id: "c4",
            label: "Priority",
          },
        ],
      }),
    });
    arriveAt("view=kanban&viewId=v-kanban");
    vi.mocked(apiClient.patch).mockRejectedValue(new Error("refused"));
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Group by" }));
    await userEvent.click(screen.getByRole("option", { name: "Priority" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByTestId("kanban-view")).toHaveAttribute("data-group-by", "c2");
  });

  it("does not reuse a saved Kanban when setting the Table format as default", async () => {
    serve();
    arriveAt("view=kanban&viewId=v-kanban");
    const post = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path, body) =>
      path === "/tables/t1/views"
        ? Promise.resolve({ ...views().items[1]!, id: "v-default-table" })
        : post(path, body),
    );
    vi.mocked(apiClient.patch).mockResolvedValue(table());
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("tab", { name: "Table" }));
    await screen.findByTestId("grid-view");
    // The old Kanban remains in the URL, but belongs to another format.
    expect(screen.getByRole("combobox", { name: "Select a table view" })).toHaveTextContent(
      "All records",
    );
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    await userEvent.click(screen.getByRole("button", { name: "Set as default" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1", {
        default_view_id: "v-default-table",
      }),
    );
    expect(apiClient.post).toHaveBeenCalledWith(
      "/tables/t1/views",
      expect.objectContaining({
        kind: "table",
        visibility: "shared",
        config: expect.objectContaining({ group_by: null }),
      }),
    );
  });

  it("keeps a Kanban view's own settings when it becomes the default", async () => {
    // #3959 review: the default used to be written from the on-screen display alone.
    const kanban = { column_limits: { o1: 3 } };
    const fixture = views();
    fixture.items[0] = { ...fixture.items[0]!, config: { ...emptyConfig, group_by: "c2", kanban } };
    serve({ viewsFixture: fixture });
    arriveAt("view=kanban&viewId=v-kanban");
    vi.mocked(apiClient.patch).mockImplementation((path: string) =>
      Promise.resolve(path === "/tables/t1" ? table() : fixture.items[0]),
    );
    renderPage();
    await screen.findByTestId("kanban-view");
    await userEvent.click(screen.getByRole("button", { name: "View settings" }));
    await userEvent.click(screen.getByRole("button", { name: "Set as default" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(
        "/tables/t1/views/v-kanban",
        expect.objectContaining({ config: expect.objectContaining({ kanban }) }),
      ),
    );
  });

  it("draws the kanban board once a grouped view is active, passing its grouping column through", async () => {
    serve();
    arriveAt("view=kanban&viewId=v-kanban");
    renderPage();

    const kanban = await screen.findByTestId("kanban-view");
    expect(kanban).toHaveAttribute("data-group-by", "c2");
  });

  it("resets the list to its first page when switching to a different saved view, even after advancing past it", async () => {
    // The regression this guards: `page` used to carry over unchanged across a
    // view switch, so a page advanced under one view became the offset for the
    // next view's own (possibly much shorter) result - rendering the
    // empty-record state even though matching records exist on page zero.
    vi.mocked(apiClient.get).mockImplementation((path: string) => {
      if (path === "/tables/t1") return Promise.resolve(table());
      if (path === "/tables/t1/views") return Promise.resolve(views());
      if (path === "/tables/t1/imports") return Promise.resolve(NO_IMPORTS);
      return Promise.resolve({ items: [], total: 0 });
    });
    const queryBodies: { skip?: number }[] = [];
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) => {
      if (path === "/tables/t1/records/query") {
        queryBodies.push(body as { skip?: number });
        return Promise.resolve({ items: [RECORD], has_more: true });
      }
      return Promise.resolve({});
    });
    arriveAt("view=list");
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("list-view");

    await user.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(queryBodies.some((body) => body.skip === PAGE_SIZE)).toBe(true));

    await user.click(screen.getByRole("combobox", { name: /select a list view/i }));
    await user.click(screen.getByRole("option", { name: "By customer" }));

    await waitFor(() => expect(queryBodies[queryBodies.length - 1]?.skip).toBe(0));
  });

  it("opens the record sheet from a grid row and advances it with each update", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "open-record-from-grid" }));
    const sheet = screen.getByRole("dialog", { name: "record-sheet" });
    expect(sheet).toHaveAttribute("data-record-id", "r1");
    expect(sheet).toHaveAttribute("data-revision", "1");

    act(() => sheetProps?.onRecordUpdated({ ...RECORD, revision: 2 }));

    expect(screen.getByRole("dialog", { name: "record-sheet" })).toHaveAttribute(
      "data-revision",
      "2",
    );
  });

  it("keeps a closed record sheet closed when a commit lands after the close", async () => {
    // A field committed on the blur the closing click caused answers one round
    // trip later; storing that answer as "the open record" reopened the sheet.
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("button", { name: "open-record-from-grid" }));

    act(() => sheetProps?.onOpenChange(false));
    act(() => sheetProps?.onRecordUpdated({ ...RECORD, revision: 2 }));

    expect(screen.queryByRole("dialog", { name: "record-sheet" })).not.toBeInTheDocument();
  });

  it("does not step the open record back to an older revision answered late", async () => {
    // A reload read before a write landed can answer after it; taking its
    // older record put the value just written back to the one before.
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("button", { name: "open-record-from-grid" }));

    act(() => sheetProps?.onRecordUpdated({ ...RECORD, revision: 3 }));
    act(() => sheetProps?.onRecordUpdated({ ...RECORD, revision: 2 }));

    expect(screen.getByRole("dialog", { name: "record-sheet" })).toHaveAttribute(
      "data-revision",
      "3",
    );
  });

  it("does not swap the open record for a different one's late update", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("button", { name: "open-record-from-grid" }));

    act(() => sheetProps?.onRecordUpdated({ ...RECORD, id: "r2", revision: 7 }));

    const sheet = screen.getByRole("dialog", { name: "record-sheet" });
    expect(sheet).toHaveAttribute("data-record-id", "r1");
    expect(sheet).toHaveAttribute("data-revision", "1");
  });

  it("keeps a view selected when deleting it is refused, and deselects it once a delete lands", async () => {
    serve();
    arriveAt("viewId=v-table");
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new ApiError(404, "View not found"));
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");

    async function deleteActive() {
      await user.click(screen.getByRole("button", { name: "Views" }));
      await user.click(screen.getByRole("menuitem", { name: /^delete$/i }));
      const confirm = screen.getByRole("dialog");
      await user.click(within(confirm).getByRole("button", { name: /^delete$/i }));
    }

    await deleteActive();
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("View not found"));
    expect(new URL(window.location.href).searchParams.get("viewId")).toBe("v-table");
    expect(screen.getByRole("combobox", { name: /select a table view/i })).toHaveTextContent(
      "By customer",
    );

    vi.mocked(apiClient.delete).mockResolvedValueOnce(undefined);
    await deleteActive();
    await waitFor(() =>
      expect(new URL(window.location.href).searchParams.get("viewId")).toBeNull(),
    );
  });

  it("holds the list's pager while the next page is still loading", async () => {
    // The previous page stands in as placeholder data while the next one
    // loads; its `has_more` kept "Next" enabled, so a double click skipped a
    // page and could land past the end.
    serve();
    let releaseSecondPage!: () => void;
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) => {
      if (path !== "/tables/t1/records/query") return Promise.resolve({});
      if ((body as { skip: number }).skip === 0)
        return Promise.resolve({ items: [RECORD], has_more: true });
      return new Promise((resolve) => {
        releaseSecondPage = () => resolve({ items: [RECORD], has_more: true });
      });
    });
    arriveAt("view=list");
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("list-view");
    await waitFor(() => expect(screen.getByRole("button", { name: "Next page" })).toBeEnabled());

    await user.click(screen.getByRole("button", { name: "Next page" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled());
    act(() => releaseSecondPage());
    await waitFor(() => expect(screen.getByRole("button", { name: "Next page" })).toBeEnabled());
  });

  it("refetches the table when the sharing dialog closes, so its visibility badge is current", async () => {
    serve();
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.click(screen.getByRole("menuitem", { name: /share/i }));
    vi.mocked(apiClient.get).mockClear();

    await user.keyboard("{Escape}");

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/tables/t1"));
  });

  describe("renaming the table", () => {
    it("renames from the title and shows the new name in the header", async () => {
      serve();
      vi.mocked(apiClient.patch).mockImplementation((path: string) => {
        if (path !== "/tables/t1") return Promise.resolve({});
        // What the table reads as once the rename has landed.
        serve({ tableFixture: table({ name: "Invoices" }) });
        return Promise.resolve(table({ name: "Invoices" }));
      });
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "Orders", description: "Rename" }));
      const field = screen.getByRole("textbox", { name: "Rename Orders" });
      await user.clear(field);
      await user.type(field, "Invoices{Enter}");

      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1", { name: "Invoices" });
      expect(await screen.findByRole("heading", { name: "Invoices" })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Tables" })).toBeInTheDocument();
      expect(screen.getByText("Invoices", { selector: "[aria-current=page]" })).toBeVisible();
    });

    it("opens the title as a field from More actions, focused", async () => {
      serve();
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "More actions" }));
      await user.click(screen.getByRole("menuitem", { name: "Rename" }));

      expect(await screen.findByRole("textbox", { name: "Rename Orders" })).toHaveFocus();
    });

    it("shows the server's refusal under the field and keeps the attempt", async () => {
      serve();
      vi.mocked(apiClient.patch).mockRejectedValue(
        new ApiError(409, "A table named 'Invoices' already exists. Choose a different name."),
      );
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "Orders", description: "Rename" }));
      const field = screen.getByRole("textbox", { name: "Rename Orders" });
      await user.clear(field);
      await user.type(field, "Invoices{Enter}");

      expect(await screen.findByText(/already exists\. Choose a different name/)).toBeVisible();
      expect(field).toHaveValue("Invoices");
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("offers no rename to a reader who may not change the table", async () => {
      serve({ tableFixture: table({ can_manage: false }) });
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      expect(screen.getByRole("heading", { name: "Orders" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Orders" })).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: "Rename" })).not.toBeInTheDocument();
    });
  });

  describe("archiving and restoring the table", () => {
    const ARCHIVED = { archived_at: "2026-10-01T09:00:00Z", can_edit: false };

    /** Answer the archive action with `answer`, every other write as `serve` does. */
    function archiveAnswers(answer: () => Promise<unknown>) {
      const served = vi.mocked(apiClient.post).getMockImplementation();
      vi.mocked(apiClient.post).mockImplementation((path: string, ...rest: unknown[]) =>
        path === "/tables/t1/archive" ? answer() : served!(path, ...rest),
      );
    }

    async function openArchiveDialog() {
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");
      await user.click(screen.getByRole("button", { name: "More actions" }));
      await user.click(screen.getByRole("menuitem", { name: "Archive table" }));
      return { user, dialog: screen.getByRole("dialog", { name: "Archive Orders?" }) };
    }

    it("offers no archive to a reader without can_edit", async () => {
      serve({ tableFixture: table({ can_edit: false }) });
      const user = userEvent.setup();
      renderPage();
      await screen.findByTestId("grid-view");

      await user.click(screen.getByRole("button", { name: "More actions" }));

      expect(screen.getByRole("menuitem", { name: "Export" })).toBeInTheDocument();
      expect(screen.queryByRole("menuitem", { name: "Archive table" })).not.toBeInTheDocument();
    });

    it("says what archiving does, archives on confirm and then shows the table archived", async () => {
      serve();
      const { user, dialog } = await openArchiveDialog();
      expect(dialog).toHaveTextContent(/records stay readable, but nobody can change them/);
      expect(dialog).toHaveTextContent(/You can restore it from this page/);
      expect(apiClient.post).not.toHaveBeenCalledWith("/tables/t1/archive");
      // What the table reads as once the archive has landed.
      serve({ tableFixture: table({ ...ARCHIVED, can_restore: true }) });

      await user.click(within(dialog).getByRole("button", { name: "Archive table" }));

      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/archive");
      expect(await screen.findByText(/^Archived on/)).toBeInTheDocument();
      expect(screen.queryByRole("dialog", { name: "Archive Orders?" })).not.toBeInTheDocument();
      expect(toast.success).toHaveBeenCalledWith("Table archived");
    });

    it("names what still uses the table when the archive is refused for it", async () => {
      serve();
      archiveAnswers(() =>
        Promise.reject(
          new ApiError(409, "Other resources depend on this and must be changed first", {
            error: {
              code: "SCHEMA_DEPENDENCY",
              message: "Other resources depend on this and must be changed first",
              details: { dependents: [{ kind: "workflow", id: "w1", name: "Sync orders" }] },
            },
          }),
        ),
      );
      const { user, dialog } = await openArchiveDialog();

      await user.click(within(dialog).getByRole("button", { name: "Archive table" }));

      expect(await within(dialog).findByRole("link", { name: "Sync orders" })).toHaveAttribute(
        "href",
        "/workflows/w1",
      );
      expect(dialog).toHaveTextContent("Still used by these - change them first:");
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("shows any other refusal in the dialog, and not the last one when it reopens", async () => {
      serve();
      archiveAnswers(() => Promise.reject(new ApiError(404, "Table not found")));
      const { user, dialog } = await openArchiveDialog();

      await user.click(within(dialog).getByRole("button", { name: "Archive table" }));
      expect(await within(dialog).findByRole("alert")).toHaveTextContent("Table not found");
      await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
      await user.click(screen.getByRole("button", { name: "More actions" }));
      await user.click(screen.getByRole("menuitem", { name: "Archive table" }));

      expect(
        within(screen.getByRole("dialog", { name: "Archive Orders?" })).queryByRole("alert"),
      ).not.toBeInTheDocument();
    });

    it("marks an archived table and restores it for whoever may", async () => {
      serve({ tableFixture: table({ ...ARCHIVED, can_restore: true }) });
      const user = userEvent.setup();
      renderPage();

      expect(await screen.findByText(/^Archived on/)).toBeInTheDocument();
      expect(screen.getByText(/Restore the table to change them again/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /add record/i })).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "View settings" }));
      expect(screen.queryByRole("button", { name: "Set as default" })).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "View settings" }));
      await user.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: "Archive table" })).not.toBeInTheDocument();
      await user.keyboard("{Escape}");

      // The refetch after the restore answers with the live table.
      serve({ tableFixture: table() });
      await user.click(screen.getByRole("button", { name: "Restore" }));

      await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/unarchive"));
      await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Table restored"));
      await waitFor(() => expect(screen.queryByText(/^Archived on/)).not.toBeInTheDocument());
      expect(await screen.findByRole("button", { name: /add record/i })).toBeInTheDocument();
    });

    it("tells a reader the table is archived without offering to restore it", async () => {
      serve({ tableFixture: table({ ...ARCHIVED, can_restore: false }) });
      renderPage();

      expect(await screen.findByText(/^Archived on/)).toBeInTheDocument();
      expect(screen.getByText(/Someone who may edit the table can restore it/)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Restore" })).not.toBeInTheDocument();
    });
  });

  it("opens the schema editor without the last save's refusal", async () => {
    serve();
    vi.mocked(apiClient.put).mockRejectedValueOnce(new ApiError(409, "Schema changed"));
    const user = userEvent.setup();
    await act(async () => {
      renderPage();
    });
    await screen.findByTestId("grid-view");
    await user.click(screen.getByRole("button", { name: /columns/i }));
    await user.click(screen.getByRole("button", { name: "save-schema" }));
    await waitFor(() =>
      expect(screen.getByRole("dialog", { name: "schema-dialog" })).toHaveAttribute(
        "data-error",
        "shown",
      ),
    );

    await user.click(screen.getByRole("button", { name: "close-schema" }));
    await user.click(screen.getByRole("button", { name: /columns/i }));

    expect(screen.getByRole("dialog", { name: "schema-dialog" })).toHaveAttribute(
      "data-error",
      "none",
    );
  });
});

it.each(["url", "default"])(
  "does not substitute unfiltered records after a failed %s saved-view read",
  async (source) => {
    if (source === "url") arriveAt("viewId=v-table");
    const fixtures = {
      tableFixture: table(source === "default" ? { default_view_id: "v-table" } : {}),
      viewsFixture: views({
        items: views().items.map((view) =>
          view.id === "v-table"
            ? { ...view, config: { ...view.config, filters: [COMPLETE] } }
            : view,
        ),
      }),
    };
    serve(fixtures);
    const read = vi.mocked(apiClient.get).getMockImplementation();
    if (!read) throw new Error("Expected the table fixture server");
    const pending = Promise.withResolvers<TableViewList>();
    vi.mocked(apiClient.get).mockImplementation((path, ...args) =>
      path === "/tables/t1/views" ? pending.promise : read(path, ...args),
    );
    renderPage();
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/views", expect.anything()),
    );
    expect(screen.queryByTestId("grid-view")).not.toBeInTheDocument();
    await act(async () => pending.reject(new Error("Saved views unavailable")));
    expect(await screen.findByRole("alert")).toHaveTextContent("Saved views unavailable");
    expect(screen.queryByTestId("grid-view")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Format" })).not.toBeInTheDocument();
    serve(fixtures);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("grid-view")).toHaveAttribute("data-sort", "c1:desc");
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/tables/t1/records/query",
        expect.objectContaining({ filters: [COMPLETE], sort: { by: "c1", direction: "desc" } }),
      ),
    );
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(apiClient.put).not.toHaveBeenCalled();
  },
);

it("retains the loaded saved view and unsaved sort when a background view refresh fails", async () => {
  arriveAt("viewId=v-table");
  const fixtures = {
    viewsFixture: views({
      items: views().items.map((view) =>
        view.id === "v-table" ? { ...view, config: { ...view.config, filters: [COMPLETE] } } : view,
      ),
    }),
  };
  serve(fixtures);
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={cache}>
      <Suspense fallback={null}>
        <TableDetailPage params={PARAMS} />
      </Suspense>
    </QueryClientProvider>,
  );
  const grid = await screen.findByTestId("grid-view");
  expect(grid).toHaveAttribute("data-sort", "c1:desc");
  await userEvent.click(screen.getByRole("button", { name: "resort-by-name" }));
  await waitFor(() => expect(grid).toHaveAttribute("data-sort", "name:desc"));
  const read = vi.mocked(apiClient.get).getMockImplementation();
  if (!read) throw new Error("Expected the table fixture server");
  vi.mocked(apiClient.get).mockImplementation((path, ...args) =>
    path === "/tables/t1/views"
      ? Promise.reject(new Error("Saved views refresh failed"))
      : read(path, ...args),
  );
  await act(async () => {
    await cache.invalidateQueries({ queryKey: qk.tables.views("t1") });
  });
  expect(await screen.findByRole("alert")).toHaveTextContent("Saved views refresh failed");
  expect(screen.getByTestId("grid-view")).toBe(grid);
  expect(grid).toHaveAttribute("data-sort", "name:desc");
  expect(apiClient.post).toHaveBeenCalledWith(
    "/tables/t1/records/query",
    expect.objectContaining({ filters: [COMPLETE], sort: { by: "name", direction: "desc" } }),
  );
  serve(fixtures);
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  expect(screen.getByTestId("grid-view")).toBe(grid);
  expect(grid).toHaveAttribute("data-sort", "name:desc");
  expect(apiClient.patch).not.toHaveBeenCalled();
  expect(apiClient.put).not.toHaveBeenCalled();
});

describe("the table's own controls", () => {
  /**
   * Signed in as the owner of the fixture views, in an organization - where the
   * task boards are read, so the person's boards are served too.
   */
  function signIn(boards: TaskBoard[] = []) {
    useAuthStore.setState({ user: { id: "u1" } as never });
    useOrgStore.setState({ activeOrgId: "org" });
    const get = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path, options) =>
      path === "/tasks/boards" ? Promise.resolve(boards) : get(path, options),
    );
  }

  /** Rendered inside `act`, so the page's `use(params)` settles however the run is filtered. */
  async function arrive() {
    await act(async () => {
      renderPage();
    });
  }

  afterEach(() => {
    useAuthStore.setState({ user: null });
    useOrgStore.setState({ activeOrgId: null });
  });

  describe("on a task board", () => {
    const BOARD: TaskBoard = {
      id: "b1",
      scope_kind: "project",
      scope_id: "p1",
      scope_name: null,
      can_edit: true,
      table_id: "t1",
    };

    it("names the board's audience and adds a task instead of a record", async () => {
      serve();
      signIn([BOARD]);
      const user = userEvent.setup();
      await arrive();

      await user.click(await screen.findByRole("button", { name: "New task" }));
      expect(screen.getByLabelText("Project tasks")).toBeInTheDocument();
      expect(screen.getByRole("dialog", { name: "New task" })).toBeInTheDocument();
      expect(screen.queryByRole("dialog", { name: "new-record-dialog" })).toBeNull();
      await user.keyboard("{Escape}");
      await user.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: "Share" })).toBeNull();
    });

    it("is a board in a project's tab, its actions in the view's menu and the page header", async () => {
      serve();
      signIn([BOARD]);
      const user = userEvent.setup();
      const header = document.createElement("div");
      document.body.append(header);
      render(<TableDetail id="t1" embedded actionsSlot={header} />, { wrapper });

      expect(await within(header).findByRole("button", { name: "New task" })).toBeInTheDocument();
      expect(screen.queryByRole("tablist", { name: "Format" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Triggers" })).toBeNull();
      expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
      await user.click(screen.getByRole("button", { name: "Views" }));
      expect(screen.getByRole("menuitem", { name: "Archive table" })).toBeInTheDocument();
      // The project's page owns the name.
      expect(screen.queryByRole("menuitem", { name: "Rename" })).toBeNull();
      await user.click(screen.getByRole("menuitem", { name: "Triggers" }));
      expect(await screen.findByTestId("triggers-panel")).toBeInTheDocument();
      header.remove();
    });
  });

  it("changes the table's icon", async () => {
    serve();
    vi.mocked(apiClient.patch).mockResolvedValue(table({ icon: "calendar" }));
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "Change icon" }));
    await user.click(screen.getByRole("button", { name: "Calendar" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(
        "/tables/t1",
        expect.objectContaining({ icon: "calendar" }),
      ),
    );
  });

  it("renames the saved view on screen, and shares it", async () => {
    serve();
    signIn();
    arriveAt("viewId=v-table");
    vi.mocked(apiClient.patch).mockResolvedValue(views().items[1]);
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    // The view's own controls are one menu beside its picker.
    await user.click(screen.getByRole("button", { name: "Views" }));
    await user.click(
      screen.getByRole("menuitem", { name: "Share with everyone who can open the table" }),
    );
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-table", {
        visibility: "shared",
      }),
    );

    await user.click(screen.getByRole("button", { name: "Views" }));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    const name = within(screen.getByRole("dialog")).getByRole("textbox");
    await user.clear(name);
    await user.type(name, "Top customers");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: /^save$/i }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-table", {
        name: "Top customers",
      }),
    );
  });

  it("makes a shared view private again, its button saying so instead of a toast", async () => {
    const fixture = views();
    fixture.items[1] = { ...fixture.items[1]!, visibility: "shared" };
    serve({ viewsFixture: fixture });
    signIn();
    arriveAt("viewId=v-table");
    vi.mocked(apiClient.patch).mockResolvedValue(fixture.items[1]);
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "Views" }));
    await user.click(screen.getByRole("menuitem", { name: "Make private, visible only to you" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-table", {
        visibility: "private",
      }),
    );
    expect(toast.success).not.toHaveBeenCalledWith("View made private");
  });

  it("names a new board apart from a view that already has its name", async () => {
    const fixture = views({
      items: [{ ...views().items[1]!, id: "v-taken", name: "Kanban by Priority" }],
      total: 1,
    });
    serve({
      tableFixture: table({
        columns: [...table().columns, { ...table().columns[1]!, id: "c4", label: "Priority" }],
      }),
      viewsFixture: fixture,
    });
    const post = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path, body) =>
      path === "/tables/t1/views"
        ? Promise.resolve({ ...views().items[0]!, id: "v-created" })
        : post(path, body),
    );
    arriveAt("view=kanban");
    const user = userEvent.setup();
    await arrive();

    await user.click(await screen.findByRole("combobox", { name: "Group by" }));
    await user.click(screen.getByRole("option", { name: "Priority" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/tables/t1/views",
        expect.objectContaining({ name: "Kanban by Priority 2", kind: "kanban" }),
      ),
    );
  });

  it("says so when the new board for a grouping is refused, and stays where it was", async () => {
    serve({
      tableFixture: table({
        columns: [...table().columns, { ...table().columns[1]!, id: "c4", label: "Priority" }],
      }),
    });
    const post = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path, body) =>
      path === "/tables/t1/views"
        ? Promise.reject(new ApiError(409, "Too many views"))
        : post(path, body),
    );
    arriveAt("view=kanban");
    const user = userEvent.setup();
    await arrive();

    await user.click(await screen.findByRole("combobox", { name: "Group by" }));
    await user.click(screen.getByRole("option", { name: "Priority" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Too many views"));
    expect(new URL(window.location.href).searchParams.get("viewId")).toBeNull();
  });

  it("regroups a board from the view settings, where a phone finds it", async () => {
    const fixture = views();
    const board = fixture.items[0]!;
    serve({
      tableFixture: table({
        columns: [...table().columns, { ...table().columns[1]!, id: "c4", label: "Priority" }],
      }),
      viewsFixture: fixture,
    });
    arriveAt("view=kanban&viewId=v-kanban");
    vi.mocked(apiClient.patch).mockImplementation((_path, body) =>
      Promise.resolve(Object.assign(board, body)),
    );
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("kanban-view");

    await user.click(screen.getByRole("button", { name: "View settings" }));
    const inSettings = screen
      .getAllByRole("combobox", { name: "Group by" })
      .find((control) => control.closest("[data-table-view-toolbar]") === null)!;
    await user.click(inSettings);
    await user.click(screen.getByRole("option", { name: "Priority" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-kanban", {
        config: expect.objectContaining({ group_by: "c4" }),
      }),
    );
  });

  it("shows and hides columns, the record's own ones too, from the view settings", async () => {
    serve();
    const user = userEvent.setup();
    await arrive();
    const grid = await screen.findByTestId("grid-view");
    expect(grid.dataset.columnIds?.split(",")).toEqual(
      expect.arrayContaining(["c1", "__created_at"]),
    );

    await user.click(screen.getByRole("button", { name: "View settings" }));
    const created = screen.getByRole("checkbox", { name: "Show Created" });
    await user.click(created);
    expect(screen.getByTestId("grid-view").dataset.columnIds).not.toContain("__created_at");
    await user.click(created);
    expect(screen.getByTestId("grid-view").dataset.columnIds).toContain("__created_at");

    await user.click(screen.getByRole("checkbox", { name: "Show Customer" }));
    expect(screen.getByTestId("grid-view").dataset.columnIds?.split(",")).not.toContain("c1");
  });

  it("offers a column to group by when a board has none", async () => {
    serve({ tableFixture: table({ columns: [table().columns[0]!] }) });
    arriveAt("view=kanban");
    const user = userEvent.setup();
    await arrive();

    await user.click(await screen.findByRole("button", { name: "Add a column" }));
    expect(screen.getByRole("dialog", { name: "Add column" })).toBeInTheDocument();
  });

  it("adds a record from the list", async () => {
    serve();
    arriveAt("view=list");
    const user = userEvent.setup();
    await arrive();

    await user.click(await screen.findByRole("button", { name: "add-from-list" }));
    expect(screen.getByRole("dialog", { name: "new-record-dialog" })).toBeInTheDocument();
  });

  it("closes the column rename without saving it", async () => {
    serve();
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "rename-c1" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByLabelText("Name")).not.toBeInTheDocument());
    expect(apiClient.put).not.toHaveBeenCalled();
  });

  it("moves a column on screen, and leaves the order alone for a column it cannot find", async () => {
    serve();
    const user = userEvent.setup();
    await arrive();
    const grid = await screen.findByTestId("grid-view");
    const before = grid.getAttribute("data-column-ids")!;

    await user.click(screen.getByRole("button", { name: "move-c2-nowhere" }));
    expect(grid).toHaveAttribute("data-column-ids", before);
    await user.click(screen.getByRole("button", { name: "move-c2-before-c1" }));
    expect(grid.getAttribute("data-column-ids")!.startsWith("c2,c1")).toBe(true);
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("changes a column's type, closing the dialog once the change lands", async () => {
    serve();
    vi.mocked(apiClient.put).mockResolvedValue(table());
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "retype-c1" }));
    expect(screen.getByRole("dialog", { name: "change-type-dialog" })).toHaveAttribute(
      "data-column",
      "c1",
    );
    await user.click(screen.getByRole("button", { name: "close-change-type" }));
    expect(screen.queryByRole("dialog", { name: "change-type-dialog" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "retype-c1" }));
    await user.click(screen.getByRole("button", { name: "change-type" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "change-type-dialog" })).toBeNull(),
    );
    expect(apiClient.put).toHaveBeenCalledWith("/tables/t1/schema", {
      expected_version: 1,
      columns: [],
    });
  });

  it("saves an agent's fill on its column, staying open on it, and closes once it is cleared", async () => {
    const filled = table({
      columns: table().columns.map((column) =>
        column.id === "c1"
          ? { ...column, fill: { agent_id: "a1", instruction: "Size it" } }
          : column,
      ) as TableRead["columns"],
    });
    serve();
    vi.mocked(apiClient.put).mockResolvedValueOnce(filled).mockResolvedValueOnce(table());
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: "fill-c1" }));
    await user.click(screen.getByRole("button", { name: "close-fill" }));
    expect(screen.queryByRole("dialog", { name: "fill-dialog" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "fill-c1" }));
    await user.click(screen.getByRole("button", { name: "save-fill" }));
    await waitFor(() =>
      expect(screen.getByRole("dialog", { name: "fill-dialog" })).toHaveAttribute(
        "data-fill",
        JSON.stringify({ agent_id: "a1", instruction: "Size it" }),
      ),
    );
    const [, sent] = vi.mocked(apiClient.put).mock.calls[0]!;
    const columns = (sent as { columns: { id: string; fill?: object }[] }).columns;
    expect(columns.find((column) => column.id === "c1")?.fill).toEqual({
      agent_id: "a1",
      instruction: "Size it",
    });
    expect(columns.find((column) => column.id === "c2")).not.toHaveProperty("fill");

    await user.click(screen.getByRole("button", { name: "clear-fill" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "fill-dialog" })).toBeNull());
    const [, cleared] = vi.mocked(apiClient.put).mock.calls[1]!;
    expect(
      (cleared as { columns: { id: string }[] }).columns.find((column) => column.id === "c1"),
    ).not.toHaveProperty("fill");
  });

  it("shows how far each agent-filled column has got", async () => {
    serve({
      tableFixture: table({
        columns: table().columns.map((column) =>
          column.id === "c2"
            ? { ...column, fill: { agent_id: "a1", instruction: "Sort" } }
            : column,
        ) as TableRead["columns"],
      }),
    });
    await arrive();

    expect(await screen.findByTestId("fill-strip-c2")).toBeInTheDocument();
    expect(screen.queryByTestId("fill-strip-c1")).toBeNull();
  });

  it("saves a board's own settings on its view", async () => {
    serve();
    arriveAt("view=kanban&viewId=v-kanban");
    vi.mocked(apiClient.patch).mockResolvedValue(views().items[0]);
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("kanban-view");

    await user.click(screen.getByRole("button", { name: "View settings" }));
    await user.click(screen.getByRole("button", { name: "hide-empty-lanes" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-kanban", {
        config: { ...emptyConfig, group_by: "c2", kanban: { hide_empty_lanes: true } },
      }),
    );
  });

  it("closes the schema editor once its save lands", async () => {
    serve();
    vi.mocked(apiClient.put).mockResolvedValueOnce(table());
    const user = userEvent.setup();
    await arrive();
    await screen.findByTestId("grid-view");

    await user.click(screen.getByRole("button", { name: /columns/i }));
    await user.click(screen.getByRole("button", { name: "save-schema" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "schema-dialog" })).not.toBeInTheDocument(),
    );
  });
});

describe("the calendar tab", () => {
  const DUE = {
    id: "c4",
    label: "Due",
    type: "date" as const,
    nullable: true,
    default: null,
    options: [],
    archived: false,
  };
  const dated = () => table({ columns: [...table().columns, DUE] });
  const CALENDAR = {
    date_field: "c4",
    end_field: null,
    title_field: null,
    color_by: null,
    mode: "month" as const,
    layers: [],
  };
  const withCalendar = (overrides: { can_manage?: boolean } = {}) =>
    views({
      items: [
        ...views().items,
        {
          id: "v-cal",
          table_id: "t1",
          owner_user_id: "u1",
          name: "Deadlines",
          kind: "calendar",
          visibility: "shared",
          config: { ...emptyConfig, calendar: CALENDAR },
          can_manage: true,
          can_delete: true,
          created_at: "2026-08-01T00:00:00Z",
          updated_at: null,
          ...overrides,
        },
      ],
      total: 3,
    });

  it("asks an editor which date lays the records out, then saves that as a calendar view", async () => {
    serve({ tableFixture: dated() });
    const fallback = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) =>
      path === "/tables/t1/views"
        ? Promise.resolve({ ...withCalendar().items[2], id: "v-new" })
        : fallback(path, body),
    );
    arriveAt("view=calendar");
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Lay the records out by a date")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "Date column" }));
    await user.click(screen.getByRole("option", { name: "Due" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/views", {
        name: "Calendar by Due",
        kind: "calendar",
        visibility: "private",
        // Coloured from the start by the table's choice column.
        config: { ...emptyConfig, calendar: { ...CALENDAR, color_by: "c2" } },
      }),
    );
    await waitFor(() => expect(window.location.search).toContain("viewId=v-new"));
  });

  it("names a second calendar by the same date apart from the first", async () => {
    const fixture = withCalendar();
    fixture.items[2] = { ...fixture.items[2]!, name: "Calendar by Due" };
    serve({ tableFixture: dated(), viewsFixture: fixture });
    const fallback = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) =>
      path === "/tables/t1/views"
        ? Promise.reject(new ApiError(422, "Not a date"))
        : fallback(path, body),
    );
    arriveAt("view=calendar&viewId=all");
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("combobox", { name: "Date column" }));
    await user.click(screen.getByRole("option", { name: "Due" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Not a date"));
    expect(vi.mocked(apiClient.post).mock.calls.at(-1)?.[1]).toMatchObject({
      name: "Calendar by Due 2",
    });
  });

  it("tells a table with no date column to add one, offering it to who manages the table", async () => {
    serve();
    arriveAt("view=calendar");
    renderPage();
    expect(
      await screen.findByText(
        "A calendar places records by a date column, such as Due. This table has none yet.",
      ),
    ).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Add a column" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("sends a reader to an editor rather than offering a choice", async () => {
    serve({ tableFixture: { ...dated(), can_edit: false, can_manage: false } });
    arriveAt("view=calendar");
    renderPage();
    expect(
      await screen.findByText("Ask someone who can edit this table to add a calendar view."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Date column" })).not.toBeInTheDocument();
  });

  it("draws a calendar view, switching its mode without rewriting it", async () => {
    serve({ tableFixture: dated(), viewsFixture: withCalendar() });
    arriveAt("view=calendar&viewId=v-cal");
    const user = userEvent.setup();
    renderPage();
    const calendar = await screen.findByTestId("calendar-view");
    expect(calendar).toHaveAttribute("data-view-id", "v-cal");
    expect(calendar).toHaveAttribute("data-mode", "month");
    await user.click(screen.getByRole("button", { name: "to-week" }));
    expect(screen.getByTestId("calendar-view")).toHaveAttribute("data-mode", "week");
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Save view" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "add-on-day" }));
    expect(await screen.findByRole("dialog", { name: "new-record-dialog" })).toHaveAttribute(
      "data-initial",
      JSON.stringify({ c4: "2026-12-15" }),
    );
  });

  it("saves a calendar's settings at once, naming its layers, and says when that is refused", async () => {
    serve({ tableFixture: dated(), viewsFixture: withCalendar() });
    arriveAt("view=calendar&viewId=v-cal");
    vi.mocked(apiClient.patch)
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new ApiError(422, "Not a single-select"));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "name-layers" }));
    await user.click(screen.getByRole("button", { name: "View settings" }));
    expect(await screen.findByTestId("calendar-settings")).toHaveAttribute(
      "data-layer",
      "Launches",
    );
    await user.click(screen.getByRole("button", { name: "colour-by-status" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-cal", {
        config: { ...emptyConfig, calendar: { ...CALENDAR, color_by: "c2" } },
      }),
    );
    await user.click(screen.getByRole("button", { name: "colour-by-status" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Not a single-select"));
  });

  it("offers a reader no day to add a record on, and no description where the table has none", async () => {
    serve({
      tableFixture: { ...dated(), can_edit: false, description: null },
      viewsFixture: withCalendar(),
    });
    arriveAt("view=calendar&viewId=v-cal");
    renderPage();
    await screen.findByTestId("calendar-view");
    expect(screen.queryByRole("button", { name: "add-on-day" })).not.toBeInTheDocument();
    expect(screen.queryByText("Customer orders")).not.toBeInTheDocument();
  });

  it("offers no calendar settings to who cannot manage the view", async () => {
    serve({ tableFixture: dated(), viewsFixture: withCalendar({ can_manage: false }) });
    arriveAt("view=calendar&viewId=v-cal");
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("calendar-view");
    await user.click(screen.getByRole("button", { name: "View settings" }));
    expect(screen.queryByTestId("calendar-settings")).not.toBeInTheDocument();
  });

  it("creates a new calendar view with where the current one places records", async () => {
    serve({ tableFixture: dated(), viewsFixture: withCalendar() });
    arriveAt("view=calendar&viewId=v-cal");
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("calendar-view");
    await user.click(screen.getByRole("button", { name: "Views" }));
    await user.click(screen.getByRole("menuitem", { name: "Save as a new view" }));
    await user.type(screen.getByRole("textbox", { name: "View name" }), "Mine");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/views", {
        name: "Mine",
        kind: "calendar",
        visibility: "private",
        config: { ...emptyConfig, calendar: CALENDAR },
      }),
    );
  });

  it("opens a record linked by address, and drops the link once it is closed", async () => {
    serve();
    arriveAt("record=r1");
    renderPage();
    const sheet = await screen.findByRole("dialog", { name: "record-sheet" });
    expect(sheet).toHaveAttribute("data-record-id", "r1");
    act(() => sheetProps!.onOpenChange(false));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "record-sheet" })).not.toBeInTheDocument(),
    );
    expect(window.location.search).not.toContain("record=");
  });

  it("opens an agent column's review from the notification's link, and a record from it", async () => {
    // #3959 review: the review notification linked to ?review= and nothing read it.
    serve({
      tableFixture: table({
        columns: table().columns.map((column) =>
          column.id === "c2"
            ? { ...column, fill: { agent_id: "a1", instruction: "Sort" } }
            : column,
        ) as TableRead["columns"],
      }),
    });
    arriveAt("review=c2");
    await act(async () => {
      renderPage();
    });
    expect(await screen.findByRole("dialog", { name: "review-sheet" })).toHaveAttribute(
      "data-column-id",
      "c2",
    );
    act(() => reviewProps!.onOpenRecord("r1"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "review-sheet" })).toBeNull());
    expect(window.location.search).not.toContain("review=");
    expect(await screen.findByRole("dialog", { name: "record-sheet" })).toHaveAttribute(
      "data-record-id",
      "r1",
    );
  });

  it("keeps the review closed for a column no agent fills, and drops the link on close", async () => {
    serve();
    arriveAt("review=c2");
    renderPage();
    await screen.findByTestId("grid-view");
    expect(screen.queryByRole("dialog", { name: "review-sheet" })).toBeNull();
    act(() => reviewProps!.onOpenChange(true));
    expect(window.location.search).toContain("review=c2");
    act(() => reviewProps!.onOpenChange(false));
    expect(window.location.search).not.toContain("review=");
  });

  it("opens the same linked record again when its link is followed a second time", async () => {
    serve();
    arriveAt("record=r1");
    const { rerender } = renderPage();
    await screen.findByRole("dialog", { name: "record-sheet" });
    act(() => sheetProps!.onOpenChange(false));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "record-sheet" })).not.toBeInTheDocument(),
    );
    // The address catches up with the close, then the same link is followed again.
    arriveAt("");
    rerender(<TableDetailPage params={PARAMS} />);
    arriveAt("record=r1");
    rerender(<TableDetailPage params={PARAMS} />);
    expect(await screen.findByRole("dialog", { name: "record-sheet" })).toHaveAttribute(
      "data-record-id",
      "r1",
    );
  });
});

describe("the timeline tab", () => {
  const date = (id: string, label: string, type: "date" | "datetime" = "date") => ({
    id,
    label,
    type,
    nullable: true,
    default: null,
    options: [],
    archived: false,
  });
  const dated = () =>
    table({
      columns: [
        ...table().columns,
        date("c4", "Due"),
        date("c5", "Start"),
        date("c6", "Opens", "datetime"),
      ],
    });
  const TIMELINE = {
    start_field: "c5",
    end_field: "c4",
    title_field: null,
    group_by: null,
    status_field: null,
    owner_field: null,
    progress_field: null,
    dependency_field: null,
    line_field: null,
    scale: "month" as const,
  };
  const withTimeline = (overrides: { can_manage?: boolean; name?: string } = {}) =>
    views({
      items: [
        ...views().items,
        {
          id: "v-tl",
          table_id: "t1",
          owner_user_id: "u1",
          name: "Roadmap",
          kind: "timeline",
          visibility: "shared",
          config: { ...emptyConfig, timeline: TIMELINE },
          can_manage: true,
          can_delete: true,
          created_at: "2026-08-01T00:00:00Z",
          updated_at: null,
          ...overrides,
        },
      ],
      total: 3,
    });

  it("asks an editor where bars start and end, then saves that as a timeline view", async () => {
    serve({ tableFixture: dated() });
    const fallback = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) =>
      path === "/tables/t1/views"
        ? Promise.resolve({ ...withTimeline().items[2], id: "v-new" })
        : fallback(path, body),
    );
    arriveAt("view=timeline");
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Draw the records as bars over time")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Ends" })).toBeDisabled();
    await user.click(screen.getByRole("combobox", { name: "Starts" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Due",
      "Start",
    ]);
    await user.click(screen.getByRole("option", { name: "Start" }));
    await user.click(screen.getByRole("combobox", { name: "Ends" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["Due"]);
    await user.click(screen.getByRole("option", { name: "Due" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/views", {
        name: "Timeline by Start",
        kind: "timeline",
        visibility: "private",
        config: { ...emptyConfig, timeline: TIMELINE },
      }),
    );
    await waitFor(() => expect(window.location.search).toContain("viewId=v-new"));
  });

  it("names a second timeline from the same start apart from the first, and says when it is refused", async () => {
    serve({ tableFixture: dated(), viewsFixture: withTimeline({ name: "Timeline by Start" }) });
    const fallback = vi.mocked(apiClient.post).getMockImplementation()!;
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) =>
      path === "/tables/t1/views"
        ? Promise.reject(new ApiError(422, "Not a date"))
        : fallback(path, body),
    );
    arriveAt("view=timeline&viewId=all");
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("combobox", { name: "Starts" }));
    await user.click(screen.getByRole("option", { name: "Start" }));
    await user.click(screen.getByRole("combobox", { name: "Ends" }));
    await user.click(screen.getByRole("option", { name: "Due" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Not a date"));
    expect(vi.mocked(apiClient.post).mock.calls.at(-1)?.[1]).toMatchObject({
      name: "Timeline by Start 2",
    });
  });

  it("tells a table without two date columns to add one, and a reader to ask an editor", async () => {
    serve();
    arriveAt("view=timeline");
    renderPage();
    expect(
      await screen.findByText(/A timeline draws records from one date column to another/),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add a column" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("sends a reader to an editor rather than offering a choice", async () => {
    serve({ tableFixture: { ...dated(), can_edit: false, can_manage: false } });
    arriveAt("view=timeline");
    renderPage();
    expect(
      await screen.findByText("Ask someone who can edit this table to add a timeline view."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Starts" })).not.toBeInTheDocument();
  });

  it("draws a timeline view, switching its scale without rewriting it", async () => {
    serve({ tableFixture: dated(), viewsFixture: withTimeline() });
    arriveAt("view=timeline&viewId=v-tl");
    const user = userEvent.setup();
    renderPage();
    const timeline = await screen.findByTestId("timeline-view");
    expect(timeline).toHaveAttribute("data-view-id", "v-tl");
    expect(timeline).toHaveAttribute("data-scale", "month");
    await user.click(screen.getByRole("button", { name: "to-quarter" }));
    expect(screen.getByTestId("timeline-view")).toHaveAttribute("data-scale", "quarter");
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("saves a timeline's settings at once and says when that is refused", async () => {
    serve({ tableFixture: dated(), viewsFixture: withTimeline() });
    arriveAt("view=timeline&viewId=v-tl");
    vi.mocked(apiClient.patch)
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new ApiError(422, "Not a single-select"));
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("timeline-view");
    await user.click(screen.getByRole("button", { name: "View settings" }));
    await user.click(await screen.findByRole("button", { name: "status-by-c2" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/views/v-tl", {
        config: { ...emptyConfig, timeline: { ...TIMELINE, status_field: "c2" } },
      }),
    );
    await user.click(screen.getByRole("button", { name: "status-by-c2" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Not a single-select"));
  });

  it("builds a second settings change on the first while that one is still saving", async () => {
    serve({ tableFixture: dated(), viewsFixture: withTimeline() });
    arriveAt("view=timeline&viewId=v-tl");
    let land: (value: unknown) => void = () => {};
    vi.mocked(apiClient.patch)
      .mockImplementationOnce(() => new Promise((resolve) => (land = resolve)))
      .mockResolvedValueOnce({});
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("timeline-view");
    await user.click(screen.getByRole("button", { name: "View settings" }));
    await user.click(await screen.findByRole("button", { name: "status-by-c2" }));
    await user.click(screen.getByRole("button", { name: "owner-by-c3" }));
    // The second waits for the first, then carries both.
    expect(apiClient.patch).toHaveBeenCalledTimes(1);
    land({});
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalledTimes(2));
    expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/views/v-tl", {
      config: { ...emptyConfig, timeline: { ...TIMELINE, status_field: "c2", owner_field: "c3" } },
    });
  });

  it("offers no timeline settings to who cannot manage the view", async () => {
    serve({ tableFixture: dated(), viewsFixture: withTimeline({ can_manage: false }) });
    arriveAt("view=timeline&viewId=v-tl");
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("timeline-view");
    await user.click(screen.getByRole("button", { name: "View settings" }));
    expect(screen.queryByTestId("timeline-settings")).not.toBeInTheDocument();
  });

  it("creates a new timeline view with what the current one draws by", async () => {
    serve({ tableFixture: dated(), viewsFixture: withTimeline() });
    arriveAt("view=timeline&viewId=v-tl");
    const user = userEvent.setup();
    renderPage();
    await screen.findByTestId("timeline-view");
    await user.click(screen.getByRole("button", { name: "Views" }));
    await user.click(screen.getByRole("menuitem", { name: "Save as a new view" }));
    await user.type(screen.getByRole("textbox", { name: "View name" }), "Mine");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/views", {
        name: "Mine",
        kind: "timeline",
        visibility: "private",
        config: { ...emptyConfig, timeline: TIMELINE },
      }),
    );
  });
});
