import { useState } from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { DEFAULT_RUN_FILTERS } from "@/lib/runs/filter-params";
import { RunHistoryTab } from "./run-history-tab";
import type { Period } from "@/lib/dashboard/period";
import type { AgentRun } from "@/types/runs";

/**
 * The sort, the window and the "slow runs" preset - the controls #210 adds.
 *
 * All three are the server's over the whole narrowed set, so the assertion is on
 * the options `useRuns` is called with rather than on which rows come back: a
 * duration sort applied over one page of twenty-five sorts the wrong set, and a
 * test reading rows off the page would pass just as happily when it did.
 */

vi.mock("@/hooks/use-agent-card", () => ({
  useAgentCard: () => ({ data: { can_view_configuration: true } }),
}));

const useRunsMock = vi.fn();
const useVersionUsageMock = vi.fn();
// The tab gates its filters on runs:view and the filter bar gates its agent
// and version selects on agents:view; these tests exercise the sort and
// filter controls, so the holder is given everything - except the no-access
// case, which flips this off.
const holdsEverything = vi.hoisted(() => ({ value: true }));
vi.mock("@/hooks/use-agents", () => ({
  useJudges: () => ({ agents: [{ id: "judge-1", slug: "eval-judge", name: "Eval judge" }] }),
}));
// Unnarrowed, the rows come from the feed and otherwise from `/runs`; both are asked the
// same question, which is what these tests read.
vi.mock("@/hooks/use-rag-activity", async () => {
  const { activityQuery } = await import("@/lib/runs/run-query");
  type Ask = typeof import("@/hooks/use-rag-activity").useActivityRows;
  return {
    useActivityRows: (...[agentId, filters, period, options]: Parameters<Ask>) => {
      const { platformWorkShown, delegatedShown, enabled = true, ...order } = options;
      const query = activityQuery(filters, period, platformWorkShown, delegatedShown);
      const ask = useRunsMock;
      const answer = enabled
        ? ask(agentId ?? undefined, { ...query, ...order, enabled })
        : { runs: [], total: 0 };
      return { ...answer, rows: answer.runs, query, operation: undefined, showsCalls: false };
    },
  };
});
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => holdsEverything.value }),
  // The model facet reads the window's own labels, so a spec about the other
  // filters supplies a window with two of them and no more.
  useUsageStats: () => ({
    usage: {
      by_model: [
        { model_label: "gpt-4o-mini", runs: 3 },
        { model_label: "claude-sonnet-5", runs: 1 },
      ],
    },
    isLoading: false,
    isStale: false,
    error: null,
  }),
  // What the filter bar's selects offer. One agent and two versions are enough
  // to prove the narrowing each control asks for.
  useAgents: () => ({
    agents: [{ id: "agent-1", slug: "support-agent", name: "Support agent" }],
    isLoading: false,
  }),
  useAllAgentVersions: () => ({
    versions: [
      { id: "ver-2", version: 2 },
      { id: "ver-1", version: 1 },
    ],
    isLoading: false,
  }),
  useMembers: () => ({
    members: [{ user_id: "user-7", email: "kim@example.com", full_name: "Kim" }],
  }),
  useGroups: () => ({
    groups: [{ id: "group-1", name: "Sales", icon: null }],
    isLoading: false,
  }),
  // Mounted by the version strip when the tab is narrowed to an agent; an
  // empty window collapses the strip, which is all these tests need of it.
  useVersionUsage: (...args: unknown[]) => {
    useVersionUsageMock(...args);
    return { byVersion: [], isLoading: false, error: null, refetch: vi.fn() };
  },
}));
vi.mock("@/stores", () => ({
  useOrgStore: (selector: (state: { activeOrgId: string | null }) => unknown) =>
    selector({ activeOrgId: "org-1" }),
  // Read by the run table for the chat-behind-a-run link; nobody signed in
  // means no link, which is not what these tests are about.
  useAuthStore: (selector: (state: { user: null }) => unknown) => selector({ user: null }),
}));

