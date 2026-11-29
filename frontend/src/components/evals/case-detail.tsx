"use client";

import { CostCriterionName, CostCriterionReason } from "@/components/money/cost-criterion";

import { useMoney } from "@/components/providers/currency-provider";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { MarkdownContent } from "@/components/chat/markdown-content";

import Link from "next/link";
import { AlertTriangle, ChevronRight } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { KnowledgeFindings } from "@/components/datasets/score-knowledge";
import { Badge } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { reasonKeyOf } from "@/lib/scoring";
import type { DatasetCaseContent } from "@/types/datasets";
import type { CallOutcome, EvalAttempt, EvalCall, EvalRunArm } from "@/types/eval-runs";
import { CheckSummary } from "./check-summary";
import { percent, seconds } from "./format";
import { sideName, type SideCheck } from "./names";
import { SCORER_TONE, VerdictBadge, VerdictIcon, type VerdictTone } from "./verdict-badge";

/** Each call with the calls its code-mode script made, which follow it in the list. */
function scripted(calls: EvalCall[]): { call: EvalCall; inner: EvalCall[] }[] {
  const groups: { call: EvalCall; inner: EvalCall[] }[] = [];
  for (const call of calls) {
    const last = groups.at(-1);
    if (call.parent && last) last.inner.push(call);
    else groups.push({ call, inner: [] });
  }
  return groups;
}

function Call({ call }: { call: EvalCall }) {
  const t = useTranslations("evals.case");
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <Badge variant={CALL_TONE[call.outcome]}>
        {call.outcome === "blocked" && call.reason
          ? t("call.blockedReason", { reason: call.reason })
          : t(`call.${call.outcome}`)}
      </Badge>
      <code className="break-all">
        {call.tool}({JSON.stringify(call.args)})
      </code>
    </div>
  );
}

const CALL_TONE: Record<CallOutcome, "secondary" | "warning" | "outline"> = {
  executed: "secondary",
  replayed: "outline",
  blocked: "warning",
  divergent: "warning",
};

function outcomeTone(outcome: boolean | null): VerdictTone {
  if (outcome === null) return "undecided";
  return outcome ? "pass" : "fail";
}

