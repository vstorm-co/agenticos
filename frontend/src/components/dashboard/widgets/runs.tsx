"use client";

import { useLocale, useTranslations } from "next-intl";

import { DeltaChip } from "@/components/ui";

import { resolveStyle } from "@/lib/dashboard/registry";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";
import { deltaPercent } from "../format";
import { CardFigure } from "../primitives/card-figure";
import { DayBars } from "../primitives/day-bars";
import { TrendChart } from "../primitives/trend-chart";
import type { UsageStats } from "@/types/stats";
import { useUsageBars } from "../usage-tabs";
import { cardRunsHref } from "@/lib/runs/filter-params";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/** The adoption curve: runs over time, at the step the window's activity calls for. */
export function RunsWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.runs");
  const style = resolveStyle("runs", options?.style);
  const locale = useLocale();

  return (
    <WidgetFrame title={title} seeAll={cardRunsHref({ period, card: options })} options={options}>
      <UsageBody widget="runs" period={period} options={options}>
        {(usage) => {
          const total = usage.total_runs ?? 0;
          const delta = deltaPercent(total, usage.previous_total_runs ?? 0);
          const label = bucketLabeller(usage, locale);
          return (
            <>
              <CardFigure value={total.toLocaleString(locale)}>
                {t("unit", { count: total })}
                {delta !== null ? <DeltaChip delta={delta} /> : null}
              </CardFigure>
              {style === "bars" ? (
                <RunBars usage={usage} />
              ) : (
                <TrendChart
                  variant="area"
                  className="mt-4 min-h-40 flex-1"
                  data={timelineOf(usage).map((step) => ({ label: label(step), value: step.runs }))}
                />
              )}
            </>
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}

/** Runs a step, the failed ones on top in red. */
export function RunBars({ usage }: { usage: UsageStats }) {
  const t = useTranslations("dashboard.usageTabs");
  const locale = useLocale();
  return (
    <DayBars
      className="mt-4 min-h-40 flex-1"
      label={t("runs")}
      bars={useUsageBars(usage)("runs")}
      format={(value) => value.toLocaleString(locale)}
    />
  );
}
