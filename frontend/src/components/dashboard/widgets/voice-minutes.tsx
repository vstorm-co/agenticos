"use client";

import { useTranslations } from "next-intl";

import { useVoiceUsage } from "@/hooks/use-voice-usage";
import { periodEnd, periodStart } from "@/lib/dashboard/period";
import { cardRunsHref } from "@/lib/runs/filter-params";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CardFigure } from "../primitives/card-figure";
import { BarList } from "../primitives/bar-list";
import { AgentFace } from "../agent-face";
import { useEverRan } from "./usage-body";
import type { DashboardWidgetProps } from "./types";

/** How many agents the card names; Activity has the rest. */
const SHOWN = 3;

/**
 * Call minutes (#54): the period's minutes and calls, which agents took them,
 * and this calendar month's minutes against the organization's monthly limit -
 * the figure a call is refused at. The period is the page's own inclusive
 * window, sent as its first and last instant like every other usage card.
 * "See all" opens Activity on the same window, narrowed to calls.
 */
export function VoiceMinutesWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.voice-minutes");
  const { usage, isLoading, error, refetch } = useVoiceUsage(
    { start: periodStart(period), end: periodEnd(period) },
    { enabled: true },
  );
  const ran = useEverRan(period);
  const calls = (agentId?: string) =>
    cardRunsHref({
      period,
      card: options,
      agentId,
      filters: { modality: "voice", source: "all" },
    });

  return (
    <WidgetFrame title={title} seeAll={calls()} options={options}>
      {isLoading ? (
        <WidgetSkeleton shape="bars" />
      ) : error || usage === null ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : usage.calls === 0 ? (
        <WidgetEmpty widget="voice-minutes" period={ran} options={options} />
      ) : (
        <>
          <CardFigure value={t("minutes", { minutes: Math.round(usage.seconds / 60) })}>
            {t("calls", { count: usage.calls })}
          </CardFigure>
          <div className="mt-3">
            <BarList
              items={usage.by_agent.slice(0, SHOWN).map((agent) => ({
                label: agent.agent_name ?? t("deletedAgent"),
                value: agent.seconds,
                display: t("minutes", { minutes: Math.round(agent.seconds / 60) }),
                icon:
                  agent.agent_id === null ? undefined : (
                    <AgentFace agentId={agent.agent_id} className="size-7" />
                  ),
                href: agent.agent_id === null ? undefined : calls(agent.agent_id),
              }))}
            />
          </div>
        </>
      )}
    </WidgetFrame>
  );
}
