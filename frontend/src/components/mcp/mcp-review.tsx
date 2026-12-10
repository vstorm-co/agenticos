"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import type { FindingAction } from "@/components/housekeeping";
import { ConfirmDialog } from "@/components/ui";
import { useMcpConnectionArchive } from "@/hooks/use-mcp-connection-archive";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { McpArchiveScope } from "@/lib/mcp-connection-archive-api";
import { ArchiveMcpConnectionDialog } from "./archive-mcp-connection-dialog";

/** Whose connection a suggestion is about: a member's own goes through their own flows. */
function scopeOf(finding: HousekeepingFinding): McpArchiveScope {
  return finding.personal ? "personal" : "organization";
}

/**
 * The list key a server suggestion opens: its catalog key, or for a custom
 * server its connection id. An archived server has no row to open.
 */
export function serverKeyOf(finding: HousekeepingFinding): string | null {
  if (finding.reason_key === "archived_long") return null;
  return typeof finding.params.server_key === "string"
    ? finding.params.server_key
    : finding.resource_id;
}

function DeleteArchivedServer({
  finding,
  onClose,
}: {
  finding: HousekeepingFinding;
  onClose: () => void;
}) {
  const t = useTranslations("housekeeping.delete");
  const { remove } = useMcpConnectionArchive(scopeOf(finding));
  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("title", { name: finding.resource_name })}
      description={t(finding.personal ? "personalServerDescription" : "serverDescription")}
      confirmLabel={t("confirm")}
      confirmText={finding.resource_name}
      destructive
      loading={remove.isPending}
      onConfirm={async () => {
        try {
          await remove.mutateAsync(finding.resource_id);
        } catch {
          return;
        }
        onClose();
      }}
    />
  );
}

/**
 * What a server suggestion's Review menu offers, and the dialogs it opens: archive a
 * server in use, delete one archived long ago. A member's own connection goes through
 * that member's own flows.
 */
export function useMcpFindingActions(): {
  actionsFor: (finding: HousekeepingFinding) => FindingAction[];
  dialogs: ReactNode;
} {
  const t = useTranslations("housekeeping");
  const [archiving, setArchiving] = useState<HousekeepingFinding | null>(null);
  const [deleting, setDeleting] = useState<HousekeepingFinding | null>(null);
  const actionsFor = (finding: HousekeepingFinding): FindingAction[] =>
    finding.reason_key === "archived_long"
      ? [
          {
            key: "delete",
            label: t("actions.delete"),
            destructive: true,
            onSelect: () => setDeleting(finding),
          },
        ]
      : [{ key: "archive", label: t("actions.archive"), onSelect: () => setArchiving(finding) }];
  const dialogs = (
    <>
      {archiving && (
        <ArchiveMcpConnectionDialog
          scope={scopeOf(archiving)}
          connection={{ id: archiving.resource_id, name: archiving.resource_name, label: null }}
          open
          onOpenChange={(open) => !open && setArchiving(null)}
        />
      )}
      {deleting && <DeleteArchivedServer finding={deleting} onClose={() => setDeleting(null)} />}
    </>
  );
  return { actionsFor, dialogs };
}
