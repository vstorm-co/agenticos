import { act, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import type { Period } from "@/lib/dashboard/period";
import { DashboardHeader, firstName, MeSummary, partOfDay } from "./me-header";

const useUsageStatsMock = vi.fn();
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
}));
const others = vi.hoisted(() => ({
  value: { review: 0, suites: 0, suggestions: 0, settled: true },
}));
const pendingMock = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-pending-approvals", () => ({ usePendingApprovals: pendingMock }));
vi.mock("@/hooks/use-waiting-on-me", async (original) => ({
  ...(await original<typeof import("@/hooks/use-waiting-on-me")>()),
  useWaitingOnMe: () => others.value,
}));
let user: { full_name?: string | null; email: string } | null = null;
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: typeof user }) => unknown) => select({ user }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/dashboard" }));

const PERIOD: Period = { preset: "30d", from: "2026-09-14", to: "2026-10-13" };

function mount(canRun = true) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <DashboardHeader description={<MeSummary period={PERIOD} canRun={canRun} />} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUsageStatsMock.mockReset();
  others.value = { review: 0, suites: 0, suggestions: 0, settled: true };
  pendingMock.mockReturnValue({ count: 0, isLoading: false, error: null });
  user = { full_name: "Kacper Włodarczyk", email: "kacper@example.com" };
});

describe("partOfDay and firstName", () => {
  it("greets by the hour", () => {
    expect(partOfDay(0)).toBe("night");
    expect(partOfDay(8)).toBe("morning");
    expect(partOfDay(13)).toBe("afternoon");
    expect(partOfDay(21)).toBe("evening");
  });

  it("calls a person by their first name, else their address", () => {
    expect(firstName("  Kacper  Włodarczyk ", "k@x.io")).toBe("Kacper");
    expect(firstName(null, "kacper@example.com")).toBe("kacper");
    expect(firstName("", undefined)).toBeNull();
  });
});

describe("the Me view's header", () => {
  it("greets the person by name and sums up their period", () => {
    // The queue they decide, not the one approval parked by their own runs.
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 73, pending_approvals: 1 } });
    pendingMock.mockReturnValue({ count: 3, isLoading: false, error: null });
    mount();

    expect(screen.getByRole("heading")).toHaveTextContent(
      /(Good (morning|afternoon|evening)|Hello), Kacper/,
    );
    expect(screen.getByText(/73 times/)).toBeVisible();
    expect(screen.getByText("3 actions to approve")).toBeVisible();
    expect(useUsageStatsMock).toHaveBeenCalledWith(
      { from: PERIOD.from, to: PERIOD.to },
      { scope: "own", enabled: true },
    );
  });

  it("greets without a name, and describes the page until the usage answers", () => {
    user = null;
    useUsageStatsMock.mockReturnValue({ usage: null });
    mount(false);

    expect(screen.getByRole("heading")).toHaveTextContent(
      /^.*(Good (morning|afternoon|evening)|Hello)$/,
    );
    expect(screen.getByText(messages.dashboard.views.me.description)).toBeVisible();
    expect(useUsageStatsMock).toHaveBeenCalledWith(expect.anything(), {
      scope: "own",
      enabled: false,
    });
  });

  it("updates a mounted greeting at midnight", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date(2026, 10, 19, 23, 59, 59));
      useUsageStatsMock.mockReturnValue({ usage: null });
      mount();
      expect(screen.getByRole("heading")).toHaveTextContent("Good evening, Kacper");
      expect(screen.getByRole("heading")).toHaveAttribute(
        "data-compact-title",
        "Good evening, Kacper",
      );
      act(() => vi.advanceTimersByTime(1_000));
      expect(screen.getByRole("heading")).toHaveTextContent("Hello, Kacper");
    } finally {
      vi.useRealTimers();
    }
  });

  it("says nothing waits when nothing does", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 0, pending_approvals: null } });
    mount();

    expect(screen.getByText(/Nothing is waiting on you/)).toBeVisible();
  });

  it("claims nothing waits only once every list it reads has answered", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 4, pending_approvals: 0 } });
    others.value = { review: 0, suites: 0, suggestions: 0, settled: false };
    mount();

    expect(screen.getByText(/4 times/)).toBeVisible();
    expect(screen.queryByText(/Nothing is waiting on you/)).toBeNull();
  });

  it.each([
    ["is still loading", { count: 0, isLoading: true, error: null }],
    ["failed to load", { count: 0, isLoading: false, error: new Error("offline") }],
  ])("does not claim nothing waits while the approval queue %s", (_, pending) => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 4, pending_approvals: 0 } });
    pendingMock.mockReturnValue(pending);
    mount();

    expect(screen.getByText(/4 times/)).toBeVisible();
    expect(screen.queryByText(/Nothing is waiting on you/)).toBeNull();
  });

  it("counts personal Inbox proposals without authoring or evaluation queues", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 16, pending_approvals: 0 } });
    others.value = { review: 9, suites: 1, suggestions: 1, settled: true };
    mount();

    expect(screen.queryByText(/Nothing is waiting on you/)).toBeNull();
    expect(screen.getByText("1 suggestion in Inbox")).toBeVisible();
  });
});
