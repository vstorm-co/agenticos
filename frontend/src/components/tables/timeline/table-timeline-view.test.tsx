import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient, ApiError } from "@/lib/api-client";
import type {
  CellValue,
  ColumnDef,
  LinkedRecord,
  RecordRead,
  TimelineConfig,
  TimelineItem,
  TimelineRead,
} from "@/types/tables";

import { TableTimelineView } from "./table-timeline-view";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("../principal-cell", () => ({
  PrincipalBadges: ({ value, kind }: { value: CellValue; kind: string }) => (
    <span data-testid="owner">{`${kind}:${String(value)}`}</span>
  ),
}));

const column = (
  id: string,
  type: ColumnDef["type"],
  extra: Partial<ColumnDef> = {},
): ColumnDef => ({
  id,
  label: id[0]!.toUpperCase() + id.slice(1),
  type,
  nullable: true,
  default: null,
  options: [],
  archived: false,
  ...extra,
});
const COLUMNS = [
  column("name", "text"),
  column("start", "date"),
  column("end", "date"),
  column("status", "single_select", {
    options: [
      { id: "ok", label: "On track", color: "green", archived: false },
      { id: "risk", label: "At risk", color: "yellow", archived: false },
    ],
  }),
  column("owner", "multi_agent"),
  column("blocked", "link", { link_table_id: "t1" }),
];
const CONFIG: TimelineConfig = {
  start_field: "start",
  end_field: "end",
  title_field: null,
  group_by: null,
  status_field: null,
  owner_field: null,
  progress_field: null,
  dependency_field: null,
  line_field: null,
  scale: "week",
};

const record = (
  id: string,
  values: Record<string, CellValue>,
  links: Record<string, LinkedRecord[]> = {},
  revision = 1,
): RecordRead => ({
  id,
  table_id: "t1",
  external_id: null,
  schema_version: 1,
  values,
  revision,
  created_at: "2026-12-01T00:00:00Z",
  links,
});
const item = (
  id: string,
  values: Record<string, CellValue>,
  links: Record<string, LinkedRecord[]> = {},
  title = `Item ${id}`,
): TimelineItem => ({
  record: record(id, values, links),
  title,
  shape: !values.end ? "unscheduled" : values.start ? "bar" : "marker",
});

function mockRead(read: Partial<TimelineRead>, records: Record<string, RecordRead> = {}) {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    if (url.endsWith("/timeline"))
      return {
        view_id: "v1",
        items: [],
        capped: false,
        unscheduled: [],
        unscheduled_total: 0,
        ...read,
      };
    const id = url.split("/").pop() as string;
    if (records[id]) return records[id];
    throw new ApiError(404, "Record not found");
  });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function renderTimeline(props: Partial<Parameters<typeof TableTimelineView>[0]> = {}) {
  const handlers = { onScaleChange: vi.fn(), onOpenRecord: vi.fn() };
  render(
    <TableTimelineView
      tableId="t1"
      viewId="v1"
      columns={COLUMNS}
      config={CONFIG}
      canEdit
      {...handlers}
      {...props}
    />,
    { wrapper },
  );
  return handlers;
}

const bar = (id: string) => document.querySelector<HTMLElement>(`[data-timeline-bar="${id}"]`)!;
const conflictError = () =>
  new ApiError(409, "stale", {
    error: { code: "REVISION_CONFLICT", message: "stale", details: null },
  });

/** A pointer drag of `dx` pixels, starting on `target` (the bar or one of its edges). */
function drag(element: HTMLElement, dx: number, target: HTMLElement = element) {
  fireEvent.pointerDown(target, { button: 0, clientX: 100, pointerId: 1 });
  fireEvent.pointerMove(element, { clientX: 100 + dx, pointerId: 1 });
  fireEvent.pointerUp(element, { clientX: 100 + dx, pointerId: 1 });
}

