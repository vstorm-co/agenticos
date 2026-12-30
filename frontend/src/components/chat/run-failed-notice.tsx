"use client";

import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { ErrorNotice } from "@/components/states/error-notice";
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
    <ErrorNotice
      frameless
      className="max-w-2xl"
      title={t("runFailedTitle")}
      action={
        (onRetry || showRun) && (
          <>
            {onRetry && (
              <Button type="button" variant="ghost" size="sm" onClick={onRetry}>
                <RotateCcw aria-hidden className="size-3.5" />
                {tc("retry")}
              </Button>
            )}
            {showRun && (
              <Button asChild variant="ghost" size="sm">
                <Link href={`/runs?run=${encodeURIComponent(runId)}`}>{t("viewRun")}</Link>
              </Button>
            )}
          </>
        )
      }
    >
      {error || (answered ? t("runFailedHint") : t("runFailedNoAnswer"))}
    </ErrorNotice>
  );
}
