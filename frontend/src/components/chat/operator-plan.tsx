"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { planProgress, turnPlan, type OperatorPlan } from "@/lib/operator-plan";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";

import { PlanChecklist } from "./plan-checklist";
import { platformCallError } from "./tool-results/platform-objects";

function WeeklyCost({ usd }: { usd: number | null }) {
  const t = useTranslations("chat.operatorPlan");
  const locale = useLocale();
  const money = useMoney();
  if (usd === null) return null;
  return (
    <p className="text-muted-foreground text-xs">
      {t("weeklyCost", { cost: money.cost(usd, locale) })}
    </p>
  );
}

/**
 * A plan an operator asks to have approved once (#3904), as the person deciding reads it.
 *
 * Each object with what happens to it, and - from the server, never worked out
 * here - whether approving the plan stands in for its call or the step asks
 * again when it runs: a delete, a publish, a role or a visibility change, and a
 * step whose ids wait on an earlier one always do.
 */
export function OperatorPlanProposal({ plan }: { plan: OperatorPlan }) {
  const t = useTranslations("chat.operatorPlan");
  return (
    <div className="space-y-2 text-sm">
      <p className="text-foreground font-medium">{plan.title}</p>
      <ol className="space-y-2">
        {plan.steps.map((step) => (
          <li key={step.number} className="flex items-start gap-2.5">
            <span className="text-muted-foreground w-4 shrink-0 pt-px text-right text-xs tabular-nums">
              {step.number}
            </span>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-baseline gap-x-1.5">
                <span className="bg-muted rounded px-1.5 py-px text-[11px] font-medium">
                  {t(`operation.${step.operation}`)}
                </span>
                <span className="text-muted-foreground text-xs">{step.kind}</span>
                <span className="text-foreground min-w-0 font-medium break-words">{step.name}</span>
              </p>
              {step.summary !== null && (
                <p className="text-muted-foreground text-[13px] leading-snug">{step.summary}</p>
              )}
              {step.tool !== null && step.covered !== null && (
                <p
                  className={cn(
                    "mt-0.5 text-xs",
                    step.covered ? "text-muted-foreground" : "text-warning-ink",
                  )}
                >
                  {t(step.covered ? "covered" : "asksAgain")}
                </p>
              )}
            </div>
          </li>
        ))}
      </ol>
      <WeeklyCost usd={plan.weeklyCostUsd} />
    </div>
  );
}

/**
 * The plan a turn had approved, ticked off by the calls that carried it out.
 *
 * Drawn under the answer rather than inside the planning step, because it is
 * the turn's receipt: what changed, what was reused, and that the writes ran as
 * the person under the one approval. The objects themselves are linked by the
 * cards beside it.
 */
export function TurnOperatorPlan({ calls, live }: { calls: ToolCall[]; live: boolean }) {
  const t = useTranslations("chat.operatorPlan");
  const proposed = turnPlan(calls);
  if (proposed === null) return null;
  const progress = planProgress(
    proposed.plan,
    proposed.after,
    (call) => platformCallError(call) !== null,
  );
  const ranUnderPlan = progress.some(
    ({ step, status }) => step.covered === true && status === "completed",
  );
  return (
    <section
      aria-label={t("receipt")}
      className="border-foreground/10 bg-muted/20 max-w-2xl space-y-2 rounded-xl border p-3"
    >
      <p className="text-foreground text-sm font-medium">{proposed.plan.title}</p>
      <PlanChecklist
        live={live}
        steps={progress.map(({ step, status }) => ({
          id: String(step.number),
          content:
            step.operation === "reuse"
              ? t("reused", { kind: step.kind, name: step.name })
              : t("step", {
                  operation: t(`operation.${step.operation}`),
                  kind: step.kind,
                  name: step.name,
                }),
          status,
        }))}
      />
      {ranUnderPlan && <p className="text-muted-foreground text-xs">{t("actedAsYou")}</p>}
      <WeeklyCost usd={proposed.plan.weeklyCostUsd} />
    </section>
  );
}