function aRun(): AgentRun {
  return {
    id: "run-1",
    agent_id: "agent-1",
    agent_version_id: "version-1",
    user_id: "user-1",
    surface: "web",
    surface_name: "web",
    status: "completed",
    model_label: "openai · gpt-5",
    input_tokens: 1000,
    output_tokens: 100,
    cost_usd: "1.000000",
    cost_is_partial: false,
    logfire_trace_id: null,
    error: null,
    started_at: "2026-08-04T09:00:00Z",
    ended_at: "2026-08-04T09:00:30Z",
    parent_run_id: null,
    subagent_task_id: null,
    modality: "text",
    voice_chain: null,
    down_rated: false,
    conversation_id: null,
    provider: null,
  };
}

const PERIOD: Period = { preset: "30d", from: "2026-07-16", to: "2026-08-14" };

/**
 * The tab is controlled: its filters are the page's, because they are the URL's
 * (#768). So the harness holds them the way the page does - handed a `vi.fn()`
 * instead, every select in these specs would announce a change nobody applied.
 */
function ControlledTab(props: Partial<Parameters<typeof RunHistoryTab>[0]>) {
  const [filters, setFilters] = useState(DEFAULT_RUN_FILTERS);
  return (
    <RunHistoryTab
      agentId={null}
      period={PERIOD}
      filters={filters}
      onFiltersChange={setFilters}
      onAgentChange={vi.fn()}
      platformWorkShown={false}
      onPlatformWorkChange={vi.fn()}
      delegatedShown
      onShowDelegated={vi.fn()}
      onFocusRun={vi.fn()}
      {...props}
    />
  );
}

function renderTab(props: Partial<Parameters<typeof RunHistoryTab>[0]> = {}) {
  const result = render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ControlledTab {...props} />
    </NextIntlClientProvider>,
  );
  const filters = within(result.container).queryByRole("button", { name: /^Filters/ });
  if (filters) fireEvent.click(filters);
  return result;
}

/** The options the most recent `useRuns` call asked with. */
function lastOptions() {
  return useRunsMock.mock.calls.at(-1)?.[1];
}

/** Opens a heading's menu and picks an order from it. */
async function sortBy(heading: string, order: string) {
  await userEvent.click(screen.getByRole("button", { name: heading }));
  await userEvent.click(screen.getByRole("menuitemcheckbox", { name: order }));
}

