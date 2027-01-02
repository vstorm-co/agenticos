import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import type { RingTone } from "@/components/ui/status-ring";
import { cn } from "@/lib/utils";
import type { AgentStatus } from "@/types/agents";
import type { RunStatus } from "@/types/runs";

/**
 * Status as a dot beside quiet text, never a filled chip.
 *
 * A gallery of solid chips is a page shouting six colours; a coloured dot
 * carries the same fact at a fraction of the volume, and the label stays
 * readable in both themes because it is always plain foreground text. The dot
 * colours are the platform's status tones - success, warning, destructive -
 * plus muted for the states that are simply "not on".
 */
export function StatusDot({ className }: { className: string }) {
  return <span aria-hidden className={cn("h-1.5 w-1.5 shrink-0 rounded-full", className)} />;
}

export const AGENT_DOT: Record<AgentStatus, string> = {
  published: "bg-success",
  draft: "bg-warning",
  archived: "bg-muted-foreground/50",
};

/**
 * The word for a status, as a key rather than the word.
 *
 * The badge used to render the enum member itself, which is English by accident
 * of the API rather than by choice - and `RUN_LABEL` below did carry the word,
 * while `agents.failed` and `chat.steps.awaitingApproval` already held it in the
 * catalog for somebody else to read (#425).
 */
export const AGENT_LABEL: Record<AgentStatus, string> = {
  published: "statusPublished",
  draft: "statusDraft",
  archived: "statusArchived",
};

/** The same statuses as the ring round an agent's avatar on its card. */
export const AGENT_RING: Record<AgentStatus, RingTone> = {
  published: "live",
  draft: "draft",
  archived: "off",
};

export function AgentStatusBadge({ status }: { status: AgentStatus }) {
  const t = useTranslations("agents");
  return (
    <Badge variant="outline" className="text-muted-foreground">
      <StatusDot className={AGENT_DOT[status]} />
      {t(AGENT_LABEL[status])}
    </Badge>
  );
}

/**
 * `budget_exceeded`, `guardrail_blocked` and `loop_stopped` read as a warning, not an error.
 *
 * Each is the platform working as designed - a cap reached, a rule enforced -
 * and colouring it like a crash makes operators chase a problem that is not one.
 */
const RUN_DOT: Record<RunStatus, string> = {
  completed: "bg-success",
  running: "bg-brand animate-pulse",
  awaiting_approval: "bg-warning",
  awaiting_answer: "bg-warning",
  budget_exceeded: "bg-warning",
  guardrail_blocked: "bg-warning",
  loop_stopped: "bg-warning",
  cancelled: "bg-muted-foreground/50",
  failed: "bg-destructive",
};

// Exported for the run-history filter, whose Select options are these same
// words - one catalog key per status, never a second copy.
export const RUN_LABEL: Record<RunStatus, string> = {
  completed: "runCompleted",
  running: "runRunning",
  awaiting_approval: "runAwaitingApproval",
  awaiting_answer: "runAwaitingAnswer",
  budget_exceeded: "runBudgetExceeded",
  guardrail_blocked: "runGuardrailBlocked",
  loop_stopped: "runLoopStopped",
  cancelled: "runCancelled",
  failed: "runFailed",
};

/** The states somebody scans a history for; the rest is work that went as it should. */
const RUN_WORD: Partial<Record<RunStatus, string>> = {
  running: "text-muted-foreground",
  awaiting_approval: "text-warning-ink",
  awaiting_answer: "text-warning-ink",
  budget_exceeded: "text-warning-ink",
  guardrail_blocked: "text-warning-ink",
  loop_stopped: "text-warning-ink",
  cancelled: "text-muted-foreground",
  failed: "text-destructive",
};

/**
 * A run's status on the corner of what ran it, so a history needs no column of
 * the word "Completed". The word is there for a screen reader and on hover.
 */
export function RunStatusMark({
  status,
  title,
  children,
}: {
  status: RunStatus;
  /** Why, where that is known: the error of a call that failed. */
  title?: string;
  children: ReactNode;
}) {
  const t = useTranslations("agents");
  const word = t(RUN_LABEL[status]);
  return (
    <span className="relative inline-flex shrink-0" title={title ?? word}>
      {children}
      <span
        aria-hidden
        className={cn(
          "ring-card absolute end-0 bottom-0 size-2.5 rounded-full ring-2",
          RUN_DOT[status],
        )}
      />
      {/* Said once: beside the name where it is written out, else here. */}
      {RUN_WORD[status] === undefined && <span className="sr-only">{word}</span>}
    </span>
  );
}

/** The status in words, only where it is worth stopping at. */
export function RunStatusWord({ status }: { status: RunStatus }) {
  const t = useTranslations("agents");
  const tone = RUN_WORD[status];
  if (tone === undefined) return null;
  return (
    <span className={cn("shrink-0 text-xs whitespace-nowrap", tone)}>{t(RUN_LABEL[status])}</span>
  );
}

export function RunStatusBadge({ status }: { status: RunStatus }) {
  const t = useTranslations("agents");
  return (
    <Badge variant="outline" className="text-muted-foreground whitespace-nowrap">
      <StatusDot className={RUN_DOT[status]} />
      {t(RUN_LABEL[status])}
    </Badge>
  );
}
