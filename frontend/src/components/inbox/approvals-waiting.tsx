"use client";

import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { PendingApproval } from "@/components/runs/approval-cards";
import { StepApprovalRow } from "@/components/runs/workflow-approvals-card";
import { Button } from "@/components/ui";
import { useDecideApproval } from "@/hooks/use-runs";
import { useDecideWorkflowApproval } from "@/hooks/use-workflow-approvals";
import { ROUTES } from "@/lib/constants";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { ToolApproval } from "@/types/runs";

import styles from "./inbox-row.module.css";

const SHOWN = 5;

export function ApprovalsWaiting({
  tools,
  steps,
  decidesAll,
}: {
  tools: ToolApproval[];
  steps: WorkflowApprovalRead[];
  /** False for a reader whose only calls here are their own: the queue is not theirs. */
  decidesAll: boolean;
}) {
  const t = useTranslations("inbox.approvals");
  const router = useRouter();
  const hidden = tools.length + steps.length - SHOWN;
  const decideTool = useDecideApproval();
  const decideStep = useDecideWorkflowApproval();
  const deciding = decideTool.isPending || decideStep.isPending;
  const queue = `${ROUTES.RUNS}?tab=approvals`;
  const shownSteps = steps.slice(0, SHOWN);

  return (
    <section aria-labelledby="inbox-approvals">
      <h2 id="inbox-approvals" className="sr-only">
        {t("title")}
      </h2>
      <ul className={styles.rows}>
        {shownSteps.map((approval) => (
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
        {tools.slice(0, SHOWN - shownSteps.length).map((approval) => (
          <PendingApproval
            key={approval.id}
            approval={approval}
            quoted
            deciding={deciding}
            onDecide={(approved, note) => decideTool.mutate({ id: approval.id, approved, note })}
            onOpenRun={
              decidesAll
                ? () => router.push(`${queue}&run=${encodeURIComponent(approval.run_id)}`)
                : undefined
            }
          />
        ))}
      </ul>
      {hidden > 0 && (decidesAll || steps.length > 0) && (
        <Button asChild variant="ghost" size="sm" className="mt-2">
          <Link href={queue}>{t("more", { count: hidden })}</Link>
        </Button>
      )}
    </section>
  );
}
