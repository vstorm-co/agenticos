"use client";

import { useMoney } from "@/components/providers/currency-provider";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { FlaskConical } from "lucide-react";
import { ModelLabel } from "@/components/icons/model-icon";
import { Spinner } from "@/components/ui";
import { DataTable, type Column } from "@/components/ui/data-table";
import { modelShortName } from "@/lib/model-profiles";
import { formatDateTime } from "@/lib/utils";
import { ROUTES } from "@/lib/constants";
import type { EvalRun } from "@/types/eval-runs";
import { EvalStatusBadge } from "./eval-status-badge";
import { VerdictChip } from "./run-row";
import { percent } from "./format";
import { ScoreRing } from "./score-ring";
import { sideName } from "./names";

/** How many answers were right, as far as the ring is filled; a run of several sides has no one share. */
function RunMark({ run }: { run: EvalRun }) {
  const candidates = run.arms.filter((arm) => arm.role === "candidate");
  const rate = candidates[0]?.summary.pass_rate ?? null;
  const settled = run.status === "completed" && candidates.length === 1;
  if (settled && rate !== null && candidates[0]?.failed_alike === null)
    return <ScoreRing share={rate} />;
  return (
    <span className="bg-muted text-muted-foreground grid size-12 shrink-0 place-items-center rounded-full">
      {run.status === "queued" || run.status === "running" ? (
        <Spinner className="size-4" aria-hidden />
      ) : (
        <FlaskConical className="size-4" aria-hidden />
      )}
    </span>
  );
}

/** Its verdict once it has one, and until then where it stands. */
function RunResult({ run }: { run: EvalRun }) {
  return run.status === "completed" ? (
    <VerdictChip run={run} />
  ) : (
    <EvalStatusBadge status={run.status} />
  );
}

export function RunsTable({
  runs,
  agentName,
}: {
  runs: EvalRun[];
  agentName?: (id: string) => string;
}) {
  const t = useTranslations("evals");
  const locale = useLocale();
  const money = useMoney();
  const columns: Column<EvalRun>[] = [
    {
      key: "run",
      kind: "text",
      header: t("table.run"),
      className: "w-[60%] min-w-0 sm:w-auto",
      cell: (run) => {
        const candidate = run.arms.find((arm) => arm.role === "candidate");
        const baseline = run.outcome?.baseline ?? run.arms.find((arm) => arm.role === "baseline");
        const version = candidate ? sideName(candidate, t) : t(`status.${run.status}`);
        const title = baseline
          ? t("row.against", { candidate: version, baseline: sideName(baseline, t) })
          : version;
        return (
          <Link
            className="group flex min-w-0 items-center gap-3 py-1"
            href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}
          >
            <RunMark run={run} />
            <span className="min-w-0 space-y-0.5">
              <span className="block font-medium break-words group-hover:underline">{title}</span>
              <span className="text-muted-foreground block text-xs">
                {agentName?.(run.agent_id) ?? run.dataset_name} ·{" "}
                {formatDateTime(run.created_at, locale)}
              </span>
              <span className="flex flex-wrap pt-1 md:hidden [&_div]:max-w-full [&_div]:whitespace-normal">
                <RunResult run={run} />
              </span>
            </span>
          </Link>
        );
      },
    },
    {
      key: "result",
      kind: "choice",
      header: t("table.result"),
      cell: (run) => <RunResult run={run} />,
      hideBelow: "md",
    },
    {
      key: "model",
      kind: "text",
      header: t("table.model"),
      hideBelow: "lg",
      cell: (run) => (
        <div className="text-muted-foreground space-y-2 text-sm">
          {run.arms
            .filter((arm) => arm.role === "candidate")
            .map((arm) => (
              <div
                key={arm.id}
                title={arm.model_label}
                className={
                  arm.summary.incomplete + arm.summary.ungraded > 0
                    ? "flex min-h-14 items-center"
                    : "flex min-h-10 items-center"
                }
              >
                <ModelLabel model={arm.model_label} label={modelShortName(arm.model_label)} />
              </div>
            ))}
        </div>
      ),
    },
    {
      key: "passRate",
      kind: "number",
      header: t("table.passRate"),
      align: "right",
      cell: (run) => {
        const candidates = run.arms.filter((arm) => arm.role === "candidate");
        return (
          <div className="space-y-2 text-right tabular-nums">
            {candidates.length === 0
              ? "—"
              : candidates.map((candidate) => (
                  <div
                    key={candidate.id}
                    className={
                      candidate.summary.incomplete + candidate.summary.ungraded > 0
                        ? "flex min-h-14 flex-col justify-center"
                        : "flex min-h-10 flex-col justify-center"
                    }
                  >
                    {candidates.length > 1 && (
                      <div className="text-sm font-semibold">
                        {candidate.failed_alike
                          ? "—"
                          : percent(candidate.summary.pass_rate, locale)}
                      </div>
                    )}
                    {candidate.failed_alike ? (
                      <div className="text-muted-foreground text-xs">
                        {t("comparison.verdict.failedAlike")}
                      </div>
                    ) : (
                      <div
                        className={
                          candidates.length > 1 ? "text-muted-foreground text-xs" : "text-sm"
                        }
                      >
                        {t("table.passedCount", {
                          passed: candidate.summary.passed,
                          total: candidate.summary.cases,
                        })}
                      </div>
                    )}
                    {candidate.summary.incomplete + candidate.summary.ungraded > 0 && (
                      <div className="text-muted-foreground text-xs">
                        {t("table.undecidedCount", {
                          count: candidate.summary.incomplete + candidate.summary.ungraded,
                        })}
                      </div>
                    )}
                    <div
                      className="text-muted-foreground max-w-full truncate text-xs lg:hidden"
                      title={candidate.model_label}
                    >
                      {modelShortName(candidate.model_label)}
                    </div>
                  </div>
                ))}
          </div>
        );
      },
    },
    {
      key: "cost",
      kind: "number",
      header: t("table.cost"),
      align: "right",
      cell: (run) => money.cost(run.cost_usd, locale),
      hideBelow: "lg",
    },
  ];
  return (
    <DataTable
      className="rounded-none border-0 [&_table]:table-fixed sm:[&_table]:table-auto"
      columns={columns}
      rows={runs}
      getRowKey={(run) => run.id}
    />
  );
}
