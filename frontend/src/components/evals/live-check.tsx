"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { isLive, useEvalCases } from "@/hooks/use-eval-runs";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { EvalRun } from "@/types/eval-runs";
import { percent } from "./format";

/** The most cases the API hands over at once, and as many squares as still read as one picture. */
const SQUARES = 100;

/**
 * A run as it answers: the agent reading, how far it has come, and one square per
 * question, turning green or red as its answer is graded. Once it ends, what is
 * left to put right.
 */
export function LiveCheck({ run, className }: { run: EvalRun; className?: string }) {
  const t = useTranslations("evals");
  const locale = useLocale();
  const live = isLive(run.status);
  const arm = run.arms.find((one) => one.role === "candidate");
  const { cases } = useEvalCases(run.id, { arm: arm?.id ?? null, limit: SQUARES, live });
  const reruns = run.attempts_total - run.first_total;
  const confirming = run.first_total > 0 && run.first_done === run.first_total && reruns > 0;
  const [done, of] = confirming
    ? [run.attempts_done - run.first_done, reruns]
    : [run.first_done, run.first_total];
  const share = live ? (of === 0 ? 0 : done / of) : (arm?.summary.pass_rate ?? 0);
  const failed = arm?.summary.failed ?? 0;
  const graded = new Map(
    cases.map((one) => [
      one.position,
      one.attempts.find((entry) => entry.arm_id === arm?.id && entry.attempt === 0)?.outcome,
    ]),
  );
  const positions = [...graded.keys()].sort((a, b) => a - b);
  const squares = Array.from({ length: Math.min(run.cases, SQUARES) }, (_, index) => {
    const position = positions[index];
    return position === undefined ? undefined : graded.get(position);
  });
  return (
    <div className={cn("flex min-w-0 flex-wrap items-center gap-x-5 gap-y-4", className)}>
      <AgentFace
        agentId={run.agent_id}
        mood={live ? "reading" : "done"}
        className="size-14 shrink-0"
      />
      <div className="min-w-0">
        <p
          {...(live && {
            role: "progressbar",
            "aria-label": t("progress"),
            "aria-valuenow": Math.round(share * 100),
            "aria-valuemin": 0,
            "aria-valuemax": 100,
          })}
          className="text-3xl font-semibold tracking-tight tabular-nums"
        >
          {percent(share, locale)}
        </p>
        <p className="text-muted-foreground text-sm" aria-live="polite">
          {live ? (
            confirming ? (
              t("live.confirming", { done, total: of })
            ) : (
              t("live.checking", { count: run.cases })
            )
          ) : (
            <Link
              href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}
              className="hover:text-foreground underline-offset-4 hover:underline"
            >
              {t("live.finished", { count: failed })}
            </Link>
          )}
        </p>
      </div>
      <span className="flex min-w-40 flex-1 flex-wrap gap-1.5 sm:justify-end" aria-hidden>
        {squares.map((outcome, index) => (
          <span
            key={index}
            data-outcome={String(outcome ?? null)}
            className={cn(
              "size-4 rounded-[5px] transition-colors duration-500",
              outcome === true
                ? "bg-success"
                : outcome === false
                  ? "bg-destructive"
                  : "bg-foreground/10",
            )}
          />
        ))}
      </span>
    </div>
  );
}
