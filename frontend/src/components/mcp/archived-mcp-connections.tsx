"use client";

import { useState } from "react";
import { Archive, ArchiveRestore, Building2, Trash2, User } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, ConfirmDialog, ListCardEmpty } from "@/components/ui";
import {
  useArchivedMcpConnections,
  useMcpConnectionArchive,
} from "@/hooks/use-mcp-connection-archive";
import { getErrorMessage } from "@/lib/api-error";
import type { McpArchiveScope } from "@/lib/mcp-connection-archive-api";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { McpConnectionRecord } from "@/lib/mcp-connections-api";

/**
 * The archived connections the reader may manage: the organization's for a
 * manager, and always their own. Each is restored or deleted from here, since
 * nothing else in the console lists one.
 *
 * Given `findings`, only the connections housekeeping suggests deleting are listed,
 * each with why and its Review menu - the archived half of the To review view.
 */
export function ArchivedMcpConnections({
  canManageOrganization,
  findings,
  actionsFor,
}: {
  canManageOrganization: boolean;
  findings?: HousekeepingFinding[];
  actionsFor?: (finding: HousekeepingFinding) => FindingAction[];
}) {
  const t = useTranslations("mcp.archive");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const organization = useArchivedMcpConnections("organization", canManageOrganization);
  const personal = useArchivedMcpConnections("personal");
  const error = organization.error ?? personal.error;

  if (organization.isLoading || personal.isLoading) {
    return <LoadingState variant="pending" />;
  }
  if (error) {
    return (
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{
          label: tc("retry"),
          onClick: () => {
            void organization.refetch();
            void personal.refetch();
          },
        }}
      />
    );
  }
  const findingOf = (connection: McpConnectionRecord) =>
    findings?.find((finding) => finding.resource_id === connection.id);
  const listed = (connections: McpConnectionRecord[]) =>
    findings === undefined ? connections : connections.filter((each) => findingOf(each));
  const ours = listed(organization.connections);
  const own = listed(personal.connections);
  if (ours.length + own.length === 0) {
    return findings === undefined ? (
      <ListCardEmpty icon={Archive} title={t("none")} description={t("noneHint")} />
    ) : null;
  }
  const review = (connection: McpConnectionRecord) => {
    const finding = findingOf(connection);
    return finding && actionsFor ? { finding, actions: actionsFor(finding) } : undefined;
  };
  return (
    <ul className="space-y-2 px-4 pb-4">
      {ours.map((connection) => (
        <ArchivedRow
          key={connection.id}
          scope="organization"
          connection={connection}
          review={review(connection)}
        />
      ))}
      {own.map((connection) => (
        <ArchivedRow
          key={connection.id}
          scope="personal"
          connection={connection}
          review={review(connection)}
        />
      ))}
    </ul>
  );
}

function ArchivedRow({
  scope,
  connection,
  review,
}: {
  scope: McpArchiveScope;
  connection: McpConnectionRecord;
  review?: { finding: HousekeepingFinding; actions: FindingAction[] };
}) {
  const t = useTranslations("mcp.archive");
  const format = useFormatter();
  const { restore, remove } = useMcpConnectionArchive(scope);
  const [deleting, setDeleting] = useState(false);
  const name = connection.label ?? connection.name;
  const Owner = scope === "organization" ? Building2 : User;
  const busy = restore.isPending || remove.isPending;
  return (
    <li className="border-border flex flex-wrap items-center gap-3 rounded-xl border px-3 py-2.5">
      <Owner className="text-muted-foreground h-4 w-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="truncate text-sm font-medium">{name}</span>
          {review && <FindingBadge finding={review.finding} />}
        </span>
        <span className="text-muted-foreground text-xs">
          {t(scope === "organization" ? "ownerOrganization" : "ownerPersonal")}
          {connection.archived_at && (
            <>
              {" · "}
              {t("archivedOn", {
                date: format.dateTime(new Date(connection.archived_at), { dateStyle: "medium" }),
              })}
            </>
          )}
        </span>
      </span>
      <span className="flex shrink-0 items-center gap-1">
        {review && <FindingActions finding={review.finding} actions={review.actions} />}
        <Button
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() => restore.mutate(connection.id)}
          aria-label={t("restoreNamed", { name })}
        >
          <ArchiveRestore className="h-3.5 w-3.5" aria-hidden />
          {t("restore")}
        </Button>
        <Button
          size="icon"
          variant="ghost"
          className="text-destructive h-8 w-8"
          disabled={busy}
          onClick={() => setDeleting(true)}
          aria-label={t("deleteNamed", { name })}
        >
          <Trash2 className="h-4 w-4" aria-hidden />
        </Button>
      </span>
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={t("deleteTitle", { name })}
        description={t("deleteDescription")}
        confirmLabel={t("delete")}
        destructive
        loading={remove.isPending}
        onConfirm={async () => {
          try {
            await remove.mutateAsync(connection.id);
          } catch {
            return;
          }
          setDeleting(false);
        }}
      />
    </li>
  );
}