beforeEach(() => {
  holdsEverything.value = true;
  useRunsMock.mockReset();
  useRunsMock.mockReturnValue({
    runs: [aRun()],
    total: 1,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
});

it("dims the last question's runs, not the filters, until the new answer is there", () => {
  useRunsMock.mockReturnValue({
    runs: [aRun()],
    total: 1,
    isStale: true,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
  renderTab();

  expect(screen.getByRole("table").closest("[aria-busy='true']")).toHaveClass("opacity-50");
  const filters = screen.getByRole("button", { name: /^Filters/ });
  expect(filters.closest("[aria-busy='true']")).toBeNull();
});

describe("a count held over from the last question", () => {
  const LEFT_OUT = { run_count: 37, cost_usd: "1.30", partial_run_count: 0 };
  const held = (selector: string) =>
    screen.getByText(selector, { exact: false }).closest("[aria-busy='true']");

  it("is dimmed with the pager and what was left out, until the new answer is there", () => {
    useRunsMock.mockReturnValue({
      runs: [aRun()],
      total: 120,
      backgroundLeftOut: LEFT_OUT,
      isStale: true,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderTab();

    expect(held("1–50 of 120")).toHaveClass("opacity-50");
    expect(held("are left out: 37 runs")).toHaveClass("opacity-50");
  });

  it("is that of every page, so turning one dims only the rows", async () => {
    const answer = {
      runs: [aRun()],
      total: 120,
      backgroundLeftOut: LEFT_OUT,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    };
    useRunsMock.mockImplementation((_agent, options: { skip: number }) => ({
      ...answer,
      isStale: options.skip > 0,
    }));
    renderTab();

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));

    expect(screen.getByRole("table").closest("[aria-busy='true']")).not.toBeNull();
    expect(held("51–100 of 120")).toBeNull();
    expect(held("are left out: 37 runs")).toBeNull();
  });

  it("says nothing of its empty list, which was the answer to something else", () => {
    useRunsMock.mockReturnValue({
      runs: [],
      total: 0,
      isStale: true,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderTab();

    expect(screen.queryByText("No runs in this window")).toBeNull();
    expect(document.querySelector("table[aria-busy='true']")).toBeVisible();
  });
});

describe("run history controls", () => {
  it("opens on the feed - newest first, over the page's window", () => {
    renderTab();

    expect(lastOptions()).toEqual({
      startedFrom: "2026-07-16T00:00:00.000Z",
      startedTo: "2026-08-14T23:59:59.999Z",
      orderBy: "started_at",
      descending: true,
      tookOverMs: undefined,
      rated: undefined,
      statuses: undefined,
      surface: undefined,
      // No source, so a link to a platform agent's run lands on a listed row.
      source: undefined,
      includeBackground: false,
      userId: undefined,
      agentVersionId: undefined,
      skip: 0,
      enabled: true,
    });
  });

  it("opens sorted by duration when the dashboard's p95 link asks for it", () => {
    renderTab({ initialDurationSort: true });

    expect(lastOptions()).toMatchObject({ orderBy: "duration", descending: true });
  });

  it("widens the window's dates into whole-day instants for the query", () => {
    // The period is inclusive whole days, so the last day must reach its final
    // instant - cut at midnight it silently drops the day the reader picked.
    renderTab({ period: { preset: "custom", from: "2026-08-01", to: "2026-08-31" } });

    expect(lastOptions()).toMatchObject({
      startedFrom: "2026-08-01T00:00:00.000Z",
      startedTo: "2026-08-31T23:59:59.999Z",
    });
  });

  it("offers no canned views, only the filters and the sort", async () => {
    // "All runs" and "Slow runs" were two buttons for one query the Took
    // header already answers - and "slow" was a fixed thirty seconds, which is
    // a definition rather than a question. The filter behind them is gone from
    // the wire and from the route.
    renderTab();

    expect(screen.queryByRole("button", { name: "Slow runs" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "All runs" })).not.toBeInTheDocument();
    expect(lastOptions()).not.toHaveProperty("tookOverMs");
  });

  it("the Took header asks for either end of the duration sort", async () => {
    renderTab();

    await sortBy("Took", "Longest first");
    expect(lastOptions()).toMatchObject({ orderBy: "duration", descending: true });

    await sortBy("Took", "Shortest first");
    expect(lastOptions()).toMatchObject({ orderBy: "duration", descending: false });
  });

  it("the Started header reverses the feed without leaving it", async () => {
    renderTab();

    await sortBy("Started", "Oldest first");

    expect(lastOptions()).toMatchObject({ orderBy: "started_at", descending: false });
  });

  it("the Cost header asks for the most expensive of the whole set", async () => {
    renderTab();

    await sortBy("Cost", "Highest first");

    expect(lastOptions()).toMatchObject({ orderBy: "cost", descending: true });
  });

  it("the Tokens header asks for the heaviest of the whole set", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("button", { name: "Columns" }));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "Tokens" }));
    await userEvent.keyboard("{Escape}");
    await sortBy("Tokens", "Highest first");

    expect(lastOptions()).toMatchObject({ orderBy: "tokens", descending: true });
    await userEvent.click(screen.getByRole("button", { name: "Columns" }));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "Tokens" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("columnheader", { name: /Tokens/ })).toBeNull();
    expect(lastOptions()).toMatchObject({ orderBy: "started_at", descending: true });
  });

  it("narrows to one status the server filters by", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Failed" }));

    expect(lastOptions()).toMatchObject({ statuses: ["failed"] });
  });

  it("problems is failed, stopped-by-budget and stopped-for-looping together", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Problems" }));

    expect(lastOptions()).toMatchObject({
      statuses: ["failed", "budget_exceeded", "guardrail_blocked", "loop_stopped"],
    });
  });

  it("lists the problems and the partial answers in one choice", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Problems and partial answers" }));

    expect(lastOptions()).toMatchObject({
      statuses: ["failed", "budget_exceeded", "guardrail_blocked", "loop_stopped"],
      partial: true,
    });
  });

  it("lists the partial answers alone, and the completions without them", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Partial answers" }));
    expect(lastOptions()).toMatchObject({ partial: true });
    expect(lastOptions().statuses).toBeUndefined();

    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Completed in full" }));
    expect(lastOptions()).toMatchObject({ statuses: ["completed"], partial: false });
  });

  it("names the judge on its grading runs, which other agent lists leave out", () => {
    useRunsMock.mockReturnValue({
      runs: [{ ...aRun(), agent_id: "judge-1", surface: "eval", surface_name: "eval" }],
      total: 1,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderTab();
    expect(screen.getAllByText("Eval judge").length).toBeGreaterThan(0);
  });

  it("narrows to the work of one source", async () => {
    renderTab();

    for (const [option, source] of [
      ["Agent work", "conversation"],
      ["Started by a person", "person"],
      ["Improve and evals", "evaluation"],
      ["System agents", "system"],
      ["Platform work", "platform_work"],
    ]) {
      await userEvent.click(screen.getByRole("combobox", { name: "Source" }));
      await userEvent.click(screen.getByRole("option", { name: option }));
      expect(lastOptions()).toMatchObject({ source });
    }
  });

  it("narrows to one surface", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Surface" }));
    await userEvent.click(screen.getByRole("option", { name: "Slack" }));

    expect(lastOptions()).toMatchObject({ surface: "slack" });
  });

  it("narrows to voice calls", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Kind" }));
    await userEvent.click(screen.getByRole("option", { name: "Voice calls" }));

    expect(lastOptions()).toMatchObject({ modality: "voice" });
  });

  it("asks for the runs people liked, not only the ones they did not", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Rating" }));
    await userEvent.click(screen.getByRole("option", { name: "Rated up" }));

    expect(lastOptions()).toMatchObject({ rated: "up" });
  });

  it("narrows to one person's runs", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Person" }));
    await userEvent.click(screen.getByRole("option", { name: "Kim" }));

    expect(lastOptions()).toMatchObject({ userId: "user-7" });
  });

  it("narrows to one group's people", async () => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Group" }));
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));

    expect(lastOptions()).toMatchObject({ groupId: "group-1" });
  });

  it("compares versions over the delegated runs the list shows, or without them", () => {
    renderTab({ agentId: "agent-1" });
    expect(useVersionUsageMock.mock.lastCall?.[2]).toEqual({ delegated: true });

    cleanup();
    renderTab({ agentId: "agent-1", delegatedShown: false });
    expect(useVersionUsageMock.mock.lastCall?.[2]).toEqual({ delegated: false });
  });

  it("compares an agent's versions over everybody's runs, never over one group's", () => {
    renderTab({ agentId: "agent-1" });
    expect(useVersionUsageMock).toHaveBeenCalled();

    cleanup();
    useVersionUsageMock.mockClear();
    renderTab({ agentId: "agent-1", filters: { ...DEFAULT_RUN_FILTERS, groupId: "group-1" } });
    expect(useVersionUsageMock).not.toHaveBeenCalled();
  });

  it("hands a picked agent to the page, which owns that narrowing", async () => {
    const onAgentChange = vi.fn();
    renderTab({ onAgentChange });

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: "Support agent" }));

    expect(onAgentChange).toHaveBeenCalledWith("agent-1");
  });

  it("narrows to one version, offered only when an agent is", async () => {
    renderTab();
    expect(screen.queryByRole("combobox", { name: "Version" })).toBeNull();

    renderTab({ agentId: "agent-1" });
    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    await userEvent.click(screen.getByRole("option", { name: "v2" }));

    expect(lastOptions()).toMatchObject({ agentVersionId: "ver-2" });
  });

  it("pages through the whole narrowed set, and says where the reader is", async () => {
    useRunsMock.mockReturnValue({
      runs: [aRun()],
      total: 120,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderTab();

    expect(screen.getByText("1–50 of 120")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));

    expect(lastOptions()).toMatchObject({ skip: 50 });
    expect(screen.getByText("51–100 of 120")).toBeInTheDocument();
  });

  it("goes to the last page there is when the list got shorter than the page being read", async () => {
    let total = 120;
    useRunsMock.mockImplementation((_agent, options: { skip: number }) => ({
      runs: options.skip < total ? [aRun()] : [],
      total,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    }));
    const { rerender } = renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByText("101–120 of 120")).toBeInTheDocument();

    total = 60;
    rerender(
      <NextIntlClientProvider locale="en" messages={messages}>
        <ControlledTab />
      </NextIntlClientProvider>,
    );

    expect(screen.getByText("51–60 of 60")).toBeInTheDocument();
    expect(lastOptions()).toMatchObject({ skip: 50 });
  });

  it("snaps back to the first page when a filter redefines the set", async () => {
    // Page three of the failed runs is not page three of everything: a filter
    // change that kept the offset would show an arbitrary slice.
    useRunsMock.mockReturnValue({
      runs: [aRun()],
      total: 120,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderTab();

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(lastOptions()).toMatchObject({ skip: 50 });

    await userEvent.click(screen.getByRole("button", { name: /^Filters/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Failed" }));

    expect(lastOptions()).toMatchObject({ statuses: ["failed"], skip: 0 });
  });

  it("opens a run's detail when its row is clicked", async () => {
    const onFocusRun = vi.fn();
    renderTab({ onFocusRun });

    expect(screen.getByRole("columnheader", { name: "Person" })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: "Model" })).toBeVisible();
    expect(screen.getByText("gpt-5")).toBeVisible();
    await userEvent.click(screen.getByText("gpt-5"));

    expect(onFocusRun).toHaveBeenCalledWith("run-1");
  });

  it("widens from one agent back to every agent", async () => {
    const onAgentChange = vi.fn();
    renderTab({ agentId: "agent-1", onAgentChange });
    await userEvent.click(screen.getByRole("button", { name: "Show every agent" }));
    expect(onAgentChange).toHaveBeenCalledWith(null);
  });

  it("asks again when the history could not be read", async () => {
    const refetch = vi.fn();
    useRunsMock.mockReturnValue({
      runs: [],
      total: 0,
      isLoading: false,
      error: new Error("down"),
      refetch,
    });
    renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("drops the version narrowing when the agent changes under it", async () => {
    // v2 of one agent is not a version of the next: carried across, the filter
    // would silently empty the other agent's history.
    renderTab({ agentId: "agent-1" });

    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    await userEvent.click(screen.getByRole("option", { name: "v2" }));
    expect(lastOptions()).toMatchObject({ agentVersionId: "ver-2" });

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: "All agents" }));

    expect(lastOptions()).toMatchObject({ agentVersionId: undefined });
  });

  it("says the filters emptied the list, not that nothing has ever run", async () => {
    useRunsMock.mockReturnValue({
      runs: [],
      total: 0,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    });
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Surface" }));
    await userEvent.click(screen.getByRole("option", { name: "Slack" }));

    expect(screen.getByText("No runs match these filters")).toBeInTheDocument();
    expect(screen.queryByText("No runs in this window")).not.toBeInTheDocument();
  });

  it("keeps the export inside the card, beside the filters it exports the result of", () => {
    renderTab();

    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
  });

  it("clears the dashboard's ?sort hand-off the moment the reader re-sorts", async () => {
    // The parameter is a hand-off, not state the tab mirrors: left standing, a
    // copied link reasserts the duration sort over whatever was chosen here.
    window.history.replaceState({}, "", "/runs?sort=duration");
    renderTab({ initialDurationSort: true });

    await sortBy("Started", "Oldest first");

    expect(lastOptions()).toMatchObject({ orderBy: "started_at" });
    expect(new URL(window.location.href).searchParams.get("sort")).toBeNull();
  });

  it("asks for nothing without runs:view, and says whose decision that is", () => {
    holdsEverything.value = false;
    renderTab();

    expect(useRunsMock).not.toHaveBeenCalled();
    expect(screen.getByText("No access to run activity")).toBeInTheDocument();
    expect(screen.queryByText("No runs in this window")).toBeNull();
    expect(screen.queryByRole("button", { name: "Export CSV" })).toBeNull();
  });
});

describe("the model narrowing", () => {
  it("asks the server for one model's runs, and exports the same set", async () => {
    // The dashboard's model card links here with `?model=`; the tab has to ask
    // for that set rather than for the window's whole history, and the export
    // beside it has to be the file of what is on screen (#763's rule, #768's
    // hand-off).
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
    await userEvent.click(await screen.findByRole("option", { name: "gpt-4o-mini" }));

    expect(lastOptions()).toMatchObject({ modelLabel: "gpt-4o-mini" });
  });

  it.each([
    ["Only test runs", true],
    ["Without test runs", false],
  ])("narrows to the Builder's test runs or away from them (%s)", async (option, isTest) => {
    renderTab();

    await userEvent.click(screen.getByRole("combobox", { name: "Test runs" }));
    await userEvent.click(await screen.findByRole("option", { name: option }));

    expect(lastOptions()).toMatchObject({ isTest });
  });
});
