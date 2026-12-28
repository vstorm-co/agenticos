"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AnimatedTally, Figure } from "@/components/ui";
import type { FigureTone } from "@/components/ui/figure";
import type { Period } from "@/lib/dashboard/period";
import {
  completedShare,
  formatCompletedShare,
  MIN_RUNS_FOR_SHARE,
  problemCount,
  statusTally,
} from "@/lib/run-outcomes";
import { runsHref } from "@/lib/runs/filter-params";
import type { StatusCount } from "@/types/stats";

interface FinishedFigureProps {
  label: string;
  byStatus: readonly StatusCount[];
  /** The window's `partial_runs`: answers counted `completed` that are not clean completions. */
  partialRuns?: number | null;
  period: Period;
  tone?: FigureTone;
  spark?: number[];
  sparkLabels?: string[];
}

/**
 * How many of a window's runs finished, with the ones that failed beside it.
 *
 * "Finished 0% of 2 runs" was true and still hid what happened: both runs
 * failed. So the failures are named in the caption, in red and as a link to
 * them, and below a handful of runs the figure is a count rather than a share.
 */
export function FinishedFigure({
  label,
  byStatus,
  partialRuns,
  period,
  tone = "teal",
  spark,
  sparkLabels,
}: FinishedFigureProps) {
  const t = useTranslations("dashboard.finishedFigure");
  const locale = useLocale();
  const tally = statusTally(byStatus, partialRuns);
  const failed = problemCount(byStatus);
  const few = tally.total < MIN_RUNS_FOR_SHARE;
  const caption =
    failed > 0
      ? t.rich("ofRunsFailed", {
          total: tally.total,
          failed,
          link: (chunks) => (
            <Link
              href={runsHref({ period, filters: { status: "problems" } })}
              className="text-destructive-ink touch-hit underline-offset-2 hover:underline"
            >
              {chunks}
            </Link>
          ),
        })
      : t("ofRuns", { total: tally.total });
  return (
    <Figure
      tone={tone}
      label={label}
      value={
        few ? (
          <AnimatedTally value={tally.completed} />
        ) : (
          formatCompletedShare(completedShare(tally), locale)
        )
      }
      caption={caption}
      spark={spark}
      sparkLabels={sparkLabels}
    />
  );
}