describe("TableTimelineView", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 9, 10));
    vi.mocked(apiClient.get).mockReset();
    vi.mocked(apiClient.patch).mockReset();
    vi.mocked(toast.error).mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it("reads with the filters and search on screen in place of the view's saved ones", async () => {
    mockRead({ items: [] });
    renderTimeline({ working: { filters: [], search: "launch" } });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    const params = (vi.mocked(apiClient.get).mock.calls[0]![1] as { params: object }).params;
    expect(params).toMatchObject({ filters: "[]", search: "launch" });
  });

  it("reads the window the scale shows and places bars, markers and today on it", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-07", end: "2026-12-09" }),
        item("m", { end: "2026-12-14" }, {}, ""),
      ],
    });
    renderTimeline();

    expect(await screen.findByRole("button", { name: /Item a, .* to / })).toBe(bar("a"));
    expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/views/v1/timeline", {
      params: {
        from: expect.stringMatching(/^2026-11-23T00:00:00/),
        to: expect.stringMatching(/^2026-02-15|^2027-02-15T00:00:00/),
      },
      signal: expect.any(AbortSignal),
    });
    // Two weeks of 32 px before the bar's Monday.
    expect(bar("a").style).toMatchObject({ left: "448px", width: "96px" });
    expect(screen.getByRole("button", { name: /^Untitled, / })).toHaveAttribute(
      "data-timeline-marker",
      "m",
    );
    expect(document.querySelector<HTMLElement>("[data-timeline-today]")!.style.left).toBe("528px");
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(/Nov.*2026.*Feb.*2027/);
  });

  it("leaves out a row with no value in a newly chosen End until its answer arrives", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-02", end: "2026-12-04", due: "2026-12-05" }),
        item("b", { start: "2026-12-02", end: "2026-12-04" }),
      ],
    });
    renderTimeline({
      columns: [...COLUMNS, column("due", "date")],
      config: { ...CONFIG, end_field: "due" },
    });
    await waitFor(() => expect(bar("a")).toBeTruthy());
    expect(bar("b")).toBeNull();
  });

  it("writes a title too long for its bar after it rather than cut inside", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-07", end: "2026-12-11" }, {}, "Ship"),
        item("b", { start: "2026-12-07", end: "2026-12-07" }, {}, "Webinar: agents in ops"),
      ],
    });
    renderTimeline();
    await screen.findByRole("button", { name: /^Ship, / });

    expect(bar("a")).toHaveTextContent("Ship");
    expect(bar("b")).toHaveTextContent("");
    expect(bar("b").nextElementSibling).toHaveTextContent("Webinar: agents in ops");
  });

  it("steps the window, comes back to today and switches the scale", async () => {
    mockRead({});
    const { onScaleChange } = renderTimeline();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await screen.findByText("Nothing is scheduled in this range.");

    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenLastCalledWith(
        "/tables/t1/views/v1/timeline",
        expect.objectContaining({
          params: expect.objectContaining({ from: expect.stringMatching(/^2026-12-21/) }),
        }),
      ),
    );
    expect(document.querySelector("[data-timeline-today]")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Previous" }));
    await user.click(screen.getByRole("button", { name: "Today" }));
    expect(document.querySelector("[data-timeline-today]")).not.toBeNull();
    await user.click(screen.getByRole("tab", { name: "Quarters" }));
    expect(onScaleChange).toHaveBeenCalledWith("quarter");
  });

  it("moves a dragged bar's two dates by whole days against its revision", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] });
    vi.mocked(apiClient.patch).mockResolvedValue(record("a", {}, {}, 2));
    renderTimeline();
    await screen.findByRole("button", { name: /Item a,/ });

    drag(bar("a"), 70);

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 1,
        values: { start: "2026-12-09", end: "2026-12-11" },
      }),
    );
  });

  it("moves one date from an edge and never past the other", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] });
    vi.mocked(apiClient.patch).mockResolvedValue(record("a", {}, {}, 2));
    renderTimeline();
    await screen.findByRole("button", { name: /Item a,/ });
    const [startEdge, endEdge] = [
      bar("a").querySelector<HTMLElement>('[data-edge="start"]')!,
      bar("a").querySelector<HTMLElement>('[data-edge="end"]')!,
    ];

    drag(bar("a"), 96, startEdge);
    drag(bar("a"), -96, endEdge);
    expect(apiClient.patch).not.toHaveBeenCalled();

    drag(bar("a"), -32, startEdge);
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 1,
        values: { start: "2026-12-06" },
      }),
    );
    drag(bar("a"), 64, endEdge);
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 2,
        values: { end: "2026-12-11" },
      }),
    );
  });

  it("never resizes a timed bar to end before it starts, hours apart included", async () => {
    // Codex on #3959: a day apart on screen, 17 hours apart in time.
    mockRead({
      items: [item("a", { start: "2026-12-07T16:00:00Z", end: "2026-12-08T09:00:00Z" })],
    });
    vi.mocked(apiClient.patch).mockResolvedValue(record("a", {}, {}, 2));
    const timed = COLUMNS.map((each) =>
      each.id === "start" || each.id === "end" ? { ...each, type: "datetime" as const } : each,
    );
    renderTimeline({ columns: timed });
    await screen.findByRole("button", { name: /Item a,/ });
    const [startEdge, endEdge] = [
      bar("a").querySelector<HTMLElement>('[data-edge="start"]')!,
      bar("a").querySelector<HTMLElement>('[data-edge="end"]')!,
    ];

    drag(bar("a"), -32, endEdge);
    drag(bar("a"), 32, startEdge);
    expect(apiClient.patch).not.toHaveBeenCalled();

    drag(bar("a"), 32, endEdge);
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 1,
        values: { end: expect.stringMatching(/^2026-12-09T09:00/) },
      }),
    );
  });

  it("moves on from a move still being written rather than from the bar drawn", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] });
    let answer = (_written: unknown) => {};
    vi.mocked(apiClient.patch)
      .mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)))
      .mockResolvedValue(record("a", {}, {}, 3));
    renderTimeline({ config: { ...CONFIG, scale: "month" } });
    await screen.findByRole("button", { name: /Item a,/ });

    // Codex on #3959: Right then Left before the first write settles ends where it began.
    fireEvent.keyDown(bar("a"), { key: "ArrowRight" });
    fireEvent.keyDown(bar("a"), { key: "ArrowLeft" });
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalledTimes(1));
    answer(record("a", {}, {}, 2));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 2,
        values: { start: "2026-12-07", end: "2026-12-09" },
      }),
    );
  });

  it("moves a focused bar by the scale's unit with the arrow keys, its end with Shift", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-07", end: "2026-12-09" }),
        item("m", { end: "2026-12-14" }),
      ],
    });
    vi.mocked(apiClient.patch).mockResolvedValue(record("a", {}, {}, 2));
    renderTimeline({ config: { ...CONFIG, scale: "month" } });
    await screen.findByRole("button", { name: /Item a,/ });

    fireEvent.keyDown(bar("a"), { key: "ArrowRight" });
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 1,
        values: { start: "2026-12-14", end: "2026-12-16" },
      }),
    );
    fireEvent.keyDown(bar("a"), { key: "ArrowRight", shiftKey: true });
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 2,
        values: { end: "2026-12-16" },
      }),
    );
    // A week back would end the two-day bar before it starts.
    fireEvent.keyDown(bar("a"), { key: "ArrowLeft", shiftKey: true });
    expect(apiClient.patch).toHaveBeenCalledTimes(2);
    fireEvent.keyDown(screen.getByRole("button", { name: /Item m,/ }), {
      key: "ArrowLeft",
      shiftKey: true,
    });
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/m", {
        expected_revision: 1,
        values: { end: "2026-12-07" },
      }),
    );
    fireEvent.keyDown(bar("a"), { key: "Enter" });
    expect(apiClient.patch).toHaveBeenCalledTimes(3);
  });

  it("lets a viewer who may not edit open bars but not move them", async () => {
    const open = record("a", { start: "2026-12-07", end: "2026-12-09" });
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] }, { a: open });
    const { onOpenRecord } = renderTimeline({ canEdit: false });
    await screen.findByRole("button", { name: /Item a,/ });

    drag(bar("a"), 70);
    fireEvent.keyDown(bar("a"), { key: "ArrowRight" });
    expect(bar("a").querySelector("[data-edge]")).toBeNull();
    expect(apiClient.patch).not.toHaveBeenCalled();

    fireEvent.click(bar("a"));
    await waitFor(() => expect(onOpenRecord).toHaveBeenCalledWith(open));
  });

  it("does not open a bar the pointer just dragged, nor write a drag under a day", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] });
    const { onOpenRecord } = renderTimeline();
    await screen.findByRole("button", { name: /Item a,/ });

    fireEvent.pointerDown(bar("a"), { button: 2, clientX: 100 });
    fireEvent.pointerMove(bar("a"), { clientX: 300 });
    fireEvent.pointerUp(bar("a"));
    drag(bar("a"), 10);
    fireEvent.click(bar("a"));
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(onOpenRecord).not.toHaveBeenCalled();
  });

  it("shows a refused move as a conflict and moves it again on the fresh revision", async () => {
    mockRead(
      { items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] },
      { a: record("a", { start: "2026-12-08", end: "2026-12-10" }, {}, 5) },
    );
    vi.mocked(apiClient.patch)
      .mockRejectedValueOnce(conflictError())
      .mockResolvedValueOnce(record("a", {}, {}, 6));
    renderTimeline({
      columns: COLUMNS.map((c) => (c.id === "start" ? { ...c, label: "Start" } : c)),
    });
    await screen.findByRole("button", { name: /Item a,/ });

    drag(bar("a"), 32);
    const alert = await screen.findByText("Someone else changed Item a before your move landed.");
    const conflict = alert.closest("[data-dated-conflict]") as HTMLElement;
    const again = within(conflict).getByRole("button", { name: "Move it again" });
    await waitFor(() => expect(again).toBeEnabled());
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(again);
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 5,
        values: { start: "2026-12-08", end: "2026-12-10" },
      }),
    );
    await waitFor(() => expect(document.querySelector("[data-dated-conflict]")).toBeNull());
  });

  it("toasts a move refused for another reason and a record that fails to open", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(500, "boom"));
    renderTimeline();
    await screen.findByRole("button", { name: /Item a,/ });

    drag(bar("a"), 32);
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(document.querySelector("[data-dated-conflict]")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Item a" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2));
  });

  it("keeps the conflict without its fresh value when that read fails, and drops it on request", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09" })] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(conflictError());
    renderTimeline();
    await screen.findByRole("button", { name: /Item a,/ });

    drag(bar("a"), 32);
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    const conflict = document.querySelector<HTMLElement>("[data-dated-conflict]")!;
    expect(within(conflict).getByRole("button", { name: "Move it again" })).toBeDisabled();
    fireEvent.click(within(conflict).getByRole("button", { name: "Keep their change" }));
    expect(document.querySelector("[data-dated-conflict]")).toBeNull();
  });

  it("groups rows with counts, collapses a group and shows status, owner and progress", async () => {
    mockRead({
      items: [
        item("a", {
          start: "2026-12-07",
          end: "2026-12-09",
          status: "risk",
          owner: ["ag"],
          done: 40,
        }),
        item("b", { start: "2026-12-08", end: "2026-12-10", status: "ok" }),
        item("c", { start: "2026-12-08", end: "2026-12-10" }),
      ],
    });
    renderTimeline({
      config: {
        ...CONFIG,
        group_by: "status",
        status_field: "status",
        owner_field: "owner",
        progress_field: "done",
      },
    });
    await screen.findByRole("button", { name: /Item a,/ });

    expect(screen.getByRole("button", { name: /On track/ })).toHaveTextContent("1");
    expect(screen.getByRole("button", { name: /No Status/ })).toBeInTheDocument();
    // Each bar takes its status option's colour; one with no status stays neutral.
    expect(bar("a").className).toContain("bg-table-yellow");
    expect(bar("b").className).toContain("bg-table-green");
    expect(bar("c").className).not.toMatch(/bg-table-/);
    expect(screen.getByText("40%")).toBeInTheDocument();
    expect(
      within(document.querySelector<HTMLElement>('[data-timeline-row="a"]')!).getByTestId("owner"),
    ).toHaveTextContent("agent:ag");

    const atRisk = screen.getByRole("button", { name: /At risk/ });
    fireEvent.click(atRisk);
    expect(atRisk).toHaveAttribute("aria-expanded", "false");
    expect(bar("a")).toBeNull();
    fireEvent.click(atRisk);
    expect(bar("a")).not.toBeNull();
  });

  it("shows a person owner as a person", async () => {
    mockRead({ items: [item("a", { start: "2026-12-07", end: "2026-12-09", lead: "u1" })] });
    renderTimeline({
      columns: [...COLUMNS, column("lead", "user")],
      config: { ...CONFIG, owner_field: "lead" },
    });

    expect(await screen.findByTestId("owner")).toHaveTextContent("user:u1");
  });

  it("draws an arrow for each blocker and marks a record that starts before one ends", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-07", end: "2026-12-10" }),
        item(
          "b",
          { start: "2026-12-09", end: "2026-12-12" },
          { blocked: [{ id: "a", label: "Item a" }] },
        ),
        item("m", { end: "2026-12-18", release: true }),
      ],
    });
    renderTimeline({
      columns: [...COLUMNS, column("release", "boolean")],
      config: { ...CONFIG, dependency_field: "blocked", line_field: "release" },
    });
    await screen.findByRole("button", { name: /Item b,/ });

    expect(document.querySelector('[data-timeline-arrow="violated"]')).not.toBeNull();
    expect(screen.getByRole("img", { name: "Starts before Item a ends" })).toBeInTheDocument();
    expect(document.querySelectorAll("[data-timeline-line]")).toHaveLength(1);
  });

  it("writes nothing for a click's jitter on the quarter scale, where a day is 3px", async () => {
    // #3959 review: 2px rounded to a day and a click moved the record's dates.
    mockRead({ items: [item("q", { start: "2026-12-07", end: "2026-12-11" })] });
    renderTimeline({ config: { ...CONFIG, scale: "quarter" } });
    const target = await screen.findByRole("button", { name: /Item q,/ });

    fireEvent.pointerDown(target, { button: 0, clientX: 100, pointerId: 1 });
    fireEvent.pointerMove(target, { clientX: 102, pointerId: 1 });
    fireEvent.pointerUp(target);

    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("drags a marker's one date, ignores a nudge and draws a marker in its status colour", async () => {
    mockRead({ items: [item("m", { end: "2026-12-14", status: "risk" })] });
    vi.mocked(apiClient.patch).mockResolvedValue(record("m", {}, {}, 2));
    renderTimeline({ config: { ...CONFIG, status_field: "status" } });
    const marker = await screen.findByRole("button", { name: /Item m,/ });
    expect(marker.className).toContain("bg-table-yellow");

    fireEvent.pointerDown(marker, { button: 0, clientX: 100, pointerId: 1 });
    fireEvent.pointerMove(marker, { clientX: 101, pointerId: 1 });
    fireEvent.pointerUp(marker);
    fireEvent.click(marker);
    expect(apiClient.patch).not.toHaveBeenCalled();
    // The nudge was a click: the marker's record is opened (and here is not found).
    await waitFor(() => expect(toast.error).toHaveBeenCalled());

    drag(marker, -64);
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/m", {
        expected_revision: 1,
        values: { end: "2026-12-12" },
      }),
    );
  });

  it("draws a kept dependency plainly and names records with no end without an end column", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-07", end: "2026-12-08" }),
        item(
          "b",
          { start: "2026-12-10", end: "2026-12-12" },
          { blocked: [{ id: "a", label: "Item a" }] },
        ),
      ],
      unscheduled: [item("u", {})],
      unscheduled_total: 1,
    });
    renderTimeline({
      columns: COLUMNS.filter((c) => c.id !== "end"),
      config: { ...CONFIG, dependency_field: "blocked" },
    });
    await screen.findByRole("button", { name: /Item b,/ });

    expect(document.querySelector('[data-timeline-arrow="kept"]')).not.toBeNull();
    expect(screen.queryByRole("img", { name: /Starts before/ })).toBeNull();
    expect(screen.getByText("1 record has no")).toBeInTheDocument();
  });

  it("names a blocker with no title as untitled", async () => {
    mockRead({
      items: [
        item("a", { start: "2026-12-07", end: "2026-12-10" }, {}, ""),
        item(
          "b",
          { start: "2026-12-08", end: "2026-12-12" },
          { blocked: [{ id: "a", label: "" }] },
        ),
      ],
    });
    renderTimeline({ config: { ...CONFIG, dependency_field: "blocked" } });

    expect(
      await screen.findByRole("img", { name: "Starts before Untitled ends" }),
    ).toBeInTheDocument();
  });

  it("lists records with no end under the rows and opens one from there", async () => {
    const open = record("u", { start: "2026-12-07" });
    mockRead(
      {
        unscheduled: [item("u", { start: "2026-12-07" }), item("v", {}, {}, "")],
        unscheduled_total: 3,
        capped: true,
      },
      { u: open },
    );
    const { onOpenRecord } = renderTimeline();

    expect(await screen.findByText("3 records have no End")).toBeInTheDocument();
    expect(screen.getAllByText("Set End to draw it.")).toHaveLength(2);
    expect(screen.getByText(/Showing the first 500 records/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Item u" }));
    await waitFor(() => expect(onOpenRecord).toHaveBeenCalledWith(open));
    expect(screen.getByRole("button", { name: "Untitled" })).toBeInTheDocument();
  });

  it("offers a retry when the first read fails", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(500, "boom"));
    renderTimeline();

    const retry = await screen.findByRole("button", { name: "Retry" });
    mockRead({});
    fireEvent.click(retry);
    expect(await screen.findByText("Nothing is scheduled in this range.")).toBeInTheDocument();
  });

  it("places a datetime timeline's instants on the viewer's days", async () => {
    mockRead({
      items: [item("a", { start: "2026-12-07T09:00:00", end: "2026-12-08T17:00:00" })],
    });
    renderTimeline({
      columns: [column("start", "datetime"), column("end", "datetime")],
    });

    expect(await screen.findByRole("button", { name: /Item a,/ })).toBe(bar("a"));
    expect(bar("a").style).toMatchObject({ left: "448px", width: "64px" });
  });
});
