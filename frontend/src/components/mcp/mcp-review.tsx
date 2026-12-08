"use client";

import { useState } from "react";
import { Plug } from "lucide-react";
import { useTranslations } from "next-intl";

import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { ErrorState, LoadingState } from "@/components/states";
import { Badge, Button, ConfirmDialog, ListCardEmpty } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useMcpConnectionArchive } from "@/hooks/use-mcp-connection-archive";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { McpArchiveScope } from "@/lib/mcp-connection-archive-api";
import { ArchiveMcpConnectionDialog } from "./archive-mcp-connection-dialog";

const SERVER_TYPES = ["mcp_connection"] as const;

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
 * The MCP servers housekeeping suggests reviewing, read from the suggestions
 * themselves: the catalog is paged by the server, and an archived server holds no
 * catalog row at all. The organization's servers reach whoever manages them; a
 * member's own connection reaches that member alone, marked as theirs.
 */
export function McpReview({ search, onOpen }: { search: string; onOpen: (key: string) => void }) {
  const t = useTranslations("housekeeping");
  const tMcp = useTranslations("mcp");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const suggestions = useHousekeepingFindings(SERVER_TYPES);
  const [archiving, setArchiving] = useState<HousekeepingFinding | null>(null);
  const [deleting, setDeleting] = useState<HousekeepingFinding | null>(null);

  if (suggestions.isLoading) return <LoadingState variant="skeleton-cards" />;
  if (suggestions.error) {
    return (
      <ErrorState
        description={getErrorMessage(suggestions.error, tErrors)}
        cta={{ label: tc("retry"), onClick: suggestions.refetch }}
      />
    );
  }
  const needle = search.trim().toLowerCase();
  const listed = suggestions.findings.filter(
    (finding) => !needle || finding.resource_name.toLowerCase().includes(needle),
  );
  if (listed.length === 0) {
    return (
      <ListCardEmpty
        icon={Plug}
        title={needle ? tMcp("noServersMatch") : tMcp("nothingToReview")}
        description={needle ? undefined : tMcp("nothingToReviewDescription")}
      />
    );
  }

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

  return (
    <>
      <ul className="divide-border divide-y px-4">
        {listed.map((finding) => {
          const key = serverKeyOf(finding);
          return (
            <li key={finding.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="flex min-w-0 flex-wrap items-center gap-2">
                {key === null ? (
                  <span className="truncate text-sm font-medium">{finding.resource_name}</span>
                ) : (
                  <Button
                    variant="link"
                    className="h-auto truncate p-0 font-medium"
                    onClick={() => onOpen(key)}
                  >
                    {finding.resource_name}
                  </Button>
                )}
                {finding.personal && <Badge variant="secondary">{tMcp("yours")}</Badge>}
                <FindingBadge finding={finding} />
              </span>
              <FindingActions finding={finding} actions={actionsFor(finding)} />
            </li>
          );
        })}
      </ul>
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
}
