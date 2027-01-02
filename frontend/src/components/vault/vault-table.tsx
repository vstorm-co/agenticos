"use client";

import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails, PhoneTableDetails } from "@/components/ui/phone-resource-details";

import { isChatGPTSignInKind } from "@/types/secrets";

import type { ReactNode } from "react";
import { Lock, Building2, LogIn, RotateCw, Trash2, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { ProviderIcon } from "./provider-icon";
import { AccessLabel } from "@/components/sharing/access-label";
import { RowActions } from "@/components/ui/row-actions";
import { DataTable, EntityAvatar, type Column } from "@/components/ui";
import type { Secret, SecretPurpose } from "@/types/secrets";
import type { ConnectedAccount } from "@/types/mirage";

type VaultEntry =
  | { kind: "key"; id: string; name: string; secret: Secret }
  | {
      kind: "account";
      id: string;
      name: string;
      account: ConnectedAccount;
    };

interface VaultTableProps {
  secrets: readonly Secret[];
  purposes: readonly SecretPurpose[];
  accounts?: readonly ConnectedAccount[];
  loading?: boolean;
  empty?: ReactNode;
  canManageAccount?: (account: ConnectedAccount) => boolean;
  onShare: (secret: Secret) => void;
  onRotate: (secret: Secret) => void;
  onDelete: (secret: Secret) => void;
  /** Authorize a Dropbox credential again at Dropbox, in place. */
  onAuthorizeAgain?: (secret: Secret) => void;
  onReconnectAccount?: (account: ConnectedAccount) => void;
  onDisconnectAccount?: (account: ConnectedAccount) => void;
}

/** Who an entry is for, drawn: one person, some people, or everyone. */
function accessIcon(row: VaultEntry) {
  if (row.kind === "account") return row.account.owner === "personal" ? Lock : Building2;
  if (row.secret.visibility === "private") return Lock;
  return row.secret.visibility === "team" ? Users : Building2;
}

/** Keys and OAuth accounts share one inventory; actions still follow each entry's own authority. */
export function VaultTable({
  secrets,
  purposes,
  accounts = [],
  loading = false,
  empty,
  canManageAccount,
  onShare,
  onRotate,
  onDelete,
  onAuthorizeAgain,
  onReconnectAccount,
  onDisconnectAccount,
}: VaultTableProps) {
  const t = useTranslations("vault");
  const tc = useTranslations("common");
  const sharing = useTranslations("sharing");
  const ta = useTranslations("pages.vault.connectedAccounts");
  const rows: VaultEntry[] = [
    ...secrets.map((secret) => ({
      kind: "key" as const,
      id: `key:${secret.id}`,
      name: secret.name,
      secret,
    })),
    ...accounts.map((account) => ({
      kind: "account" as const,
      id: `account:${account.owner}:${account.id}`,
      name: account.label || account.email,
      account,
    })),
  ];
  const providerIcon = (row: VaultEntry) => (
    <ProviderIcon
      provider={row.kind === "key" ? (row.secret.purpose ?? "custom") : row.account.provider}
      brand={
        row.kind === "key"
          ? purposes.find((p) => p.id === row.secret.purpose)?.icon || undefined
          : row.account.provider
      }
    />
  );
  const access = (row: VaultEntry) =>
    row.kind === "account"
      ? t(row.account.owner === "personal" ? "visibilityPrivate" : "visibilityOrg")
      : t(
          row.secret.visibility === "private"
            ? "visibilityPrivate"
            : row.secret.visibility === "team"
              ? "visibilityTeam"
              : "visibilityOrg",
        );
  /** What the credential is for, in the words its form uses. */
  const purpose = (row: VaultEntry) =>
    row.kind === "account"
      ? ta(`setup.provider.${row.account.provider}`)
      : !row.secret.purpose || row.secret.purpose === "custom"
        ? t("customService")
        : (purposes.find((p) => p.id === row.secret.purpose)?.label ?? row.secret.purpose);
  const columns: Column<VaultEntry>[] = [
    {
      key: "name",
      kind: "text",
      value: (row) => row.name,
      header: t("name"),
      className: "w-full max-w-0 pl-6 sm:w-[30%]",

      cell: (row) => (
        <div className="flex min-w-0 items-center gap-3">
          {providerIcon(row)}
          <div className="min-w-0 space-y-0.5">
            <p title={row.name} className="truncate text-sm font-medium">
              {row.name}
            </p>
            {row.kind === "account" &&
              row.account.label &&
              row.account.label !== row.account.email && (
                <p className="text-muted-foreground truncate text-xs">{row.account.email}</p>
              )}
            {row.kind === "key" ? (
              <>
                <p className="text-muted-foreground font-mono text-xs">····{row.secret.hint}</p>
                {!!row.secret.endpoints?.length && (
                  <p
                    title={row.secret.endpoints.join("\n")}
                    className="text-muted-foreground truncate text-xs"
                  >
                    {t("sentTo", { endpoints: row.secret.endpoints.join(", ") })}
                  </p>
                )}
              </>
            ) : (
              <p
                className={
                  row.account.needs_reconnect || row.account.polling_failed
                    ? "text-destructive-ink text-xs"
                    : "text-muted-foreground text-xs"
                }
              >
                {row.account.needs_reconnect
                  ? ta("needsReconnect")
                  : row.account.polling_failed
                    ? ta("pollingFailed")
                    : ta("scopes", { count: row.account.scopes.length })}
              </p>
            )}
          </div>
        </div>
      ),
    },
    {
      key: "for",
      kind: "choice",
      value: purpose,
      header: t("for"),
      hideBelow: "sm",
      cell: (row) => <span className="text-muted-foreground text-sm">{purpose(row)}</span>,
    },
    {
      key: "access",
      kind: "choice",
      value: access,
      header: t("access"),
      hideBelow: "sm",
      cell: (row) => (
        <div className="flex flex-col items-start gap-1">
          <AccessLabel icon={accessIcon(row)} label={access(row)} />
          {row.kind === "key" &&
            row.secret.visibility !== "org" &&
            (row.secret.shared_with ?? 0) > 0 && (
              <span className="text-muted-foreground text-xs">
                {t("sharedWithPeople", { count: row.secret.shared_with ?? 0 })}
              </span>
            )}
        </div>
      ),
    },
    {
      key: "addedBy",
      kind: "choice",
      value: (row) => (row.kind === "key" ? row.secret.created_by_email : null),
      missingLabel: t("notRecorded"),
      header: t("addedBy"),
      hideBelow: "lg",

      cell: (row) =>
        row.kind === "account" ||
        (!row.secret.created_by_user_id && !row.secret.created_by_email) ? (
          <span className="text-muted-foreground text-xs" aria-label={t("notRecorded")}>
            —
          </span>
        ) : row.secret.created_by_email ? (
          <div className="flex items-center gap-2">
            <EntityAvatar
              seed={row.secret.created_by_user_id ?? row.secret.created_by_email}
              name={row.secret.created_by_email}
              imageSrc={row.secret.created_by_avatar_url ?? undefined}
              className="size-6 text-xs"
              ariaHidden
            />
            <span className="text-muted-foreground truncate text-xs">
              {row.secret.created_by_email}
            </span>
          </div>
        ) : (
          <span className="text-muted-foreground text-xs">{t("noLongerHere")}</span>
        ),
    },
    {
      key: "usedBy",
      kind: "text",
      value: (row) =>
        row.kind === "key" ? row.secret.used_by?.map((use) => use.name).join(", ") : null,
      missingLabel: t("notRecorded"),
      header: t("usedBy"),
      hideBelow: "lg",
      cell: (row) => (
        <span className="text-muted-foreground text-xs">
          {row.kind === "account" ? (
            <span aria-label={t("notRecorded")}>—</span>
          ) : row.secret.used_by?.length ? (
            row.secret.used_by.map((use) => use.name).join(", ")
          ) : (
            t("notUsedYet")
          )}
        </span>
      ),
    },
    {
      key: "actions",
      header: t("actions"),
      align: "right",
      className: "w-14 pr-6",
      cell: (row) => {
        if (row.kind === "account") {
          if (!canManageAccount?.(row.account)) return null;
          return (
            <RowActions
              name={row.name}
              actions={[
                (row.account.needs_reconnect || row.account.polling_failed) &&
                  onReconnectAccount && {
                    key: "reconnect",
                    label: ta("reconnect"),
                    icon: RotateCw,
                    onSelect: () => onReconnectAccount(row.account),
                  },
                onDisconnectAccount && {
                  key: "disconnect",
                  label: ta("disconnectConfirm"),
                  icon: Trash2,
                  destructive: true,
                  onSelect: () => onDisconnectAccount(row.account),
                },
              ]}
            />
          );
        }
        const { secret } = row;
        if (secret.can_edit !== true) return null;
        return (
          <RowActions
            name={row.name}
            actions={[
              {
                key: "share",
                label: sharing("share"),
                icon: Users,
                onSelect: () => onShare(secret),
              },
              secret.kind === "dropbox_app" &&
                secret.can_rotate !== false &&
                onAuthorizeAgain && {
                  key: "authorize",
                  label: t("authorizeAgain"),
                  icon: LogIn,
                  onSelect: () => onAuthorizeAgain(secret),
                },
              secret.can_rotate !== false && {
                key: "rotate",
                label: t(isChatGPTSignInKind(secret.kind) ? "chatgptReconnect" : "rotate"),
                icon: RotateCw,
                onSelect: () => onRotate(secret),
              },
              {
                key: "delete",
                label: tc("delete"),
                icon: Trash2,
                destructive: true,
                onSelect: () => onDelete(secret),
              },
            ]}
          />
        );
      },
    },
  ];
  return (
    <DataTable
      // Paged only past one page: a "1-3 of 3 · 1/1" bar repeated the count.
      clientPagination
      fillHeight
      pageList
      columns={columns}
      phoneRow={(row) => (
        <PhoneResourceDetails
          name={row.name}
          avatar={<PhoneResourceIcon>{providerIcon(row)}</PhoneResourceIcon>}
          access={{
            label: access(row),
            icon: accessIcon(row),
          }}
          subtitle={
            row.kind === "key"
              ? `····${row.secret.hint}`
              : row.account.needs_reconnect
                ? ta("needsReconnect")
                : row.account.polling_failed
                  ? ta("pollingFailed")
                  : row.account.label && row.account.label !== row.account.email
                    ? row.account.email
                    : undefined
          }
        >
          <PhoneTableDetails row={row} columns={columns} />
        </PhoneResourceDetails>
      )}
      rows={rows}
      loading={loading}
      empty={empty}
      getRowKey={(row) => row.id}
    />
  );
}
