"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { EvalStatusBadge } from "@/components/evals/eval-status-badge";
import { percent } from "@/components/evals/format";
import { sideName } from "@/components/evals/names";
import { VerdictBadge } from "@/components/evals/verdict-headline";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge, Button } from "@/components/ui";
import { useAgent } from "@/hooks";
import { useEvalComparison, useEvalRun } from "@/hooks/use-eval-runs";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { EvalRun } from "@/types/eval-runs";
import { ResultCard, ResultFooter, ResultHeader, ResultRow, ResultRows } from "./result-card";
import { ResultGate } from "./result-gate";

const CASES = 4;

/** An eval run the turn started or read: both pass rates and the answers that moved. */
export function EvalResult({ id }: { id: string }) {
  const { run, isLoading, error, refetch } = useEvalRun(id);
  return (
    <ResultGate data={run} isLoading={isLoading} error={error} retry={refetch} title={null}>
      {(loaded) => <EvalCard run={loaded} />}
    </ResultGate>
  );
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
        action={
          comparison ? (
            <VerdictBadge comparison={comparison} undecided={outcome?.candidate_undecided ?? 0} />
          ) : (
            <EvalStatusBadge status={run.status} />
          )
        }
      />
      {outcome && (
        <div className={cn("grid gap-2 px-4 pb-4", outcome.baseline && "grid-cols-2")}>
          {outcome.baseline && (
            <Rate
              label={sideName(outcome.baseline, words, run.proposal_check)}
              rate={outcome.baseline_pass_rate}
            />
          )}
          <Rate
            label={candidate ? sideName(candidate, words, run.proposal_check) : t("eval.answered")}
            rate={outcome.candidate_pass_rate}
            strong
          />
        </div>
      )}
      {flips.length > 0 && (
        <ResultRows>
          {flips.slice(0, CASES).map((item) => (
            <ResultRow key={item.case_id}>
              <span className="line-clamp-2 min-w-0 flex-1">{item.input}</span>
              <Badge variant={item.flip === "fixed" ? "success" : "destructive"}>
                {t(item.flip === "fixed" ? "eval.fixed" : "eval.broken")}
              </Badge>
            </ResultRow>
          ))}
        </ResultRows>
      )}
      <ResultFooter>
        <span className="text-muted-foreground min-w-0 flex-1 text-[13px]">
          {t("eval.cost", { cost: money.cost(run.cost_usd, locale) })}
        </span>
        <Button asChild size="sm" variant="secondary">
          <Link href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}>{t("eval.open")}</Link>
        </Button>
      </ResultFooter>
    </ResultCard>
  );
}

function Rate({ label, rate, strong }: { label: string; rate: number | null; strong?: boolean }) {
  const locale = useLocale();
  return (
    <div className="bg-muted/50 min-w-0 rounded-xl px-3 py-2.5">
      <p className="text-muted-foreground truncate text-xs">{label}</p>
      <p className="mt-0.5 text-lg font-semibold tabular-nums">{percent(rate, locale)}</p>
      <div className="bg-foreground/10 mt-2 h-1.5 overflow-hidden rounded-full" aria-hidden>
        <div
          className={cn("h-full rounded-full", strong ? "bg-success" : "bg-foreground/35")}
          style={{ width: `${(rate ?? 0) * 100}%` }}
        />
      </div>
    </div>
  );
}
