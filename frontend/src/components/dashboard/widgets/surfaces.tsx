"use client";

import { useTranslations } from "next-intl";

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
export function SurfacesWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.surfaces");
  const tSurfaces = useTranslations("pages.runs");
  const style = resolveStyle("surfaces", options?.style);

  return (
    <WidgetFrame
      title={title}
      suffix={t("byRuns")}
      seeAll={cardRunsHref({ period, card: options })}
      options={options}
    >
      <UsageBody widget="surfaces" period={period} options={options}>
        {(usage) => {
          const rows = (usage.by_surface ?? []).slice(0, 5).map(({ surface_name: name, runs }) => ({
            // The card says some surfaces its own way, and the rest as the run list does.
            label: t.has(`names.${name}`) ? t(`names.${name}`) : surfaceLabel(name, tSurfaces),
            value: runs,
            icon: (
              <span className="bg-foreground/[0.05] text-muted-foreground grid size-7 place-items-center rounded-lg">
                <SurfaceIcon surface={name} className="size-4" />
              </span>
            ),
            // The runs behind this bar, over the window this bar counted -
            // the hand-off the p95 figure has had all along, now that
            // Activity's facets travel in the URL (#768).
            href: cardRunsHref({ period, card: options, filters: { surface: name } }),
          }));
          return (
            <Breakdown rows={rows} style={style === "donut" ? "donut" : "bars"} next="surfaces" />
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
