"use client";

import { useTranslations } from "next-intl";

import { useAdminRatingsSummary } from "@/hooks";
import { RatingsTrend } from "../primitives/ratings-trend";
import { WidgetFrame } from "../widget-frame";
import { ThumbsUp } from "lucide-react";

import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Answer quality across every organization, over the page's period. */
export function PlatformRatingsWidget({
  title,
  hint,
  period,
  seeAll,
  options,
}: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.platform-ratings");
  const { summary, isLoading, isStale, error, refetch } = useAdminRatingsSummary(period);

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options} isStale={isStale}>
      {isLoading ? (
        <WidgetSkeleton variant="chart" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : !summary || summary.total_ratings === 0 ? (
        <WidgetEmptyBody
          icon={ThumbsUp}
          title={t("empty.title")}
          description={t("empty.description")}
        />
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
