import { render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { OutcomesWidget } from "./outcomes";
import type { Period } from "@/lib/dashboard/period";

/**
 * The card names the statuses a window held. Finished and failed are always on
 * it - no failures is an answer worth keeping - and any other one at zero is not.
 */

const useUsageStatsMock = vi.fn();
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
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

function renderWidget(style?: "bars" | "donut") {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <OutcomesWidget title="Outcomes" period={PERIOD} options={{ style }} />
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

    const clean = within(rowFor("Finished")).getByRole("link").getAttribute("href");
    const partial = within(rowFor("Partial answer")).getByRole("link").getAttribute("href");
    expect(clean).toContain("status=whole");
    expect(partial).toContain("status=partial");
  });

  it.each(["bars", "donut"] as const)(
    "keeps failures at zero and leaves other statuses out as %s",
    (style) => {
      withStatuses([{ status: "completed", runs: 56 }]);
      renderWidget(style);

      const { status } = messages.dashboard.widgets.outcomes;
      expect(within(rowFor(status.failed)).getByText("0")).toBeInTheDocument();
      expect(screen.queryByText(status.budget_exceeded)).toBeNull();
      expect(screen.queryByText(status.partial)).toBeNull();
    },
  );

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
    renderWidget("donut");

    const partial = rowFor(messages.dashboard.widgets.outcomes.status.partial);
    expect(within(partial).getByText("4")).toBeInTheDocument();
    expect(within(partial).getByText("40%")).toBeInTheDocument();
    const completed = rowFor(messages.dashboard.widgets.outcomes.status.completed);
    expect(within(completed).getByText("6")).toBeInTheDocument();
  });

  it("prints each status's share as well as its count", () => {
    // The count answers "how many" and the share answers "how much of the
    // window", and a ring read by area is asking the second one.
    withStatuses([
      { status: "completed", runs: 3 },
      { status: "failed", runs: 1 },
    ]);
    renderWidget("donut");

    const failed = rowFor(messages.dashboard.widgets.outcomes.status.failed);
    expect(within(failed).getByText("25%")).toBeInTheDocument();
    expect(within(failed).getByText("1")).toBeInTheDocument();
  });

  it("tells a failure, a wait and a clean finish apart by colour", () => {
    withStatuses([
      { status: "completed", runs: 4 },
      { status: "failed", runs: 1 },
      { status: "awaiting_approval", runs: 1 },
    ]);
    const { container } = renderWidget();

    const swatches = Array.from(container.querySelectorAll<HTMLElement>("li span[style]")).map(
      (span) => span.style.background,
    );
    expect(new Set(swatches).size).toBe(3);
  });
});
