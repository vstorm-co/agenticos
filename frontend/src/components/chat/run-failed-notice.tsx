"use client";

import { CircleAlert, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";

interface RunFailedNoticeProps {
  /** The run's own error, when the run recorded one. */
  error?: string;
  /** What to say without an error: whether the turn left work above or nothing at all. */
  answered: boolean;
  runId?: string;
  /** Send the question again; absent where the reader may not, or for an older turn. */
  onRetry?: () => void;
}

/**
 * A run that ended failed, over budget or blocked, said where the answer would be.
 *
 * Drawn under the agent's last segment, and under the question itself when the run
 * failed before it stored any answer - a reloaded chat used to show the question
 * and then nothing.
 */
export function RunFailedNotice({ error, answered, runId, onRetry }: RunFailedNoticeProps) {
  const t = useTranslations("chat");
  const tc = useTranslations("common");
  const { can } = usePermissions();
  const showRun = runId !== undefined && can(Perm.runsView);
  return (
    <div
      role="alert"
      className="border-destructive/25 bg-destructive/5 flex max-w-2xl gap-3 rounded-xl border px-4 py-3 text-sm"
    >
      <CircleAlert aria-hidden className="text-destructive mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-1">
        <p className="font-medium">{t("runFailedTitle")}</p>
        <p className="text-muted-foreground break-words">
          {error || (answered ? t("runFailedHint") : t("runFailedNoAnswer"))}
        </p>
        {(onRetry || showRun) && (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            {onRetry && (
              <Button type="button" variant="outline" size="sm" onClick={onRetry}>
                <RotateCcw aria-hidden className="size-3.5" />
                {tc("retry")}
              </Button>
            )}
            {showRun && (
              <Button asChild variant="ghost" size="sm">
                <Link href={`/runs?run=${encodeURIComponent(runId)}`}>{t("viewRun")}</Link>
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
