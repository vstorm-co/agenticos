import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";

import { ActivityRhythmWidget } from "./activity-rhythm";
import { MyQualityWidget } from "./my-quality";
import { NeedsAttentionWidget } from "./needs-attention";
import { OrgRatingsWidget } from "./org-ratings";
import { PlatformRatingsWidget } from "./platform-ratings";
import { TopPeopleWidget } from "./top-people";
import { VersionCompareWidget } from "./version-compare";

const PERIOD: Period = { preset: "7d", from: "2026-12-23", to: "2026-12-29" };

const answers = vi.hoisted(() => ({ usageIsStale: false, isStale: false }));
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
      usage: { by_agent: [{ agent_id: "a-1", name: "Refund desk" }] },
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

const CARDS = [
  ["Top people", TopPeopleWidget, "Nora Lind"],
  ["Activity rhythm", ActivityRhythmWidget, "Mon"],
  ["My quality", MyQualityWidget, "75%"],
  ["the organization's ratings", OrgRatingsWidget, "75%"],
  ["the platform's ratings", PlatformRatingsWidget, "75%"],
  ["Needs attention", NeedsAttentionWidget, "Refund desk"],
  ["the comparison of versions", VersionCompareWidget, "v2"],
] as const;

/** The part of the card that is marked as the last period's, if any is. */
function marked(Widget: (typeof CARDS)[number][1], figure: string) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <Widget title="A card" hint="" period={PERIOD} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
  return screen.getByText(figure).closest("[aria-busy='true']");
}

describe("a card that still draws the last period", () => {
  beforeEach(() => {
    answers.usageIsStale = false;
    answers.isStale = false;
  });

  it.each(CARDS)("marks the figures of %s, and not its title", (_, Widget, figure) => {
    answers.isStale = true;

    const old = marked(Widget, figure);

    expect(old).not.toBeNull();
    expect(old).not.toContainElement(screen.getByText("A card"));
  });

  it.each(CARDS)("marks nothing on %s once the answer is there", (_, Widget, figure) => {
    expect(marked(Widget, figure)).toBeNull();
  });

  it.each([CARDS[0], CARDS[6]])(
    "marks %s while the totals it also reads are old",
    (_, Widget, figure) => {
      answers.usageIsStale = true;

      expect(marked(Widget, figure)).not.toBeNull();
    },
  );
});
