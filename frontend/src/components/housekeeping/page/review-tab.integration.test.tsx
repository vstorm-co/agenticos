import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CurrencyProvider } from "@/components/providers/currency-provider";
import { apiClient } from "@/lib/api-client";
import type { CurrencyContext } from "@/lib/currency-api";
import { TooltipProvider } from "@/components/ui";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import { ReviewTab, useReviewFilters } from "./review-tab";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
const url = vi.hoisted(() => ({ params: new URLSearchParams() }));
const currency = vi.hoisted(() => ({ context: null as CurrencyContext | null }));
vi.mock("@/hooks/use-currencies", () => ({ useCurrencies: () => ({ data: currency.context }) }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => url.params,
  usePathname: () => "/housekeeping",
}));
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
// The Review menu is the dashboard card's, tested there; here it is enough that each
// row carries one, opening where the resource lives.
vi.mock("@/components/dashboard/widgets/housekeeping-row-actions", () => ({
  HousekeepingRowActions: ({
    finding,
    open,
  }: {
    finding: HousekeepingFinding;
    open: { href: string };
  }) => <a href={open.href}>{`review ${finding.id}`}</a>,
}));

const DAY = 24 * 60 * 60 * 1000;

function finding(overrides: Partial<HousekeepingFinding>): HousekeepingFinding {
  return {
    id: "f",
    resource_type: "agent",
    resource_id: "r",
    resource_name: "Name",
    rule: "agent_unused",
    reason_key: "no_real_run",
    params: {},
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    owner: { user_id: "olivia", name: "Olivia Owner" },
    ...overrides,
  };
}

function inDays(days: number) {
  const at = new Date(Date.now() + days * DAY).toISOString();
  return { kind: "pause" as const, warned_at: at, due_at: at };
}

let findings: HousekeepingFinding[];
let failing: boolean;

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

const opened = vi.fn();
const ordered = vi.fn();

function Tab({
  moneyVisible,
  otherTypes,
}: {
  moneyVisible: boolean;
  otherTypes: HousekeepingResourceType[];
}) {
  return (
    <ReviewTab
      filters={useReviewFilters()}
      moneyVisible={moneyVisible}
      otherTypes={otherTypes}
      onOpen={opened}
      onOrder={ordered}
    />
  );
}

function show(moneyVisible = true, otherTypes: HousekeepingResourceType[] = []) {
  render(<Tab moneyVisible={moneyVisible} otherTypes={otherTypes} />, { wrapper });
}

/** The names on the cards, in the order they are drawn. */
function cards() {
  return screen
    .getAllByTestId("housekeeping-card")
    .map((card) => within(card).getAllByRole("link")[0]!.textContent);
}

/** The card whose name link reads `name`. */
function cardOf(name: string) {
  const found = screen
    .getAllByTestId("housekeeping-card")
    .find((card) => within(card).getAllByRole("link")[0]!.textContent === name);
  if (!found) throw new Error(`no card named ${name}`);
  return found;
}

/** Sixteen unpriced keys with nothing planned: enough rows to lead with the wins. */
function manyKeys() {
  return Array.from({ length: 16 }, (_, index) =>
    finding({
      id: `k${index}`,
      resource_type: "api_key",
      resource_id: `k${index}`,
      resource_name: `Key ${index}`,
      rule: "api_key_unused",
      reason_key: "unused",
      params: { days: 100 },
      identity: { prefix: `sk-${index}` },
    }),
  );
}

beforeEach(() => {
  url.params = new URLSearchParams();
  failing = false;
  useAuthStore.setState({ user: { id: "me" } as User });
  findings = [
    finding({
      id: "writer",
      resource_id: "a1",
      resource_name: "Quarterly writer",
      estimated_monthly_usd: "3",
      owner: { user_id: "ana", name: "Ana Nowak" },
    }),
    finding({
      id: "writer-model",
      resource_id: "a1",
      resource_name: "Quarterly writer",
      rule: "agent_expensive_model",
      reason_key: "expensive_model",
      estimated_monthly_usd: "0.5",
      first_seen_at: "2026-10-01T00:00:00Z",
      owner: { user_id: "ana", name: "Ana Nowak" },
    }),
    finding({
      id: "triage",
      resource_type: "routine",
      resource_id: "r1",
      resource_name: "Ticket triage",
      rule: "routine_cadence",
      reason_key: "fires_more_than_read",
      params: { fires: 28, read_every_days: 6 },
      estimated_monthly_usd: "5.79",
      identity: { schedule_kind: "interval", interval_seconds: 6 * 3600 },
    }),
    finding({
      id: "kpi",
      resource_type: "routine",
      resource_id: "r2",
      resource_name: "KPI pull",
      rule: "routine_paused",
      reason_key: "paused_long",
      params: { days: 45 },
      identity: { active: false },
      planned_action: inDays(3),
    }),
    finding({
      id: "vault",
      resource_type: "secret",
      resource_id: "s1",
      resource_name: "OLD_TOKEN",
      rule: "secret_unreferenced",
      reason_key: "unreferenced",
      owner: null,
    }),
    finding({ id: "snoozed", resource_name: "Snoozed one", snoozed_until: "2026-12-30T00:00:00Z" }),
  ];
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    if (path === "/housekeeping/findings") {
      if (failing) throw new Error("down");
      return { items: findings, total: findings.length };
    }
    throw new Error(`unexpected read ${String(path)}`);
  });
});

