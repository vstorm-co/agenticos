import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SpendTab } from "./spend-tab";
import type { Period } from "@/lib/dashboard/period";
import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import { parseRunFilters, showsPlatformWork, type SpendFacet } from "@/lib/runs/filter-params";
import { activityQuery, runListParams } from "@/lib/runs/run-query";
import { useOrgStore } from "@/stores";
import type { CostByAgent, CostByPlatformWork, CostSummary } from "@/types/runs";

/**
 * The Spend table with money in it.
 *
 * One table, five facets. The cases here are the ones that decide whether the
 * slices *add up*: a vendor recorded before the column existed and a key since
 * deleted are kept and muted rather than dropped, because the money was spent
 * either way and a breakdown that quietly stops summing to the total is worse
 * than one with an honest "not recorded" line in it.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: vi.fn(), raw: vi.fn() } };
});
vi.mock("@/lib/file-access", async (original) => ({
  ...(await original<typeof import("@/lib/file-access")>()),
  saveBlob: vi.fn(),
}));

// The tab and its export are both gated on `runs:view`; the holder is the
// default so every table case reads as before, and the no-access case flips it.
const holdsRunsView = vi.hoisted(() => ({ value: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => holdsRunsView.value, isLoading: false }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-07-16", to: "2026-08-14" };

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** The tab with its slice and its group held outside it, as the page's address holds them. */
function Tab({
  period = PERIOD,
  periodControl,
  opensOn,
}: {
  period?: Period;
  periodControl?: ReactNode;
  opensOn?: string;
}) {
  const [slice, setSlice] = useState<SpendFacet>("agent");
  const [groupId, setGroupId] = useState<string | null>(opensOn ?? null);
  return (
    <SpendTab
      period={period}
      periodControl={periodControl}
      groupId={groupId ?? undefined}
      onGroupChange={setGroupId}
      facet={slice}
      onFacetChange={setSlice}
    />
  );
}

function serve(spend: Partial<CostSummary>) {
  vi.mocked(apiClient.get).mockResolvedValue({
    period_days: 30,
    from_date: "2026-07-08T00:00:00Z",
    to_date: null,
    month_to_date_usd: "0.00",
    partial_run_count: 0,
    by_agent: [],
    by_provider: [],
    by_key: [],
    by_day: [],
    cache_by_agent_model: [],
    ...spend,
  });
}

/** The table row holding `label`, so a figure is read against its own subject. */
function row(label: string): HTMLElement {
  // `getAllByText`, because the Spending-the-most card names an agent too: the
  // one inside a `tr` is the breakdown's own row.
  const found = screen
    .getAllByText(label)
    .map((node) => node.closest<HTMLElement>("tr"))
    .find((node) => node !== null);
  if (found === undefined || found === null) throw new Error(`no spend row for ${label}`);
  return found;
}

function cells(label: string): (string | null)[] {
  return [...row(label).querySelectorAll("td")].slice(1).map((cell) => cell.textContent);
}

async function facet(name: string) {
  // findBy, because the facet choice renders only once /spend has answered.
  await userEvent.click(await screen.findByRole("radio", { name }));
}

beforeEach(() => {
  holdsRunsView.value = true;
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.raw).mockReset();
});

