"use client";

import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import { useAgents } from "@/hooks";

interface DeleteAgentDialogProps {
  agent: { id: string; name: string; slug: string };
  /** Delete only a never-published draft the caller created; the server refuses anything else. */
  draftOnly?: boolean;
  onClose: () => void;
}

/**
 * The confirmation for deleting one agent for good, typed by its handle and
 * saying what goes and what stays.
 */
export function DeleteAgentDialog({ agent, draftOnly = false, onClose }: DeleteAgentDialogProps) {
  const t = useTranslations("pages.agents");
  const tc = useTranslations("common");
  const { remove, removeDraft } = useAgents({ enabled: false });
  const mutation = draftOnly ? removeDraft : remove;
  return (
    <ConfirmDialog
      open
      onOpenChange={onClose}
      title={tc("deleteNamedConfirm", { name: agent.name })}
      description={draftOnly ? t("deleteDraftDescription") : t("removesAgentEveryVersion2")}
      confirmLabel={t("delete2")}
      confirmText={agent.slug}
      destructive
      loading={mutation.isPending}
      onConfirm={async () => {
        await mutation.mutateAsync(agent.id);
        onClose();
      }}
    />
  );
}
