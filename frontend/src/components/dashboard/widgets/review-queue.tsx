"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { useReviewQueue } from "@/hooks/use-scoring";
import { ROUTES } from "@/lib/constants";
import { busiestDataset } from "@/lib/dataset-review";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { ListChecks } from "lucide-react";
import { Button } from "@/components/ui";
import { CardRows } from "../primitives/card-rows";
import { Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

/** How many datasets a card lists; each dataset's Scores tab has its own queue. */
const SHOWN = 4;

const OUTCOMES = ["failed", "unscored", "passed"] as const;

/**
 * Eval results waiting for a person's verdict, across the datasets the reader
 * may see: how many did not pass, could not be scored, or passed and were sent
 * anyway, and which datasets hold them - each opening on its Scores tab.
 */
export function ReviewQueueWidget({ title, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.review-queue");
  // The card reads the breakdown, not the scores; one row keeps the page small.
  const { datasets, total, isLoading, error, refetch } = useReviewQueue({ limit: 1 });
  const busiest = busiestDataset(datasets);

  return (
    <WidgetFrame
      title={title}
      suffix={total > 0 ? total : null}
      seeAll={busiest && `${ROUTES.DATASET_DETAIL(busiest.dataset_id)}?tab=review`}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : total === 0 ? (
        <WidgetEmpty widget="review-queue" />
      ) : (
        <CardRows
          rows={datasets.slice(0, SHOWN).map((dataset) => ({
            id: dataset.dataset_id,
            mark: (
              <Tile>
                <ListChecks aria-hidden />
              </Tile>
            ),
            title: dataset.name,
            sub: OUTCOMES.filter((outcome) => dataset[outcome] > 0)
              .map((outcome) => t(`outcome.${outcome}`, { count: dataset[outcome] }))
              .join(" · "),
            end: (
              <Button asChild size="sm" variant="secondary">
                <Link href={`${ROUTES.DATASET_DETAIL(dataset.dataset_id)}?tab=review`}>
                  {t("check")}
                </Link>
              </Button>
            ),
          }))}
        />
      )}
    </WidgetFrame>
  );
}
