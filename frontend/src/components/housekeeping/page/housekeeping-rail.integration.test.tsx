import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Measure } from "@/components/dashboard/widgets/housekeeping-charts";
import { CurrencyProvider } from "@/components/providers/currency-provider";
import { TooltipProvider } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import type { CurrencyContext } from "@/lib/currency-api";
import type {
  HousekeepingFinding,
  HousekeepingKeep,
  HousekeepingMute,
  HousekeepingSummary,
  HousekeepingSummaryItem,
  PlannedPause,
} from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import { HousekeepingRail } from "./housekeeping-rail";

const currency = vi.hoisted(() => ({ context: null as CurrencyContext | null }));
vi.mock("@/hooks/use-currencies", () => ({ useCurrencies: () => ({ data: currency.context }) }));

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));

const DAY = 24 * 60 * 60 * 1000;
const SINCE = "2026-11-01T00:00:00Z";

function item(
  resource_type: HousekeepingSummaryItem["resource_type"],
  count: number,
  amount: string | null = null,
): HousekeepingSummaryItem {
  return {
    resource_type,
    count,
    estimated_monthly_usd: amount,
    estimated_monthly_reported: amount,
    oldest_since: SINCE,
    newest_since: SINCE,
  };
}

function planned(overrides: Partial<PlannedPause>): PlannedPause {
  return {
    id: "p",
    kind: "pause",
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Ticket triage",
    warned_at: new Date().toISOString(),
    due_at: new Date(Date.now() + 2 * DAY).toISOString(),
    done_at: null,
    source_ids: [],
    ...overrides,
  };
}

function finding(overrides: Partial<HousekeepingFinding>): HousekeepingFinding {
  return {
    id: "f",
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Ticket triage",
    rule: "routine_unread",
    reason_key: "output_unread",
    params: {},
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: SINCE,
    first_seen_at: SINCE,
    snoozed_until: null,
    ...overrides,
  };
}

let summary: HousekeepingSummary;
let actions: PlannedPause[];
let findings: HousekeepingFinding[];
let mutes: HousekeepingMute[];
let keeps: HousekeepingKeep[];
let failing: boolean;

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function show({
  type = null,
  measure = "amount" as Measure,
}: { type?: string | null; measure?: Measure } = {}) {
  const handlers = {
    onMeasure: vi.fn(),
    onType: vi.fn(),
    onShowDue: vi.fn(),
    onOpenHidden: vi.fn(),
  };
  render(<HousekeepingRail summary={summary} measure={measure} type={type} {...handlers} />, {
    wrapper,
  });
  return handlers;
}

function card(name: RegExp | string) {
  return screen.getByRole("heading", { name }).closest("[data-rail-card]") as HTMLElement;
}

beforeEach(() => {
  failing = false;
  useAuthStore.setState({ user: { id: "me" } as User });
  summary = {
    items: [
      item("routine", 4, "10"),
      item("watch", 1, "2.5"),
      item("agent", 3, "4"),
      item("api_key", 2),
    ],
    as_of: SINCE,
    money_visible: true,
    enabled: true,
  };
  findings = [
    finding({ id: "a", estimated_monthly_usd: "10" }),
    finding({ id: "a2", rule: "routine_cadence", estimated_monthly_usd: "5" }),
    finding({ id: "b", resource_id: "r2", estimated_monthly_usd: "2.5" }),
    finding({ id: "c" }),
    finding({ id: "snoozed", estimated_monthly_usd: "1", snoozed_until: SINCE }),
  ];
  mutes = [];
  keeps = [];
  actions = [
    planned({
      id: "later",
      resource_name: "Old wiki",
      resource_type: "knowledge_base",
      due_at: new Date(Date.now() + 12 * DAY).toISOString(),
    }),
    { ...planned({ id: "triage" }), kind: undefined },
    planned({
      id: "mine",
      kind: "revoke",
      resource_type: "api_key",
      resource_id: "k1",
      resource_name: undefined,
      due_at: new Date(Date.now() + 1 * DAY).toISOString(),
      owner: { user_id: "me", name: null },
    }),
    planned({
      id: "theirs",
      kind: "revoke",
      resource_type: "api_key",
      resource_id: "k2",
      resource_name: "Bo's key",
      due_at: new Date(Date.now() + 2 * DAY).toISOString(),
      owner: { user_id: "bo", name: "Bo" },
    }),
    planned({ id: "done", resource_name: "Paused already", done_at: new Date().toISOString() }),
  ];
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    switch (path) {
      case "/housekeeping/planned-actions":
        if (failing) throw new Error("down");
        return { items: actions };
      case "/housekeeping/findings":
        return { items: findings, total: findings.length };
      case "/housekeeping/mutes":
        return { items: mutes };
      case "/housekeeping/keeps":
        return { items: keeps };
      default:
        throw new Error(`unexpected read ${String(path)}`);
    }
  });
});