describe("the vendor and key facets", () => {
  it("names each vendor with what it was paid", async () => {
    serve({
      by_provider: [
        { provider: "openai", cost_usd: "1.5000", run_count: 12 },
        { provider: "anthropic", cost_usd: "0.2500", run_count: 3 },
      ],
    });

    render(<Tab />, { wrapper });
    await facet("By provider");

    expect(await screen.findByText("openai")).toBeVisible();
    expect(cells("openai")).toEqual(["12", "86%", "$1.50"]);
    expect(cells("anthropic")).toEqual(["3", "14%", "$0.25"]);
  });

  it("keeps spend from before the vendor was recorded, and says so", async () => {
    // Dropping the row would make the column stop summing to the total above it.
    // Folding it into a named vendor would be worse: an invoice checked against
    // it would disagree, and nothing on screen would say why.
    serve({ by_provider: [{ provider: null, cost_usd: "0.4000", run_count: 2 }] });

    render(<Tab />, { wrapper });
    await facet("By provider");

    expect(await screen.findByText("Not recorded")).toBeVisible();
    expect(row("Not recorded")).toHaveTextContent("$0.40");
  });

  it("names the key each run was billed through", async () => {
    // How a leaked or misused credential is found: not which vendor was paid,
    // but which key it was paid with.
    serve({
      by_key: [
        { secret_id: "sec-1", label: "OpenAI · production", cost_usd: "2.0000", run_count: 8 },
      ],
      by_day: [],
    });

    render(<Tab />, { wrapper });
    await facet("By key");

    expect(await screen.findByText("OpenAI · production")).toBeVisible();
    expect(cells("OpenAI · production")).toEqual(["8", "100%", "$2.00"]);
  });

  it("shows where the prompt cache did not hold, under the breakdown", async () => {
    serve({
      cache_by_agent_model: [
        {
          agent_id: "a-1",
          agent_slug: "clerk",
          agent_name: "Billing clerk",
          model_label: "gpt-4.1",
          busts: 3,
          expiries: 0,
          missed_tokens: 12000,
          run_count: 2,
        },
      ],
    });

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Prompt cache")).toBeVisible();
    expect(screen.getByText("gpt-4.1")).toBeVisible();
  });

  it("still accounts for a key that has since been deleted", async () => {
    // Rotating a key must not silently take its spend out of the history.
    serve({ by_key: [{ secret_id: null, label: null, cost_usd: "0.7500", run_count: 4 }] });

    render(<Tab />, { wrapper });
    await facet("By key");

    expect(await screen.findByText("Deleted key")).toBeVisible();
    expect(row("Deleted key")).toHaveTextContent("$0.75");
  });

  it("says so when the request answered with no body at all", async () => {
    // A 200 with nothing in it is not the failure the error state catches, and it
    // used to be seven `?? []` fallbacks scattered down the component - none of
    // them reachable by a test, and together a tab that would have drawn "$0.00"
    // and empty tables for an answer nobody received.
    vi.mocked(apiClient.get).mockResolvedValue(undefined);

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Spend could not be read")).toBeVisible();
  });

  it("asks for the summary again when a failed read is retried", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("unreachable"));
    serve({
      by_provider: [{ provider: "openai", cost_usd: "1.5000", run_count: 12 }],
    });

    render(<Tab />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));

    await facet("By provider");
    expect(await screen.findByText("openai")).toBeVisible();
    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("slices by the facet picked from the phone's select", async () => {
    serve({
      by_provider: [{ provider: "openai", cost_usd: "1.5000", run_count: 12 }],
    });

    render(<Tab />, { wrapper });
    await userEvent.click(await screen.findByRole("combobox", { name: "Slice spend by" }));
    await userEvent.click(await screen.findByRole("option", { name: "By provider" }));

    expect(await screen.findByText("openai")).toBeVisible();
    expect(row("openai")).toHaveTextContent("$1.50");
  });

  it("says nothing spent when a facet genuinely has no rows", async () => {
    serve({});

    render(<Tab />, { wrapper });
    await facet("By provider");

    // The empty sentence rather than the failed one -
    // `tab-failures.integration.test.tsx` covers the difference between them.
    expect(await screen.findByText("Nothing spent yet.")).toBeVisible();
  });

  it("hands the person facet to its own table", async () => {
    // The by-person breakdown reads a different endpoint with its own paging, so
    // it is its own component - this only proves the pill actually mounts it
    // (its behaviour lives in spend-by-person.integration.test.tsx).
    serve({});

    render(<Tab />, { wrapper });
    await facet("By person");

    expect(await screen.findByText("Nobody has run anything yet.")).toBeVisible();
  });
});

describe("the rows against the bill", () => {
  const LINE = /^\$0\.60 of the spend above is in no row of this table, for example indexing/;
  const RUNS = "Runs counts every run, also platform work and tasks one agent gave to another.";
  const ROWS: Partial<CostSummary> = {
    by_agent: [
      agentRow({ cost_usd: "1.00", background_usd: "0.25" }),
      agentRow({ agent_id: "a2", agent_name: "Clerk", cost_usd: "0.40" }),
    ],
    by_provider: [
      { provider: "openai", cost_usd: "1.10", run_count: 4 },
      { provider: null, cost_usd: "0.30", run_count: 1 },
    ],
    by_key: [{ secret_id: null, label: null, cost_usd: "1.40", run_count: 5 }],
  };

  it("says under every table how much of the bill is in none of its rows", async () => {
    serve({ ...ROWS, window_cost_usd: "2.00" });
    render(<Tab />, { wrapper });

    expect(await screen.findByText(LINE)).toBeVisible();
    expect(screen.queryByText(RUNS)).toBeNull();
    for (const slice of ["By provider", "By key"]) {
      await facet(slice);
      expect(screen.getByText(LINE)).toBeVisible();
      // The column it explains is not on a phone.
      expect(screen.getByText(RUNS)).toHaveClass("max-sm:hidden");
    }
  });

  it("marks the amount as a guess when the bill is one", async () => {
    serve({
      ...ROWS,
      window_cost_usd: "2.00",
      window_retained_usd: "0.10",
      from_date: "2026-07-08T00:00:00Z",
    });
    render(<Tab />, { wrapper });
    expect(await screen.findByText(/^≈ \$0\.60 of the spend above/)).toBeVisible();
  });

  it.each([
    ["the rows hold it all", { window_cost_usd: "1.40" }, undefined],
    ["the bill is not known", {}, undefined],
    ["the bill is one group's", { window_cost_usd: "2.00" }, "group-1"],
  ])("says nothing when %s", async (_when, bill, group) => {
    serve({ ...ROWS, ...bill });
    render(<Tab opensOn={group} />, { wrapper });

    for (const slice of ["By agent", "By provider", "By key"]) {
      await facet(slice);
      expect(screen.queryByText(/of the spend above/)).toBeNull();
    }
  });

  it("explains no count above a table without rows", async () => {
    serve({ window_cost_usd: "0.60" });
    render(<Tab />, { wrapper });
    for (const slice of ["By provider", "By key"]) {
      await facet(slice);
      expect(screen.getByText(LINE)).toBeVisible();
      expect(screen.queryByText(RUNS)).toBeNull();
    }
  });
});

