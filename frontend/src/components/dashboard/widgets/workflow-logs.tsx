"use client";

import { useLocale, useTranslations } from "next-intl";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CardRows } from "../primitives/card-rows";
import type { DashboardWidgetProps } from "./types";
import { useRecentWorkflowLogs } from "@/hooks";
import { LogOutcome } from "@/components/workflows/logs/workflow-logs";
import { logStepName } from "@/lib/workflows/node-copy";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";

/** How many of the newest lines the card draws. */
const SHOWN_LINES = 4;

/**
 * What the workflows the reader may view wrote to their logs lately: the last
 * 24 hours' lines and how many of them were errors, then the newest few, each
 * linking to its run and its workflow's Logs page. Real runs only. The card
 * ignores the dashboard's period - "lately" is the last day, whatever it is set to.
 */
export function WorkflowLogsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.workflow-logs");
  const tNode = useTranslations("workflowNodes");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { logs, isLoading, error, refetch } = useRecentWorkflowLogs(SHOWN_LINES);

  const errors = logs?.counts["error"] ?? 0;

  return (
    <WidgetFrame
      title={title}
      suffix={errors > 0 ? t("errorCount", { count: errors }) : null}
      seeAll={seeAll}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error || !logs ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : logs.items.length === 0 ? (
        <WidgetEmpty widget="workflow-logs" />
      ) : (
        <CardRows
          rows={logs.items.map((entry) => ({
            id: entry.id,
            title: entry.message,
            sub: [
              entry.workflow_name,
              logStepName(entry, tNode),
              timeAgo(entry.created_at, tTime, locale),
            ].join(" · "),
            href: ROUTES.WORKFLOW_RUN_DETAIL(entry.workflow_id, entry.run_id),
            end: <LogOutcome entry={entry} />,
          }))}
        />
      )}
    </WidgetFrame>
  );
}
