"use client";

import { useState } from "react";
import { Archive, ArchiveRestore, Building2, Trash2, User } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import { Button, ConfirmDialog, ListCardEmpty } from "@/components/ui";
import {
  useArchivedMcpConnections,
  useMcpConnectionArchive,
} from "@/hooks/use-mcp-connection-archive";
import { getErrorMessage } from "@/lib/api-error";
import type { McpArchiveScope } from "@/lib/mcp-connection-archive-api";
import type { McpConnectionRecord } from "@/lib/mcp-connections-api";

/**
 * The archived connections the reader may manage: the organization's for a
 * manager, and always their own. Each is restored or deleted from here, since
 * nothing else in the console lists one.
 */
export function ArchivedMcpConnections({
  canManageOrganization,
}: {
  canManageOrganization: boolean;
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
  if (organization.connections.length + personal.connections.length === 0) {
    return <ListCardEmpty icon={Archive} title={t("none")} description={t("noneHint")} />;
  }
  return (
    <ul className="space-y-2 px-4 pb-4">
      {organization.connections.map((connection) => (
        <ArchivedRow key={connection.id} scope="organization" connection={connection} />
      ))}
      {personal.connections.map((connection) => (
        <ArchivedRow key={connection.id} scope="personal" connection={connection} />
      ))}
    </ul>
  );
}

function ArchivedRow({
  scope,
  connection,
}: {
  scope: McpArchiveScope;
  connection: McpConnectionRecord;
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
        <span className="block truncate text-sm font-medium">{name}</span>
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