describe("the unpriced-runs caveat over the whole window", () => {
  it("says how many of the window's runs could not be priced", async () => {
    // The one caveat that governs every figure below: the slices are a floor
    // by exactly this many, and saying so once at the top is what stops a reader
    // treating the totals as exact.
    serve({ partial_run_count: 3, month_to_date_usd: "31.20" });

    render(<Tab />, { wrapper });

    expect(
      await screen.findByText(
        /3 runs in this window could not be priced, so the real amounts may be higher/,
      ),
    ).toBeVisible();
  });

  it("says nothing when every run in the window was priced", async () => {
    serve({ partial_run_count: 0 });

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Where the money went")).toBeVisible();
    expect(screen.queryByText(/could not be priced/)).toBeNull();
  });
});

function agentRow(overrides: Partial<CostByAgent> = {}): CostByAgent {
  return {
    agent_id: "agent-1",
    agent_name: "Billing clerk",
    agent_slug: "analyst",
    // Null on every row this endpoint returns. It is populated only on the usage
    // email's per-model rows, which is the whole reason the tab must not read it.
    model_label: null,
    cost_usd: "1.2500",
    run_count: 5,
    partial_run_count: 0,
    month_to_date_usd: "1.2500",
    monthly_cap_usd: null,
    ...overrides,
  };
}

