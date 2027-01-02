import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BackgroundWork, backgroundIssues, RECENT_BACKGROUND_RUNS } from "./background-work";
import { parsePeriodParam } from "@/lib/dashboard/period";
import { parseRunFilters } from "@/lib/runs/filter-params";
import { activityQuery } from "@/lib/runs/run-query";
import type { Watch } from "@/lib/watches-api";
import type { Trigger } from "@/types/triggers";
import type { AgentRun } from "@/types/runs";

const triggers = vi.fn<() => Trigger[]>(() => []);
const watches = vi.fn<() => Watch[]>(() => []);
const runsBy = vi.fn<(options: { surface?: string; statuses?: string[] }) => AgentRun[]>(() => []);
const runQueries = vi.fn();
/** Platform work of the agent's, which a list leaves out unless it is asked not to. */
const platformWork = vi.fn<() => AgentRun[]>(() => []);
const stillLoading = vi.fn<(options: { surface?: string }) => boolean>(() => false);

vi.mock("@/hooks/use-triggers", () => ({ useTriggers: () => ({ triggers: triggers() }) }));
vi.mock("@/hooks/use-watches", () => ({ useWatches: () => ({ watches: watches() }) }));
vi.mock("@/hooks/use-runs", () => ({
  useRuns: (
    agentId: string,
    options: {
      enabled?: boolean;
      surface?: string;
      statuses?: string[];
      includeBackground?: boolean;
    },
  ) => {
    runQueries(agentId, options);
    if (options.enabled === false) return { runs: [], total: 0, isLoading: false };
    const platform = platformWork().filter((run) => run.surface === options.surface);
    const leavesOut = options.includeBackground === false;
    const runs = [...runsBy(options), ...(leavesOut ? [] : platform)];
    return {
      runs,
      total: runs.length,
      backgroundLeftOut: leavesOut ? { run_count: platform.length } : null,
      isLoading: stillLoading(options),
    };
  },
}));

const trigger = (overrides: Partial<Trigger> = {}) =>
  ({ id: "t1", name: "Morning briefing", consecutive_failures: 0, ...overrides }) as Trigger;
const watch = (overrides: Partial<Watch> = {}) =>
  ({
    id: "w1",
    agent_id: "a1",
    title: "Inbox",
    stopped: null,
    consecutive_failures: 0,
    ...overrides,
  }) as Watch;
const run = (id: string, overrides: Partial<AgentRun> = {}) =>
  ({
    id,
    agent_id: "a1",
    surface: "schedule",
    surface_name: "schedule",
    status: "completed",
    started_at: new Date(Date.now() - 60_000).toISOString(),
    preview: null,
    trigger_id: null,
    ...overrides,
  }) as AgentRun;

describe("backgroundIssues", () => {
  it("names what stopped, cannot run, ran out of money or keeps failing", () => {
    const issues = backgroundIssues(
      [
        trigger({ id: "a", auto_stopped_at: "2026-12-01T00:00:00Z" }),
        trigger({ id: "b", setup_required: true }),
        trigger({ id: "c", paused_for_budget: true }),
        trigger({ id: "d", consecutive_failures: 2 }),
        trigger({ id: "e" }),
      ],
      [
        watch({ id: "x", auto_stopped_at: "2026-12-01T00:00:00Z" }),
        watch({ id: "y", consecutive_failures: 1 }),
        watch({ id: "z" }),
      ],
      3,
    );

    expect(issues.map((issue) => issue.kind)).toEqual([
      "routineStopped",
      "routineSetup",
      "routineBudget",
      "routineFailing",
      "watchStopped",
      "watchFailing",
      "runsFailed",
    ]);
  });

  it("has nothing to say about healthy work", () => {
    expect(backgroundIssues([trigger()], [watch()], 0)).toEqual([]);
  });
});

