"use client";

import { useTranslations } from "next-intl";

import { useRatingsSummary } from "@/hooks";
import { RatingsTrend } from "../primitives/ratings-trend";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { useEverRan } from "./usage-body";
import type { DashboardWidgetProps } from "./types";

/** Thumbs the caller gave in their own conversations - their trend, only theirs. */
export function MyQualityWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-quality");
  const ran = useEverRan(period, "own");
  const { ratings, isLoading, isStale, error, refetch } = useRatingsSummary(
    { from: period.from, to: period.to },
    { scope: "own" },
  );

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options} isStale={isStale}>
      {isLoading ? (
        <WidgetSkeleton shape="bars" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : !ratings || ratings.total_ratings === 0 ? (
        <WidgetEmpty widget="my-quality" period={ran} options={options} />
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
