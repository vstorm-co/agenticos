"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AnimatedTally, Figure } from "@/components/ui";
import type { FigureTone } from "@/components/ui/figure";
import { usePermissions } from "@/hooks";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import {
  completedShare,
  formatCompletedShare,
  MIN_RUNS_FOR_SHARE,
  problemCount,
  statusTally,
} from "@/lib/run-outcomes";
import { cardRunsHref } from "@/lib/runs/filter-params";
import { Perm } from "@/types/permissions";
import type { StatusCount } from "@/types/stats";

interface FinishedFigureProps {
  label: string;
  byStatus: readonly StatusCount[];
  /** The window's `partial_runs`: answers counted `completed` that are not clean completions. */
  partialRuns?: number | null;
  period: Period;
  /** Whose runs the card counts, when it is narrowed. */
  card: WidgetOptions | undefined;
  tone?: FigureTone;
  spark?: number[];
  sparkLabels?: string[];
}

/**
 * How many of a window's runs finished, with the ones that failed beside it.
 *
 * "Finished 0% of 2 runs" was true and still hid what happened: both runs
 * failed. So the failures are named in the caption, in red and as a link to
 * them for a reader who may open Activity, and below a handful of runs the
 * figure is a count rather than a share.
 */
export function FinishedFigure({
  label,
  byStatus,
  partialRuns,
  period,
  card,
  tone = "teal",
  spark,
  sparkLabels,
}: FinishedFigureProps) {
  const t = useTranslations("dashboard.finishedFigure");
  const locale = useLocale();
  const { can } = usePermissions();
  const tally = statusTally(byStatus, partialRuns);
  const failed = problemCount(byStatus);
  const failures = can(Perm.runsView)
    ? cardRunsHref({ period, card, filters: { status: "problems" } })
    : undefined;
  const few = tally.total < MIN_RUNS_FOR_SHARE;
  const caption =
    failed > 0
      ? t.rich("ofRunsFailed", {
          total: tally.total,
          failed,
          link: (chunks) =>
            failures ? (
              <Link href={failures} className="text-destructive underline-offset-2 hover:underline">
                {chunks}
              </Link>
            ) : (
              <span className="text-destructive">{chunks}</span>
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
