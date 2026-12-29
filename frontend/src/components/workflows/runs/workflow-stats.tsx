"use client";

import { DataTable } from "@/components/ui/data-table";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { formatShare } from "@/components/dashboard/format";
import { Card, CardContent, FigureCard, Skeleton } from "@/components/ui";
import { useNodeCatalog, useWorkflowStats } from "@/hooks";
import { cn, formatElapsed } from "@/lib/utils";
import type { WorkflowStats as Stats } from "@/lib/workflows/types";

/** The windows the figures can cover, in days. */
const WINDOWS = [7, 30, 90] as const;

function seconds(value: number | null): string {
  return value === null ? "-" : formatElapsed(value * 1000);
}

function share(value: number | null, locale: string): string {
  return value === null ? "-" : formatShare(value, locale);
}

/**
 * What a workflow's real runs did over the last week, month or quarter: how many
 * ran and how they ended, how long they took, what they cost against the month's
 * budget, and which steps the cost and the failures came from.
 *
 * Test runs are left out of every figure but the month's spend, because the
 * budget counts them: a draft tried twenty times is not twenty runs of the
 * workflow, but it is twenty runs somebody paid for.
 */
export function WorkflowStats({ workflowId }: { workflowId: string }) {
  const t = useTranslations("pages.workflows.stats");
  const locale = useLocale();
  const [days, setDays] = useState<(typeof WINDOWS)[number]>(30);
  const { stats, isLoading } = useWorkflowStats(workflowId, days);

  return (
    <section className="space-y-3" aria-label={t("heading")} data-tour="workflow-stats">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-medium">{t("heading")}</h2>
        <div
          className="bg-muted inline-flex rounded-lg p-0.5"
          role="group"
          aria-label={t("window")}
        >
          {WINDOWS.map((window) => (
            <button
              key={window}
              type="button"
              aria-pressed={window === days}
              onClick={() => setDays(window)}
              className={cn(
                "rounded-md px-3 py-1 text-xs",
                window === days ? "bg-background shadow-sm" : "text-muted-foreground",
              )}
            >
              {t("days", { days: window })}
            </button>
          ))}
        </div>
      </div>
      {isLoading || stats === null ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {["runs", "succeeded", "duration", "cost"].map((key) => (
            <Skeleton key={key} className="h-28 w-full" />
          ))}
        </div>
      ) : (
        <StatsBody stats={stats} locale={locale} />
      )}
    </section>
  );
}

function StatsBody({ stats, locale }: { stats: Stats; locale: string }) {
  const t = useTranslations("pages.workflows.stats");
  const money = useMoney();
  const formatCost = (amount: number): string => money.cost(amount, locale);
  // A step taken out of the workflow keeps its past runs; its rows are hidden unless asked
  // for. An approval step is a step too, so this one switch covers both tables.
  const [showRemoved, setShowRemoved] = useState(false);
  const anyRemoved = [...stats.steps, ...stats.approvals.steps].some(
    (step) => step.definition_id === null,
  );
  const { nodes } = useNodeCatalog();
  // An unnamed step reads as what it is - "Manual" - not as its id.
  const typeName = (definitionId: string | null) =>
    nodes.find((definition) => definition.id === definitionId)?.name ?? definitionId;
  const shown = (step: { definition_id: string | null }) =>
    showRemoved || step.definition_id !== null;
  const steps = stats.steps
    .filter(shown)
    .sort((a, b) => b.cost_usd - a.cost_usd || b.failed - a.failed);
  const budget = stats.monthly_budget_usd;
  const over = budget !== null && stats.month_cost_usd >= budget;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <FigureCard
          label={t("runs")}
          value={stats.runs.toLocaleString(locale)}
          caption={t("runsCaption", { failed: stats.failed })}
          spark={stats.by_day.map((day) => day.succeeded + day.failed + day.other)}
        />
        <FigureCard
          label={t("succeeded")}
          value={stats.success_rate === null ? "-" : formatShare(stats.success_rate, locale)}
          caption={t("succeededCaption", { succeeded: stats.succeeded, ended: stats.ended })}
        />
        <FigureCard
          label={t("duration")}
          value={seconds(stats.duration_p50_seconds)}
          caption={t("durationCaption", { p95: seconds(stats.duration_p95_seconds) })}
        />
        <FigureCard
          label={t("cost")}
          value={money.runCost(stats.cost_usd, stats.cost_is_partial, locale)}
          caption={
            budget === null
              ? t("monthSpent", { amount: formatCost(stats.month_cost_usd) })
              : t("monthOfBudget", {
                  amount: formatCost(stats.month_cost_usd),
                  budget: formatCost(budget),
                })
          }
          captionTone={over ? "destructive" : "muted"}
          spark={stats.by_day.map((day) => day.cost_usd)}
        />
      </div>
      <Card>
        <CardContent className="p-0">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b px-4 py-3">
            <div>
              <h3 className="text-sm font-medium">{t("stepsHeading")}</h3>
              <p className="text-muted-foreground text-xs">{t("stepsHint")}</p>
            </div>
            {anyRemoved && (
              <button
                type="button"
                aria-pressed={showRemoved}
                onClick={() => setShowRemoved((shown) => !shown)}
                className={cn(
                  "rounded-md border px-3 py-1 text-xs",
                  showRemoved ? "bg-muted" : "text-muted-foreground",
                )}
              >
                {t("showRemoved")}
              </button>
            )}
          </div>
          {steps.length === 0 ? (
            <p className="text-muted-foreground px-4 py-6 text-center text-sm">{t("stepsNone")}</p>
          ) : (
            <DataTable
              rows={steps}
              getRowKey={(step) => step.node_instance_id}
              columns={[
                {
                  key: "step",
                  kind: "text",
                  value: (step) => step.label ?? typeName(step.definition_id) ?? t("stepGone"),
                  header: t("step"),
                  className: "max-w-64 truncate",
                  cell: (step) => step.label ?? typeName(step.definition_id) ?? t("stepGone"),
                },
                {
                  key: "runs",
                  kind: "number",
                  value: (step) => step.runs,
                  header: t("stepRuns"),
                  align: "right",
                  cell: (step) => step.runs,
                },
                {
                  key: "failed",
                  kind: "number",
                  value: (step) => step.failed,
                  header: t("stepFailed"),
                  align: "right",
                  cell: (step) => (
                    <span className={cn(step.failed > 0 && "text-destructive")}>{step.failed}</span>
                  ),
                },
                {
                  key: "time",
                  kind: "duration",
                  value: (step) => step.avg_seconds,
                  header: t("stepTime"),
                  align: "right",
                  cell: (step) => seconds(step.avg_seconds),
                },
                {
                  key: "cost",
                  kind: "number",
                  value: (step) => step.cost_usd,
                  header: t("stepCost"),
                  align: "right",
                  cell: (step) => formatCost(step.cost_usd),
                },
              ]}
            />
          )}
        </CardContent>
      </Card>
      {stats.approvals.requests > 0 && (
        <Approvals
          approvals={{ ...stats.approvals, steps: stats.approvals.steps.filter(shown) }}
          locale={locale}
          typeName={typeName}
        />
      )}
    </div>
  );
}

