"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { Meter } from "@/components/ui/meter";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { Button, Card } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { cn, formatDateTime } from "@/lib/utils";
import type { EvalRun, EvalRunArm } from "@/types/eval-runs";
import { EvalStatusBadge } from "./eval-status-badge";
import { percent } from "./format";
import { sideName } from "./names";
import { stageOf, VerdictChip } from "./run-row";

/** What the candidate's bar says about it: better, worse, or neither. */
function toneOf(run: EvalRun): string {
  const { outcome } = run;
  if (outcome?.verdict === "worse" || outcome?.overall === "worse") return "bg-destructive";
  if (outcome?.verdict === "better" || outcome?.overall === "better") return "bg-success";
  return "bg-foreground/45";
}

/**
 * One eval run as a card: which agent on which questions, how each side did as
 * a bar, and what the change fixed and broke. The whole card opens the answers.
 */
export function EvalRunCard({ run, agentName }: { run: EvalRun; agentName?: string }) {
  const t = useTranslations("evals");
  const locale = useLocale();
  const stage = stageOf(run);
  const when = formatDateTime(run.created_at, locale);
  // The baseline first, as the reader compares: what it was, then what it is.
  const arms = [...run.arms]
    .filter((arm) => arm.summary.pass_rate != null)
    .sort((a, b) => Number(a.role !== "baseline") - Number(b.role !== "baseline"));
  const models = new Set(run.arms.map((arm) => arm.model_label));
  const label = (arm: EvalRunArm) =>
    models.size > 1 ? `${sideName(arm, t, stage)} · ${arm.model_label}` : sideName(arm, t, stage);
  const { outcome } = run;
  const href = `${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`;

  return (
    <Card className="hover:border-foreground/25 relative flex h-full flex-col gap-5 rounded-2xl p-5 transition-colors">
      <Link
        href={href}
        aria-label={t("card.open", { dataset: run.dataset_name, when })}
        className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
      />
      <div className="pointer-events-none flex items-center gap-3">
        <AgentFace agentId={run.agent_id} className="size-10" />
        <span className="min-w-0 flex-1">
          <span className="text-foreground block truncate font-semibold">
            {agentName ?? run.dataset_name}
          </span>
          <span className="text-muted-foreground block truncate text-sm">
            {agentName ? `${run.dataset_name} · ${when}` : when}
          </span>
        </span>
        <VerdictChip run={run} />
      </div>

      {arms.length > 0 && (
        <dl className="pointer-events-none space-y-2.5">
          {arms.map((arm) => (
            <div
              key={arm.id}
              className="grid grid-cols-[6.5rem_1fr_3rem] items-center gap-3 text-sm"
            >
              <dt className="text-muted-foreground truncate" title={label(arm)}>
                {label(arm)}
              </dt>
              <dd className="contents">
                <Meter
                  className="h-4 rounded-md"
                  fill={cn(
                    "rounded-md",
                    arm.role === "candidate" ? toneOf(run) : "bg-foreground/25",
                  )}
                  share={arm.summary.pass_rate ?? 0}
                />
                <span className="text-foreground text-end font-semibold tabular-nums">
                  {percent(arm.summary.pass_rate, locale)}
                </span>
              </dd>
            </div>
          ))}
        </dl>
      )}

      <div className="mt-auto flex min-h-9 items-center gap-3 text-sm font-medium">
        {outcome !== null && outcome.verdict !== null ? (
          <>
            <span
              className={outcome.fixed_confirmed > 0 ? "text-success-ink" : "text-muted-foreground"}
            >
              {t("card.fixed", { count: outcome.fixed_confirmed })}
            </span>
            <span
              className={
                outcome.regressions_confirmed > 0 ? "text-destructive-ink" : "text-muted-foreground"
              }
            >
              {t("card.broke", { count: outcome.regressions_confirmed })}
            </span>
          </>
        ) : (
          run.status !== "completed" && <EvalStatusBadge status={run.status} />
        )}
        <Button asChild variant="secondary" size="sm" className="touch:h-11 relative ms-auto">
          <Link href={href}>{t("card.answers")}</Link>
        </Button>
      </div>
    </Card>
  );
}

/** The cards' place while the runs are read. */
export function EvalCardsLoading({ cards = 6 }: { cards?: number }) {
  const t = useTranslations("states");
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label={t("loading")}
      className="grid grid-cols-1 gap-3 lg:grid-cols-2"
    >
      {Array.from({ length: cards }, (_, index) => (
        <Card key={index} aria-hidden="true" className="flex h-36 flex-col rounded-2xl p-5">
          <div className="flex items-center gap-3">
            <Skeleton className="size-10 shrink-0 rounded-full" />
            <div className="flex-1 space-y-2.5">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-3.5 w-1/2" />
            </div>
            <Skeleton className="h-5.5 w-32 rounded-full" />
          </div>
          <div className="mt-auto flex items-center justify-between">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-8 w-24 rounded-lg" />
          </div>
        </Card>
      ))}
    </div>
  );
}
