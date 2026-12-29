"use client";

import { useTranslations } from "next-intl";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { SplitList } from "../primitives/split-list";
import { useEverRan } from "./usage-body";
import type { DashboardWidgetProps } from "./types";
import { useWorkflowApprovalsSummary } from "@/hooks";
import type { WorkflowApprovalsSummary } from "@/lib/workflows/types";
import { formatElapsed } from "@/lib/utils";

/**
 * How people decided what the workflows the reader may see asked them over the
 * page's window: the share approved as proposed, how many were edited and by how
 * much, how long deciding took, and the five workflows asked most. Figures only -
 * no request's text reaches this card.
 */
export function ApprovalOutcomesWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const { summary, isLoading, error, refetch } = useWorkflowApprovalsSummary(
    period.from,
    period.to,
  );

  const ran = useEverRan(period);

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error || !summary ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : summary.requests === 0 ? (
        <WidgetEmpty widget="approval-outcomes" period={ran} />
      ) : (
        <Decisions summary={summary} />
      )}
    </WidgetFrame>
  );
}

function Decisions({ summary }: { summary: WorkflowApprovalsSummary }) {
  const t = useTranslations("dashboard.widgets.approval-outcomes");
  const { approved_unchanged: unchanged, approved_edited: edited, rejected } = summary;
  return (
    <>
      <SplitList
        parts={[
          {
            id: "unchanged",
            label: t("unchanged"),
            value: unchanged,
            color: "var(--color-success)",
          },
          { id: "edited", label: t("edited"), value: edited, color: "var(--series-1)" },
          {
            id: "rejected",
            label: t("rejected"),
            value: rejected,
            color: "var(--color-destructive)",
          },
        ]}
      />
      {summary.decide_p50_seconds === null ? null : (
        <p className="text-muted-foreground mt-auto flex justify-between gap-3 pt-3 text-sm">
          {t("decideTime")}
          <span className="text-foreground">
            {formatElapsed(summary.decide_p50_seconds * 1000)}
          </span>
        </p>
      )}
    </>
  );
}