/**
 * How people decided the workflow's approval requests: how many went out as
 * proposed, how many were edited and by how much, how many were turned down,
 * and how long deciding took. Counts only what the figures hold - an expired
 * request was never decided, so it is not in the share approved.
 */
function Approvals({
  approvals,
  locale,
  typeName,
}: {
  approvals: Stats["approvals"];
  locale: string;
  typeName: (definitionId: string | null) => string | null;
}) {
  const t = useTranslations("pages.workflows.stats");
  const decided = approvals.approved_unchanged + approvals.approved_edited + approvals.rejected;

  return (
    <section aria-label={t("approvalsHeading")}>
      <Card>
        <CardContent className="p-0">
          <div className="border-b px-4 py-3">
            <h3 className="text-sm font-medium">{t("approvalsHeading")}</h3>
            <p className="text-muted-foreground text-xs">{t("approvalsHint")}</p>
          </div>
          <div className="grid grid-cols-2 gap-3 p-4 lg:grid-cols-4">
            <FigureCard
              label={t("approvalsUnchanged")}
              value={share(approvals.unchanged_rate, locale)}
              caption={t("approvalsUnchangedCaption", {
                approved: approvals.approved_unchanged,
                decided,
              })}
              spark={approvals.by_day.map((day) => day.approved_unchanged)}
            />
            <FigureCard
              label={t("approvalsEdited")}
              value={approvals.approved_edited.toLocaleString(locale)}
              caption={
                approvals.edit_ratio_median !== null
                  ? t("approvalsEditedCaption", {
                      ratio: formatShare(approvals.edit_ratio_median, locale),
                    })
                  : approvals.approved_edited > 0
                    ? t("approvalsNotMeasured")
                    : undefined
              }
            />
            <FigureCard
              label={t("approvalsRejected")}
              value={approvals.rejected.toLocaleString(locale)}
              caption={t("approvalsExpiredCaption", { count: approvals.expired })}
            />
            <FigureCard
              label={t("approvalsDecideTime")}
              value={seconds(approvals.decide_p50_seconds)}
              caption={t("approvalsDecideCaption", {
                p95: seconds(approvals.decide_p95_seconds),
              })}
            />
          </div>
          {approvals.steps.length > 0 && (
            <div className="border-t">
              <DataTable
                rows={approvals.steps}
                getRowKey={(step) => step.node_instance_id}
                columns={[
                  {
                    key: "step",
                    kind: "text",
                    value: (step) => step.label ?? typeName(step.definition_id) ?? t("stepGone"),
                    header: t("step"),
                    className: "max-w-64 truncate",
                    cell: (step) => step.label ?? typeName(step.definition_id) ?? t("stepGone"),
                  },
                  {
                    key: "requests",
                    kind: "number",
                    value: (step) => step.requests,
                    header: t("approvalsRequests"),
                    align: "right",
                    cell: (step) => step.requests,
                  },
                  {
                    key: "unchanged",
                    kind: "number",
                    value: (step) => step.unchanged_rate,
                    header: t("approvalsUnchanged"),
                    align: "right",
                    cell: (step) => share(step.unchanged_rate, locale),
                  },
                  {
                    key: "edited",
                    kind: "number",
                    value: (step) => step.approved_edited,
                    header: t("approvalsEdited"),
                    align: "right",
                    cell: (step) => step.approved_edited,
                  },
                  {
                    key: "rejected",
                    kind: "number",
                    value: (step) => step.rejected,
                    header: t("approvalsRejected"),
                    align: "right",
                    cell: (step) => step.rejected,
                  },
                  {
                    key: "expired",
                    kind: "number",
                    value: (step) => step.expired,
                    header: t("approvalsExpired"),
                    align: "right",
                    cell: (step) => step.expired,
                  },
                  {
                    key: "median",
                    kind: "number",
                    value: (step) => step.edit_ratio_median,
                    header: t("approvalsMedianEdit"),
                    align: "right",
                    cell: (step) => share(step.edit_ratio_median, locale),
                  },
                  {
                    key: "time",
                    kind: "duration",
                    value: (step) => step.decide_p50_seconds,
                    header: t("approvalsDecideTime"),
                    align: "right",
                    cell: (step) => seconds(step.decide_p50_seconds),
                  },
                ]}
              />
            </div>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
