"use client";

import { Square } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { useCancelWorkflowRun } from "@/hooks/use-workflow-runs";
import { isRunTerminal, type WorkflowRunRead } from "@/lib/workflows/types";

export function CancelRunButton({ run }: { run: WorkflowRunRead }) {
  const t = useTranslations("pages.workflows");
  const cancel = useCancelWorkflowRun(run.id);
  if (!run.can_cancel || isRunTerminal(run.status)) return null;

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={cancel.isPending}
      onClick={(event) => {
        event.stopPropagation();
        cancel.mutate();
      }}
    >
      <Square aria-hidden="true" />
      {t("cancelRun")}
    </Button>
  );
}