describe("BackgroundWork", () => {
  beforeEach(() => {
    triggers.mockReset().mockReturnValue([]);
    watches.mockReset().mockReturnValue([]);
    runsBy.mockReset().mockReturnValue([]);
    platformWork.mockReset().mockReturnValue([]);
    runQueries.mockReset();
    stillLoading.mockReset().mockReturnValue(false);
  });

  it("puts what needs attention above the routines and the latest runs below", () => {
    triggers.mockReturnValue([trigger({ setup_required: true })]);
    // Somebody else's agent's watch is not this agent's business.
    watches.mockReturnValue([watch({ agent_id: "other", stopped: { reason: "x" } as never })]);
    runsBy.mockImplementation(({ surface, statuses }) =>
      statuses
        ? [run("f1", { status: "failed" })]
        : surface === "schedule"
          ? [run("r1", { trigger_id: "t1", preview: "Summarise the inbox" })]
          : [run("r2", { surface: "proactive", surface_name: "watch_check" })],
    );

    render(
      <BackgroundWork agentId="a1" canViewRuns>
        <p>routines</p>
      </BackgroundWork>,
    );

    const attention = screen.getByRole("region", { name: "Needs attention" });
    expect(
      within(attention)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Morning briefing needs setting up before it can run",
      "1 routine run ended on a problem in the last 7 days",
    ]);
    const order = Array.from(
      document.querySelectorAll("[data-agent-background] > *"),
      (node) => node.textContent ?? "",
    );
    expect(order[0]).toContain("Needs attention");
    expect(order[1]).toBe("routines");
    expect(order[2]).toContain("Recent background runs");

    const routineRun = document.querySelector('[data-background-run="r1"]');
    expect(routineRun).toHaveAttribute("href", "/runs?run=r1");
    expect(routineRun).toHaveTextContent("Morning briefing");
    expect(routineRun).toHaveTextContent("Summarise the inbox");
    expect(document.querySelector('[data-background-run="r2"]')).toHaveTextContent("Watch check");
    expect(runQueries).toHaveBeenCalledWith(
      "a1",
      expect.objectContaining({ surface: "proactive", includeBackground: false }),
    );
  });

  it("opens the failed routine runs it counted", () => {
    vi.setSystemTime(new Date("2026-12-31T10:00:00Z"));
    runsBy.mockImplementation(({ statuses }) => (statuses ? [run("f1"), run("f2")] : []));
    render(<BackgroundWork agentId="a1" canViewRuns />);

    const link = screen.getByRole("link", {
      name: "2 routine runs ended on a problem in the last 7 days",
    });
    expect(link).toHaveAttribute(
      "href",
      "/runs?surface=schedule&status=problems&agent=a1&period=7d",
    );
    const opened = new URL(link.getAttribute("href")!, "https://console.test").searchParams;
    const listed = activityQuery(
      parseRunFilters(opened),
      parsePeriodParam(opened.get("period")),
      false,
    );
    expect(runQueries).toHaveBeenCalledWith("a1", { enabled: true, ...listed });
    vi.useRealTimers();
  });

  it("names each run as the run list does, and a routine's run as what it is", () => {
    runsBy.mockImplementation(({ surface }) =>
      surface === "schedule"
        ? [run("deleted-routine", { surface: "schedule", trigger_id: null })]
        : [
            run("watch", { surface: "proactive", surface_name: "watch_check" }),
            run("reply", { surface: "proactive", surface_name: "channel_reply" }),
            run("waiting", { surface: "proactive", surface_name: "platform_work" }),
          ],
    );

    render(<BackgroundWork agentId="a1" canViewRuns />);

    const row = (id: string) => document.querySelector(`[data-background-run="${id}"]`);
    expect(row("watch")).toHaveTextContent("Watch check");
    expect(row("reply")).toHaveTextContent("Channel reply");
    expect(row("waiting")).toHaveTextContent("Platform work");
    expect(row("deleted-routine")).toHaveTextContent("Routine run");
  });

  it("lists every check of a watch once, and says which found nothing", () => {
    const check = (id: string, overrides: Partial<AgentRun> = {}) =>
      run(id, { surface: "proactive", surface_name: "watch_check", ...overrides });
    const found = check("found", { preview: "Two reviews wait for you" });
    runsBy.mockImplementation(({ surface }) => {
      if (surface === "proactive") return [found];
      if (surface === "watch_check") return [check("empty", { found_nothing: true }), found];
      return [];
    });

    render(<BackgroundWork agentId="a1" canViewRuns />);

    const rows = [...document.querySelectorAll<HTMLElement>("[data-background-run]")];
    expect(rows.map((row) => row.dataset.backgroundRun).sort()).toEqual(["empty", "found"]);
    expect(rows.find((row) => row.dataset.backgroundRun === "empty")).toHaveTextContent(
      "Nothing new",
    );
    expect(rows.find((row) => row.dataset.backgroundRun === "found")).toHaveTextContent(
      "Two reviews wait for you",
    );
    expect(runQueries).toHaveBeenCalledWith("a1", { enabled: true, surface: "watch_check" });
  });

  it("lists only the latest few runs", () => {
    runsBy.mockImplementation(({ statuses }) =>
      statuses
        ? []
        : Array.from({ length: RECENT_BACKGROUND_RUNS }, (_, index) =>
            run(`r${index}`, {
              started_at: new Date(Date.now() - index * 60_000).toISOString(),
            }),
          ),
    );

    render(<BackgroundWork agentId="a1" canViewRuns />);

    expect(document.querySelectorAll("[data-background-run]")).toHaveLength(RECENT_BACKGROUND_RUNS);
  });

  it("names the watch that failed on its latest check", () => {
    watches.mockReturnValue([watch({ consecutive_failures: 1 })]);
    render(<BackgroundWork agentId="a1" canViewRuns />);

    expect(
      within(screen.getByRole("region", { name: "Needs attention" })).getByText(
        "Watch Inbox failed on its last check",
      ),
    ).toBeVisible();
  });

  it("asks for no runs and shows none to a reader without runs:view", () => {
    render(<BackgroundWork agentId="a1" canViewRuns={false} />);

    const asked = runQueries.mock.calls.map(([, options]) => options.enabled);
    expect(new Set(asked)).toEqual(new Set([false]));
    expect(screen.queryByText("Recent background runs")).toBeNull();
  });

  it.each([
    [
      "nightly suggestions",
      { surface: "proactive", surface_name: "platform_work", system_role: "daily_briefing" },
      "Daily briefing",
    ],
    [
      "memory upkeep",
      { surface: "proactive", surface_name: "platform_work", system_role: "memory_maintenance" },
      "Memory maint",
    ],
    ["follow-up questions", { surface: "follow_ups", surface_name: "follow_ups" }, "Follow-ups"],
  ])("says when only platform work ran, and lists it on request: %s", async (_what, work, name) => {
    platformWork.mockReturnValue([run("p1", work)]);
    render(<BackgroundWork agentId="a1" canViewRuns />);

    expect(screen.getByText("Only platform work ran here")).toBeVisible();
    expect(screen.queryByText("Nothing has run on its own yet")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Show platform work" }));

    const row = document.querySelector('[data-background-run="p1"]');
    expect(row).toHaveTextContent(name);
    expect(document.body).not.toHaveFocus();
    expect(document.activeElement).toContainElement(row as HTMLElement);
  });

  it.each([
    ["a routine's run", "schedule", {}],
    ["a watch's check that found nothing", "watch_check", { found_nothing: true }],
  ])("keeps to the agent's own runs when it has any: %s", (_what, asked, work) => {
    runsBy.mockImplementation(({ surface }) => (surface === asked ? [run("r1", work)] : []));
    platformWork.mockReturnValue([run("p1", { surface: "follow_ups" })]);
    render(<BackgroundWork agentId="a1" canViewRuns />);

    expect(document.querySelectorAll("[data-background-run]")).toHaveLength(1);
    expect(screen.queryByText("Only platform work ran here")).toBeNull();
    const followUps = runQueries.mock.calls.filter(([, query]) => query.surface === "follow_ups");
    expect(followUps.map(([, query]) => query.enabled)).not.toContain(true);
  });

  it("says nothing has run when nothing has", () => {
    render(<BackgroundWork agentId="a1" canViewRuns />);
    expect(screen.getByText("Nothing has run on its own yet.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Needs attention" })).toBeNull();
  });

  it("does not say so while the watches' checks are still on their way", () => {
    stillLoading.mockImplementation(({ surface }) => surface === "watch_check");
    render(<BackgroundWork agentId="a1" canViewRuns />);

    expect(screen.queryByText("Nothing has run on its own yet")).toBeNull();
  });
});
