"use client";

import { useListSize } from "@/hooks/use-list-size";
import { useState, type ReactNode } from "react";
import { Search, Users } from "lucide-react";
import { useTranslations } from "next-intl";

import { GroupCard } from "@/components/orgs/group-card";
import { ErrorState } from "@/components/states";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { ListCard, ListCardEmpty, SearchInput } from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import type { Group } from "@/types/groups";

interface GroupListProps {
  groups: Group[];
  isLoading: boolean;
  error: Error | null;
  canManage: boolean;
  onCreate: () => void;
  onEdit: (group: Group) => void;
  onDelete: (group: Group) => void;
  onOpenMembers: (group: Group) => void;
  onRetry?: () => void;
  /** The page's primary action, on the list's header; the empty state carries its own. */
  action?: ReactNode;
}

/**
 * An organization's groups as cards that show who is in each, like the other
 * galleries. An organization has tens of groups, so the search reads the whole
 * list and nothing is paged.
 */
export function GroupList({
  groups,
  isLoading,
  error,
  canManage,
  onCreate,
  onEdit,
  onDelete,
  onOpenMembers,
  onRetry,
  action,
}: GroupListProps) {
  const t = useTranslations("groups");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [query, setQuery] = useState("");
  useListSize("group", isLoading || error ? undefined : groups.length);
  const needle = query.trim().toLowerCase();
  const visible = groups.filter(
    (group) =>
      group.name.toLowerCase().includes(needle) ||
      (group.description ?? "").toLowerCase().includes(needle),
  );

  return (
    <ListCard
      data-tour="org-groups"
      layout="grid"
      fill
      namedByPage
      title={t("title")}
      empty={!isLoading && !error && groups.length === 0}
      action={groups.length > 0 && action}
      controls={
        (isLoading || groups.length > 0) &&
        !error && (
          <SearchInput
            phoneDock
            value={query}
            onChange={setQuery}
            placeholder={t("searchGroups")}
            className="sm:w-56"
          />
        )
      }
    >
      {error ? (
        <ErrorState
          description={getErrorMessage(error, tErrors)}
          cta={onRetry ? { label: tc("retry"), onClick: onRetry } : undefined}
        />
      ) : isLoading ? (
        <CatalogLoading kind="group" />
      ) : groups.length === 0 ? (
        <ListCardEmpty
          icon={Users}
          title={t("emptyTitle")}
          description={t("emptyBody")}
          cta={
            canManage
              ? {
                  repeatsPageCreate: true,
                  label: <span data-tour="org-groups-new">{t("newGroup")}</span>,
                  onClick: onCreate,
                }
              : undefined
          }
        />
      ) : visible.length === 0 ? (
        <ListCardEmpty
          onClearFilters={() => setQuery("")}
          icon={Search}
          title={t("noMatches")}
          description={t("searchHint")}
        />
      ) : (
        <div className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {visible.map((group) => (
            <GroupCard
              key={group.id}
              group={group}
              canManage={canManage}
              onEdit={() => onEdit(group)}
              onDelete={() => onDelete(group)}
              onOpenMembers={() => onOpenMembers(group)}
            />
          ))}
        </div>
      )}
    </ListCard>
  );
}
