"use client";

import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import { useAgents } from "@/hooks";
import { ArchiveImpactLine } from "./archive-impact";

interface ArchiveAgentDialogProps {
  agent: { id: string; name: string };
  onClose: () => void;
  /** After the archive succeeded, before the dialog closes. */
  onArchived?: () => void;
}

/**
 * The confirmation for archiving one agent, naming what the archive turns off
 * with it. Every place that offers Archive on an agent opens this one.
 */
export function ArchiveAgentDialog({ agent, onClose, onArchived }: ArchiveAgentDialogProps) {
  const t = useTranslations("pages.agents");
  const tc = useTranslations("common");
  const { archive } = useAgents({ enabled: false });
  return (
    <ConfirmDialog
      open
      onOpenChange={onClose}
      title={tc("archiveNamedConfirm", { name: agent.name })}
      description={t("stopsAnsweringEverywhereAvailable2")}
      confirmLabel={t("archive2")}
      loading={archive.isPending}
      onConfirm={() =>
        archive.mutate(agent.id, {
          onSuccess: () => {
            onArchived?.();
            onClose();
          },
        })
      }
    >
      <ArchiveImpactLine agentId={agent.id} />
    </ConfirmDialog>
  );
}
