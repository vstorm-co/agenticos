"use client";

import { StatusText, StatusToneDot } from "@/components/ui";
import type { ApiKeyStatus } from "@/types/api-keys";
import { useMemo, useState } from "react";
import { KeyRound, Plus, Search } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useAuthStore } from "@/stores";

import { ApiKeyCard, STATUS_TONE } from "@/components/settings/api-key-card";
import { CreateApiKeyDialog } from "@/components/settings/create-api-key-dialog";
import { ErrorState } from "@/components/states";
import {
  Button,
  ConfirmDialog,
  DataTable,
  ListCard,
  ListCardEmpty,
  SearchInput,
  type Column,
} from "@/components/ui";
import { useApiKeys, usePermissions } from "@/hooks";
import { formatDate } from "@/lib/utils";
import type { ApiKey } from "@/types/api-keys";
import { Perm } from "@/types/permissions";

const apiKeyRowId = (key: ApiKey): string => key.id;

/**
 * The caller's organization API keys - every key in the organization for
 * somebody holding `api_keys:view` - with the create and revoke controls. A key
 * is revocable here when it is the caller's own, or with `api_keys:revoke`.
 *
 * Creating is gated on `api_keys:create` and not rendered without it. A key is
 * never shown here, only its prefix: the create dialog is the one place the key
 * itself appears.
 */
export function ApiKeysManager() {
  const t = useTranslations("apiKeys");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { can } = usePermissions();
  const canCreate = can(Perm.apiKeysCreate);
  const manages = can(Perm.apiKeysView);
  const userId = useAuthStore((state) => state.user?.id);
  const revokesAll = can(Perm.apiKeysRevoke);
  const mayRevoke = (key: ApiKey) => revokesAll || key.user_id === userId;
  const { keys, isLoading, error, refetch, catalog, catalogError, retryCatalog, create, revoke } =
    useApiKeys({ canCreate });
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);

  const ordered = useMemo(
    () => [...keys].sort((a, b) => Number(a.status !== "active") - Number(b.status !== "active")),
    [keys],
  );
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const found = ordered.filter((key) =>
    `${key.name} ${key.prefix} ${key.issuer_email}`.toLowerCase().includes(needle),
  );

  const columns: Column<ApiKey>[] = [
    {
      key: "name",
      kind: "text",
      value: (key) => key.name,
      header: t("name"),
      cell: (key) => (
        <div className="min-w-0">
          <p className="text-foreground text-sm font-medium [overflow-wrap:anywhere]">{key.name}</p>
          <p className="text-muted-foreground font-mono text-xs">{key.prefix}…</p>
        </div>
      ),
    },
    {
      key: "scopes",
      kind: "number",
      value: (key) => key.scopes.length,
      header: t("access"),
      cell: (key) => (
        <span className="text-muted-foreground font-mono text-xs" title={key.scopes.join(", ")}>
          {t("scopeCount", { count: key.scopes.length })}
        </span>
      ),
      hideBelow: "md",
    },
    ...(manages
      ? [
          {
            key: "issuer",
            kind: "choice" as const,
            value: (key: ApiKey) => key.issuer_email,
            header: t("issuer"),
            cell: (key: ApiKey) => (
              <span className="text-xs [overflow-wrap:anywhere]">{key.issuer_email}</span>
            ),
            hideBelow: "lg" as const,
          },
        ]
      : []),
    {
      key: "status",
      kind: "status",
      value: (key) => key.status,
      order: ["revoked", "expired", "active"],
      optionLabel: (value) => t(`state.${value}`),
      optionIcon: (value) => <StatusToneDot tone={STATUS_TONE[value as ApiKeyStatus]} />,
      header: t("status"),
      cell: (key) => (
        <StatusText tone={STATUS_TONE[key.status]}>{t(`state.${key.status}`)}</StatusText>
      ),
    },
    {
      key: "used",
      kind: "date",
      value: (key) => key.last_used_at,
      missingLabel: t("never"),
      header: t("lastUsed"),
      cell: (key) => (
        <span className="text-muted-foreground text-xs">
          {key.last_used_at ? formatDate(key.last_used_at, locale) : t("never")}
        </span>
      ),
      hideBelow: "sm",
    },
    {
      key: "expires",
      kind: "date",
      value: (key) => key.expires_at,
      missingLabel: t("noExpiry"),
      header: t("expires"),
      cell: (key) => (
        <span className="text-muted-foreground text-xs">
          {key.expires_at ? formatDate(key.expires_at, locale) : t("noExpiry")}
        </span>
      ),
      hideBelow: "md",
    },
    {
      key: "actions",
      header: "",
      align: "right",
      cell: (key) =>
        key.status === "active" && mayRevoke(key) ? (
          <Button size="sm" variant="outline" onClick={() => setRevoking(key)}>
            {t("revoke")}
          </Button>
        ) : null,
    },
  ];

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-tour="api-keys">
      <ListCard
        fill
        namedByPage
        // With nothing to search, a phone keeps the add button beside the page's title.
        compactControls={keys.length === 0}
        contentClassName="p-0"
        title={t("title")}
        controls={
          (isLoading || keys.length > 0) &&
          !error && (
            <div data-phone-search className="flex min-w-0 flex-1 items-center gap-2 md:contents">
              <SearchInput
                className="min-w-0 max-md:flex-1"
                value={query}
                onChange={setQuery}
                placeholder={t("search")}
              />
            </div>
          )
        }
        action={
          canCreate &&
          catalog && (
            <Button data-phone-create onClick={() => setCreating(true)}>
              <Plus aria-hidden />
              <span className="max-md:sr-only">{t("createTitle")}</span>
            </Button>
          )
        }
      >
        {canCreate && catalogError && (
          <ErrorState
            title={t("couldNotLoadScopes")}
            cta={{ label: tc("retry"), onClick: () => void retryCatalog() }}
          />
        )}
        {!isLoading && !error && keys.length === 0 ? (
          <ListCardEmpty icon={KeyRound} title={t("emptyTitle")} description={t("emptyWhy")} />
        ) : (
          <>
            {error ? (
              <ErrorState
                title={t("couldNotLoad")}
                cta={{ label: tc("retry"), onClick: () => void refetch() }}
              />
            ) : (
              <DataTable
                fillHeight
                clientPagination
                pageSize={10}
                className="rounded-none border-0"
                columns={columns}
                rows={found}
                query={query}
                getRowKey={apiKeyRowId}
                loading={isLoading}
                phoneRow={(key) => (
                  <ApiKeyCard
                    apiKey={key}
                    manages={manages}
                    canRevoke={mayRevoke(key)}
                    onRevoke={setRevoking}
                  />
                )}
                empty={
                  <ListCardEmpty
                    onClearFilters={() => setQuery("")}
                    icon={Search}
                    title={t("noMatches")}
                    description={t("searchHint")}
                  />
                }
              />
            )}
          </>
        )}
        {catalog && (
          <CreateApiKeyDialog
            open={creating}
            onOpenChange={(open) => {
              setCreating(open);
              if (!open) create.reset();
            }}
            catalog={catalog}
            onCreate={(input) => create.mutateAsync(input)}
            busy={create.isPending}
          />
        )}
        {revoking && (
          <ConfirmDialog
            open
            onOpenChange={() => setRevoking(null)}
            title={t("revokeTitle", { name: revoking.name })}
            description={t("revokeWhy")}
            confirmLabel={t("revoke")}
            destructive
            loading={revoke.isPending}
            onConfirm={() => revoke.mutate(revoking.id, { onSuccess: () => setRevoking(null) })}
          />
        )}
      </ListCard>
    </div>
  );
}
