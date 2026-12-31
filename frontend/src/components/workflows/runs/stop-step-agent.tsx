"use client";

import { Square } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { useStopStepAgent } from "@/hooks/use-workflow-runs";
import type { WorkflowNodeRunRead, WorkflowRunRead } from "@/lib/workflows/types";

/**
 * Stops the agent one step is running, and says so until the step settles.
 *
 * Offered on a run that failed too: its other branch may still be working. A
 * cancelled run, or one that spent its budget, already stops its agents itself.
 */
export function StopStepAgent({ run, step }: { run: WorkflowRunRead; step: WorkflowNodeRunRead }) {
  const t = useTranslations("pages.workflows");
  if (step.last_attempt_status !== "in_flight" || !step.agent_run_id) return null;
  if (step.stop_requested) {
    return (
      <p role="status" className="text-muted-foreground px-2 text-xs">
        {t("runStepStopping")}
      </p>
    );
  }
  if (!run.can_cancel || run.status === "cancelled" || run.status === "budget_exceeded") {
    return null;
  }
  return <StopButton runId={run.id} stepId={step.id} />;
}

/** Apart, so a run of thousands of steps holds a mutation only where one is offered. */
function StopButton({ runId, stepId }: { runId: string; stepId: string }) {
  const t = useTranslations("pages.workflows");
  const stop = useStopStepAgent(runId, stepId);
  return (
    <Button size="sm" variant="outline" disabled={stop.isPending} onClick={() => stop.mutate()}>
      <Square aria-hidden="true" />
      {t("runStepStop")}
    </Button>
  );
}
