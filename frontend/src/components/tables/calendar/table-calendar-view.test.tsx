import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient, ApiError } from "@/lib/api-client";
import type {
  CalendarConfig,
  CalendarLayerRead,
  CalendarRead,
  CalendarRecord,
  ColumnDef,
  RecordRead,
} from "@/types/tables";

import { TableCalendarView } from "./table-calendar-view";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const push = vi.fn();
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));

const column = (id: string, type: ColumnDef["type"]): ColumnDef => ({
  id,
  label: id === "due" ? "Due" : id,
  type,
  nullable: true,
  default: null,
  options: [],
  archived: false,
});
const COLUMNS = [column("name", "text"), column("due", "date"), column("ends", "date")];
const CONFIG: CalendarConfig = {
  date_field: "due",
  end_field: "ends",
  title_field: null,
  color_by: null,
  mode: "month",
  layers: [],
};

const entry = (id: string, start: string, extra: Partial<CalendarRecord> = {}): CalendarRecord => ({
  id,
  revision: 1,
  title: `Record ${id}`,
  start,
  end: null,
  color: null,
  ...extra,
});

const full = (id: string, revision: number, due: string): RecordRead => ({
  id,
  table_id: "t1",
  external_id: null,
  schema_version: 1,
  values: { name: `Record ${id}`, due },
  revision,
  created_at: "2026-12-01T00:00:00Z",
});

