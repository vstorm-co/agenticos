import { act, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import type { Period } from "@/lib/dashboard/period";
import { firstName, MeHeader, partOfDay } from "./me-header";

const useUsageStatsMock = vi.fn();
const readsRuns = vi.hoisted(() => ({ value: true }));
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
  usePermissions: () => ({
    can: (permission: string) => permission === "runs:view" && readsRuns.value,
  }),
}));
const NOTHING = {
  approvals: 0,
  questions: 0,
  suggestions: 0,
  decidesAll: false,
  runsToDecide: 0,
  settled: true,
};
const others = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock("@/hooks/use-waiting-on-me", async (original) => ({
  ...(await original<typeof import("@/hooks/use-waiting-on-me")>()),
  useWaitingOnMe: () => others.value,
}));
let user: { id?: string; full_name?: string | null; email: string } | null = null;
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: typeof user }) => unknown) => select({ user }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/dashboard" }));

const PERIOD: Period = { preset: "30d", from: "2026-09-14", to: "2026-10-13" };

function mount(canRun = true) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <MeHeader period={PERIOD} canRun={canRun} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUsageStatsMock.mockReset();
  others.value = NOTHING;
  readsRuns.value = true;
  user = { id: "user-1", full_name: "Kacper Włodarczyk", email: "kacper@example.com" };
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
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 73, pending_approvals: 0 } });
    others.value = { ...NOTHING, approvals: 1 };
    mount();

    expect(screen.getByRole("heading")).toHaveTextContent(
      /(Good (morning|afternoon|evening)|Hello), Kacper/,
    );
    expect(screen.getByText(/73 times/)).toBeVisible();
    expect(screen.getByText("1 action to approve")).toBeVisible();
    expect(useUsageStatsMock).toHaveBeenCalledWith(
      { from: PERIOD.from, to: PERIOD.to },
      { scope: "own", enabled: true },
    );
  });

  it("marks the last period's count, and not what waits now, while the next one loads", () => {
    const usage = { total_runs: 73, pending_approvals: 1 };
    useUsageStatsMock.mockReturnValue({ usage, isStale: true });
    others.value = { ...NOTHING, approvals: 1, decidesAll: true };
    mount();

    expect(screen.getByText(/73 times/).closest("[aria-busy='true']")).not.toBeNull();
    expect(screen.getByText("1 action to approve").closest("[aria-busy='true']")).toBeNull();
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
    others.value = { ...NOTHING, settled: false };
    mount();

    expect(screen.getByText(/4 times/)).toBeVisible();
    expect(screen.queryByText(/Nothing is waiting on you/)).toBeNull();
  });

  it("counts personal Inbox proposals without authoring or evaluation queues", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 16, pending_approvals: 0 } });
    others.value = { ...NOTHING, review: 9, suites: 1, suggestions: 1 };
    mount();

    expect(screen.queryByText(/Nothing is waiting on you/)).toBeNull();
    expect(screen.getByText("1 suggestion in Inbox")).toBeVisible();
  });

  it("tells the person whose run waits that somebody else has to decide", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 3, pending_approvals: 1 } });
    mount();

    expect(screen.getByText(/3 times/).parentElement?.parentElement).toHaveTextContent(
      /in this period\. 1 of your runs is waiting on someone's decision\.$/,
    );
    expect(screen.queryByText(/to approve/)).toBeNull();
  });

  it("names what the reader has to do before what others have to", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 3, pending_approvals: 2 } });
    others.value = { ...NOTHING, questions: 1 };
    mount();

    expect(screen.getByText(/3 times/).parentElement?.parentElement).toHaveTextContent(
      /You have 1 question to answer\. 2 of your runs are waiting on someone's decision\.$/,
    );
  });

  it("does not say so to a reader who may release the run themselves", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 3, pending_approvals: 1 } });
    others.value = { ...NOTHING, approvals: 1, decidesAll: true };
    mount();

    expect(screen.getByText("1 action to approve")).toBeVisible();
    expect(screen.queryByText(/someone's decision/)).toBeNull();
  });

  it("does not say who has to decide before it knows what the reader may decide", () => {
    useUsageStatsMock.mockReturnValue({ usage: { total_runs: 3, pending_approvals: 1 } });
    others.value = { ...NOTHING, settled: false };
    mount();

    expect(screen.queryByText(/someone's decision/)).toBeNull();
  });

  describe("beside what ran in the reader's name", () => {
    const summary = () => document.querySelector("[data-page-summary]")!;

    it("says they ran none themselves, how many ran without them and where those are", () => {
      useUsageStatsMock.mockReturnValue({
        usage: { total_runs: 0, automatic_runs: 15, pending_approvals: 0 },
      });
      mount();

      expect(summary()).toHaveTextContent(
        /^You ran no agents yourself in this period\. 15 runs started automatically in your name\. See all 15\. Nothing is waiting on you\./,
      );
      expect(screen.getByRole("link", { name: "See all 15" })).toHaveAttribute(
        "href",
        "/runs?person=user-1&source=conversation&period=30d",
      );
    });

    it("counts both in the link, because the list it opens holds both", () => {
      useUsageStatsMock.mockReturnValue({
        usage: { total_runs: 3, automatic_runs: 1, pending_approvals: 0 },
      });
      mount();

      expect(summary()).toHaveTextContent(
        /^You ran agents 3 times in this period\. 1 run started automatically in your name\. See all 4\./,
      );
    });

    it("gives no link to a reader who may not open that list", () => {
      readsRuns.value = false;
      useUsageStatsMock.mockReturnValue({
        usage: { total_runs: 0, automatic_runs: 15, pending_approvals: 0 },
      });
      mount();

      expect(summary()).toHaveTextContent(/15 runs started automatically in your name\. Nothing/);
      expect(screen.queryByRole("link", { name: /See/ })).toBeNull();
    });

    it("says nothing about automatic runs when there were none", () => {
      useUsageStatsMock.mockReturnValue({
        usage: { total_runs: 1, automatic_runs: 0, pending_approvals: 0 },
      });
      mount();

      expect(summary()).toHaveTextContent(
        /^You ran an agent once in this period\. Nothing is waiting on you\./,
      );
    });
  });
});
