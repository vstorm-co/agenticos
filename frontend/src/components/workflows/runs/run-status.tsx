import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { cn } from "@/lib/utils";
import type { NodeRunStatus, WorkflowRunStatus } from "@/lib/workflows/types";

/**
 * A run's and a step's status as a dot beside quiet text - the console's
 * status idiom (`AgentStatusBadge`, `RunStatusBadge`), in the platform's status
 * tones. A pause a person has to act on is a warning, not a failure.
 */
export const RUN_DOT: Record<WorkflowRunStatus, string> = {
  queued: "bg-muted-foreground/50",
  running: "bg-brand animate-pulse",
  waiting_approval: "bg-warning",
  waiting_for_user: "bg-warning",
  waiting_retry: "bg-warning animate-pulse",
  needs_attention: "bg-warning",
  budget_exceeded: "bg-warning",
  failed: "bg-destructive",
  cancelled: "bg-muted-foreground/50",
  succeeded: "bg-success",
};

export const NODE_DOT: Record<NodeRunStatus, string> = {
  pending: "bg-muted-foreground/50",
  running: "bg-brand animate-pulse",
  waiting: "bg-warning",
  needs_attention: "bg-warning",
  succeeded: "bg-success",
  failed: "bg-destructive",
  skipped: "bg-muted-foreground/30",
  cancelled: "bg-muted-foreground/50",
};

function Dot({ className }: { className: string }) {
  return <span aria-hidden className={cn("h-1.5 w-1.5 shrink-0 rounded-full", className)} />;
}

export function WorkflowRunStatusBadge({ status }: { status: WorkflowRunStatus }) {
  const t = useTranslations("pages.workflows.runStatus");
  return (
    <Badge variant="outline" className="text-muted-foreground">
      <Dot className={RUN_DOT[status]} />
      {t(status)}
    </Badge>
  );
}

/** A step's status; a step switched off in the run's graph reads so, whatever its row says. */
export function NodeRunStatusLabel({
  status,
  switchedOff = false,
  standIn = null,
}: {
  status: NodeRunStatus;
  switchedOff?: boolean;
  /** A step that stood in for a real try reads so, never as running; one that failed still reads failed. */
  standIn?: "reused" | "pinned" | null;
}) {
  const t = useTranslations("pages.workflows.nodeStatus");
  const stoodIn = standIn !== null && (status === "running" || status === "succeeded");
  return (
    <span className="text-muted-foreground inline-flex items-center gap-1.5 text-xs">
      <Dot
        className={switchedOff ? NODE_DOT.skipped : stoodIn ? NODE_DOT.succeeded : NODE_DOT[status]}
      />
      {switchedOff ? t("switchedOff") : stoodIn ? t(standIn) : t(status)}
    </span>
  );
}
