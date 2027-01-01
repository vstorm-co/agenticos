"use client";

import { useTranslations } from "next-intl";

import { useRatingsSummary } from "@/hooks";
import { RatingsTrend } from "../primitives/ratings-trend";
import { WidgetFrame } from "../widget-frame";
import { ThumbsUp } from "lucide-react";

import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Thumbs the caller gave in their own conversations - their trend, only theirs. */
export function MyQualityWidget({ title, hint, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-quality");
  const { ratings, isLoading, isStale, error, refetch } = useRatingsSummary(
    { from: period.from, to: period.to },
    { scope: "own" },
  );

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options} isStale={isStale}>
      {isLoading ? (
        <WidgetSkeleton variant="chart" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : !ratings || ratings.total_ratings === 0 ? (
        <WidgetEmptyBody
          icon={ThumbsUp}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <RatingsTrend
          positivePercent={Math.round((ratings.like_count / ratings.total_ratings) * 100)}
          subline={t("subline", { count: ratings.total_ratings })}
          data={ratings.ratings_by_day}
        />
      )}
    </WidgetFrame>
  );
}
