"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { EvalStatusBadge } from "@/components/evals/eval-status-badge";
import { percent } from "@/components/evals/format";
import { sideName } from "@/components/evals/names";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge, Button } from "@/components/ui";
import { useAgent } from "@/hooks";
import { useEvalCases, useEvalComparison, useEvalRun } from "@/hooks/use-eval-runs";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { diffWords, type WordPart } from "@/lib/word-diff";
import type { CaseFlip, ComparisonSide, EvalComparison, EvalRun } from "@/types/eval-runs";
import { ResultCard, ResultFooter, ResultHeader, ResultRow, ResultRows } from "./result-card";
import { ResultGate } from "./result-gate";

const CASES = 4;
/** More questions than this are a texture, not something to read dot by dot. */
const DOTS = 60;

/** An eval run the turn started or read: what to do about it, then the numbers behind that. */
export function EvalResult({ id }: { id: string }) {
  const { run, isLoading, error, refetch } = useEvalRun(id);
  return (
    <ResultGate data={run} isLoading={isLoading} error={error} retry={refetch} title={null}>
      {(loaded) => <EvalCard run={loaded} />}
    </ResultGate>
  );
}

/** The decision the comparison allows: a case left undecided settles nothing but a break. */
function decision(comparison: EvalComparison, undecided: number) {
  const { verdict } = comparison;
  if (verdict === null || verdict === "invalid") return null;
  return undecided > 0 && verdict !== "worse" && verdict !== "mixed" ? "unclear" : verdict;
}

function EvalCard({ run }: { run: EvalRun }) {
  const t = useTranslations("chat.resultCards");
  const words = useTranslations("evals");
  const locale = useLocale();
  const money = useMoney();
  const { agent } = useAgent(run.agent_id);
  const compared = run.status === "completed" && run.paired;
  const { comparison } = useEvalComparison(run.id, { enabled: compared });
  const candidate = run.arms.find((arm) => arm.id === run.outcome?.candidate_arm_id);
  const title = agent?.name ?? run.dataset_name;
  // Only what a rerun confirmed: one different answer is luck as often as not.
  const flips = (comparison?.cases ?? [])
    .filter((item) => item.confirmed && (item.flip === "regression" || item.flip === "fixed"))
    .sort((a, b) => Number(b.flip === "regression") - Number(a.flip === "regression"));
  const outcome = run.outcome;
  const decided = comparison ? decision(comparison, outcome?.candidate_undecided ?? 0) : null;
  const first = flips[0];
  const broken = first?.flip === "regression" ? first : null;
  return (
    <ResultCard label={title}>
      <ResultHeader
        mark={
          agent && (
            <AgentAvatar
              agentId={agent.id}
              slug={agent.slug}
              hasAvatar={agent.has_avatar}
              colorSlot={agent.avatar_color}
              size="md"
            />
          )
        }
        title={title}
        subtitle={t("eval.asked", { count: run.cases, dataset: run.dataset_name })}
        action={!decided && <EvalStatusBadge status={run.status} />}
      />
      {decided && comparison && (
        <p className="px-4 pb-3 text-lg leading-snug font-semibold text-balance">
          {t(`eval.say.${decided}`, { count: comparison.regressions_confirmed })}
        </p>
      )}
      {outcome && (
        <div className="flex flex-wrap items-end gap-x-5 gap-y-2 px-4 pb-4">
          {outcome.baseline && (
            <>
              <Rate
                label={sideName(outcome.baseline, words, run.proposal_check)}
                rate={outcome.baseline_pass_rate}
              />
              <ArrowRight className="text-muted-foreground mb-2 size-5" aria-hidden />
            </>
          )}
          <Rate
            label={candidate ? sideName(candidate, words, run.proposal_check) : t("eval.answered")}
            rate={outcome.candidate_pass_rate}
            better={decided === "better"}
          />
        </div>
      )}
      {candidate && run.status === "completed" && run.cases <= DOTS && (
        <Dots run={run} armId={candidate.id} flips={flips} />
      )}
      {broken && comparison?.baseline && (
        <WordByWord item={broken} before={comparison.baseline} after={comparison.candidate} />
      )}
      {flips.length > (broken ? 1 : 0) && (
        <ResultRows>
          {flips.slice(broken ? 1 : 0, CASES).map((item) => (
            <ResultRow key={item.case_id}>
              <span className="line-clamp-2 min-w-0 flex-1">{item.input}</span>
              <FlipBadge flip={item.flip} />
            </ResultRow>
          ))}
        </ResultRows>
      )}
      <ResultFooter>
        <span className="text-muted-foreground min-w-0 flex-1 text-sm">
          {t("eval.cost", { cost: money.cost(run.cost_usd, locale) })}
        </span>
        <Button asChild size="sm" variant="secondary">
          <Link href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}>{t("eval.open")}</Link>
        </Button>
      </ResultFooter>
    </ResultCard>
  );
}

