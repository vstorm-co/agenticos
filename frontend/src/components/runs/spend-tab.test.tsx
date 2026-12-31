import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SpendTab } from "./spend-tab";
import type { Period } from "@/lib/dashboard/period";
import { apiClient } from "@/lib/api-client";
import type { CostByAgent, CostSummary } from "@/types/runs";

/**
 * The Spend table with money in it.
 *
 * One table, four facets. The cases here are the ones that decide whether the
 * slices *add up*: a vendor recorded before the column existed and a key since
 * deleted are kept and muted rather than dropped, because the money was spent
 * either way and a breakdown that quietly stops summing to the total is worse
 * than one with an honest "not recorded" line in it.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: vi.fn(), raw: vi.fn() } };
});
vi.mock("@/lib/file-access", () => ({ saveBlob: vi.fn() }));

// The tab and its export are both gated on `runs:view`; the holder is the
// default so every table case reads as before, and the no-access case flips it.
const holdsRunsView = vi.hoisted(() => ({ value: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => holdsRunsView.value, isLoading: false }),
}));

const org = vi.hoisted(() => ({
  value: { id: "o1", name: "Acme", monthly_budget_usd: null as string | null },
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({ orgs: [org.value], activeOrgId: "o1" }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-07-16", to: "2026-08-14" };

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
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

/** The table row or card holding `label`, so a figure is read against its own subject. */
function row(label: string): HTMLElement {
  const found = screen
    .getAllByText(label)
    .map((node) => node.closest<HTMLElement>("tr, li"))
    .find((node) => node !== null);
  if (found === undefined || found === null) throw new Error(`no spend row for ${label}`);
  return found;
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

    render(<SpendTab period={PERIOD} />, { wrapper });
    await facet("By provider");

    expect(await screen.findByText("openai")).toBeVisible();
    expect(row("openai")).toHaveTextContent("$1.50");
    expect(row("openai")).toHaveTextContent("12");
    expect(row("anthropic")).toHaveTextContent("$0.25");
  });

  it("keeps spend from before the vendor was recorded, and says so", async () => {
    // Dropping the row would make the column stop summing to the total above it.
    // Folding it into a named vendor would be worse: an invoice checked against
    // it would disagree, and nothing on screen would say why.
    serve({ by_provider: [{ provider: null, cost_usd: "0.4000", run_count: 2 }] });

    render(<SpendTab period={PERIOD} />, { wrapper });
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

    render(<SpendTab period={PERIOD} />, { wrapper });
    await facet("By key");

    expect(await screen.findByText("OpenAI · production")).toBeVisible();
    expect(row("OpenAI · production")).toHaveTextContent("$2.00");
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

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Prompt cache")).toBeVisible();
    expect(screen.getByText("gpt-4.1")).toBeVisible();
  });

  it("still accounts for a key that has since been deleted", async () => {
    // Rotating a key must not silently take its spend out of the history.
    serve({ by_key: [{ secret_id: null, label: null, cost_usd: "0.7500", run_count: 4 }] });

    render(<SpendTab period={PERIOD} />, { wrapper });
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

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Spend could not be read")).toBeVisible();
  });

  it("asks for the summary again when a failed read is retried", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("unreachable"));
    serve({
      by_provider: [{ provider: "openai", cost_usd: "1.5000", run_count: 12 }],
    });

    render(<SpendTab period={PERIOD} />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));

    await facet("By provider");
    expect(await screen.findByText("openai")).toBeVisible();
    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("slices by the facet picked from the phone's select", async () => {
    serve({
      by_provider: [{ provider: "openai", cost_usd: "1.5000", run_count: 12 }],
    });

    render(<SpendTab period={PERIOD} />, { wrapper });
    await userEvent.click(await screen.findByRole("combobox", { name: "Slice spend by" }));
    await userEvent.click(await screen.findByRole("option", { name: "By provider" }));

    expect(await screen.findByText("openai")).toBeVisible();
    expect(row("openai")).toHaveTextContent("$1.50");
  });

  it("says nothing spent when a facet genuinely has no rows", async () => {
    serve({});

    render(<SpendTab period={PERIOD} />, { wrapper });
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

    render(<SpendTab period={PERIOD} />, { wrapper });
    await facet("By person");

    expect(await screen.findByText("Nobody has run anything yet.")).toBeVisible();
  });
});

