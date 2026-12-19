import { useTranslations } from "next-intl";

import { StatusDot } from "@/components/agents/status-badge";
import { Badge } from "@/components/ui";
import type { PartialReason } from "@/types/runs";

interface PartialBadgeProps {
  /** Why the answer is only part of what was asked; null or absent for a whole one. */
  reason?: PartialReason | null;
  /**
   * The run's status, where the caller has it. A reason is stored only on a run
   * that completed, so anything else draws nothing rather than a badge the run
   * cannot have earned.
   */
  status?: string;
}

/**
 * "Partial": a run that completed, but whose answer is not all that was asked.
 *
 * One component for run history, the trigger and chat views, so a partial answer
 * reads the same wherever it is listed. The reason is the hover text, in the
 * reader's language; the badge itself stays one word, because a status column
 * has no room for a sentence.
 */
export function PartialBadge({ reason, status }: PartialBadgeProps) {
  const t = useTranslations("agents");
  if (reason == null) return null;
  if (status !== undefined && status !== "completed") return null;
  return (
    <Badge
      variant="outline"
      className="text-muted-foreground whitespace-nowrap"
      title={t(`partialReason.${reason}`)}
    >
      <StatusDot className="bg-warning" />
      {t("runPartial")}
    </Badge>
  );
}
