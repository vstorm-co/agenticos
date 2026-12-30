import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import type { UsageStats } from "@/types/stats";

import { ActiveUsersWidget } from "./active-users";
import { ActivityRhythmWidget } from "./activity-rhythm";
import { AgentsAdoptionWidget } from "./agents-adoption";
import { LatencyWidget } from "./latency";
import { ModelMixWidget } from "./model-mix";
import { OutcomesWidget } from "./outcomes";
import { RunsWidget } from "./runs";
import { SummaryWidget } from "./summary";
import { SurfacesWidget } from "./surfaces";
import type { DashboardWidgetProps } from "./types";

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
    { surface: "web", surface_name: "web", runs: 6 },
    { surface: "workflow", surface_name: "workflow", runs: 3 },
  ],
  latency_ms: { p50: 1000, p95: 2000 },
  active_users: { active: 1, total_members: 3 },
} as Partial<UsageStats> as UsageStats;

vi.mock("@/hooks", () => ({
  useUsageStats: () => ({
    usage: USAGE,
    isLoading: false,
    isStale: false,
    error: null,
    refetch: vi.fn(),
  }),
  useUsageByHour: () => ({
    byHour: [{ weekday: 1, hour: 9, runs: 9 }],
    isLoading: false,
    isStale: false,
    error: null,
    refetch: vi.fn(),
  }),
  usePermissions: () => ({ can: () => true }),
  useAgents: () => ({ agents: [] }),
  useMembers: () => ({ members: [] }),
}));

const CARDS = [
  ["At a glance", SummaryWidget],
  ["Runs", RunsWidget],
  ["Outcomes", OutcomesWidget],
  ["When the work happens", ActivityRhythmWidget],
  ["Where runs come from", SurfacesWidget],
  ["Latency", LatencyWidget],
  ["Models", ModelMixWidget],
  ["Agents", AgentsAdoptionWidget],
] as const;

/** What every link on the card asks Activity for. */
function asked(
  Widget: (props: DashboardWidgetProps) => React.ReactNode,
  options?: WidgetOptions,
): URLSearchParams[] {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <Widget title="A card" hint="" period={PERIOD} options={options} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
  const links = screen.queryAllByRole("link").map((link) => link.getAttribute("href") ?? "");
  cleanup();
  return links.map((href) => new URL(href, "http://console.test").searchParams);
}

describe("the runs a card opens", () => {
  it.each(CARDS)("are the ones a person started, from %s about that person", (_, Widget) => {
    const queries = asked(Widget, { userId: "user-1" });

    expect(queries).not.toEqual([]);
    for (const query of queries) {
      expect([query.get("person"), query.get("source")]).toEqual(["user-1", "person"]);
    }
  });

  it.each(CARDS)("are everybody's, from %s about everybody", (_, Widget) => {
    const queries = asked(Widget);

    expect(queries).not.toEqual([]);
    for (const query of queries) {
      expect(query.get("person")).toBeNull();
      expect(query.get("source")).not.toBe("person");
    }
  });

  it.each(CARDS)("are of the period %s draws", (_, Widget) => {
    const periods = asked(Widget).map((query) => query.get("period"));

    expect(new Set(periods)).toEqual(new Set(["7d"]));
  });

  it.each(CARDS)("stay with the agent %s is narrowed to, unless a row names one", (_, Widget) => {
    const agents = asked(Widget, { agentId: "agent-1" }).map((query) => query.get("agent"));

    const expected = Widget === AgentsAdoptionWidget ? "agent-2" : "agent-1";
    expect(new Set(agents)).toEqual(new Set([expected]));
  });

  it.each(CARDS)(
    "cannot be opened from %s about a group, which Activity has no filter for",
    (_, Widget) => {
      expect(asked(Widget, { groupId: "group-1" })).toEqual([]);
    },
  );

  it("are the ones people started themselves, from the card that counts those people", () => {
    const [everybody] = asked(ActiveUsersWidget);
    const [one] = asked(ActiveUsersWidget, { agentId: "agent-1" });

    expect(String(everybody)).toBe("source=person&period=7d");
    expect(String(one)).toBe("source=person&agent=agent-1&period=7d");
  });
});
