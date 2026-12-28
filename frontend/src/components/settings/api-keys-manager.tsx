"use client";

import { useMemo, useState } from "react";
import { KeyRound, Plus, Search } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useAuthStore } from "@/stores";

import {
  type FindingAction,
  FindingActions,
  FindingBadge,
  HousekeepingBanner,
  PlannedActionBadge,
  PlannedActionMenu,
  REVIEW,
  ReviewFilter,
} from "@/components/housekeeping";
import { ApiKeyCard, KeyUsage, STATUS_VARIANT } from "@/components/settings/api-key-card";
import { CreateApiKeyDialog } from "@/components/settings/create-api-key-dialog";
import { EmptyState, ErrorState } from "@/components/states";
import {
  Badge,
  Button,
  ConfirmDialog,
  DataTable,
  ListCardEmpty,
  Pager,
  SearchInput,
  Skeleton,
  useListControls,
  type Column,
} from "@/components/ui";
import { useApiKeys, usePermissions } from "@/hooks";
import { useHousekeepingFindings, usePlannedPauses } from "@/hooks/use-housekeeping-findings";
import { useUrlState } from "@/hooks/use-url-state";
import { formatDate } from "@/lib/utils";
import type { ApiKey } from "@/types/api-keys";
import { Perm } from "@/types/permissions";
import { SectionCard } from "@/components/settings/settings-section";

