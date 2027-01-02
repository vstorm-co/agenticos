import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import { GROUP_WIDGETS, type WidgetOptions } from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import type { WidgetId } from "@/lib/dashboard/registry";
import type { UsageStats } from "@/types/stats";

import { WIDGET_COMPONENTS } from "./index";

/**
 * Every card that links to Activity, and what each of its links asks for.
 *
 * A card and the page behind it show the same number only when the link carries all the
 * card was counted by: its period, the kind of work, and the agent, person or group it is
 * narrowed to.
 */

const PERIOD: Period = { preset: "7d", from: "2026-12-23", to: "2026-12-29" };

const USAGE = {
  total_runs: 9,
  previous_total_runs: 0,
  by_agent: [{ agent_id: "agent-2", name: "Refund desk", runs: 9 }],
  by_model: [{ model_label: "Default", provider: null, runs: 9, tool_args_repaired: 0 }],
  by_status: [
    { status: "completed", runs: 7 },
    { status: "failed", runs: 2 },
  ],
  by_surface: [
    { surface: "web", surface_name: "web", runs: 5 },
    { surface: "workflow", surface_name: "workflow", runs: 3 },
    { surface: "proactive", surface_name: "watch_check", runs: 1 },
  ],
  latency_ms: { p50: 1000, p95: 2000 },
  active_users: { active: 1, total_members: 3 },
  cost: {
    period_usd: "4.20",
    previous_period_usd: "0",
    model_usd: "4.20",
    eval_usd: "0",
    background_usd: "0",
    ingestion_usd: "0",
    by_provider: [],
  },
} as Partial<UsageStats> as UsageStats;

const ADA = {
  user_id: "user-9",
  email: "ada@example.com",
  full_name: "Ada",
  runs: 4,
  cost_usd: "0.50",
  background_usd: "0",
  last_run_at: "2026-12-28T09:30:00Z",
};

const ANSWERED = { isLoading: false, isStale: false, error: null, refetch: vi.fn() };

vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [], isLoading: false }) }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks", async (original) => ({
  ...(await original<typeof import("@/hooks")>()),
  useUsageStats: () => ({ ...ANSWERED, usage: USAGE }),
  useUsageByHour: () => ({ ...ANSWERED, byHour: [{ weekday: 1, hour: 9, runs: 9 }] }),
  usePeopleUsage: () => ({
    ...ANSWERED,
    byUser: [ADA],
    withoutUse: { people: 2, cost_usd: "0.40" },
  }),
  useRecentFailures: () => ({ ...ANSWERED, failures: [] }),
  useOrganizationList: () => ({ data: [] }),
  useSpend: () => ({ ...ANSWERED, spend: undefined }),
  useProviderCatalog: () => ({ data: undefined }),
  usePermissions: () => ({ can: () => true }),
  useAgents: () => ({ agents: [] }),
  useMembers: () => ({ members: [] }),
}));
vi.mock("@/hooks/use-voice-usage", () => ({
  useVoiceUsage: () => ({
    ...ANSWERED,
    usage: {
      seconds: 60,
      calls: 1,
      by_agent: [{ agent_id: "agent-2", agent_name: "Refund desk", seconds: 60, calls: 1 }],
    },
  }),
}));

/** Each card's links to the run list, by the kind of work the card counts. */
const KIND: Partial<Record<WidgetId, "conversation" | "person" | null>> = {
  runs: "conversation",
  outcomes: "conversation",
  "activity-rhythm": "conversation",
  surfaces: "conversation",
  latency: "conversation",
  "model-mix": "conversation",
  agents: "conversation",
  "active-users": "person",
  "top-people": "person",
  // These two list runs of every kind.
  "recent-failures": null,
  "voice-minutes": null,
};
const RUN_CARDS = Object.keys(KIND) as WidgetId[];
/** Cards that name an agent in every link, whatever they are narrowed to. */
const NAMES_AN_AGENT: WidgetId[] = ["agents"];

