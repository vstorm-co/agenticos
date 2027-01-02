import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ComponentType } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";

import { ActivityRhythmWidget } from "./activity-rhythm";
import { MyActivityWidget } from "./my-activity";
import { MyAgentsWidget } from "./my-agents";
import { MyQualityWidget } from "./my-quality";
import { MySummaryWidget } from "./my-summary";
import { MyTopAgentsWidget } from "./my-top-agents";
import { NeedsAttentionWidget } from "./needs-attention";
import { OrgRatingsWidget } from "./org-ratings";
import { PlatformRatingsWidget } from "./platform-ratings";
import { TopPeopleWidget } from "./top-people";
import type { DashboardWidgetProps } from "./types";
import { VersionCompareWidget } from "./version-compare";

const PERIOD: Period = { preset: "7d", from: "2026-12-23", to: "2026-12-29" };

const answers = vi.hoisted(() => ({ usageIsStale: false, isStale: false, seesRuns: true }));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [], isLoading: false }) }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks", () => {
  const settled = { isLoading: false, error: null, refetch: () => undefined };
  const ratings = { total_ratings: 4, like_count: 3, ratings_by_day: [] };
  const version = {
    runs: 2,
    completed_runs: 2,
    p95_ms: 900,
    avg_cost_usd: "0.01",
    like_count: 0,
    rating_count: 0,
  };
  const own = (data: object) => () => ({ ...settled, isStale: answers.isStale, ...data });
  return {
    useUsageStats: () => ({
      ...settled,
      isStale: answers.usageIsStale,
      usage: { total_runs: 3, by_agent: [{ agent_id: "a-1", name: "Refund desk", runs: 3 }] },
    }),
    usePermissions: () => ({ can: (perm: string) => perm !== "runs:view" || answers.seesRuns }),
    useAgents: () => ({
      ...settled,
      agents: [{ id: "a-1", slug: "refund-desk", name: "Refund desk", owner_user_id: "u-1" }],
    }),
    useUsageByHour: own({ byHour: [{ weekday: 1, hour: 9, runs: 3 }] }),
    useRatingsSummary: own({ ratings }),
    useAdminRatingsSummary: own({ summary: ratings }),
    useAgentAttention: own({
      agents: [{ agent_id: "a-1", name: "Refund desk", failed_runs: 2, can_edit: false }],
    }),
    usePeopleUsage: own({
      withoutUse: null,
      byUser: [
        {
          user_id: "u-1",
          email: "nora@example.com",
          full_name: "Nora Lind",
          runs: 3,
          cost_usd: "1.00",
          background_usd: "0",
          last_run_at: "2026-12-28T09:00:00Z",
        },
      ],
    }),
    useVersionUsage: own({
      byVersion: [
        { ...version, agent_version_id: "v-1", version: 1 },
        { ...version, agent_version_id: "v-2", version: 2 },
      ],
    }),
  };
});

vi.mock("@/stores", () => ({
  useAuthStore: (pick: (state: object) => unknown) => pick({ user: { id: "u-1" } }),
  useOrgStore: (pick: (state: object) => unknown) => pick({ activeOrgId: "org-1" }),
}));
const CARDS = [
  ["Top people", TopPeopleWidget, "Nora Lind"],
  ["Activity rhythm", ActivityRhythmWidget, "Mon"],
  ["My quality", MyQualityWidget, "75%"],
  ["the organization's ratings", OrgRatingsWidget, "75%"],
  ["the platform's ratings", PlatformRatingsWidget, "75%"],
  ["Needs attention", NeedsAttentionWidget, "Refund desk"],
  ["the comparison of versions", VersionCompareWidget, "v2"],
] as const;

const TOTALS_CARDS = [
  ["My summary", MySummaryWidget, "Costs"],
  ["Your agents", MyAgentsWidget, "Refund desk"],
  ["My activity", MyActivityWidget, "3"],
  ["My top agents", MyTopAgentsWidget, "Refund desk"],
] as const;

/** The part of the card that is marked as the last period's, if any is. */
function marked(Widget: ComponentType<DashboardWidgetProps>, figure: string) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <Widget title="A card" period={PERIOD} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
  return screen.getByText(figure).closest("[aria-busy='true']");
}

describe("a card that still draws the last period", () => {
  beforeEach(() => {
    answers.usageIsStale = false;
    answers.isStale = false;
    answers.seesRuns = true;
  });

  it.each(CARDS)("marks the figures of %s, and not its title", (_, Widget, figure) => {
    answers.isStale = true;

    const old = marked(Widget, figure);

    expect(old).not.toBeNull();
    expect(old).not.toContainElement(screen.getByText("A card"));
  });

  it.each(TOTALS_CARDS)("marks the figures of %s, and not its title", (_, Widget, figure) => {
    answers.usageIsStale = true;

    const old = marked(Widget, figure);

    expect(old).not.toBeNull();
    expect(old).not.toContainElement(screen.getByText("A card"));
  });

  it.each([...CARDS, ...TOTALS_CARDS])(
    "marks nothing on %s once the answer is there",
    (_, Widget, figure) => {
      expect(marked(Widget, figure)).toBeNull();
    },
  );

  it("does not wait for run counts that somebody may not see", () => {
    answers.usageIsStale = true;
    answers.seesRuns = false;

    expect(marked(MyAgentsWidget, "Refund desk")).toBeNull();
  });

  it.each([CARDS[0], CARDS[6]])(
    "marks %s while the totals it also reads are old",
    (_, Widget, figure) => {
      answers.usageIsStale = true;

      expect(marked(Widget, figure)).not.toBeNull();
    },
  );
});