const apiKeyRowId = (key: ApiKey): string => key.id;
const API_KEY_TYPES = ["api_key"] as const;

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
  const [shown, setShown] = useUrlState("show");
  const reviewing = shown === "review";
  const suggestions = useHousekeepingFindings(API_KEY_TYPES);
  const { findingFor } = suggestions;
  const findingOf = (key: ApiKey) =>
    key.status === "active" ? findingFor("api_key", key.id) : undefined;
  const revocationOf = usePlannedPauses("api_key");
  // Whoever manages keys is told before the policy revokes one; the suggestion stays its owner's.
  const plannedOf = (key: ApiKey) => {
    const revocation =
      key.status === "active" && !findingOf(key) ? revocationOf(key.id) : undefined;
    return revocation && { revocation, mine: key.user_id === userId };
  };
  const reviewActions = (key: ApiKey): FindingAction[] => [
    { key: "revoke", label: t("revoke"), destructive: true, onSelect: () => setRevoking(key) },
  ];

  const ordered = useMemo(
    () =>
      [...keys]
        .filter(
          (key) =>
            !reviewing || (key.status === "active" && findingFor("api_key", key.id) !== undefined),
        )
        .sort((a, b) => Number(a.status !== "active") - Number(b.status !== "active")),
    [keys, reviewing, findingFor],
  );
  const list = useListControls({
    items: ordered,
    pageSize: 10,
    matches: (key, query) =>
      `${key.name} ${key.prefix} ${key.issuer_email}`.toLowerCase().includes(query),
  });

  const columns: Column<ApiKey>[] = [
    {
      key: "name",
      header: t("name"),
      cell: (key) => {
        const finding = findingOf(key);
        const planned = plannedOf(key);
        return (
          <div className="min-w-0">
            <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
              <p className="text-foreground text-sm font-medium [overflow-wrap:anywhere]">
                {key.name}
              </p>
              {finding && <FindingBadge finding={finding} />}
              {finding?.planned_action && (
                <PlannedActionBadge planned={finding.planned_action} resourceType="api_key" />
              )}
              {planned && (
                <PlannedActionMenu planned={planned.revocation} personal={planned.mine} />
              )}
            </div>
            <p className="text-muted-foreground font-mono text-xs">{key.prefix}…</p>
            {finding && (
              <div className="mt-1.5">
                <KeyUsage apiKey={key} />
              </div>
            )}
          </div>
        );
      },
    },
    {
      key: "scopes",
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
      header: t("status"),
      cell: (key) => <Badge variant={STATUS_VARIANT[key.status]}>{t(`state.${key.status}`)}</Badge>,
    },
    {
      key: "used",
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
      cell: (key) => {
        const finding = findingOf(key);
        if (finding) return <FindingActions finding={finding} actions={reviewActions(key)} />;
        return key.status === "active" && mayRevoke(key) ? (
          <Button size="sm" variant="outline" onClick={() => setRevoking(key)}>
            {t("revoke")}
          </Button>
        ) : null;
      },
    },
  ];

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-tour="api-keys">
      <SectionCard
        framed
        className="flex min-h-0 flex-1 flex-col"
        contentClassName="flex min-h-0 flex-1 flex-col gap-4"
        title={t("title")}
        description={t("why")}
        action={
          canCreate &&
          catalog && (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden />
              {t("createTitle")}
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
        <HousekeepingBanner
          list="api-keys"
          resourceTypes={API_KEY_TYPES}
          onReview={() => setShown("review")}
        />
        {!isLoading && !error && keys.length === 0 ? (
          <EmptyState
            icon={KeyRound}
            title={t("emptyTitle")}
            description={t("emptyWhy")}
            className="flex-1 border-0 bg-transparent"
          />
        ) : (
          <div className="flex min-h-0 flex-1 flex-col gap-4">
            {(isLoading || keys.length > 0) && !error && (
              <div className="flex flex-wrap items-center gap-2">
                <SearchInput
                  value={list.query}
                  onChange={list.setQuery}
                  placeholder={t("search")}
                  className="w-full sm:max-w-sm"
                />
                <ReviewFilter
                  value={reviewing ? REVIEW : "all"}
                  onValueChange={(value) => setShown(value === REVIEW ? REVIEW : null)}
                  options={[{ value: "all", label: t("filterAll") }]}
                  resourceTypes={API_KEY_TYPES}
                  aria-label={t("filterLabel")}
                />
              </div>
            )}
            {error || (reviewing && suggestions.error) ? (
              <ErrorState
                title={t("couldNotLoad")}
                cta={{
                  label: tc("retry"),
                  onClick: () => {
                    void refetch();
                    if (reviewing) suggestions.refetch();
                  },
                }}
              />
            ) : isLoading || (reviewing && suggestions.isLoading) ? (
              <>
                <DataTable
                  fillHeight
                  className="hidden rounded-none border-0 md:flex"
                  columns={columns}
                  rows={[]}
                  getRowKey={apiKeyRowId}
                  loading
                />
                <div aria-busy="true" className="space-y-3 md:hidden">
                  {[0, 1, 2].map((row) => (
                    <div key={row} aria-hidden="true" className="rounded-xl border p-4">
                      <div className="flex justify-between gap-3">
                        <Skeleton className="h-4 w-32" />
                        <Skeleton className="h-5 w-16 rounded-full" />
                      </div>
                      <Skeleton className="mt-2 h-3 w-24" />
                      <div className="mt-4 space-y-3">
                        {Array.from({ length: manages ? 3 : 2 }, (_, index) => (
                          <Skeleton key={index} className="h-3 w-full" />
                        ))}
                      </div>
                      <Skeleton className="mt-4 h-8 w-full rounded-lg" />
                    </div>
                  ))}
                </div>
              </>
            ) : list.visible.length === 0 ? (
              <ListCardEmpty
                onClearFilters={() => {
                  list.setQuery("");
                  setShown(null);
                }}
                icon={Search}
                title={reviewing && !list.query ? t("nothingToReview") : t("noMatches")}
                description={
                  reviewing && !list.query ? t("nothingToReviewDescription") : t("searchHint")
                }
              />
            ) : (
              <>
                <DataTable
                  fillHeight
                  className="hidden rounded-none border-0 md:flex"
                  columns={columns}
                  rows={list.visible}
                  getRowKey={apiKeyRowId}
                />
                <div className="min-h-0 flex-1 overflow-auto md:hidden">
                  <ul className="space-y-3">
                    {list.visible.map((key) => {
                      const finding = findingOf(key);
                      return (
                        <ApiKeyCard
                          key={key.id}
                          apiKey={key}
                          manages={manages}
                          canRevoke={mayRevoke(key)}
                          onRevoke={setRevoking}
                          review={finding && { finding, actions: reviewActions(key) }}
                          planned={plannedOf(key)}
                        />
                      );
                    })}
                  </ul>
                </div>
                <Pager
                  page={list.page}
                  pageCount={list.pageCount}
                  matched={list.matched}
                  total={list.total}
                  onPage={list.setPage}
                  counted={t("keyCount", { count: list.total })}
                />
              </>
            )}
          </div>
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
      </SectionCard>
    </div>
  );
}
