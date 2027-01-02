"use client";

import Link from "next/link";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { formatShare } from "@/components/dashboard/format";
import { Button, Skeleton } from "@/components/ui";
import { DayTiles, type DayTone } from "@/components/ui/day-tiles";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { useWorkflowRunDays } from "@/hooks/use-workflows-summary";
import { ROUTES } from "@/lib/constants";
import { formatDateTime } from "@/lib/utils";
import type { WorkflowDays, WorkflowStatsDay } from "@/lib/workflows/types";

const DAYS = 30;
/** Two rows on a wide screen; the rest wait behind one button. */
const SHOWN = 4;

export function dayTone({ succeeded, failed, other }: WorkflowStatsDay): DayTone {
  if (failed > 0) return succeeded > 0 ? "mixed" : "bad";
  if (succeeded > 0) return "good";
  return other > 0 ? "other" : "quiet";
}

/** Every workflow that ran this month as a card: one tile a day, coloured by how it went. */
export function WorkflowRunDays() {
  const t = useTranslations("pages.workflows.runDays");
  const { workflows, isLoading } = useWorkflowRunDays(DAYS);
  const [all, setAll] = useState(false);
  if (!isLoading && workflows.length === 0) return null;
  return (
    <section aria-label={t("label")} className="shrink-0 space-y-3">
      <div className="grid gap-4 lg:grid-cols-2">
        {isLoading
          ? [0, 1].map((key) => <Skeleton key={key} className="h-36 rounded-2xl" />)
          : (all ? workflows : workflows.slice(0, SHOWN)).map((workflow) => (
              <RunDaysCard key={workflow.id} workflow={workflow} />
            ))}
      </div>
      {!all && workflows.length > SHOWN && (
        <Button variant="ghost" size="sm" onClick={() => setAll(true)}>
          {t("all", { count: workflows.length })}
        </Button>
      )}
    </section>
  );
}

function RunDaysCard({ workflow }: { workflow: WorkflowDays }) {
  const t = useTranslations("pages.workflows.runDays");
  const locale = useLocale();
  const { succeeded, failed } = workflow;
  const day = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", timeZone: "UTC" });
  return (
    <Link
      href={ROUTES.WORKFLOW_RUNS(workflow.id)}
      prefetch={false}
      className="bg-card hover:border-foreground/25 focus-visible:ring-ring min-w-0 space-y-4 rounded-2xl border p-5 transition-colors outline-none focus-visible:ring-2"
    >
      <span className="flex items-center gap-3">
        <ResourceIcon kind="workflow" icon={workflow.icon} />
        <span className="min-w-0 flex-1 truncate text-base font-semibold">{workflow.name}</span>
        {succeeded + failed > 0 && (
          <span className="text-sm font-medium tabular-nums">
            {formatShare(succeeded / (succeeded + failed), locale)}
          </span>
        )}
      </span>
      <DayTiles
        label={t("window", { count: workflow.by_day.length })}
        days={workflow.by_day.map((entry) => ({
          key: entry.day,
          tone: dayTone(entry),
          said: t("day", {
            day: day.format(new Date(`${entry.day}T00:00:00Z`)),
            outcome:
              dayTone(entry) === "quiet"
                ? t("quiet")
                : t("outcome", { succeeded: entry.succeeded, failed: entry.failed }),
          }),
        }))}
      />
      <span className="text-muted-foreground flex flex-wrap justify-between gap-x-4 gap-y-1 text-sm">
        <span>{t("outcome", { succeeded, failed })}</span>
        <span>{t("last", { when: formatDateTime(workflow.last_run_at, locale) })}</span>
      </span>
    </Link>
  );
}