/** What every link from the card to Activity asks for. */
function asked(widget: WidgetId, options?: WidgetOptions): URLSearchParams[] {
  const Widget = WIDGET_COMPONENTS[widget];
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <Widget title="A card" period={PERIOD} options={options} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
  const links = screen.queryAllByRole("link").map((link) => link.getAttribute("href") ?? "");
  cleanup();
  const queries = links
    .map((href) => new URL(href, "http://console.test"))
    .filter((url) => url.pathname === "/runs")
    .map((url) => url.searchParams);
  expect(queries).not.toEqual([]);
  return queries;
}

const runs = (queries: URLSearchParams[]) => queries.filter((query) => !query.has("tab"));
const each = (queries: URLSearchParams[], name: string) =>
  new Set(queries.map((query) => query.get(name)));

describe("the runs a card opens", () => {
  it.each(RUN_CARDS)("are of the period %s draws", (widget) => {
    expect(each(asked(widget), "period")).toEqual(new Set(["7d"]));
  });

  it.each(RUN_CARDS)("are of the kind %s counts", (widget) => {
    expect(each(runs(asked(widget)), "source")).toEqual(new Set([KIND[widget]]));
  });

  it.each(RUN_CARDS)("are of the group %s is about", (widget) => {
    expect(each(asked(widget, { groupId: "group-1" }), "group")).toEqual(new Set(["group-1"]));
    expect(each(asked(widget), "group")).toEqual(new Set([null]));
  });

  it.each(RUN_CARDS)("stay with the agent %s is pinned to, unless a row names one", (widget) => {
    const agents = each(runs(asked(widget, { agentId: "agent-1" })), "agent");

    expect(agents).toContain(NAMES_AN_AGENT.includes(widget) ? "agent-2" : "agent-1");
    expect(agents).not.toContain(null);
  });

  it.each(RUN_CARDS)("are the ones a person started, from %s pinned to that person", (widget) => {
    for (const query of runs(asked(widget, { userId: "user-1" }))) {
      expect(["user-1", "user-9"]).toContain(query.get("person"));
      expect(query.get("source")).toBe("person");
    }
  });

  it("are one person's own, from the row that names them", () => {
    const queries = runs(asked("top-people", { groupId: "group-1", agentId: "agent-1" }));

    expect(queries.map(String)).toContain(
      "person=user-9&source=person&group=group-1&agent=agent-1&period=7d",
    );
  });

  it("stay the same runs where a bar is a kind of work that has a filter of its own", () => {
    const surfaces = runs(asked("surfaces")).filter((query) => query.has("surface"));

    expect(surfaces.map(String)).toEqual([
      "surface=web&source=conversation&period=7d",
      "surface=workflow&source=conversation&period=7d",
      "surface=watch_check&source=conversation&period=7d",
    ]);
  });
});

describe("the spend a card opens", () => {
  const spend = (widget: WidgetId, options?: WidgetOptions) =>
    asked(widget, options)
      .filter((query) => query.get("tab") === "spend")
      .map(String);

  it("is the bill the card shows, for everybody and for one group", () => {
    expect(spend("spend")).toEqual(["tab=spend&period=7d"]);
    expect(spend("spend", { groupId: "group-1" })).toEqual(["group=group-1&tab=spend&period=7d"]);
  });

  it("is the slice with a row for the agent or the person the card is pinned to", () => {
    expect(spend("spend", { agentId: "agent-1" })).toEqual(["tab=spend&period=7d"]);
    expect(spend("spend", { userId: "user-1" })).toEqual(["tab=spend&by=person&period=7d"]);
  });

  it("names the people agents only worked for, in the group the card is about", () => {
    expect(spend("top-people")).toEqual(["tab=spend&by=person&period=7d"]);
    expect(spend("top-people", { groupId: "group-1" })).toEqual([
      "group=group-1&tab=spend&by=person&period=7d",
    ]);
  });
});

it("goes through every card of a group's dashboard", () => {
  const others: WidgetId[] = ["spend", "org-ratings", "summary"];
  expect([...RUN_CARDS, ...others]).toEqual(expect.arrayContaining([...GROUP_WIDGETS]));
});