describe("the unpriced-runs caveat over the whole window", () => {
  it("says how many of the window's runs could not be priced", async () => {
    // The one caveat that governs every figure below: the slices are a floor
    // by exactly this many, and saying so once at the top is what stops a reader
    // treating the totals as exact.
    serve({ partial_run_count: 3, month_to_date_usd: "31.20" });

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(
      await screen.findByText(
        /3 runs in this window could not be priced, so the real amounts may be higher/,
      ),
    ).toBeVisible();
  });

  it("says nothing when every run in the window was priced", async () => {
    serve({ partial_run_count: 0 });

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Nothing spent yet.")).toBeVisible();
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

describe("a breakdown read as a whole", () => {
  it.each([
    ["By provider", "openai"],
    ["By key", "Production key"],
  ])("gives each row of %s its share, and the columns their totals", async (name, label) => {
    const user = userEvent.setup();
    serve({
      by_provider: [
        { provider: "openai", cost_usd: "1.5000", run_count: 12 },
        { provider: "anthropic", cost_usd: "0.5000", run_count: 3 },
      ],
      by_key: [
        { secret_id: "s1", label: "Production key", cost_usd: "1.5000", run_count: 12 },
        { secret_id: "s2", label: "Spare key", cost_usd: "0.5000", run_count: 3 },
      ],
    });
    render(<SpendTab period={PERIOD} />, { wrapper });
    await facet(name);

    await screen.findByText(label);
    expect(row(label)).toHaveTextContent("75%");
    await user.click(screen.getByRole("button", { name: "Runs" }));
    expect(screen.getByRole("menu")).toHaveTextContent("Total15");
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Cost" }));
    expect(screen.getByRole("menu")).toHaveTextContent("Total$2.00");
  });
});

describe("the agent facet, which is the tab's opening view", () => {
  it("names the agent, which is what the row is", async () => {
    // It rendered `model_label` here once, which this endpoint sends as null on
    // every row - so the column read "-" all the way down. Before the backend
    // grouped by agent it read model labels, and one agent run on two models was
    // two rows with no agent named on either.
    serve({ by_agent: [agentRow()] });

    render(<SpendTab period={PERIOD} />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(row("Billing clerk")).toHaveTextContent("5");
    expect(row("Billing clerk")).toHaveTextContent("$1.25");
  });

  it("groups one agent into one row whatever it ran on", async () => {
    serve({ by_agent: [agentRow(), agentRow({ agent_id: "agent-2", agent_name: "Researcher" })] });

    render(<SpendTab period={PERIOD} />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(screen.getByText("Researcher")).toBeVisible();
  });

  it("marks a cost that is only a floor, and says by how many runs", async () => {
    // The count, not just a marker: "3 runs could not be priced" is actionable
    // where a bare figure a reader has to take on trust is not.
    serve({ by_agent: [agentRow({ run_count: 40, partial_run_count: 3 })] });

    render(<SpendTab period={PERIOD} />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(screen.getByTitle(/3 runs behind this amount could not be priced/)).toBeVisible();
  });

  it("says nothing about pricing when every run was priced", async () => {
    serve({ by_agent: [agentRow({ partial_run_count: 0 })] });

    render(<SpendTab period={PERIOD} />, { wrapper });

    await screen.findAllByText("Billing clerk");
    expect(row("Billing clerk")).toBeVisible();
    expect(screen.queryByTitle(/could not be priced/)).toBeNull();
  });

  it("still accounts for an agent that has since been deleted", async () => {
    serve({ by_agent: [agentRow({ agent_name: null })] });

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Deleted agent")).toBeVisible();
  });

  it("says nothing spent yet when no agent has cost anything", async () => {
    serve({ by_agent: [] });

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Nothing spent yet.")).toBeVisible();
  });
});

describe("the window these figures cover", () => {
  it("explains monthly retained charges in a shorter window", async () => {
    serve({ window_cost_usd: "9.80", window_retained_usd: "3.75" });
    render(<SpendTab period={PERIOD} />, { wrapper });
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
    render(<SpendTab period={PERIOD} />, { wrapper });
    expect(await screen.findByText(label)).toBeVisible();
  });

  it("uses the organization total for the period and agent spend for the average", async () => {
    serve({ window_cost_usd: "9.80", by_agent: [agentRow()] });
    render(<SpendTab period={PERIOD} />, { wrapper });
    expect(await screen.findByText("$9.80")).toBeVisible();
    expect(screen.getByText("$0.25 per run on average")).toBeVisible();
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

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Jul 1, 2026 to Jul 31, 2026.")).toBeVisible();
    expect(screen.queryByText(/Last 30 days/)).toBeNull();
  });

  it("says the range runs up to now when it has no end", async () => {
    // A word, not a date. `to` is optional on the route and defaults to now, and
    // putting that through the date formatter writes a bare dash where the end
    // of the window should be.
    serve({ period_days: null, from_date: "2026-07-01T00:00:00Z", to_date: null });

    render(<SpendTab period={PERIOD} />, { wrapper });

    expect(await screen.findByText("Jul 1, 2026 to now.")).toBeVisible();
  });
});

describe("a caller without runs:view", () => {
  it("is told whose decision the absence is, and nothing is asked", async () => {
    // `GET /spend` refuses that caller, so the request would be a predictable
    // 403 drawn as "Spend could not be read" - a failure card for a page that
    // never had anything to show them.
    holdsRunsView.value = false;
    serve({});

    render(<SpendTab period={PERIOD} />, { wrapper });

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

    render(<SpendTab period={PERIOD} />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));

    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(1));
    const call = vi.mocked(apiClient.raw).mock.calls.at(-1);
    expect(call?.[0]).toBe("/spend/export");
    expect((call?.[1] as { params: Record<string, string> }).params).toEqual({
      from: "2026-07-16T00:00:00.000Z",
      to: "2026-08-14T23:59:59.999Z",
    });
  });
});

it("says it is loading while the figures are on their way", () => {
  vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
  render(<SpendTab period={PERIOD} />, { wrapper });
  expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
});

describe("the month against its budget", () => {
  it("offers to set a budget where there is none, and draws no meter", async () => {
    serve({ month_to_date_usd: "31.20" });
    render(<SpendTab period={PERIOD} />, { wrapper });
    expect(await screen.findByText("$31.20 this month")).toBeVisible();
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.getByRole("link", { name: "Set a budget" })).toBeVisible();
  });

  it("measures the month against the budget it has", async () => {
    org.value = { ...org.value, monthly_budget_usd: "100.00" };
    serve({ month_to_date_usd: "31.20" });
    render(<SpendTab period={PERIOD} />, { wrapper });
    const meter = await screen.findByRole("meter", { name: "$31.20 of $100.00 this month" });
    expect(meter).toHaveAttribute("aria-valuenow", "31");
    org.value = { ...org.value, monthly_budget_usd: null };
  });
});

it("puts the window above the figures, beside the export", async () => {
  serve({});
  render(<SpendTab period={PERIOD} periodControl={<button type="button">Window</button>} />, {
    wrapper,
  });
  const period = await screen.findByRole("button", { name: "Window" });
  expect(screen.getByRole("region", { name: "Spend" })).not.toContainElement(period);
  expect(period.parentElement).toContainElement(screen.getByRole("button", { name: "Export CSV" }));
});
