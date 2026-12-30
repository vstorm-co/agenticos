"use client";

import { StatusText, StatusToneDot } from "@/components/ui";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails, PhoneTableDetails } from "@/components/ui/phone-resource-details";

import { useMemo, type ReactNode } from "react";
import { Pencil, ShieldCheck, Star, Trash2 } from "lucide-react";

import { Badge, DataTable, type Column } from "@/components/ui";
import { ConnectionKindIcon } from "./connection-kind-icon";
import type { SandboxConnectionRecord } from "@/lib/sandbox-connections-api";
import { useTranslations } from "next-intl";

import { RowActions } from "@/components/ui/row-actions";

interface ConnectionsTableProps {
  connections: readonly SandboxConnectionRecord[];
  loading?: boolean;
  empty?: ReactNode;
  onEdit: (connection: SandboxConnectionRecord) => void;
  onInspect: (connection: SandboxConnectionRecord) => void;
  onDelete: (connection: SandboxConnectionRecord) => void;
  canManage?: boolean;
}

/** What kind of host this is, in words rather than the stored string. The mark
 * beside them is `ConnectionKindIcon`, which the dialog and the Builder draw too. */
function kindLabel(kind: string, t: (key: string) => string): string {
  if (kind === "daytona") return t("daytonaCloud");
  if (kind === "e2b") return t("e2bCloud");
  if (kind === "opensandbox") return "OpenSandbox";
  if (kind === "boxd") return t("boxdCloud");
  return t("containerService");
}

/**
 * Where a connection points, for someone comparing rows.
 *
 * Daytona has no address of ours to show, and printing an empty cell reads as a
 * misconfiguration rather than as the answer.
 */
function addressLabel(connection: SandboxConnectionRecord, t: (key: string) => string): string {
  if (connection.kind === "daytona" || connection.kind === "e2b" || connection.kind === "boxd")
    return t("theirApi");
  return connection.base_url ?? "—";
}

/**
 * The hosts this organization's agents can be given a workspace on.
 *
 * A table because every question asked here compares rows: which is the default,
 * which is switched off, which has a credential attached. The credential itself
 * is never a column - only whether one is there, which is the part an operator
 * can act on.
 */
export function ConnectionsTable({
  connections,
  loading = false,
  empty,
  onEdit,
  onInspect,
  onDelete,
  canManage = true,
}: ConnectionsTableProps) {
  const t = useTranslations("sandboxes.table");
  const tc = useTranslations("common");

  const rows = useMemo(() => [...connections], [connections]);

  const columns = useMemo<Column<SandboxConnectionRecord>[]>(
    () => [
      {
        key: "name",
        kind: "text",
        value: (connection) => connection.name,
        // Takes what the others leave and cuts a long name short, rather than
        // pushing the actions off a phone.
        // Bound the name on wider screens instead of separating it from its metadata.
        className: "w-[28%] pl-6 @max-md/table:w-full",
        header: t("name"),

        cell: (connection) => (
          <div className="min-w-0">
            <div className="flex min-w-0 items-center gap-2">
              <ConnectionKindIcon
                kind={connection.kind}
                className="text-muted-foreground size-4 shrink-0"
              />
              <span title={connection.name} className="truncate font-medium">
                {connection.name}
              </span>
              {connection.is_default && (
                <Badge variant="secondary" className="shrink-0 gap-1">
                  <Star className="h-3 w-3" aria-hidden />
                  {t("default")}
                </Badge>
              )}
              {!connection.is_active && <StatusText className="shrink-0">{t("off")}</StatusText>}
            </div>
            <span className="text-muted-foreground mt-1 block pl-6 text-xs">
              {kindLabel(connection.kind, t)}
            </span>
          </div>
        ),
      },
      {
        key: "address",
        kind: "text",
        value: (connection) => addressLabel(connection, t),
        className: "w-[26%] @max-md/table:w-full",
        header: t("address"),
        cell: (connection) => (
          <span
            title={addressLabel(connection, t)}
            className="text-muted-foreground block truncate font-mono text-xs"
          >
            {addressLabel(connection, t)}
          </span>
        ),
      },
      {
        key: "credential",
        kind: "status",
        order: ["missing", "stored"],
        value: (connection) => (connection.secret_id === null ? "missing" : "stored"),
        optionLabel: (value) => t(value === "missing" ? "missing" : "inTheVault"),
        optionIcon: (value) => (
          <StatusToneDot tone={value === "missing" ? "destructive" : "neutral"} />
        ),
        header: t("credential"),
        cell: (connection) =>
          connection.secret_id === null ? (
            // Not cosmetic: a connection with no credential resolves and
            // then refuses every session, which surfaces inside somebody's
            // conversation rather than here.
            <StatusText tone="destructive">{t("missing")}</StatusText>
          ) : (
            <StatusText>{t("inTheVault")}</StatusText>
          ),
      },
      {
        key: "defaultRuntime",
        kind: "choice",
        value: (connection) => connection.default_runtime,
        missingLabel: t("serviceSOwn"),
        header: t("defaultRuntime"),
        cell: (connection) =>
          // A runtime's name is an identifier and reads as one; "the service's
          // own" is a phrase and does not.
          connection.default_runtime ? (
            <span className="text-muted-foreground font-mono text-xs">
              {connection.default_runtime}
            </span>
          ) : (
            <span className="text-muted-foreground inline-block text-xs whitespace-nowrap first-letter:uppercase">
              {t("serviceSOwn")}
            </span>
          ),
      },
      {
        key: "actions",
        className: "pr-6 @max-md/table:w-full @max-md/table:text-left",
        header: t("actions"),
        align: "right",
        cell: (connection) => (
          <RowActions
            name={connection.name}
            actions={[
              connection.kind === "docker" && {
                key: "inspect",
                label: t("whatAllows"),
                icon: ShieldCheck,
                onSelect: () => onInspect(connection),
              },
              canManage && {
                key: "edit",
                label: tc("edit"),
                icon: Pencil,
                onSelect: () => onEdit(connection),
              },
              canManage && {
                key: "delete",
                label: tc("delete"),
                icon: Trash2,
                destructive: true,
                onSelect: () => onDelete(connection),
              },
            ]}
          />
        ),
      },
    ],
    [t, tc, onEdit, onInspect, onDelete, canManage],
  );

  return (
    <DataTable<SandboxConnectionRecord>
      // Paged only past one page: a "1-3 of 3 · 1/1" bar repeated the count.
      clientPagination
      empty={empty}
      fillHeight
      pageList
      columns={columns}
      phoneRow={(connection) => (
        <PhoneResourceDetails
          name={connection.name}
          avatar={
            <PhoneResourceIcon>
              <ConnectionKindIcon kind={connection.kind} className="size-5" />
            </PhoneResourceIcon>
          }
          subtitle={connection.is_active ? kindLabel(connection.kind, t) : t("off")}
        >
          <PhoneTableDetails row={connection} columns={columns} />
        </PhoneResourceDetails>
      )}
      rows={rows}
      loading={loading}
      skeletonRows={3}
      stackOnNarrow
      getRowKey={(connection) => connection.id}
    />
  );
}