function FlipBadge({ flip }: { flip: CaseFlip["flip"] }) {
  const t = useTranslations("chat.resultCards");
  return (
    <Badge variant={flip === "fixed" ? "success" : "destructive"}>
      {t(flip === "fixed" ? "eval.fixed" : "eval.broken")}
    </Badge>
  );
}

function Rate({ label, rate, better }: { label: string; rate: number | null; better?: boolean }) {
  const locale = useLocale();
  return (
    <div className="min-w-0">
      <p className="text-muted-foreground truncate text-xs">{label}</p>
      <p className={cn("text-3xl font-semibold tabular-nums", better && "text-success-ink")}>
        {percent(rate, locale)}
      </p>
    </div>
  );
}

/** A dot per question; the ones that changed sides turn over as the card arrives. */
function Dots({ run, armId, flips }: { run: EvalRun; armId: string; flips: CaseFlip[] }) {
  const t = useTranslations("chat.resultCards");
  const { cases } = useEvalCases(run.id, { arm: armId, limit: DOTS });
  if (cases.length === 0) return null;
  const moved = new Map(flips.map((item) => [item.case_id, item.flip]));
  const fixed = flips.filter(({ flip }) => flip === "fixed").length;
  return (
    <div className="px-4 pb-4">
      <ul aria-hidden className="flex flex-wrap gap-2">
        {cases.map((item) => {
          const passed = item.attempts.find((attempt) => attempt.arm_id === armId)?.outcome;
          return (
            <li
              key={item.case_id}
              data-dot-flip={moved.get(item.case_id)}
              className={cn(
                "size-3.5 rounded-full",
                passed === true ? "bg-success" : passed === false ? "bg-destructive" : "bg-muted",
                moved.size > 0 && !moved.has(item.case_id) && "opacity-35",
              )}
            />
          );
        })}
      </ul>
      {flips.length > 0 && (
        <p className="mt-3 text-sm">
          {t("eval.moved", { fixed, broken: flips.length - fixed, count: cases.length })}
        </p>
      )}
    </div>
  );
}

/** The question that got worse, both answers beside each other with the difference marked. */
function WordByWord({
  item,
  before,
  after,
}: {
  item: CaseFlip;
  before: ComparisonSide;
  after: ComparisonSide;
}) {
  const t = useTranslations("chat.resultCards");
  const was = useAnswer(before, item.case_id);
  const now = useAnswer(after, item.case_id);
  // The same words can fail for what the agent did, not what it said: nothing to compare.
  const parts = was && now && was !== now ? diffWords(was, now) : null;
  return (
    <div className="border-t px-4 py-3 text-sm">
      <p className="flex items-start gap-3">
        <span className="min-w-0 flex-1 font-medium">{item.input}</span>
        <FlipBadge flip={item.flip} />
      </p>
      {parts && (
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <Side label={t("eval.before")} parts={parts.before} tone="text-success-ink" />
          <Side label={t("eval.now")} parts={parts.after} tone="text-destructive-ink" />
        </div>
      )}
    </div>
  );
}

function Side({ label, parts, tone }: { label: string; parts: WordPart[]; tone: string }) {
  return (
    <div className="min-w-0">
      <p className="text-muted-foreground text-xs">{label}</p>
      <p className="mt-1 line-clamp-6 leading-relaxed wrap-anywhere">
        {parts.map(({ text, changed }, index) => (
          <span key={index}>
            {index > 0 && " "}
            {changed ? (
              <span className={cn("font-medium underline underline-offset-4", tone)}>{text}</span>
            ) : (
              text
            )}
          </span>
        ))}
      </p>
    </div>
  );
}

function useAnswer(side: ComparisonSide, caseId: string): string | null {
  const { cases } = useEvalCases(side.run_id, { arm: side.arm_id, caseIds: [caseId], limit: 1 });
  return cases[0]?.attempts.find((attempt) => attempt.arm_id === side.arm_id)?.answer ?? null;
}