function mockRead(read: Partial<CalendarRead>, records: Record<string, RecordRead> = {}) {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    if (url.endsWith("/calendar"))
      return {
        view_id: "v1",
        date_field: "due",
        end_field: "ends",
        records: [],
        capped: false,
        undated: 0,
        layers: [],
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

function renderCalendar(props: Partial<Parameters<typeof TableCalendarView>[0]> = {}) {
  const handlers = { onModeChange: vi.fn(), onOpenRecord: vi.fn(), onAddRecord: vi.fn() };
  render(
    <TableCalendarView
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

const day = (key: string) => document.querySelector<HTMLElement>(`[data-calendar-day="${key}"]`)!;

/** The entries a day shows: in its own cell, or as a month's bars drawn across it. */
const entriesOn = (key: string) => [
  ...document.querySelectorAll<HTMLElement>(
    `[data-calendar-day="${key}"] [data-calendar-entry], [data-calendar-span~="${key}"] [data-calendar-entry]`,
  ),
];
const textsOn = (key: string) => entriesOn(key).map((entry) => entry.textContent ?? "");

/** Native drag and drop: jsdom has no layout for the pointer path. */
function dragTo(title: string, target: string) {
  const card = screen.getAllByRole("button", { name: title })[0]!.closest("[data-calendar-entry]")!;
  fireEvent.dragStart(card, { dataTransfer: { setData: vi.fn(), effectAllowed: "none" } });
  fireEvent.drop(day(target));
}

describe("TableCalendarView", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 9, 10));
    vi.mocked(apiClient.get).mockReset();
    vi.mocked(apiClient.patch).mockReset();
    vi.mocked(apiClient.post).mockReset();
    vi.mocked(toast.error).mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it("reads six weeks of a month and places each record on its day", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] });
    renderCalendar();
    expect(await screen.findByRole("button", { name: "Record a" })).toBeInTheDocument();
    expect(document.querySelectorAll("[data-calendar-day]")).toHaveLength(42);
    expect(textsOn("2026-12-03")).toContain("Record a");
    expect(screen.getByRole("heading", { name: /December 2026/ })).toBeInTheDocument();
    const [url, options] = vi.mocked(apiClient.get).mock.calls[0]!;
    expect(url).toBe("/tables/t1/views/v1/calendar");
    const params = (options as { params: { from: string; to: string } }).params;
    expect(params.from.startsWith("2026-11-30T00:00:00")).toBe(true);
    expect(params.to.startsWith("2027-01-11T00:00:00")).toBe(true);
  });

  it("reads with the filters and search on screen in place of the view's saved ones", async () => {
    mockRead({ records: [] });
    const filters = [{ column_id: "c9", op: "contains" as const, value: "Acme" }];
    renderCalendar({ working: { filters, search: null } });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    const params = (vi.mocked(apiClient.get).mock.calls[0]![1] as { params: object }).params;
    expect(params).toMatchObject({ filters: JSON.stringify(filters), search: "" });
  });

  it("draws a multi-day record as one bar across every day it covers", async () => {
    mockRead({ records: [entry("a", "2026-12-03", { end: "2026-12-05" })] });
    renderCalendar();
    await screen.findAllByRole("button", { name: "Record a" });
    expect(screen.getAllByRole("button", { name: "Record a" })).toHaveLength(1);
    for (const key of ["2026-12-03", "2026-12-04", "2026-12-05"])
      expect(textsOn(key)).toContain("Record a");
    expect(textsOn("2026-12-06")).not.toContain("Record a");
  });

  it("keeps three entries on a month's day and the rest behind N more", async () => {
    mockRead({
      records: ["a", "b", "c", "d", "e"].map((id) => entry(id, "2026-12-10")),
    });
    renderCalendar();
    const more = await screen.findByRole("button", { name: "2 more" });
    expect(entriesOn("2026-12-10")).toHaveLength(3);
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(more);
    const popover = await screen.findByRole("dialog");
    expect(within(popover).getAllByRole("button", { name: /^Record / })).toHaveLength(5);
  });

  it("orders a day's timed entries by when they start, not by how the time reads", async () => {
    const at = (hour: number) => new Date(2026, 11, 3, hour).toISOString();
    mockRead({ records: [entry("pm", at(13)), entry("am", at(9)), entry("late", at(23))] });
    renderCalendar({
      columns: [column("name", "text"), column("due", "datetime")],
      config: { ...CONFIG, end_field: null },
    });
    await screen.findByRole("button", { name: /Record pm/ });

    expect(textsOn("2026-12-03").map((text) => text.replace(/^.*Record /, ""))).toEqual([
      "am",
      "pm",
      "late",
    ]);
  });

  it("says how many records have no date and when the range was capped", async () => {
    mockRead({ undated: 4, capped: true });
    renderCalendar();
    expect(await screen.findByText(/4 records have no Due and aren't shown\./)).toBeInTheDocument();
    expect(screen.getByText(/Showing the first 500 records/)).toBeInTheDocument();
  });

  it("says only what applies: undated records alone, or a capped range alone", async () => {
    mockRead({ undated: 1 });
    renderCalendar();
    const undated = await screen.findByText("1 record has no Due and isn't shown.");
    expect(undated.textContent).toBe("1 record has no Due and isn't shown.");
    cleanup();
    mockRead({ capped: true });
    renderCalendar();
    const capped = await screen.findByText(/Showing the first 500 records/);
    expect(capped.textContent).not.toMatch(/·/);
  });

  it("says which shown layers stopped at their cap", async () => {
    // #3959 review: an hourly routine's runs past the cap read as days with nothing on.
    const layer = (key: string, label: string, available: boolean) => ({
      key,
      kind: "view" as const,
      label,
      available,
      capped: true,
      items: [],
    });
    mockRead({
      undated: 1,
      layers: [layer("runs", "Agent runs", true), layer("view:v2", "Launches", false)],
    });
    renderCalendar();
    const notice = await screen.findByText(/Agent runs: showing only the first entries/);
    expect(notice.textContent).toBe(
      "1 record has no Due and isn't shown. · Agent runs: showing only the first entries in this range. Narrow the view to see the rest.",
    );
  });

  it("places a datetime record on the viewer's day with its time, and keeps the time when moved", async () => {
    const nine = new Date(2026, 11, 3, 9, 30).toISOString();
    mockRead({ records: [entry("a", nine, { color: "blue" })] });
    vi.mocked(apiClient.patch).mockResolvedValue(full("a", 2, nine));
    renderCalendar({
      columns: [column("name", "text"), column("due", "datetime")],
      config: { ...CONFIG, end_field: null },
    });
    const button = await screen.findByRole("button", { name: /Record a/ });
    expect(button).toHaveTextContent(/09:30/);
    expect(textsOn("2026-12-03").join()).toContain("Record a");
    const chip = button.closest("[data-calendar-entry]") as HTMLElement;
    fireEvent.dragStart(chip, { dataTransfer: { setData: vi.fn(), effectAllowed: "none" } });
    fireEvent.drop(day("2026-12-05"));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    const body = vi.mocked(apiClient.patch).mock.calls[0]![1] as { values: { due: string } };
    const moved = new Date(body.values.due);
    expect([moved.getDate(), moved.getHours(), moved.getMinutes()]).toEqual([5, 9, 30]);
  });

  it("shows a pointer drag's preview with the record's colour and title", async () => {
    mockRead({
      records: [
        entry("a", "2026-12-03", { color: "green" }),
        entry("b", "2026-12-04", { title: "" }),
      ],
    });
    renderCalendar();
    await screen.findByRole("button", { name: "Record a" });
    const frames: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((step) => frames.push(step));
    const flush = () => frames.splice(0).forEach((step) => step(0));
    const pointerDrag = (title: string) => {
      const chip = screen.getByRole("button", { name: title }).closest("[data-calendar-entry]")!;
      vi.spyOn(chip, "getBoundingClientRect").mockReturnValue(new DOMRect(10, 10, 120, 20));
      const pointer = (type: string, x: number, y: number) => {
        const event = new MouseEvent(type, { bubbles: true, button: 0, clientX: x, clientY: y });
        Object.defineProperty(event, "pointerId", { value: 1 });
        fireEvent(chip, event);
      };
      pointer("pointerdown", 20, 20);
      pointer("pointermove", 60, 60);
      return document.querySelector("[data-kanban-drag-preview]");
    };
    const coloured = pointerDrag("Record a");
    expect(coloured).toHaveTextContent("Record a");
    expect(coloured?.firstElementChild?.className).toMatch(/bg-table-green/);
    // It follows the pointer past where the drag began, through the hook's variables.
    const chip = screen.getByRole("button", { name: "Record a" }).closest("[data-calendar-entry]")!;
    const further = new MouseEvent("pointermove", { bubbles: true, clientX: 100, clientY: 90 });
    Object.defineProperty(further, "pointerId", { value: 1 });
    flush();
    fireEvent(chip, further);
    flush();
    expect((coloured as HTMLElement).style.getPropertyValue("--drag-x")).toBe("40px");
    expect((coloured as HTMLElement).style.getPropertyValue("--drag-y")).toBe("30px");
    expect((coloured as HTMLElement).style.transform).toContain("var(--drag-x");
    fireEvent.keyDown(document, { key: "Escape" });
    const untitled = pointerDrag("Untitled");
    expect(untitled).toHaveTextContent("Untitled");
    expect(untitled?.firstElementChild?.className).toMatch(/bg-muted/);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("switches modes through its caller and steps by a week", async () => {
    mockRead({});
    const { onModeChange } = renderCalendar({ config: { ...CONFIG, mode: "week" } });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(document.querySelectorAll("[data-calendar-day]")).toHaveLength(7);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("tab", { name: "Day" }));
    expect(onModeChange).toHaveBeenCalledWith("day");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    const params = (vi.mocked(apiClient.get).mock.calls[1]![1] as { params: { from: string } })
      .params;
    expect(params.from.startsWith("2026-12-14T00:00:00")).toBe(true);
    await user.click(screen.getByRole("button", { name: "Today" }));
    expect(document.querySelector('[data-calendar-day="2026-12-09"]')).not.toBeNull();
  });

  it("shows a layer the viewer may not read as unavailable and draws nothing from it", async () => {
    const hidden: CalendarLayerRead = {
      key: "view:v9",
      kind: "view",
      label: "",
      available: false,
      capped: false,
      items: [],
    };
    const tasks: CalendarLayerRead = {
      key: "my_tasks",
      kind: "my_tasks",
      label: "",
      available: true,
      capped: false,
      items: [
        {
          id: "task1",
          title: "Call the bank",
          start: "2026-12-11",
          end: null,
          color: null,
          table_id: "board",
          record_id: "task1",
          run: null,
        },
      ],
    };
    mockRead({ layers: [hidden, tasks] });
    renderCalendar();
    const chip = await screen.findByRole("button", { name: "Not available" });
    expect(chip).toBeDisabled();
    expect(chip).toHaveAttribute(
      "title",
      "You don't have access to this calendar, so it isn't shown.",
    );
    expect(textsOn("2026-12-11").join()).toContain("Call the bank");
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(screen.getByRole("button", { name: "My tasks" }));
    expect(textsOn("2026-12-11").join()).not.toContain("Call the bank");
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(screen.getByRole("button", { name: "My tasks" }));
    expect(textsOn("2026-12-11").join()).toContain("Call the bank");
  });

  it("moves a dragged record and its end by the same days against its revision", async () => {
    mockRead({ records: [entry("a", "2026-12-03", { end: "2026-12-04", revision: 3 })] });
    vi.mocked(apiClient.patch).mockResolvedValue(full("a", 4, "2026-12-08"));
    renderCalendar();
    await screen.findAllByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-08");
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 3,
        values: { due: "2026-12-08", ends: "2026-12-09" },
      }),
    );
  });

  it("moves a record in the fields its dates were read from while a new Start loads", async () => {
    mockRead({ records: [entry("a", "2026-12-03", { end: "2026-12-04", revision: 3 })] });
    vi.mocked(apiClient.patch).mockResolvedValue(full("a", 4, "2026-12-08"));
    renderCalendar({ config: { ...CONFIG, date_field: "ends", end_field: null } });
    await screen.findAllByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-08");
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 3,
        values: { due: "2026-12-08", ends: "2026-12-09" },
      }),
    );
  });

  it("keeps a drag on the fields its card was drawn from when Start changes mid-drag", async () => {
    // #3959 review: a refetch naming another Start must not get this card's dates.
    mockRead({ records: [entry("a", "2026-12-03", { end: "2026-12-04", revision: 3 })] });
    vi.mocked(apiClient.patch).mockResolvedValue(full("a", 4, "2026-12-08"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TableCalendarView
          tableId="t1"
          viewId="v1"
          columns={[...COLUMNS, column("at", "datetime")]}
          config={CONFIG}
          canEdit
          onModeChange={vi.fn()}
          onOpenRecord={vi.fn()}
        />
      </QueryClientProvider>,
    );
    const card = (await screen.findAllByRole("button", { name: "Record a" }))[0]!.closest(
      "[data-calendar-entry]",
    )!;
    fireEvent.dragStart(card, { dataTransfer: { setData: vi.fn(), effectAllowed: "none" } });

    mockRead({
      date_field: "at",
      end_field: null,
      records: [entry("a", new Date(2026, 11, 3, 15).toISOString(), { revision: 3 })],
    });
    await act(() => client.invalidateQueries());
    // The refreshed read is drawn before the drop: the card is now timed.
    await waitFor(() => expect(entriesOn("2026-12-04")).toHaveLength(0));
    fireEvent.drop(day("2026-12-08"));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 3,
        values: { due: "2026-12-08", ends: "2026-12-09" },
      }),
    );
  });

  it("moves a multi-day record from the day of the copy that was held", async () => {
    mockRead({ records: [entry("a", "2026-12-07", { end: "2026-12-09", revision: 2 })] });
    vi.mocked(apiClient.patch).mockResolvedValue(full("a", 3, "2026-12-08"));
    renderCalendar({ config: { ...CONFIG, mode: "week" } });
    await screen.findAllByRole("button", { name: "Record a" });
    const lastDay = () => day("2026-12-09").querySelector("[data-calendar-entry]")!;
    const hold = () =>
      fireEvent.dragStart(lastDay(), {
        dataTransfer: { setData: vi.fn(), effectAllowed: "none" },
      });
    hold();
    fireEvent.drop(day("2026-12-09"));
    expect(apiClient.patch).not.toHaveBeenCalled();
    hold();
    fireEvent.drop(day("2026-12-10"));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 2,
        values: { due: "2026-12-08", ends: "2026-12-10" },
      }),
    );
  });

  it("moves a month bar from the day under the pointer that held it", async () => {
    // Codex on #3959: the bar kept its first day's copy, so a move counted from there.
    mockRead({ records: [entry("a", "2026-12-07", { end: "2026-12-09", revision: 2 })] });
    vi.mocked(apiClient.patch).mockResolvedValue(full("a", 3, "2026-12-08"));
    renderCalendar();
    await screen.findAllByRole("button", { name: "Record a" });
    const chip = screen.getByRole("button", { name: "Record a" }).closest("[data-calendar-entry]")!;
    // Three days, 300px: the pointer at 250 is over the last of them, December 9.
    vi.spyOn(chip.parentElement!, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, 300, 20),
    );
    const held = createEvent.dragStart(chip, {
      dataTransfer: { setData: vi.fn(), effectAllowed: "none" },
    });
    // jsdom's drag events carry no pointer position of their own.
    Object.defineProperty(held, "clientX", { value: 250 });
    fireEvent(chip, held);
    fireEvent.drop(day("2026-12-10"));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/a", {
        expected_revision: 2,
        values: { due: "2026-12-08", ends: "2026-12-10" },
      }),
    );
  });

  it("starts a pointer drag of a month bar from the day under the pointer", async () => {
    mockRead({ records: [entry("a", "2026-12-07", { end: "2026-12-09", revision: 2 })] });
    renderCalendar();
    await screen.findAllByRole("button", { name: "Record a" });
    const chip = screen.getByRole("button", { name: "Record a" }).closest("[data-calendar-entry]")!;
    vi.spyOn(chip.parentElement!, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, 300, 20),
    );
    // The pointer path is the drag's own; pressing the bar must not throw or move it.
    fireEvent.pointerDown(chip, { clientX: 250, clientY: 10, pointerId: 1, button: 0 });
    fireEvent.pointerUp(chip, { clientX: 250, clientY: 10, pointerId: 1 });
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("writes nothing for a record dropped back on its own day", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] });
    renderCalendar();
    await screen.findByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-03");
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("drags nothing for a viewer who may not edit", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] });
    renderCalendar({ canEdit: false, onAddRecord: undefined });
    await screen.findByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-08");
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /Add a record on/ })).toBeNull();
  });

  it("shows a refused move as a conflict and moves it again on the fresh revision", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] }, { a: full("a", 5, "2026-12-06") });
    vi.mocked(apiClient.patch)
      .mockRejectedValueOnce(
        new ApiError(409, "stale", {
          error: { code: "REVISION_CONFLICT", message: "stale", details: null },
        }),
      )
      .mockResolvedValueOnce(full("a", 6, "2026-12-08"));
    renderCalendar();
    await screen.findByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-08");
    const alert = await screen.findByText("Someone else changed Record a before your move landed.");
    expect(toast.error).not.toHaveBeenCalled();
    const conflict = alert.closest("[data-dated-conflict]") as HTMLElement;
    const again = within(conflict).getByRole("button", { name: "Move it again" });
    await waitFor(() => expect(again).toBeEnabled());
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(again);
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith("/tables/t1/records/a", {
        expected_revision: 5,
        values: { due: "2026-12-08" },
      }),
    );
    await waitFor(() => expect(document.querySelector("[data-dated-conflict]")).toBeNull());
  });

  it("drops a conflict the viewer chooses to keep", async () => {
    mockRead(
      { records: [entry("a", "2026-12-03", { title: "" })] },
      { a: full("a", 5, "2026-12-06") },
    );
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    renderCalendar();
    await screen.findByRole("button", { name: "Untitled" });
    dragTo("Untitled", "2026-12-08");
    expect(
      await screen.findByText("Someone else changed Untitled before your move landed."),
    ).toBeInTheDocument();
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(await screen.findByRole("button", { name: "Keep their change" }));
    expect(document.querySelector("[data-dated-conflict]")).toBeNull();
  });

  it("opens a clicked record and starts a new one on an empty day", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] }, { a: full("a", 1, "2026-12-03") });
    const { onOpenRecord, onAddRecord } = renderCalendar();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(await screen.findByRole("button", { name: "Record a" }));
    await waitFor(() => expect(onOpenRecord).toHaveBeenCalledWith(full("a", 1, "2026-12-03")));
    await user.click(screen.getByRole("button", { name: "Add a record on 2026-12-15" }));
    expect(onAddRecord).toHaveBeenCalledWith({ due: "2026-12-15" });
  });

  it("starts a new record in the format of the start field the settings name now", async () => {
    // #3959 review: the read still named a date field while the settings had moved to a
    // date and time one, and the new record was seeded with a bare day.
    mockRead({ records: [] });
    const { onAddRecord } = renderCalendar({
      columns: [...COLUMNS, column("at", "datetime")],
      config: { ...CONFIG, date_field: "at" },
    });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(await screen.findByRole("button", { name: "Add a record on 2026-12-15" }));
    const seeded = vi.mocked(onAddRecord).mock.calls[0]?.[0] as Record<string, string>;
    expect(Object.keys(seeded)).toEqual(["at"]);
    expect(seeded.at).toMatch(/^2026-12-1[45]T\d\d:\d\d:00\.000Z$/);
  });

  it.each(["week", "day"] as const)("opens a record clicked in a %s", async (mode) => {
    mockRead({ records: [entry("a", "2026-12-09")] }, { a: full("a", 1, "2026-12-09") });
    const { onOpenRecord } = renderCalendar({ config: { ...CONFIG, mode } });
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(await screen.findByRole("button", { name: "Record a" }));
    await waitFor(() => expect(onOpenRecord).toHaveBeenCalledWith(full("a", 1, "2026-12-09")));
  });

  it("says why a record could not be opened", async () => {
    mockRead({ records: [entry("gone", "2026-12-03")] });
    renderCalendar();
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(await screen.findByRole("button", { name: "Record gone" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("opens an agent run's card, with Run now for who manages it", async () => {
    const at = new Date(2026, 11, 12, 9).toISOString();
    mockRead({
      layers: [
        {
          key: "agent_runs",
          kind: "agent_runs",
          label: "",
          available: true,
          capped: false,
          items: [
            {
              id: "r1",
              title: "Weekly digest",
              start: at,
              end: null,
              color: null,
              table_id: null,
              record_id: null,
              run: {
                trigger_id: "tr1",
                agent_id: "ag1",
                agent_name: "Nora",
                agent_slug: "nora",
                agent_has_avatar: false,
                agent_avatar_color: null,
                one_shot: false,
                expected_seconds: 300,
                task_id: null,
                task_table_id: null,
                can_run: true,
                can_move: false,
              },
            },
            {
              id: "r2",
              title: "Inbox sweep",
              start: at,
              end: null,
              color: null,
              table_id: null,
              record_id: null,
              run: {
                trigger_id: "tr2",
                agent_id: "ag2",
                agent_name: "Theo",
                agent_slug: null,
                agent_has_avatar: false,
                agent_avatar_color: null,
                one_shot: true,
                expected_seconds: null,
                task_id: null,
                task_table_id: null,
                can_run: false,
                can_move: false,
              },
            },
          ],
        },
      ],
    });
    vi.mocked(apiClient.post).mockResolvedValue({});
    renderCalendar();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(await screen.findByRole("button", { name: /Weekly digest/ }));
    const card = await screen.findByRole("dialog");
    expect(within(card).getByText("Nora")).toBeInTheDocument();
    expect(within(card).getByText(/about 5 min/)).toBeInTheDocument();
    expect(within(card).getByText("Repeats on a schedule")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Move" })).toBeNull();
    await user.click(within(card).getByRole("button", { name: "Run now" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/agents/ag1/triggers/tr1/run", {}),
    );
  });

  it("offers a retry when the range cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(503, "down"));
    renderCalendar();
    const retry = await screen.findByRole("button", { name: "Retry" });
    mockRead({ records: [entry("a", "2026-12-03")] });
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(retry);
    expect(await screen.findByRole("button", { name: "Record a" })).toBeInTheDocument();
  });

  it("opens another table's record from a layer on that table's page", async () => {
    mockRead({
      layers: [
        {
          key: "view:v2",
          kind: "view",
          label: "Launches",
          available: true,
          capped: false,
          items: [
            {
              id: "x1",
              title: "",
              start: "2026-12-16",
              end: null,
              color: "green",
              table_id: "t2",
              record_id: "x1",
              run: null,
            },
          ],
        },
      ],
    });
    renderCalendar();
    expect(await screen.findByRole("button", { name: "Launches" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(
        within(
          entriesOn("2026-12-16").find((entry) => entry.textContent === "Untitled")!,
        ).getByRole("button", { name: "Untitled" }),
      );
    expect(push).toHaveBeenCalledWith("/tables/t2?record=x1");
  });

  it("says why the changed record could not be read, leaving only Keep their change", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    renderCalendar();
    await screen.findByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-08");
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "Move it again" })).toBeDisabled();
  });

  it("reports what each layer is called to its caller", async () => {
    const onLayerNames = vi.fn();
    mockRead({
      layers: [
        {
          key: "view:v2",
          kind: "view",
          label: "Launches",
          available: true,
          capped: false,
          items: [],
        },
      ],
    });
    renderCalendar({ onLayerNames });
    await waitFor(() =>
      expect(onLayerNames).toHaveBeenCalledWith(new Map([["view:v2", "Launches"]])),
    );
  });

  it("names a single day and steps back by one", async () => {
    mockRead({});
    renderCalendar({ config: { ...CONFIG, mode: "day" } });
    expect(
      await screen.findByRole("heading", { name: /9 December 2026|December 9, 2026/ }),
    ).toBeInTheDocument();
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(screen.getByRole("button", { name: "Previous" }));
    expect(document.querySelector('[data-calendar-day="2026-12-08"]')).not.toBeNull();
  });

  it("lists a day's entries as rows, says when it is empty and adds a record on it", async () => {
    mockRead({ records: [entry("a", "2026-12-09")] });
    const handlers = renderCalendar({ config: { ...CONFIG, mode: "day" } });
    expect(await screen.findByRole("button", { name: "Record a" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Wednesday/ })).toBeInTheDocument();
    expect(textsOn("2026-12-09")).toEqual([expect.stringContaining("Record a")]);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole("button", { name: "Add record" }));
    expect(handlers.onAddRecord).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Nothing on this day.")).toBeInTheDocument();
  });

  it("leaves a refused move that is not a conflict to the toast", async () => {
    mockRead({ records: [entry("a", "2026-12-03")] });
    vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(422, "Not a date"));
    renderCalendar();
    await screen.findByRole("button", { name: "Record a" });
    dragTo("Record a", "2026-12-08");
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(document.querySelector("[data-dated-conflict]")).toBeNull();
  });
});
