"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { ROUTES } from "@/lib/constants";
import { cn, formatDateTime } from "@/lib/utils";
import type { EvalRun, EvalRunArm } from "@/types/eval-runs";
import { percent } from "./format";
import { sideName } from "./names";

/** As many versions as fit a phone's width side by side. */
const SHOWN = 8;

export interface VersionStep {
  run: EvalRun;
  arm: EvalRunArm;
  rate: number;
}

/**
 * How each version did, oldest first: the newest finished run of every version
 * of one agent on one dataset. Two agents, or two datasets, are two stairs, so
 * only those of the newest run are drawn.
 */
export function versionSteps(runs: readonly EvalRun[]): VersionStep[] {
  const steps = new Map<string, VersionStep>();
  let first: EvalRun | undefined;
  for (const run of [...runs].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const arm =
      run.arms.find((one) => one.id === run.outcome?.candidate_arm_id) ??
      run.arms.find((one) => one.role === "candidate");
    const rate = arm?.summary.pass_rate ?? null;
    if (run.status !== "completed" || !arm || arm.failed_alike !== null || rate === null) continue;
    first ??= run;
    if (run.agent_id !== first.agent_id || run.dataset_id !== first.dataset_id) continue;
    const version = arm.version_number === null ? arm.source : String(arm.version_number);
    if (!steps.has(version)) steps.set(version, { run, arm, rate });
  }
  return [...steps.values()].slice(0, SHOWN).reverse();
}

/** An agent's versions as stairs: the higher the step, the more answers were right. */
export function VersionSteps({
  runs,
  name,
  className,
}: {
  runs: readonly EvalRun[];
  /** Whose stairs these are, said beside the heading. */
  name?: (run: EvalRun) => string | undefined;
  className?: string;
}) {
  const t = useTranslations("evals");
  const locale = useLocale();
  const steps = versionSteps(runs);
  const newest = steps.at(-1);
  if (steps.length < 2 || newest === undefined) return null;
  const whose = name?.(newest.run);
  return (
    <section
      aria-label={t("steps.title")}
      data-tour="evals-trend"
      className={cn("shrink-0 space-y-3", className)}
    >
      <h3 className="flex min-w-0 items-baseline gap-2 text-sm font-medium">
        {t("steps.title")}
        {whose && <span className="text-muted-foreground truncate font-normal">{whose}</span>}
      </h3>
      <ol className="flex items-end gap-2">
        {steps.map(({ run, arm, rate }) => (
          <li key={run.id} className="max-w-24 min-w-0 flex-1">
            <Link
              href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}
              title={formatDateTime(run.created_at, locale)}
              className="focus-visible:ring-ring group block rounded-lg text-center outline-none focus-visible:ring-2"
            >
              <span
                className={cn(
                  "block text-sm tabular-nums",
                  run === newest.run ? "font-semibold" : "text-muted-foreground",
                )}
              >
                {percent(rate, locale)}
              </span>
              <span className="mt-1 flex h-20 items-end">
                <span
                  style={{ height: `${Math.max(rate * 100, 4)}%` }}
                  className={cn(
                    "rise-in block w-full rounded-lg transition-colors",
                    run === newest.run
                      ? "bg-foreground"
                      : "bg-foreground/12 group-hover:bg-foreground/25",
                  )}
                />
              </span>
              <span className="text-muted-foreground mt-1.5 block truncate text-xs">
                {sideName(arm, t, run.proposal_check)}
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