afterEach(() => {
  cleanup();
  vi.mocked(apiClient.get).mockReset();
  useAuthStore.setState({ user: null });
});

describe("the rail's Could save", () => {
  it("totals the saving in the reporting currency as the sum of the type amounts shown", async () => {
    currency.context = {
      currency: "EUR",
      default_currency: "EUR",
      inherited: false,
      reporting_units_per_usd: "0.92",
      rates: { USD: "1", EUR: "0.92" },
    };
    summary = {
      ...summary,
      items: (["routine", "agent", "skill"] as const).map((type) => ({
        ...item(type, 1, "10.10"),
        estimated_monthly_reported: "9.30",
      })),
    };
    render(
      <HousekeepingRail
        summary={summary}
        measure="amount"
        type={null}
        onMeasure={vi.fn()}
        onType={vi.fn()}
        onShowDue={vi.fn()}
        onOpenHidden={vi.fn()}
      />,
      {
        wrapper: ({ children }) =>
          wrapper({ children: <CurrencyProvider>{children}</CurrencyProvider> }),
      },
    );

    const save = card("Could save");
    expect(within(save).getByText(/^EUR\s27\.90$/)).toBeVisible();
    expect(within(save).getAllByText(/EUR\s9\.30/)).toHaveLength(3);
    currency.context = null;
  });

  it("totals the saving, counts the resources that are priced, and bars each section", async () => {
    show();
    const save = card("Could save");
    expect(within(save).getByText("$16.50")).toBeVisible();
    expect(await within(save).findByText("10 suggestions · 2 of them have a price")).toBeVisible();
    const bars = within(save).getAllByRole("button", { name: / · / });
    expect(bars.map((bar) => bar.textContent)).toEqual([
      expect.stringContaining("Routines · 5"),
      expect.stringContaining("Agents · 3"),
      expect.stringContaining("API keys · 2"),
    ]);
  });

  it("selects a type, and clears it on a second click", async () => {
    const first = show();
    await userEvent.click(screen.getByRole("button", { name: /Routines · 5/ }));
    expect(first.onType).toHaveBeenCalledWith("routine");
    cleanup();
    const second = show({ type: "routine" });
    const routines = screen.getByRole("button", { name: /Routines · 5/ });
    expect(routines).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(routines);
    expect(second.onType).toHaveBeenCalledWith(null);
  });

  it("switches the measure", async () => {
    const { onMeasure } = show();
    await userEvent.click(screen.getByRole("button", { name: "Count" }));
    expect(onMeasure).toHaveBeenCalledWith("count");
  });

  it("folds the sections past seven into Other, naming them on hover", async () => {
    summary.items = [
      item("agent", 9),
      item("workflow", 8),
      item("routine", 7),
      item("knowledge_base", 6),
      item("skill", 5),
      item("channel_bot", 4),
      item("eval_suite", 3),
      item("mcp_connection", 1),
      item("secret", 1),
    ];
    const { onType } = show({ measure: "count" });
    const other = screen.getByRole("button", { name: /^Other/ });
    fireEvent.pointerMove(other, { pointerType: "mouse" });
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Integrations (MCP), Vault");
    await userEvent.click(other);
    expect(onType).toHaveBeenCalledWith("other");
  });

  it("counts what is to review for a reader who may not see spending", () => {
    summary.money_visible = false;
    show();
    const review = card("To review");
    expect(within(review).getByText("10")).toBeVisible();
    expect(within(review).queryByText(/\$/)).not.toBeInTheDocument();
    expect(within(review).queryByRole("button", { name: "Count" })).not.toBeInTheDocument();
    expect(screen.queryByText("Could save")).not.toBeInTheDocument();
  });

  it("draws no bars when nothing is to review", () => {
    summary.items = [];
    show();
    expect(within(card("Could save")).queryAllByRole("button", { name: / · / })).toHaveLength(0);
  });
});

