"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { CircleAlert } from "lucide-react";
import { WorkflowIcon as Workflow } from "@/components/icons/product-icons";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";

import { CardRows } from "../primitives/card-rows";
import { StatusWord, Tile } from "../primitives/status-list";
import { useEverRan } from "./usage-body";
import type { DashboardWidgetProps } from "./types";
import { useWorkflowsSummary } from "@/hooks";
import { ROUTES } from "@/lib/constants";

const SHOWN = 4;

/**
 * What the workflows the reader may see did over the page's window: how many
 * real runs, how many failed, what they cost, and the busiest five - plus, ahead
 * of all of it, how many runs are waiting on a person right now. That last count
 * ignores the window on purpose: an approval asked for last month still blocks
 * its run today.
 */
export function WorkflowsWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.workflows");
  const ran = useEverRan(period);
  const { summary, isLoading, error, refetch } = useWorkflowsSummary(period.from, period.to);

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("all")} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error || !summary ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : summary.runs === 0 && summary.needs_you === 0 ? (
        <WidgetEmpty widget="workflows" period={ran} />
      ) : (
        <>
          {summary.needs_you > 0 ? (
            <Link
              href={ROUTES.WORKFLOW_ALL_RUNS}
              className="text-warning-ink mb-1 flex items-center gap-2 text-sm font-medium hover:underline"
            >
              <CircleAlert className="size-4 shrink-0" aria-hidden />
              {t("needsYou", { count: summary.needs_you })}
            </Link>
          ) : null}
          <CardRows
            next="workflows"
            rows={summary.workflows.slice(0, SHOWN).map((workflow) => ({
              id: workflow.id,
              mark: (
                <Tile>
                  <Workflow aria-hidden />
                </Tile>
              ),
              title: workflow.name,
              sub: t("row", { runs: workflow.runs }),
              href: ROUTES.WORKFLOW_RUNS(workflow.id),
              end:
                workflow.failed > 0 ? (
                  <StatusWord tone="err">{t("failedCount", { count: workflow.failed })}</StatusWord>
                ) : null,
            }))}
          />
        </>
      )}
    </WidgetFrame>
  );
}
