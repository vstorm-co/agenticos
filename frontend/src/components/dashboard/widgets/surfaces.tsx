"use client";

import { useLocale, useTranslations } from "next-intl";

import { SurfaceIcon, surfaceLabel } from "@/components/runs/surface-icon";
import { resolveStyle } from "@/lib/dashboard/registry";
import { cardRunsHref } from "@/lib/runs/filter-params";
import { Breakdown } from "../primitives/breakdown";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/**
 * Where runs come from, as recorded on each run. Old periods fold widget
 * runs into `web` and early Mattermost runs into `api` - the recording
 * widened without a backfill, and the chart shows what was recorded.
 *
 * Each row wears the surface's own mark, from the module the run table and the
 * surface filter draw from - one face per surface across the product, never a
 * second mapping (#144's rule).
 */
export function SurfacesWidget({ title, hint, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.surfaces");
  const tSurfaces = useTranslations("pages.runs");
  const locale = useLocale();
  const style = resolveStyle("surfaces", options?.style);

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={cardRunsHref({ period, card: options })}
      options={options}
    >
      <UsageBody period={period} emptyKey="surfaces" loadingVariant="bars" options={options}>
        {(usage) => {
          const rows = (usage.by_surface ?? []).map(({ surface_name: name, runs }) => ({
            // The card says some surfaces its own way, and the rest as the run list does.
            label: t.has(`names.${name}`) ? t(`names.${name}`) : surfaceLabel(name, tSurfaces),
            value: runs,
            icon: <SurfaceIcon surface={name} />,
            // The runs behind this bar, over the window this bar counted -
            // the hand-off the p95 figure has had all along, now that
            // Activity's facets travel in the URL (#768).
            href: cardRunsHref({
              period,
              card: options,
              // A step tried on its cases runs on the same surface, and no card counts it.
              filters: { surface: name, source: name === "workflow" ? "conversation" : "all" },
              // Nor does one count a watch's check that found nothing.
              background: name === "watch_check" ? "hide" : undefined,
            }),
          }));
          const total = rows.reduce((sum, row) => sum + row.value, 0);
          return (
            <Breakdown
              rows={rows}
              style={style === "donut" ? "donut" : "bars"}
              centerLabel={total.toLocaleString(locale)}
              centerSub={t("unit")}
            />
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