describe("the rail's This week", () => {
  it("groups what falls due this week by day, soonest first, and leaves the rest out", async () => {
    show();
    const week = card(/This week/);
    expect(
      await within(week).findByRole("heading", { name: "This week · 3 planned · 0 in your list" }),
    ).toBeVisible();
    const days = within(week).getAllByRole("region");
    expect(days).toHaveLength(2);
    expect(within(days[0]!).getByText("Unnamed resource")).toBeVisible();
    expect(within(days[0]!).getByRole("button", { name: "Revokes" })).toBeVisible();
    expect(
      within(days[1]!)
        .getAllByRole("listitem")
        .map((line) => line.textContent),
    ).toEqual([expect.stringContaining("Ticket triage"), expect.stringContaining("Bo's key")]);
    expect(within(week).queryByText("Old wiki")).not.toBeInTheDocument();
    expect(within(week).queryByText("Paused already")).not.toBeInTheDocument();
    expect(within(week).getByText("Keep a resource to call its action off.")).toBeVisible();
  });

  it("says how many of the week's actions the reader's list holds, and marks the rest", async () => {
    findings = [
      finding({
        id: "own-key",
        resource_type: "api_key",
        resource_id: "k1",
        planned_action: { kind: "revoke", warned_at: SINCE, due_at: actions[2]!.due_at },
      }),
    ];
    show();
    const week = card(/This week/);
    expect(
      await within(week).findByRole("heading", {
        name: "This week · 3 planned · 1 in your list",
      }),
    ).toBeVisible();
    const lines = within(week).getAllByRole("listitem");
    expect(lines[0]).not.toHaveTextContent("Not in your list");
    expect(lines[1]).toHaveTextContent("Not in your list");
    expect(lines[2]).toHaveTextContent("Bo's key · not in your list");
    expect(within(lines[2]!).getByRole("button", { name: "Revokes" })).toBeVisible();
  });

  it("shows what falls due in the list", async () => {
    const { onShowDue } = show();
    await userEvent.click(await screen.findByRole("button", { name: "Show in list" }));
    expect(onShowDue).toHaveBeenCalled();
  });

  it("names the first action as a sentence for the narrow strip", async () => {
    show();
    expect(await screen.findByText(/^First: Unnamed resource is revoked on /)).toBeInTheDocument();
  });

  it("names a pause as the first action", async () => {
    actions = [{ ...planned({ id: "triage" }), kind: undefined }];
    show();
    expect(await screen.findByText(/^First: Ticket triage pauses on /)).toBeInTheDocument();
  });

  it.each([
    ["the reader's own key, for them alone", 0, /You aren't asked about it again/],
    ["a member's key, for the organization", 1, /Nobody in the organization is asked/],
  ])("keeps %s", async (_what, index, description) => {
    show();
    const revokes = await within(card(/This week/)).findAllByRole("button", { name: "Revokes" });
    await userEvent.click(revokes[index]!);
    await userEvent.click(await screen.findByRole("menuitem", { name: "Keep it…" }));
    expect(within(await screen.findByRole("dialog")).getByText(description)).toBeVisible();
  });

  it("says when nothing is planned this week", async () => {
    actions = [planned({ due_at: new Date(Date.now() + 9 * DAY).toISOString() })];
    show();
    expect(await screen.findByText("Housekeeping plans nothing on what is yours.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Show in list" })).not.toBeInTheDocument();
  });

  it("says when the plan could not be read, and reads it again on Retry", async () => {
    failing = true;
    show();
    expect(await screen.findByText("This week's plan could not be loaded.")).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Ticket triage")).toBeVisible();
  });
});

describe("the rail's Set aside", () => {
  it("counts what was snoozed, muted and kept, and opens the tab", async () => {
    mutes = [
      { resource_type: "agent", resource_id: "a1", resource_name: "Old bot" } as HousekeepingMute,
    ];
    const { onOpenHidden } = show();
    const aside = card("Set aside");
    expect(await within(aside).findByText("Snoozed")).toBeVisible();
    const counts = within(aside)
      .getAllByRole("definition")
      .map((count) => count.textContent);
    expect(counts).toEqual(["1", "1", "0"]);
    await userEvent.click(within(aside).getByRole("button", { name: "Open" }));
    expect(onOpenHidden).toHaveBeenCalled();
  });

  it("says when what was set aside could not be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("down"));
    show();
    expect(await screen.findByText("What you set aside could not be loaded.")).toBeVisible();
  });

  it("says so when nothing is set aside", async () => {
    findings = [];
    show();
    expect(await screen.findByText("You have snoozed, muted or kept nothing.")).toBeVisible();
  });
});
