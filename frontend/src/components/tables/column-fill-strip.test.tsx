import { render as renderInto, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ColumnDef, FillRead } from "@/types/tables";

import { ColumnFillStrip } from "./column-fill-strip";

const NOW = new Date("2026-12-09T12:00:00Z");

const state = vi.hoisted(() => ({
  fill: null as FillRead | null | undefined,
  stops: 0,
  stopError: null as unknown,
  readError: null as unknown,
  refetches: 0,
}));

vi.mock("@/hooks/use-column-fill", () => ({
  useColumnFill: () => ({
    data: state.fill === undefined ? undefined : { fill: state.fill },
    error: state.readError,
    isFetching: false,
    refetch: () => {
      state.refetches += 1;
    },
  }),
  useFillControls: () => ({
    stop: {
      mutate: () => {
        state.stops += 1;
      },
      isPending: false,
      error: state.stopError,
    },
  }),
}));

const column: ColumnDef = {
  id: "c1",
  label: "City",
  type: "text",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};

function fill(overrides: Partial<FillRead> = {}): FillRead {
  return {
    id: "f1",
    column_id: "c1",
    agent_id: "a1",
    runs_as_user_id: "u1",
    started_by: "u1",
    trigger: "manual",
    refill: false,
    state: "running",
    stop_reason: null,
    total: 10,
    filled: 3,
    review: 1,
    failed: 1,
    skipped: 1,
    queued: 4,
    cost_usd: "0.12",
    created_at: "2026-12-09T10:00:00Z",
    finished_at: null,
    ...overrides,
  };
}

/** The strip reads the time from the provider: a fixed one makes "a day ago" exact. */
function render(ui: ReactNode) {
  return renderInto(
    <NextIntlClientProvider locale="en" messages={{}} now={NOW}>
      {ui}
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  state.fill = null;
  state.stops = 0;
  state.stopError = null;
  state.readError = null;
  state.refetches = 0;
});

describe("ColumnFillStrip", () => {
  it("shows a running fill's progress and stops it", async () => {
    state.fill = fill();
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    const strip = screen.getByRole("status");
    expect(strip).toHaveTextContent("Filling “City”: 6 of 10");
    expect(strip).toHaveTextContent("1 to review");
    expect(strip).toHaveTextContent("1 failed");
    expect(strip).toHaveTextContent("$0.12");
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(state.stops).toBe(1);
  });

  it("says when the fill's state could not be read, and reads it again on Retry", async () => {
    state.fill = undefined;
    state.readError = new Error("offline");
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    expect(screen.getByRole("alert")).toHaveTextContent("Could not read how filling “City” goes.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetches).toBe(1);
  });

  it("offers no Stop to someone who may not edit the table", () => {
    state.fill = fill({ review: 0, failed: 0 });
    render(<ColumnFillStrip tableId="t1" column={column} canEdit={false} />);
    expect(screen.getByRole("status")).not.toHaveTextContent("review");
    expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument();
  });

  it("shows a refused stop", () => {
    state.fill = fill();
    state.stopError = new Error("No access");
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    expect(screen.getByText("No access")).toBeInTheDocument();
  });

  it.each([
    ["budget", "the budget ran out"],
    ["limit", "the daily cell limit was reached"],
    ["access", "it lost access to the table or the agent"],
    ["changed", "its settings changed"],
  ] as const)("says a fill stopped by itself for %s, for a day", (reason, words) => {
    state.fill = fill({
      state: "stopped",
      stop_reason: reason,
      review: 0,
      finished_at: "2026-12-09T09:00:00Z",
    });
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    expect(screen.getByRole("status")).toHaveTextContent(`Filling “City” stopped: ${words}`);
  });

  it("says a finished fill left cells to review, and opens them", async () => {
    window.history.replaceState(null, "", "/tables/t1");
    state.fill = fill({ state: "done", finished_at: "2026-12-09T09:00:00Z" });
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    expect(screen.getByRole("status")).toHaveTextContent("Filled “City”");
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(new URLSearchParams(window.location.search).get("review")).toBe("c1");
    window.history.replaceState(null, "", "/");
  });

  it("says a finished fill's failures and cost even with nothing to review", () => {
    // #3959 review: failed=5, review=0 drew nothing at all.
    state.fill = fill({ state: "done", review: 0, failed: 5, finished_at: "2026-12-09T09:00:00Z" });
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    expect(screen.getByRole("status")).toHaveTextContent("5 failed");
    expect(screen.getByRole("status")).toHaveTextContent("$0.12");
  });

  it.each([
    ["no fill yet", undefined],
    ["a column never filled", null],
    [
      "a fill stopped on request",
      fill({
        state: "stopped",
        stop_reason: "asked",
        review: 0,
        failed: 0,
        finished_at: "2026-12-09T09:00:00Z",
      }),
    ],
    [
      "a fill done with nothing to review",
      fill({ state: "done", review: 0, failed: 0, finished_at: "2026-12-09T09:00:00Z" }),
    ],
    [
      "a fill that stopped over a day ago",
      fill({ state: "stopped", stop_reason: "budget", finished_at: "2026-12-08T09:00:00Z" }),
    ],
  ])("shows nothing for %s", (_name, value) => {
    state.fill = value;
    render(<ColumnFillStrip tableId="t1" column={column} canEdit />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
