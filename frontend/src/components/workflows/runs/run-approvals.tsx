"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { PendingApproval } from "@/components/runs/approval-cards";
import { StepApprovalRow } from "@/components/runs/workflow-approvals-card";
import { useDecideApproval, useParkedCalls } from "@/hooks/use-runs";
import { useDecideWorkflowApproval, useRunWorkflowApprovals } from "@/hooks/use-workflow-approvals";
import { qk } from "@/lib/query-keys";
import type { WorkflowNodeRunRead } from "@/lib/workflows/types";

/**
 * What a live workflow run waits on that the reader may decide, on its own page (#3938).
 *
 * Two kinds of wait share the panel: a step's own approval (a `human.approval`
 * or a write through `mcp.call`), and a tool call an `agent.run` step's agent
 * parked on. The second is the agent's approval like any other - decided by the
 * agent's approvers - so the step's parked run is looked up rather than a
 * workflow request. Each list shows only what the server lets this reader see.
 */
export function WorkflowRunApprovals({
  runId,
  nodes,
}: {
  runId: string;
  nodes: readonly WorkflowNodeRunRead[];
}) {
  const t = useTranslations("pages.workflows");
  const waitingOnApproval = nodes.some(
    (node) => node.status === "waiting" && node.waiting_reason === "approval",
  );
  const parkedRuns = nodes
    .filter((node) => node.status === "waiting" && node.waiting_agent_run_id)
    .map((node) => node.waiting_agent_run_id as string);
  const steps = useRunWorkflowApprovals(runId, { enabled: waitingOnApproval });
  const calls = useParkedCalls(parkedRuns);
  const decideStep = useDecideWorkflowApproval();
  const decideCall = useDecideApproval({ resumesRun: false });
  const deciding = decideStep.isPending || decideCall.isPending;
  const queryClient = useQueryClient();

  if (steps.error || calls.error) {
    return (
      <div role="alert" className="space-y-2 text-sm">
        <p>{t("runApprovalsFailed")}</p>
        <Button
          size="sm"
          variant="outline"
          onClick={() =>
            void Promise.all([
              waitingOnApproval && steps.refetch(),
              parkedRuns.length > 0 && calls.refetch(),
            ])
          }
        >
          {t("runQuestionsRetry")}
        </Button>
      </div>
    );
  }
  const stepApprovals = waitingOnApproval ? steps.approvals : [];
  if (stepApprovals.length === 0 && calls.approvals.length === 0) return null;
  return (
    <section aria-labelledby="workflow-run-approvals" className="space-y-3">
      <h2
        id="workflow-run-approvals"
        data-tour="workflow-run-approvals"
        className="text-sm font-medium"
      >
        {t("runApprovalsTitle")}
      </h2>
      <ul className="bg-card divide-y rounded-xl border">
        {stepApprovals.map((approval) => (
          <li key={approval.id}>
            <StepApprovalRow
              approval={approval}
              deciding={deciding}
              onDecide={(approved, final, choice, note) =>
                decideStep.mutate({ id: approval.id, approved, final, choice, note })
              }
            />
          </li>
        ))}
        {calls.approvals.map((approval) => (
          <PendingApproval
            key={approval.id}
            approval={approval}
            deciding={deciding}
            onDecide={(approved, note) =>
              decideCall.mutate(
                { id: approval.id, approved, note },
                // The step wakes on its own; refresh the run so it stops reading as waiting.
                {
                  onSuccess: () =>
                    void queryClient.invalidateQueries({ queryKey: qk.workflows.all() }),
                },
              )
            }
          />
        ))}
      </ul>
    </section>
  );
}
