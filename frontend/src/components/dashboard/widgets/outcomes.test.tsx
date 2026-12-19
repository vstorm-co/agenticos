import { render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { OutcomesWidget } from "./outcomes";
import type { Period } from "@/lib/dashboard/period";

/**
 * The ring reports the statuses a window held; the legend reports the statuses
 * it could have held. A status at zero is the difference between the two, and
 * "nothing was refused for budget" is an answer worth keeping on the card.
 */

const useUsageStatsMock = vi.fn();
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
}));

const PERIOD: Period = { preset: "30d", from: "2026-07-07", to: "2026-08-05" };

function withStatuses(byStatus: { status: string; runs: number }[]) {
  useUsageStatsMock.mockReturnValue({
    usage: { total_runs: byStatus.reduce((sum, row) => sum + row.runs, 0), by_status: byStatus },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
}

function renderWidget() {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <OutcomesWidget title="Outcomes" hint="" period={PERIOD} />
    </NextIntlClientProvider>,
  );
}

const rowFor = (name: string): HTMLElement => screen.getByText(name).closest("li") as HTMLElement;

beforeEach(() => useUsageStatsMock.mockReset());

describe("the outcomes widget", () => {
  it("links the clean row and the partial row to the runs each counts", () => {
    useUsageStatsMock.mockReturnValue({
      usage: {
        total_runs: 10,
        partial_runs: 3,
        by_status: [
          { status: "completed", runs: 8 },
          { status: "failed", runs: 2 },
        ],
      },
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderWidget();

    const clean = within(rowFor("Completed")).getByRole("link").getAttribute("href");
    const partial = within(rowFor("Partial answer")).getByRole("link").getAttribute("href");
    expect(clean).toContain("status=whole");
    expect(partial).toContain("status=partial");
  });

  it("keeps a status that did not happen, at zero", () => {
    withStatuses([
      { status: "completed", runs: 56 },
      { status: "failed", runs: 2 },
    ]);
    renderWidget();

    const budget = rowFor(messages.dashboard.widgets.outcomes.status.budget_exceeded);
    expect(within(budget).getByText("0")).toBeInTheDocument();
    expect(within(budget).getByText("0%")).toBeInTheDocument();
  });

  it("counts partial answers apart from clean completions", () => {
    // A completed run that wrapped up at a limit is a status of `completed` on
    // the wire; read as a clean completion it would flatter the window.
    useUsageStatsMock.mockReturnValue({
      usage: {
        total_runs: 10,
        by_status: [{ status: "completed", runs: 10 }],
        partial_runs: 4,
      },
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderWidget();

    const partial = rowFor(messages.dashboard.widgets.outcomes.status.partial);
    expect(within(partial).getByText("4")).toBeInTheDocument();
    expect(within(partial).getByText("40%")).toBeInTheDocument();
    const completed = rowFor(messages.dashboard.widgets.outcomes.status.completed);
    expect(within(completed).getByText("6")).toBeInTheDocument();
  });

  it("keeps a window with no partial answers exactly as it was", () => {
    withStatuses([{ status: "completed", runs: 5 }]);
    renderWidget();

    const partial = rowFor(messages.dashboard.widgets.outcomes.status.partial);
    expect(within(partial).getByText("0")).toBeInTheDocument();
    const completed = rowFor(messages.dashboard.widgets.outcomes.status.completed);
    expect(within(completed).getByText("5")).toBeInTheDocument();
  });

  it("prints each status's share as well as its count", () => {
    // The count answers "how many" and the share answers "how much of the
    // window", and a ring read by area is asking the second one.
    withStatuses([
      { status: "completed", runs: 3 },
      { status: "failed", runs: 1 },
    ]);
    renderWidget();

    const failed = rowFor(messages.dashboard.widgets.outcomes.status.failed);
    expect(within(failed).getByText("25%")).toBeInTheDocument();
    expect(within(failed).getByText("1")).toBeInTheDocument();
  });

  it("gives every status its own colour rather than sorting them into two", () => {
    withStatuses([
      { status: "completed", runs: 4 },
      { status: "failed", runs: 1 },
      { status: "awaiting_approval", runs: 1 },
    ]);
    const { container } = renderWidget();

    const swatches = Array.from(container.querySelectorAll<HTMLElement>("li span[style]")).map(
      (span) => span.style.background,
    );
    expect(new Set(swatches).size).toBe(6);
  });

  it("says how often a run needed attention, and only when one did", () => {
    withStatuses([
      { status: "completed", runs: 57 },
      { status: "failed", runs: 1 },
    ]);
    const { unmount } = renderWidget();
    expect(screen.getByText(/needed attention/)).toBeInTheDocument();

    unmount();
    withStatuses([{ status: "completed", runs: 58 }]);
    renderWidget();
    expect(screen.queryByText(/needed attention/)).toBeNull();
  });
});