describe("the agent facet, which is the tab's opening view", () => {
  it("draws the picture and the colour each agent was given, in both tables", async () => {
    const pictured = { agent_id: "a-1", agent_name: "Pictured", agent_has_avatar: true };
    const coloured = { agent_id: "a-2", agent_name: "Coloured", agent_avatar_color: 4 };
    const cache = {
      agent_slug: "analyst",
      model_label: null,
      busts: 1,
      expiries: 0,
      missed_tokens: 10,
      run_count: 1,
    };
    serve({
      by_agent: [agentRow(pictured), agentRow(coloured)],
      cache_by_agent_model: [
        { ...cache, ...pictured },
        { ...cache, ...coloured },
      ],
    });

    const { container } = render(<Tab />, { wrapper });
    await screen.findAllByText("Pictured");

    const faces = (id: string) => [...container.querySelectorAll(`[data-agent-avatar="${id}"]`)];
    expect(faces("a-1")).toHaveLength(2);
    // An uploaded picture is waited for, so no generated face stands in for it.
    for (const face of faces("a-1")) expect(face.querySelector("svg")).toBeNull();
    expect(faces("a-2")).toHaveLength(2);
    for (const face of faces("a-2")) {
      expect(face.querySelector("g.mo-root path")).toHaveStyle({ fill: "var(--avatar-4)" });
    }
  });

  it("names the agent, which is what the row is", async () => {
    // It rendered `model_label` here once, which this endpoint sends as null on
    // every row - so the column read "-" all the way down. Before the backend
    // grouped by agent it read model labels, and one agent run on two models was
    // two rows with no agent named on either.
    serve({ by_agent: [agentRow()] });

    render(<Tab />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(row("Billing clerk")).toHaveTextContent("5");
    expect(row("Billing clerk")).toHaveTextContent("$1.25");
  });

  it("groups one agent into one row whatever it ran on", async () => {
    serve({ by_agent: [agentRow(), agentRow({ agent_id: "agent-2", agent_name: "Researcher" })] });

    render(<Tab />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(screen.getByText("Researcher")).toBeVisible();
  });

  it("marks a cost that is only a floor, and says by how many runs", async () => {
    // The count, not just a marker: "3 runs could not be priced" is actionable
    // where a bare figure a reader has to take on trust is not.
    serve({ by_agent: [agentRow({ run_count: 40, partial_run_count: 3 })] });

    render(<Tab />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(
      screen.getByRole("button", { name: /^3 runs behind this amount could not be priced/ }),
    ).toBeVisible();
  });

  it("says nothing about pricing when every run was priced", async () => {
    serve({ by_agent: [agentRow({ partial_run_count: 0 })] });

    render(<Tab />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(screen.queryByTitle(/could not be priced/)).toBeNull();
  });

  it("still accounts for an agent that has since been deleted", async () => {
    serve({ by_agent: [agentRow({ agent_name: null })] });

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Deleted agent")).toBeVisible();
  });

  it("says nothing spent yet when no agent has cost anything", async () => {
    serve({ by_agent: [] });

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Nothing spent yet.")).toBeVisible();
  });
});

describe("an agent's name", () => {
  /** What Activity asks the server for when somebody follows the link in this row. */
  function opened(name: string): Record<string, string> {
    const link = within(row(name)).getByRole("link", { name });
    const address = new URL(link.getAttribute("href")!, "http://localhost");
    expect(address.pathname).toBe("/runs");
    expect(address.searchParams.get("period")).toBe("30d");
    const filters = parseRunFilters(address.searchParams);
    const query = activityQuery(
      filters,
      PERIOD,
      showsPlatformWork(address.searchParams.get("background"), filters),
      address.searchParams.get("delegated") !== "hide",
    );
    return runListParams(address.searchParams.get("agent")!, query);
  }

  const WINDOW = {
    started_from: "2026-07-16T00:00:00.000Z",
    started_to: "2026-08-14T23:59:59.999Z",
  };

  it.each([
    ["the organization's", undefined, {}],
    ["one group's", "group-1", { group_id: "group-1" }],
  ])("opens the runs its row counts, on %s spend", async (_whose, opensOn, group) => {
    serve({
      by_agent: [
        agentRow({ run_count: 7, background_run_count: 2, background_usd: "0.2500" }),
        agentRow({
          agent_id: "agent-2",
          agent_name: "Starter",
          run_count: 4,
          background_run_count: 4,
          background_usd: "1.2500",
        }),
      ],
    });
    render(<Tab opensOn={opensOn} />, { wrapper });
    await screen.findAllByText("Billing clerk");

    expect(opened("Billing clerk")).toEqual({
      ...WINDOW,
      ...group,
      agent_id: "agent-1",
      include_background: "false",
    });
    expect(opened("Starter")).toMatchObject({
      ...WINDOW,
      ...group,
      agent_id: "agent-2",
      source: "platform_work",
    });
  });

  it("opens nothing where the agent did nothing in this window", async () => {
    serve({ by_agent: [agentRow({ run_count: 0, cost_usd: "0", month_to_date_usd: "3.00" })] });
    render(<Tab />, { wrapper });

    expect(await screen.findByText("Billing clerk")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Billing clerk" })).toBeNull();
  });
});

describe("the platform work facet", () => {
  const KINDS: CostByPlatformWork[] = [
    { kind: "watch_check", cost_usd: "0.6000", run_count: 31, partial_run_count: 0 },
    { kind: "daily_briefing", cost_usd: "0.4200", run_count: 14, partial_run_count: 2 },
    { kind: "memory_maintenance", cost_usd: "0.1800", run_count: 9, partial_run_count: 0 },
    { kind: "follow_ups", cost_usd: "0.0600", run_count: 6, partial_run_count: 0 },
    { kind: "other", cost_usd: "0.0500", run_count: 1, partial_run_count: 0 },
    { kind: "channel_decision", cost_usd: "0.0400", run_count: 4, partial_run_count: 0 },
  ];

  it("names each kind with its runs, its share and what it cost", async () => {
    serve({ by_platform_work: KINDS });
    render(<Tab />, { wrapper });
    await facet("Platform work");

    expect(cells("Watch checks that found nothing")).toEqual(["31", "44%", "$0.60"]);
    expect(cells("Memory maintenance (system)")).toEqual(["9", "13%", "$0.18"]);
    expect(cells("Follow-ups")).toEqual(["6", "4%", "$0.06"]);
    expect(cells("Other platform work")).toEqual(["1", "4%", "$0.05"]);
    expect(cells("Channel participation decision (system)")).toEqual(["4", "3%", "$0.04"]);
    expect(
      within(row("Daily briefing (system)")).getByRole("button", {
        name: /^2 runs behind this amount could not be priced/,
      }),
    ).toBeVisible();
    expect(screen.getByText(/^The daily briefing, memory maintenance/)).toBeVisible();
  });

  it.each([
    [undefined, {}],
    ["group-1", { group_id: "group-1" }],
  ])("opens the runs a row counts, for the group %s", async (opensOn, group) => {
    serve({ by_platform_work: KINDS });
    render(<Tab opensOn={opensOn} />, { wrapper });
    await facet("Platform work");

    const link = screen.getByRole("link", { name: "Other platform work" });
    const { searchParams } = new URL(link.getAttribute("href")!, "http://localhost");
    const filters = parseRunFilters(searchParams);
    const query = activityQuery(filters, PERIOD, showsPlatformWork(null, filters));

    expect(searchParams.get("period")).toBe("30d");
    expect(runListParams(undefined, query)).toEqual({
      started_from: "2026-07-16T00:00:00.000Z",
      started_to: "2026-08-14T23:59:59.999Z",
      source: "platform_work",
      platform_work_kind: "other",
      ...group,
    });
  });

  it("says that there was none, and does not say so of an answer without it", async () => {
    serve({ by_platform_work: [] });
    const { unmount } = render(<Tab />, { wrapper });
    await facet("Platform work");
    expect(await screen.findByText("No platform work in this window")).toBeVisible();
    expect(screen.queryByText(/^The daily briefing/)).toBeNull();
    unmount();

    serve({});
    render(<Tab />, { wrapper });
    await facet("Platform work");
    expect(await screen.findByText("Spend could not be read")).toBeVisible();
    expect(screen.queryByText("No platform work in this window")).toBeNull();
  });
});

/** The summary tile called `label`: its figure and the line under it. */
function tile(label: string): HTMLElement | null {
  return screen.getByTitle(label).parentElement;
}

describe("platform work on the agent facet", () => {
  const clerk = agentRow({
    cost_usd: "1.2500",
    run_count: 7,
    background_usd: "0.2500",
    background_run_count: 2,
  });
  const starter = agentRow({
    agent_id: "agent-2",
    agent_name: "Starter",
    cost_usd: "3.0000",
    run_count: 40,
    background_usd: "3.0000",
    background_run_count: 40,
  });

  it("is a column of its own, and is in no other figure of the row", async () => {
    serve({ by_agent: [clerk] });

    render(<Tab />, { wrapper });

    expect(await screen.findByRole("columnheader", { name: "Platform work" })).toBeVisible();
    expect(cells("Billing clerk")).toEqual(["5", "100%", "$1.00", "$0.25"]);
    expect(screen.getByText(/^Platform work is counted apart from the cost\./)).toBeVisible();
  });

  it("takes the room of the share on a tablet, on this facet alone", async () => {
    serve({
      by_agent: [clerk],
      by_provider: [{ provider: "openai", cost_usd: "1", run_count: 1 }],
    });

    render(<Tab />, { wrapper });

    expect(await screen.findByRole("columnheader", { name: "Share" })).toHaveClass("lg:table-cell");
    await facet("By provider");
    expect(screen.getByRole("columnheader", { name: "Share" })).toHaveClass("sm:table-cell");
  });

  it("breaks its heading on a phone, where a long translation would push the amount off", async () => {
    serve({ by_agent: [clerk] });

    render(<Tab />, { wrapper });

    expect(await screen.findByRole("columnheader", { name: "Platform work" })).toHaveClass(
      "max-sm:whitespace-normal",
    );
  });

  it.each<[SpendFacet, number]>([
    ["agent", 5],
    ["provider", 4],
  ])("has its place held while the %s facet loads", (slice, columns) => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));

    render(
      <SpendTab period={PERIOD} onGroupChange={vi.fn()} facet={slice} onFacetChange={vi.fn()} />,
      { wrapper },
    );

    expect(screen.getAllByRole("columnheader")).toHaveLength(columns);
  });

  it("is left out of the average, and never makes an agent the dearest", async () => {
    serve({ window_cost_usd: "4.25", by_agent: [starter, clerk] });

    render(<Tab />, { wrapper });

    await screen.findByText("Starter");
    expect(tile("Cost per run")).toHaveTextContent("$0.20");
    expect(tile("Cost per run")).toHaveTextContent(
      "Over 5 runs in this window, without platform work.",
    );
    expect(tile("Spending the most")).toHaveTextContent("Billing clerk");
    expect(tile("Spending the most")).toHaveTextContent("$1.00");
    expect(tile("Spend")).toHaveTextContent("$4.25");
  });

  it("puts the agent whose own runs cost the most first", async () => {
    serve({ by_agent: [starter, clerk] });

    render(<Tab />, { wrapper });

    await screen.findByText("Starter");
    const names = screen.getAllByRole("row").map((line) => line.textContent);
    expect(names[1]).toContain("Billing clerk");
    expect(names[2]).toContain("Starter");
    expect(cells("Starter")).toEqual(["0", "0%", "$0.00", "$3.00"]);
  });

  it("leaves nothing to average when it is all there was", async () => {
    serve({ by_agent: [starter] });

    render(<Tab />, { wrapper });

    await screen.findByText("Starter");
    expect(tile("Cost per run")).toHaveTextContent("\u2014");
    expect(tile("Spending the most")).toHaveTextContent(
      "No agent has cost anything beyond platform work.",
    );
    // The bill is still the whole of it, for a server that sends no total of its own.
    expect(tile("Spend")).toHaveTextContent("$3.00");
  });

  it("is not blamed where nothing has cost anything", async () => {
    serve({ by_agent: [agentRow({ cost_usd: "0", background_usd: "0" })] });

    render(<Tab />, { wrapper });

    await screen.findByText("Billing clerk");
    expect(tile("Spending the most")).toHaveTextContent("No agent has cost anything yet.");
  });

  it("marks the cost that is only a floor, and not the one beside it", async () => {
    serve({
      by_agent: [
        { ...clerk, partial_run_count: 1, background_partial_run_count: 1 },
        { ...starter, cost_usd: "3.5000", run_count: 41, partial_run_count: 2 },
        {
          ...clerk,
          agent_id: "agent-3",
          agent_name: "Both",
          partial_run_count: 7,
          background_partial_run_count: 3,
        },
      ],
    });

    render(<Tab />, { wrapper });

    await screen.findAllByText("Starter");
    expect(cells("Billing clerk").slice(2)).toEqual(["$1.00", "$0.25 +"]);
    expect(cells("Starter").slice(2)).toEqual(["$0.50 +", "$3.00"]);
    expect(cells("Both").slice(2)).toEqual(["$1.00 +", "$0.25 +"]);
    const unpriced = (label: string) =>
      [...row(label).querySelectorAll("button")].map((mark) => mark.getAttribute("aria-label"));
    expect(unpriced("Billing clerk")).toEqual([
      "1 run behind this amount could not be priced, so the real amount may be higher.",
    ]);
    expect(unpriced("Both")).toEqual([
      "4 runs behind this amount could not be priced, so the real amount may be higher.",
      "3 runs behind this amount could not be priced, so the real amount may be higher.",
    ]);
  });

  it("says that the month beside a budget includes it, where there is one", async () => {
    const capped = { ...clerk, monthly_cap_usd: "10.0", month_to_date_usd: "1.2500" };
    serve({ by_agent: [capped, starter] });
    const { unmount } = render(<Tab />, { wrapper });

    expect(await screen.findByText("$1.25 of $10.00 this month")).toBeVisible();
    expect(screen.getByText(/^The month under an agent's name includes/)).toBeVisible();

    unmount();
    serve({ by_agent: [clerk] });
    render(<Tab />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(screen.queryByText(/^The month under an agent's name includes/)).toBeNull();
  });

  it("is a dash, and never $0.00, where the answer does not say", async () => {
    serve({ by_agent: [agentRow()] });

    render(<Tab />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(cells("Billing clerk")).toEqual(["5", "100%", "$1.25", "\u2014"]);
    expect(screen.queryByText(/^Platform work is counted apart/)).toBeNull();
    // Those five runs may hold platform work, so nothing may say that they do not.
    expect(tile("Cost per run")).toHaveTextContent("$0.25");
    expect(tile("Cost per run")).not.toHaveTextContent("without platform work");
  });
});

describe("the window these figures cover", () => {
  it("explains monthly retained charges in a shorter window", async () => {
    serve({ window_cost_usd: "9.80", window_retained_usd: "3.75" });
    render(<Tab />, { wrapper });
    expect(await screen.findByText("≈ $9.80")).toBeVisible();
    expect(screen.getByText(/\$3.75 for deleted runs/)).toBeVisible();
  });

  it.each<[string | null, string]>([
    [null, "$9.80"],
    ["2026-07-31T23:59:59.999Z", "$9.80"],
    ["2026-08-01T00:00:00Z", "$9.80"],
    ["2026-07-05T00:00:00Z", "≈ $9.80"],
  ])("checks the end of the month for retained costs through %s", async (end, label) => {
    serve({
      window_cost_usd: "9.80",
      window_retained_usd: "3.75",
      from_date: "2026-07-01T00:00:00Z",
      to_date: end,
    });
    render(<Tab />, { wrapper });
    expect(await screen.findByText(label)).toBeVisible();
  });

  it("uses the organization total for the period and agent spend for the average", async () => {
    serve({ window_cost_usd: "9.80", by_agent: [agentRow()] });
    render(<Tab />, { wrapper });
    expect(await screen.findByText("$9.80")).toBeVisible();
    expect(screen.getByText("$0.25")).toBeVisible();
  });

  it("names an explicit range rather than the default number of days", async () => {
    // `GET /spend` answers `period_days: null` whenever `from` was sent, because
    // a count of days beside a range is a second answer to a settled question.
    // Read through a `?? 30` it rendered "Last 30 days." over July, which is the
    // reassuring wrong answer: nothing on screen looks unusual.
    serve({
      period_days: null,
      from_date: "2026-07-01T00:00:00Z",
      to_date: "2026-07-31T00:00:00Z",
    });

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Jul 1, 2026 to Jul 31, 2026.")).toBeVisible();
    expect(screen.queryByText(/Last 30 days/)).toBeNull();
  });

  it.each(["America/New_York", "Europe/Warsaw"])(
    "names the days of the chart to a reader in %s",
    async (timeZone) => {
      vi.stubEnv("TZ", timeZone);
      try {
        serve({
          period_days: null,
          from_date: "2026-11-30T00:00:00Z",
          to_date: "2026-12-29T23:59:59.999Z",
        });

        render(<Tab />, { wrapper });

        expect(await screen.findByText("Nov 30, 2026 to Dec 29, 2026.")).toBeVisible();
      } finally {
        vi.unstubAllEnvs();
      }
    },
  );

  it("says the range runs up to now when it has no end", async () => {
    // A word, not a date. `to` is optional on the route and defaults to now, and
    // putting that through the date formatter writes a bare dash where the end
    // of the window should be.
    serve({ period_days: null, from_date: "2026-07-01T00:00:00Z", to_date: null });

    render(<Tab />, { wrapper });

    expect(await screen.findByText("Jul 1, 2026 to now.")).toBeVisible();
  });
});

describe("another period on its way", () => {
  const WEEK: Period = { preset: "7d", from: "2026-08-08", to: "2026-08-14" };
  const busy = (node: HTMLElement) => node.closest("[aria-busy='true']");

  it("marks every figure of the last one, and leaves the choices within reach", async () => {
    serve({
      period_days: null,
      month_to_date_usd: "9.00",
      partial_run_count: 2,
      by_provider: [{ provider: "openai", cost_usd: "3.00", run_count: 2 }],
      by_key: [{ secret_id: "s1", label: "Main key", cost_usd: "3.00", run_count: 2 }],
      by_agent: [
        {
          agent_id: "a1",
          agent_slug: "helper",
          agent_name: "Helper",
          model_label: null,
          cost_usd: "3.00",
          run_count: 2,
          partial_run_count: 0,
          month_to_date_usd: "9.00",
          monthly_cap_usd: null,
        },
      ],
      cache_by_agent_model: [
        {
          agent_id: "a1",
          agent_slug: "helper",
          agent_name: "Helper",
          model_label: "a-model",
          busts: 4,
          expiries: 1,
          missed_tokens: 900,
          run_count: 2,
        },
      ],
    });
    const control = <button type="button">Period</button>;
    const view = render(<Tab periodControl={control} />, { wrapper });
    const figures = () => [
      screen.getByText("Month to date"),
      screen.getByText("Spend over time"),
      screen.getByRole("note"),
      screen.getByText(/to now\.$/),
      row("Helper"),
      screen.getByText("a-model"),
    ];
    await screen.findByRole("note");
    for (const figure of figures()) expect(busy(figure)).toBeNull();

    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    view.rerender(<Tab period={WEEK} periodControl={control} />);

    for (const figure of figures()) {
      expect(busy(figure)).toHaveClass("opacity-50", "pointer-events-none");
    }
    expect(busy(screen.getByRole("button", { name: "Period" }))).toBeNull();
    expect(busy(screen.getByRole("radio", { name: "By provider" }))).toBeNull();

    await facet("By provider");
    expect(busy(row("openai"))).toHaveClass("opacity-50");
    await facet("By key");
    expect(busy(row("Main key"))).toHaveClass("opacity-50");
  });
});

describe("one group's spend", () => {
  const SALES = { id: "group-1", name: "Sales", icon: null };
  const NOTE = "Includes platform work, indexing and workflow charges.";
  const groupFilter = () => screen.findByRole("combobox", { name: "Filter by group" });
  const spendCalls = () =>
    vi
      .mocked(apiClient.get)
      .mock.calls.filter(([path]) => path === "/spend")
      .map(([, options]) => (options?.params as Record<string, string>).group_id);

  function serveBoth({ group = {} }: { group?: Partial<CostSummary> | Error } = {}) {
    const answer = {
      period_days: 30,
      from_date: "2026-07-08T00:00:00Z",
      to_date: null,
      by_agent: [],
      by_provider: [],
      by_key: [],
      by_day: [],
      cache_by_agent_model: [],
      partial_run_count: 0,
    };
    vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) => {
      const { params } = (options ?? {}) as { params?: Record<string, string> };
      if (path.endsWith("/groups")) return Promise.resolve({ items: [SALES], total: 1 });
      if (params?.group_id === undefined)
        return Promise.resolve({ ...answer, window_cost_usd: "21.10", month_to_date_usd: "30.00" });
      if (group instanceof Error) return Promise.reject(group);
      return Promise.resolve({
        ...answer,
        window_cost_usd: "12.33",
        month_to_date_usd: null,
        ...group,
      });
    });
  }

  beforeEach(() => useOrgStore.setState({ activeOrgId: "org-1" }));
  afterEach(() => useOrgStore.setState({ activeOrgId: null }));

  it("replaces the organization's figures, and leaves out what only the organization has", async () => {
    serveBoth();
    render(<Tab />, { wrapper });
    expect(await screen.findByText("$21.10")).toBeVisible();
    expect(screen.getByText("Month to date")).toBeVisible();
    expect(screen.getByText(NOTE)).toBeVisible();

    await userEvent.click(await groupFilter());
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));

    expect(await screen.findByText("$12.33")).toBeVisible();
    expect(screen.queryByText("$21.10")).toBeNull();
    expect(screen.queryByText("Month to date")).toBeNull();
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(spendCalls()).toEqual([undefined, "group-1"]);

    await userEvent.click(await groupFilter());
    await userEvent.click(screen.getByRole("option", { name: "Every group" }));
    expect(await screen.findByText("$21.10")).toBeVisible();
  });

  it("dims the organization's figures until the group's are there", async () => {
    serveBoth();
    render(<Tab />, { wrapper });
    const total = await screen.findByText("$21.10");

    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    await userEvent.click(await groupFilter());
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));

    expect(total.closest("[aria-busy='true']")).toHaveClass("opacity-50");
  });

  it("shows an agent's cost without the month and the budget that hold everybody's runs", async () => {
    serveBoth({
      group: {
        by_agent: [
          {
            agent_id: "a1",
            agent_slug: "helper",
            agent_name: "Helper",
            model_label: null,
            cost_usd: "3.00",
            run_count: 2,
            partial_run_count: 0,
            month_to_date_usd: null,
            monthly_cap_usd: null,
          },
        ],
      },
    });
    render(<Tab opensOn="group-1" />, { wrapper });

    await screen.findByText("$12.33");
    expect(row("Helper")).toHaveTextContent("$3.00");
    expect(screen.queryByText(/this month/)).toBeNull();
  });

  it("asks for the group's people, and exports only what they cost", async () => {
    serveBoth();
    vi.mocked(apiClient.raw).mockResolvedValue({
      blob: async () => new Blob(["agent_id\n"], { type: "text/csv" }),
      headers: { get: () => null },
    } as unknown as Response);
    render(<Tab opensOn="group-1" />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(1));
    const [, exported] = vi.mocked(apiClient.raw).mock.calls[0]!;
    expect((exported as { params: Record<string, string> }).params.group_id).toBe("group-1");

    await facet("By person");
    await waitFor(() =>
      expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith("/stats/usage", {
        params: expect.objectContaining({ group_by: "user", group_id: "group-1" }),
      }),
    );
  });

  it("speaks only of the window when the group spent nothing in it", async () => {
    serveBoth({ group: { by_agent: [], by_provider: [], by_key: [] } });
    render(<Tab opensOn="group-1" />, { wrapper });

    for (const slice of ["By agent", "By provider", "By key"]) {
      await facet(slice);
      expect(screen.getByText("No runs in this window")).toBeVisible();
      expect(screen.queryByText("Nothing spent yet.")).toBeNull();
    }
    expect(screen.getByText("Spending the most")).toBeVisible();
    expect(screen.queryByText("No agent has cost anything yet.")).toBeNull();
  });

  it("holds places for the figures a group has, and no more", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    render(<Tab opensOn="group-1" />, { wrapper });

    expect(screen.getByText("Cost per run")).toBeInTheDocument();
    expect(screen.queryByText("Month to date")).toBeNull();
  });

  it("lets the reader leave a group that has been deleted", async () => {
    serveBoth({ group: new Error("Group not found") });
    render(<Tab opensOn="gone" />, { wrapper });
    expect(await screen.findByText("Spend could not be read")).toBeVisible();

    await userEvent.click(await groupFilter());
    await userEvent.click(screen.getByRole("option", { name: "Every group" }));

    expect(await screen.findByText("$21.10")).toBeVisible();
  });
});

describe("a caller without runs:view", () => {
  it("is told whose decision the absence is, and nothing is asked", async () => {
    // `GET /spend` refuses that caller, so the request would be a predictable
    // 403 drawn as "Spend could not be read" - a failure card for a page that
    // never had anything to show them.
    holdsRunsView.value = false;
    serve({});

    render(<Tab />, { wrapper });

    expect(await screen.findByText("No access to run activity")).toBeVisible();
    expect(apiClient.get).not.toHaveBeenCalled();
    expect(screen.queryByText("Spend could not be read")).toBeNull();
    expect(screen.queryByRole("button", { name: "Export CSV" })).toBeNull();
  });
});

describe("the export beside the facets", () => {
  it("asks the spend export for the page's window, in the route's own names", async () => {
    serve({});
    vi.mocked(apiClient.raw).mockResolvedValue({
      blob: async () => new Blob(["agent_id\n"], { type: "text/csv" }),
      headers: { get: () => null },
    } as unknown as Response);

    render(<Tab />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));

    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(1));
    const call = vi.mocked(apiClient.raw).mock.calls.at(-1);
    expect(call?.[0]).toBe("/spend/export");
    expect((call?.[1] as { params: Record<string, string> }).params).toEqual({
      from: "2026-07-16T00:00:00.000Z",
      to: "2026-08-14T23:59:59.999Z",
    });
    await waitFor(() =>
      expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), "spend_export.csv"),
    );
  });
});

it("loads the summary card, the spend chart and the breakdown in their own frames", () => {
  vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
  const { container } = render(<Tab />, { wrapper });
  for (const title of ["Spend over time", "Where the money went"]) {
    expect(screen.getByText(title)).toBeInTheDocument();
  }
  expect(container.querySelector(".lg\\:grid-cols-4")?.children).toHaveLength(4);
  // One summary card holding the four figures, not four boxes of one number.
  expect(container.querySelectorAll(".bg-card")).toHaveLength(3);
});

it("puts the window in the summary card's toolbar, not among the breakdown's facets", async () => {
  serve({});
  render(<Tab periodControl={<button type="button">Window</button>} />, {
    wrapper,
  });
  const window = await screen.findByRole("button", { name: "Window" });
  const summary = window.closest<HTMLElement>(".bg-card");
  expect(summary).toHaveTextContent("Month to date");
  expect(summary).not.toHaveTextContent("Where the money went");
});
