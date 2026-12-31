"use client";

import { useTranslations } from "next-intl";

import { useAdminRatingsSummary } from "@/hooks";
import { RatingsTrend } from "../primitives/ratings-trend";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Answer quality across every organization, over the page's period. */
export function PlatformRatingsWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.platform-ratings");
  const { summary, isLoading, isStale, error, refetch } = useAdminRatingsSummary(period);

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options} isStale={isStale}>
      {isLoading ? (
        <WidgetSkeleton shape="bars" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : !summary || summary.total_ratings === 0 ? (
        <WidgetEmpty widget="platform-ratings" period={period} />
      ) : (
        <RatingsTrend
          positivePercent={Math.round((summary.like_count / summary.total_ratings) * 100)}
          subline={t("subline", { count: summary.total_ratings })}
          data={summary.ratings_by_day}
        />
      )}
    </WidgetFrame>
  );
}
