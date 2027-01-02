"use client";

import { useLocale, useTranslations } from "next-intl";

import { cardRunsHref } from "@/lib/runs/filter-params";
import { formatMs } from "../format";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty } from "../widget-states";
import { CardFigure } from "../primitives/card-figure";
import { BarList } from "../primitives/bar-list";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/** Started-to-finished percentiles. Null latency means nothing finished yet. */
export function LatencyWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.latency");
  const locale = useLocale();

  return (
    <WidgetFrame
      title={title}
      seeAll={cardRunsHref({ period, card: options, sort: "duration" })}
      seeAllLabel={t("viewSlowest")}
      options={options}
    >
      <UsageBody widget="latency" period={period} options={options}>
        {(usage) => {
          const p50 = usage.latency_ms?.p50 ?? null;
          const p95 = usage.latency_ms?.p95 ?? null;
          if (p50 === null)
            return <WidgetEmpty widget="latency" period={period} options={options} />;
          const rows = [
            { label: t("p50"), value: p50 },
            { label: t("p95"), value: p95 },
          ];
          return (
            <>
              <CardFigure value={formatMs(p50, locale)}>{t("typical")}</CardFigure>
              <div className="mt-3">
                <BarList
                  items={rows
                    .filter((row) => row.value !== null)
                    .map((row) => ({
                      label: row.label,
                      value: row.value ?? 0,
                      display: formatMs(row.value, locale),
                    }))}
                />
              </div>
            </>
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
