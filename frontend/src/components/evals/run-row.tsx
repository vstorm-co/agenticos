"use client";

import { useMoney } from "@/components/providers/currency-provider";

import Link from "next/link";
import { ChevronRight, XCircle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { formatDateTime } from "@/lib/utils";
import type { EvalRun } from "@/types/eval-runs";
import { EvalStatusBadge } from "./eval-status-badge";
import { percent } from "./format";
import { sideName, type SideCheck } from "./names";
import { VERDICT_TONE } from "./verdict-headline";

/**
 * The verdict as a chip: "Breaks 2", "Worse overall · 4 broke", "First result",
 * "Pending" - and "Inconclusive" while a case is undecided and nothing broke.
 */
export function VerdictChip({ run }: { run: EvalRun }) {
  const t = useTranslations("evals.chip");
  const { outcome } = run;
  if (outcome === null) {
    return run.status === "queued" || run.status === "running" ? (
      <Badge variant="outline">{t("pending")}</Badge>
    ) : null;
  }
  if (outcome.candidate_crashed > 0) {
    return (
      <Badge variant="destructive">
        <XCircle className="h-3.5 w-3.5" aria-hidden />
        {t("crashed", { count: outcome.candidate_crashed })}
      </Badge>
    );
  }
  const broke =
    outcome.verdict === "worse" ||
    outcome.verdict === "mixed" ||
    outcome.verdict === "invalid" ||
    outcome.overall === "worse";
  if (outcome.candidate_undecided > 0 && !broke) {
    return <Badge variant="warning">{t("inconclusive")}</Badge>;
  }
  if (outcome.verdict === null) return <Badge variant="outline">{t("first")}</Badge>;
  const counts = { broke: outcome.regressions_confirmed, fixed: outcome.fixed_confirmed };
  if (outcome.overall !== null) {
    return (
      <Badge variant={outcome.overall === "worse" ? "destructive" : "success"}>
        {t("overall", { ...counts, overall: outcome.overall })}
      </Badge>
    );
  }
  return <Badge variant={VERDICT_TONE[outcome.verdict]}>{t(outcome.verdict, counts)}</Badge>;
}

/** A run that is one stage of a skill's check, with the version its current side read. */
function stageOf(run: EvalRun): SideCheck | null {
  const record = run.proposal_check;
  if (record?.kind !== "skill" || !record.skill_check_id) return null;
  const skill = run.arms.find((arm) => arm.role === "candidate")?.skill_ids?.[0];
  return {
    ...record,
    current: run.arms
      .find((arm) => arm.role === "baseline")
      ?.skill_versions?.find((served) => served.skill_id === skill),
  };
}

/**
 * One run in a list: what was tested against what, when, on which model, how
 * it came out and what it cost. `agentName` prefixes it where runs of several
 * agents share a list. A stage of a skill's check says so and names its sides
 * by the text each read, since its verdict belongs to the check.
 */
export function EvalRunRow({ run, agentName }: { run: EvalRun; agentName?: string }) {
  const t = useTranslations("evals");
  const locale = useLocale();
  const money = useMoney();
  const candidates = run.arms.filter((arm) => arm.role === "candidate");
  const first = candidates[0];
  const stage = stageOf(run);
  const baseline = stage
    ? run.arms.find((arm) => arm.role === "baseline")
    : (run.outcome?.baseline ?? run.arms.find((arm) => arm.role === "baseline"));
  const tested = first ? sideName(first, t, stage) : "";
  const against = baseline
    ? t("row.against", { candidate: tested, baseline: sideName(baseline, t, stage) })
    : tested;
  const title = stage ? t("row.checkStage", { title: against }) : against;
  return (
    <li>
      <Link
        href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}
        className="hover:bg-accent/40 max-md:active:bg-accent/60 flex flex-wrap items-center justify-between gap-3 rounded-md px-2 py-3 max-md:relative max-md:gap-1.5 max-md:ps-0 max-md:pe-6"
      >
        <span className="max-w-full min-w-0 space-y-1 max-md:flex max-md:w-full max-md:flex-wrap max-md:items-baseline max-md:space-y-0 max-md:gap-x-2">
          <span className="text-foreground block truncate text-sm font-medium max-md:min-w-24 max-md:flex-1">
            {agentName ? t("row.agent", { agent: agentName, title }) : title}
          </span>
          <span className="text-muted-foreground block text-xs max-md:text-[11px]">
            {formatDateTime(run.created_at, locale)}
          </span>
        </span>
        <span className="flex w-full max-w-full min-w-0 flex-wrap items-center gap-x-3 gap-y-2 text-xs max-md:gap-x-2 max-md:gap-y-1 md:w-auto md:shrink-0">
          <VerdictChip run={run} />
          {candidates.map((arm) => (
            <span
              key={arm.id}
              className="text-foreground max-w-full min-w-0 wrap-anywhere tabular-nums"
              title={t("row.firstRate", { rate: percent(arm.summary.first_pass_rate, locale) })}
            >
              {t("row.rate", {
                model: arm.model_label,
                rate: percent(arm.summary.pass_rate, locale),
                undecided: arm.summary.incomplete + arm.summary.ungraded,
              })}
            </span>
          ))}
          <span className="text-muted-foreground tabular-nums">
            {money.cost(run.cost_usd, locale)}
          </span>
          {run.status !== "completed" && <EvalStatusBadge status={run.status} />}
        </span>
        <ChevronRight
          className="text-muted-foreground absolute end-0 top-1/2 size-4 -translate-y-1/2 md:hidden"
          aria-hidden
        />
      </Link>
    </li>
  );
}