function Attempt({ attempt }: { attempt: EvalAttempt }) {
  const t = useTranslations("evals.case");
  const tScoring = useTranslations("datasets.scoring");
  const locale = useLocale();
  const money = useMoney();
  // An answer no scorer reached a verdict on is not graded, not merely undecided.
  const why = attempt.outcome === null ? (attempt.score?.unscored_reason ?? null) : null;
  const known = reasonKeyOf(why);
  return (
    <div className="min-w-0 overflow-hidden rounded-md border wrap-anywhere">
      <div className="bg-muted/40 flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-2">
        <p className="text-sm font-semibold">
          {attempt.attempt === 0 ? t("firstAnswer") : t("rerun", { n: attempt.attempt })}
        </p>
        <VerdictBadge
          tone={why === null ? outcomeTone(attempt.outcome) : "undecided"}
          className={why === null ? undefined : "whitespace-normal"}
        >
          {why === null
            ? t(`outcome.${String(attempt.outcome)}`)
            : t("notGraded", { reason: known ? tScoring(known) : why })}
        </VerdictBadge>
        <span className="text-muted-foreground text-xs tabular-nums">
          {money.cost(attempt.cost_usd, locale)}
        </span>
        <span className="text-muted-foreground text-xs tabular-nums">
          {seconds(attempt.latency_ms, locale)}
        </span>
      </div>
      <div className="space-y-2 p-3">
        {attempt.answer !== null && (
          <div className="prose-sm min-w-0 text-sm leading-relaxed wrap-anywhere">
            <MarkdownContent content={attempt.answer} inertImages />
          </div>
        )}
        {attempt.error && (
          <div
            role="alert"
            className="bg-destructive/5 text-destructive-ink border-destructive/15 flex items-start gap-2 rounded-lg border p-3 text-sm leading-relaxed"
          >
            <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
            <p>{attempt.error}</p>
          </div>
        )}
        {attempt.calls.length > 0 && (
          <ul className="space-y-1">
            {scripted(attempt.calls).map(({ call, inner }, index) => (
              <li key={index} className="space-y-1">
                <Call call={call} />
                {inner.length > 0 && (
                  <ul className="ms-2 space-y-1 border-s ps-3">
                    {inner.map((made, position) => (
                      <li key={position}>
                        <Call call={made} />
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        )}
        {attempt.agent_run_id && (
          <Link
            href={`${ROUTES.RUNS}?run=${attempt.agent_run_id}&view=input`}
            className="text-muted-foreground block text-xs underline underline-offset-4"
          >
            {t("whatTheModelSaw")}
          </Link>
        )}
        {attempt.score && (
          <ul className="divide-border divide-y rounded-md border text-sm">
            {attempt.score.results.map((result, index) => {
              const tone = SCORER_TONE[result.status];
              return (
                <li key={index}>
                  <NativeDisclosure className="group">
                    <summary className="hover:bg-muted/40 flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 py-2">
                      <VerdictIcon tone={tone} />
                      <span className="text-foreground min-w-0 flex-1 font-semibold">
                        <CostCriterionName result={result} />
                      </span>
                      <VerdictBadge tone={tone}>{t(`scorer.${result.status}`)}</VerdictBadge>
                      {result.score !== null && (
                        <span className="text-muted-foreground tabular-nums">
                          {percent(result.score, locale)}
                        </span>
                      )}
                      <ChevronRight
                        className="h-4 w-4 shrink-0 transition-transform group-open:rotate-90"
                        aria-hidden
                      />
                    </summary>
                    <div className="text-muted-foreground space-y-1 px-3 pb-3 text-xs">
                      <p className="whitespace-pre-wrap">
                        <CostCriterionReason result={result} fallback={result.reason} />
                      </p>
                      {result.rule && <p>{tScoring("rule", { rule: result.rule })}</p>}
                      <KnowledgeFindings findings={result.knowledge} />
                    </div>
                  </NativeDisclosure>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}

/** What the case asks for, read before the answers it is measured against. */
function Expectation({
  expectation,
  datasetId,
  caseId,
}: {
  expectation: DatasetCaseContent;
  datasetId: string;
  caseId: string;
}) {
  const t = useTranslations("evals.case.expect");
  const tDatasets = useTranslations("datasets");
  const calls = expectation.expected_tool_calls;
  return (
    <div className="bg-muted/40 space-y-2 rounded-md border p-3 text-sm">
      <p className="text-sm font-semibold">{t("title")}</p>
      {expectation.reference_answer && (
        <p>
          <span className="text-muted-foreground text-xs">{t("reference")} </span>
          <span className="whitespace-pre-wrap">{expectation.reference_answer}</span>
        </p>
      )}
      {expectation.counter_example && (
        <p>
          <span className="text-muted-foreground text-xs">{t("counterExample")} </span>
          <span className="whitespace-pre-wrap">{expectation.counter_example}</span>
        </p>
      )}
      {calls.length > 0 && (
        <div className="space-y-1">
          <p className="text-muted-foreground text-xs">
            {t("calls", { order: tDatasets(`orderMode.${expectation.order_mode}`) })}
          </p>
          <ul className="space-y-0.5 text-xs">
            {calls.map((call, index) => (
              <li key={index}>
                <code className="break-all">
                  {call.tool}({JSON.stringify(call.args)})
                </code>
              </li>
            ))}
          </ul>
        </div>
      )}
      {expectation.checks.length > 0 && (
        <div className="space-y-1">
          <p className="text-muted-foreground text-xs">{t("checks")}</p>
          <ul className="list-disc space-y-0.5 pl-5 text-sm">
            {expectation.checks.map((check, index) => (
              <li key={index}>
                <CheckSummary check={check} />
              </li>
            ))}
          </ul>
        </div>
      )}
      <Link
        href={`${ROUTES.DATASET_DETAIL(datasetId)}?tab=cases&case=${caseId}`}
        className="text-muted-foreground block text-xs underline underline-offset-4"
      >
        {t("openDataset")}
      </Link>
    </div>
  );
}

/**
 * One case answered by every side of the run, next to each other - the draft
 * beside what is live when both ran here - under what the case expects, with
 * each answer, its calls and what every scorer said.
 */
export function CaseDetail({
  attempts,
  arms,
  check,
  expectation,
  datasetId,
  caseId,
}: {
  attempts: EvalAttempt[];
  arms: EvalRunArm[];
  /** The proposal the run checks, which names its sides. */
  check?: SideCheck | null;
  expectation: DatasetCaseContent | null;
  datasetId: string;
  caseId: string;
}) {
  const t = useTranslations("evals");
  const tScoring = useTranslations("datasets.scoring");
  const unverified = attempts.some((attempt) =>
    attempt.score?.results.some((result) => result.unverified),
  );
  return (
    <div className="space-y-3">
      {expectation && (
        <NativeDisclosure className="text-sm">
          <summary className="text-muted-foreground cursor-pointer">
            {t("plain.expectation")}
          </summary>
          <div className="pt-3">
            <Expectation expectation={expectation} datasetId={datasetId} caseId={caseId} />
          </div>
        </NativeDisclosure>
      )}
      {unverified && (
        <p className="bg-warning/10 border-warning/35 flex items-start gap-2 rounded-md border p-3 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {tScoring("unverifiedGrade")}
        </p>
      )}
      <div className={arms.length > 1 ? "grid gap-3 md:grid-cols-2" : "space-y-3"}>
        {[...arms]
          .sort((a, b) => Number(b.role === "baseline") - Number(a.role === "baseline"))
          .map((arm) => {
            const own = attempts.filter((attempt) => attempt.arm_id === arm.id);
            return (
              <div key={arm.id} className="space-y-2">
                <p className="text-sm font-semibold">
                  {t("sideModel", { name: sideName(arm, t, check), model: arm.model_label })}
                </p>
                {own
                  .filter((attempt) => attempt.attempt === 0)
                  .map((attempt) => (
                    <Attempt key={attempt.id} attempt={attempt} />
                  ))}
                {own.some((attempt) => attempt.attempt > 0) && (
                  <NativeDisclosure className="text-sm">
                    <summary className="text-muted-foreground cursor-pointer">
                      {t("resultReruns", {
                        count: own.filter((attempt) => attempt.attempt > 0).length,
                      })}
                    </summary>
                    <div className="mt-3 space-y-3">
                      {own
                        .filter((attempt) => attempt.attempt > 0)
                        .map((attempt) => (
                          <Attempt key={attempt.id} attempt={attempt} />
                        ))}
                    </div>
                  </NativeDisclosure>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
}
