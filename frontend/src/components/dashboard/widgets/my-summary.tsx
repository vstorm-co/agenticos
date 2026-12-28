"use client";

import { useMoney } from "@/components/providers/currency-provider";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AnimatedAmount, AnimatedTally, Figure } from "@/components/ui";
import { useUsageStats } from "@/hooks";
import { useWaitingOnMe, waitingOn, type WaitingKind } from "@/hooks/use-waiting-on-me";
import { ROUTES } from "@/lib/constants";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";
import { completedSeries } from "@/lib/run-outcomes";

import { FinishedFigure } from "../finished-figure";
import { WidgetFrame } from "../widget-frame";
import { WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const MIN_RUNS_FOR_TREND = 5;

/**
 * A person's own period at a glance: their runs, how many finished, what is
 * waiting on a decision and what it cost - four measures, each in its own
 * colour, so they are told apart before they are read.
 *
 * The organization's summary answers the same four questions for everybody;
 * this is the one a member opens their dashboard on. Read from the caller's own
 * usage (`scope=own`), which carries the waiting count the organization's does
 * not. What waits counts the same as the dashboard's greeting: tool calls,
 * parked questions and personal Inbox proposals. An empty period still draws
 * the four figures at zero: a person with no runs yet is told so by numbers, not
 * by a card that says nothing. It counts what waits only once every list behind
 * that figure answered, and fails as a whole when one of them is refused.
 */
export function MySummaryWidget({ title, hint, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-summary");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const others = useWaitingOnMe();
  const { usage, isLoading, error, refetch } = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own" },
  );

  const labels = timelineOf(usage).map(bucketLabeller(usage, locale));
  const waiting = waitingOn(usage?.pending_approvals ?? 0, others);
  const onlyWaitingKind = waiting.length === 1 ? waiting[0]?.[0] : undefined;
  // A line through two runs is a drop and a flat tail, which reads as a trend
  // that is not there; below a handful the figures stand alone.
  const trend = (usage?.total_runs ?? 0) >= MIN_RUNS_FOR_TREND;

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {error || others.failed ? (
        <WidgetErrorBody
          onRetry={() => {
            if (error) void refetch();
            others.retry();
          }}
        />
      ) : isLoading || !others.settled ? (
        <WidgetSkeleton variant="metrics" />
      ) : (
        <div
          data-phone-summary
          className="max-md:[&>*]:border-border/70 max-md:[&>*]:bg-card grid flex-1 grid-cols-2 gap-5 max-md:gap-2 @min-[36rem]/widget:grid-cols-4 max-md:[&>*]:rounded-2xl max-md:[&>*]:border max-md:[&>*]:p-3"
        >
          <Figure
            tone="indigo"
            label={t("runs")}
            value={<AnimatedTally value={usage?.total_runs ?? 0} />}
            spark={trend ? timelineOf(usage).map((step) => step.runs) : undefined}
            sparkLabels={labels}
          />
          <FinishedFigure
            label={t("finished")}
            byStatus={usage?.by_status ?? []}
            partialRuns={usage?.partial_runs}
            period={period}
            spark={trend ? completedSeries(timelineOf(usage)) : undefined}
            sparkLabels={labels}
          />
          <Figure
            tone="amber"
            label={onlyWaitingKind ? t(`waitingLabel.${onlyWaitingKind}`) : t("waiting")}
            value={<AnimatedTally value={waiting.reduce((sum, [, count]) => sum + count, 0)} />}
            caption={
              waiting.length > 0 ? (
                <WaitingParts waiting={waiting} deadlinesHref={others.deadlinesHref} />
              ) : undefined
            }
          />
          <Figure
            tone="violet"
            label={t("spent")}
            value={
              <AnimatedAmount
                value={usage?.cost?.period_usd}
                label={t("spentLabel", { amount: formatMoney(usage?.cost?.period_usd, locale) })}
              />
            }
            spark={trend ? timelineOf(usage).map((step) => Number(step.cost_usd)) : undefined}
            sparkLabels={labels}
            sparkFormat={(value) => formatMoney(value, locale)}
          />
        </div>
      )}
    </WidgetFrame>
  );
}

/** What waits, as one list, each part a link to where it is decided. */
function WaitingParts({
  waiting,
  deadlinesHref,
}: {
  waiting: [WaitingKind, number][];
  deadlinesHref: string;
}) {
  const t = useTranslations("dashboard.greeting.waiting");
  const locale = useLocale();
  const parts = new Intl.ListFormat(locale, { type: "conjunction" }).formatToParts(
    waiting.map(([kind, count]) => t(kind, { count })),
  );
  let item = 0;
  return parts.map((part, index) => {
    if (part.type !== "element") return part.value;
    const [kind] = waiting[item++]!;
    return (
      <Link
        key={index}
        href={
          kind === "approvals"
            ? `${ROUTES.RUNS}?tab=approvals`
            : kind === "deadlines"
              ? deadlinesHref
              : ROUTES.INBOX
        }
        className="hover:text-foreground underline underline-offset-2"
      >
        {part.value}
      </Link>
    );
  });
}
