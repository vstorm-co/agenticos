"use client";

import { useTranslations } from "next-intl";

import type { FindingAction } from "@/components/housekeeping";
import { ConfirmDialog } from "@/components/ui";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";

/**
 * What housekeeping's review menu offers for a workflow: one nobody runs is
 * archived, which pauses its triggers; a draft nobody finished, or one archived
 * for long, is deleted.
 */
export function useWorkflowReviewActions() {
  const tActions = useTranslations("housekeeping.actions");
  return (
    finding: HousekeepingFinding,
    handlers: { onArchive: () => void; onDelete: () => void },
  ): FindingAction[] =>
    finding.reason_key === "no_run"
      ? [{ key: "archive", label: tActions("archive"), onSelect: handlers.onArchive }]
      : [
          {
            key: "delete",
            label: tActions("delete"),
            destructive: true,
            onSelect: handlers.onDelete,
          },
        ];
}

interface DeleteWorkflowDialogProps {
  name: string;
  pending: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

/** Deleting a workflow housekeeping suggested, once its name is typed. */
export function DeleteWorkflowDialog({
  name,
  pending,
  onConfirm,
  onClose,
}: DeleteWorkflowDialogProps) {
  const t = useTranslations("housekeeping.delete");
  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("title", { name })}
      description={t("workflowDescription")}
      confirmLabel={t("confirm")}
      confirmText={name}
      destructive
      loading={pending}
      onConfirm={onConfirm}
    />
  );
}