afterEach(() => {
  currency.context = null;
  cleanup();
  vi.mocked(apiClient.get).mockReset();
  opened.mockReset();
  ordered.mockReset();
  useAuthStore.setState({ user: null });
});

describe("the To review tab", () => {
  it("draws one card per resource with its largest saving, its other suggestions as more", async () => {
    show();
    await screen.findByText("Ticket triage");
    expect(cards()).toEqual(["Ticket triage", "Quarterly writer", "KPI pull", "OLD_TOKEN"]);
    const writer = screen.getAllByTestId("housekeeping-card")[1]!;
    expect(within(writer).getByText("$3.00")).toBeVisible();
    expect(within(writer).getByText("+1 more")).toBeVisible();
    expect(within(writer).getByRole("link", { name: "review writer" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /All suggestions/ })).toHaveTextContent(
      "All suggestions4 · could save $8.79 a month",
    );
    expect(screen.queryByText("Snoozed one")).not.toBeInTheDocument();
  });

  it("names every card's owner, the reader as You", async () => {
    findings = findings.map((each) =>
      each.id === "kpi" ? { ...each, owner: { user_id: "me", name: "Maya Member" } } : each,
    );
    show();
    await screen.findByText("Ticket triage");
    expect(within(cardOf("KPI pull")).getByText("You")).toBeVisible();
    expect(within(cardOf("KPI pull")).queryByText("Maya")).not.toBeInTheDocument();
    expect(within(cardOf("Quarterly writer")).getByText("Ana")).toBeVisible();
    expect(within(cardOf("Ticket triage")).getByText("Olivia")).toBeVisible();
    expect(within(cardOf("OLD_TOKEN")).getByText("The organization")).toBeVisible();
  });

  it("keeps the owner on every card for a reader who owns them all", async () => {
    findings = findings.map((each) => ({ ...each, owner: { user_id: "me", name: "Maya" } }));
    show();
    await screen.findByText("Ticket triage");
    for (const each of screen.getAllByTestId("housekeeping-card")) {
      expect(within(each).getByText("You")).toBeVisible();
    }
  });

  it("leads with what saves money or falls due past fifteen cards, then shows the others", async () => {
    findings = [...findings, ...manyKeys()];
    show();
    await screen.findByText("Ticket triage");
    expect(cards()).toEqual(["Ticket triage", "Quarterly writer", "KPI pull"]);
    expect(screen.getByRole("heading", { name: /Biggest wins first/ })).toHaveTextContent(
      "3 of 20 · save money or fall due",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show the other 17" }));
    expect(cards()).toHaveLength(20);
    expect(screen.queryByRole("button", { name: /Show the other/ })).not.toBeInTheDocument();
  });

  it("puts the reader's own rows first, each group by saving", async () => {
    findings = findings.map((each) =>
      each.id === "kpi" || each.id === "vault"
        ? { ...each, owner: { user_id: "me", name: "Maya Member" } }
        : each,
    );
    show();
    await screen.findByText("Ticket triage");
    const [yours, others] = screen.getAllByRole("region");
    expect(within(yours!).getByRole("heading", { name: "Yours" })).toBeVisible();
    expect(within(others!).getByRole("heading", { name: "Others" })).toBeVisible();
    expect(cards()).toEqual(["KPI pull", "OLD_TOKEN", "Ticket triage", "Quarterly writer"]);
    expect(ordered).toHaveBeenLastCalledWith(
      ["routine:r2", "secret:s1", "routine:r1", "agent:a1"],
      "All suggestions",
    );
  });

  it("never folds the reader's own rows away behind the biggest wins", async () => {
    findings = [
      ...findings,
      ...manyKeys().map((key, index) =>
        index === 0 ? { ...key, owner: { user_id: "me", name: "Maya Member" } } : key,
      ),
    ];
    show();
    await screen.findByText("Ticket triage");
    expect(cards()).toEqual(["Key 0", "Ticket triage", "Quarterly writer", "KPI pull"]);
    expect(screen.getByRole("heading", { name: /Biggest wins first/ })).toHaveTextContent(
      "4 of 20 · yours, then what saves money or falls due",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show the other 16" }));
    expect(cards()).toHaveLength(20);
    expect(cards()[0]).toBe("Key 0");
  });

  it("keeps one list without group headings for a reader who owns none of it", async () => {
    show();
    await screen.findByText("Ticket triage");
    expect(screen.queryByRole("heading", { name: "Yours" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Others" })).not.toBeInTheDocument();
    cleanup();
    findings = findings.map((each) => ({ ...each, owner: { user_id: "me", name: "Maya" } }));
    show();
    await screen.findByText("Ticket triage");
    expect(screen.queryByRole("heading", { name: "Yours" })).not.toBeInTheDocument();
  });

  it("shows everything a search matches, wins or not", async () => {
    findings = [...findings, ...manyKeys()];
    show();
    await userEvent.type(await screen.findByRole("textbox"), "key 1");
    expect(cards()).toEqual(["Key 1", ...Array.from({ length: 6 }, (_, i) => `Key ${10 + i}`)]);
  });

  it("filters to the type the rail picked, with a chip, its list and no type word", async () => {
    url.params = new URLSearchParams("type=routine");
    show();
    await screen.findByText("Ticket triage");
    expect(cards()).toEqual(["Ticket triage", "KPI pull"]);
    expect(screen.getByRole("heading", { name: /Routines/ })).toHaveTextContent(
      "Routines2 · could save $5.79 a month",
    );
    expect(screen.getByRole("link", { name: "Open Routines" })).toHaveAttribute(
      "href",
      "/routines?show=review",
    );
    expect(screen.getByText("Every 6 hours").parentElement).toHaveTextContent(/^Every 6 hours$/);
    await userEvent.click(screen.getByRole("button", { name: "Remove the Routines filter" }));
    expect(cards()).toHaveLength(4);
  });

  it("filters to the types the rail folds into Other", async () => {
    url.params = new URLSearchParams("type=other");
    show(true, ["secret"]);
    await screen.findByText("OLD_TOKEN");
    expect(cards()).toEqual(["OLD_TOKEN"]);
    expect(screen.getByRole("heading", { name: /Other/ })).toBeVisible();
    expect(screen.queryByRole("link", { name: /^Open / })).not.toBeInTheDocument();
  });

  it("filters to what falls due this week, and clears it", async () => {
    url.params = new URLSearchParams("due=week");
    show();
    await screen.findByText("KPI pull");
    expect(cards()).toEqual(["KPI pull"]);
    await userEvent.click(
      screen.getByRole("button", { name: "Remove the Falls due this week filter" }),
    );
    expect(cards()).toHaveLength(4);
  });

  it("filters by owner and by reason", async () => {
    show();
    await screen.findByText("Ticket triage");
    await userEvent.click(screen.getByRole("button", { name: /Filters/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Owner" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Any owner",
      "Ana Nowak",
      "Olivia Owner",
      "The organization",
    ]);
    await userEvent.click(screen.getByRole("option", { name: "Ana Nowak" }));
    expect(cards()).toEqual(["Quarterly writer"]);

    await userEvent.click(screen.getByRole("combobox", { name: "Owner" }));
    await userEvent.click(screen.getByRole("option", { name: "Any owner" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Reason" }));
    await userEvent.click(
      screen.getByRole("option", { name: "Rarely used agent on a costly model" }),
    );
    expect(cards()).toEqual(["Quarterly writer"]);
  });

  it("picks a type in the filters where the rail's bars are folded away", async () => {
    show(true, ["secret"]);
    await screen.findByText("Ticket triage");
    await userEvent.click(screen.getByRole("button", { name: /Filters/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Any type",
      "Agents",
      "Routines",
      "Vault",
      "Other",
    ]);
    await userEvent.click(screen.getByRole("option", { name: "Agents" }));
    expect(cards()).toEqual(["Quarterly writer"]);
  });

  it("totals the list as the sum of the amounts its cards show", async () => {
    findings = ["a", "b", "c"].map((id) =>
      finding({ id, resource_id: id, resource_name: id, estimated_monthly_usd: "3.335" }),
    );
    show();
    await screen.findByText("a");
    expect(screen.getAllByText("$3.34")).toHaveLength(3);
    expect(screen.getByRole("heading", { name: /All suggestions/ })).toHaveTextContent(
      "All suggestions3 · could save $10.02 a month",
    );
  });

  it("totals the list in the reporting currency as the sum of the converted amounts shown", async () => {
    currency.context = {
      currency: "EUR",
      default_currency: "EUR",
      inherited: false,
      reporting_units_per_usd: "0.92",
      rates: { USD: "1", EUR: "0.92" },
    };
    findings = ["a", "b", "c"].map((id) =>
      finding({ id, resource_id: id, resource_name: id, estimated_monthly_usd: "10.104" }),
    );
    render(<Tab moneyVisible otherTypes={[]} />, {
      wrapper: ({ children }) =>
        wrapper({ children: <CurrencyProvider>{children}</CurrencyProvider> }),
    });
    await screen.findByText("a");
    expect(screen.getAllByText("EUR 9.30")).toHaveLength(3);
    expect(screen.getByRole("heading", { name: /All suggestions/ })).toHaveTextContent(
      "All suggestions3 · could save EUR 27.90 a month",
    );
  });

  it("names an owner nobody named, and a reason this console does not know", async () => {
    findings = [
      finding({ id: "x", resource_id: "x", rule: "new_rule", owner: { user_id: "z", name: null } }),
    ];
    show();
    await screen.findByText("Name");
    await userEvent.click(screen.getByRole("button", { name: /Filters/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Owner" }));
    expect(screen.getByRole("option", { name: "Member" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("combobox", { name: "Reason" }));
    expect(screen.getByRole("option", { name: "Another reason" })).toBeInTheDocument();
  });

  it.each([
    ["waiting", ["Quarterly writer", "Ticket triage", "KPI pull", "OLD_TOKEN"]],
    ["due", ["KPI pull", "Ticket triage", "Quarterly writer", "OLD_TOKEN"]],
  ])("sorts by %s", async (sort, order) => {
    url.params = new URLSearchParams(`sort=${sort}`);
    show();
    await screen.findByText("Ticket triage");
    expect(cards()).toEqual(order);
  });

  it("waits longest first and offers no saving order to somebody who may not see spending", async () => {
    show(false);
    await screen.findByText("Ticket triage");
    expect(cards()).toEqual(["Quarterly writer", "Ticket triage", "KPI pull", "OLD_TOKEN"]);
    expect(screen.getByRole("combobox", { name: "Sort" })).toHaveTextContent("Waiting longest");
    await userEvent.click(screen.getByRole("combobox", { name: "Sort" }));
    expect(screen.queryByRole("option", { name: "Saving" })).toBeNull();
  });

  it("changes the sort", async () => {
    show();
    await screen.findByText("Ticket triage");
    await userEvent.click(screen.getByRole("combobox", { name: "Sort" }));
    await userEvent.click(screen.getByRole("option", { name: "Due date" }));
    expect(cards()[0]).toBe("KPI pull");
    await userEvent.click(screen.getByRole("combobox", { name: "Sort" }));
    await userEvent.click(screen.getByRole("option", { name: "Saving" }));
    expect(cards()[0]).toBe("Ticket triage");
  });

  it("says when nothing matches, and clears every filter", async () => {
    url.params = new URLSearchParams("type=routine&owner=ana&reason=x&due=week");
    show();
    expect(await screen.findByText("No suggestion matches these filters")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(cards()).toHaveLength(4);
  });

  it("gives a costly model two lines of figures, the rest behind ?", async () => {
    const user = userEvent.setup();
    findings = [
      finding({
        id: "costly",
        resource_id: "a9",
        resource_name: "Contract reviewer",
        rule: "agent_expensive_model",
        reason_key: "expensive_model",
        params: {
          runs: 9,
          days: 30,
          profile: "Opus",
          cheaper_profile: "Sonnet",
          same_provider: true,
          spent_usd: "5.54",
          cheaper_spent_usd: "1.98",
        },
        estimated_monthly_usd: "3.56",
      }),
    ];
    show();
    const card = (await screen.findAllByTestId("housekeeping-card"))[0]!;
    expect(card).toHaveTextContent("Spending: $5.54 · Opus");
    expect(card).toHaveTextContent("Could save: $3.56 a month · Sonnet");
    await user.click(within(card).getByRole("button", { name: "About these figures" }));
    const details = await screen.findByRole("dialog");
    expect(details).toHaveTextContent("Opus: 9 runs in 30 days, costing about $5.54.");
    await user.click(within(details).getByText(/9 runs in 30 days/));
    expect(opened).not.toHaveBeenCalled();
  });

  it("shows no amounts to a reader who may not see spending", async () => {
    show(false);
    await screen.findByText("Ticket triage");
    expect(screen.queryByText(/\$/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /All suggestions/ })).toHaveTextContent(
      "All suggestions4",
    );
  });

  it("says when there is nothing to review", async () => {
    findings = [];
    show();
    expect(await screen.findByText("Nothing to review")).toBeVisible();
  });

  it("says when the suggestions could not be read, and reads them again on Retry", async () => {
    failing = true;
    show();
    expect(await screen.findByText("The suggestions could not be loaded.")).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Ticket triage")).toBeVisible();
  });
});
