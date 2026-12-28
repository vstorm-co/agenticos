"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { useState, type ReactNode } from "react";

import { Pencil, Search, Trash2, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";

import { GroupIcon } from "@/components/groups/group-icon";
import { ErrorState } from "@/components/states";
import {
  Button,
  DataTable,
  IconButton,
  ListCard,
  ListCardEmpty,
  SearchInput,
  type Column,
} from "@/components/ui";
import { ROUTES } from "@/lib/constants";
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
 * An organization's groups as a table, like its members and directory mappings: one
 * full-height card per list, a row per group with its people and actions.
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
  const needle = query.trim().toLowerCase();
  const visible = groups.filter(
    (group) =>
      group.name.toLowerCase().includes(needle) ||
      (group.description ?? "").toLowerCase().includes(needle),
  );

  const phone = usePhoneLayout();
  const management = (group: Group) => (
    <div className="flex items-center justify-end gap-0.5">
      <IconButton onClick={() => onEdit(group)} aria-label={t("editNamed", { name: group.name })}>
        <Pencil />
      </IconButton>
      <IconButton
        className="text-muted-foreground hover:text-destructive"
        onClick={() => onDelete(group)}
        aria-label={tc("removeNamed", { name: group.name })}
      >
        <Trash2 />
      </IconButton>
    </div>
  );
  const members = (group: Group) => (
    <Button
      variant="ghost"
      size="sm"
      className="max-md:h-11 md:-ms-2"
      onClick={() => onOpenMembers(group)}
      aria-label={t("membersOf", { name: group.name })}
    >
      <Users aria-hidden className="size-4" />
      {t("memberCount", { count: group.member_count })}
    </Button>
  );
  const columns: Column<Group>[] = [
    {
      key: "group",
      header: t("title"),
      className: `pl-6 @max-md/table:w-full @max-md/table:ps-0 @max-md/table:pb-1 ${canManage ? "@max-md/table:pe-24" : ""}`,
      cell: (group) => (
        <div className="flex min-w-0 items-center gap-3">
          <GroupIcon icon={group.icon} className="size-9 shrink-0 rounded-lg [&_svg]:size-4" />
          <div className="min-w-0">
            <Link
              href={ROUTES.GROUP_DETAIL(group.id)}
              className="text-foreground font-medium [overflow-wrap:anywhere] underline-offset-4 hover:underline"
            >
              {group.name}
            </Link>
            {group.description && (
              <p className="text-muted-foreground line-clamp-1 text-xs" title={group.description}>
                {group.description}
              </p>
            )}
          </div>
        </div>
      ),
    },
    {
      key: "members",
      header: t("membersHeader"),
      className: "@max-md/table:ps-12 @max-md/table:pt-0",
      cell: (group) => members(group),
    },
  ];
  if (canManage) {
    columns.push({
      key: "actions",
      header: "",
      align: "right",
      className:
        "w-0 pe-6 @max-md/table:absolute @max-md/table:end-2 @max-md/table:top-2 @max-md/table:w-auto @max-md/table:p-0",
      cell: (group) => management(group),
    });
  }

  return (
    <ListCard
      data-tour="org-groups"
      fill
      namedByPage
      title={t("title")}
      counted={isLoading || error ? null : t("groupCount", { count: groups.length })}
      empty={!isLoading && !error && groups.length === 0}
      contentClassName="p-0 max-md:pt-2"
      action={groups.length > 0 && action}
      controls={
        (isLoading || groups.length > 0) &&
        !error && (
          <search className="min-w-0 flex-1 sm:max-w-sm">
            <SearchInput
              phoneDock
              value={query}
              onChange={setQuery}
              placeholder={t("searchGroups")}
              className="w-full"
            />
          </search>
        )
      }
    >
      {error ? (
        <ErrorState
          description={getErrorMessage(error, tErrors)}
          cta={onRetry ? { label: tc("retry"), onClick: onRetry } : undefined}
          className="my-6"
        />
      ) : (
        <DataTable<Group>
          key={needle}
          clientPagination
          empty={
            groups.length > 0 ? (
              <ListCardEmpty
                onClearFilters={() => setQuery("")}
                icon={Search}
                title={t("noMatches")}
                description={t("searchHint")}
              />
            ) : (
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
            )
          }
          columns={
            phone
              ? [
                  {
                    key: "group",
                    header: t("title"),
                    className: "w-full p-0 @max-md/table:p-0",
                    cell: (group) => (
                      <PhoneResourceRow
                        name={group.name}
                        href={ROUTES.GROUP_DETAIL(group.id)}
                        avatar={<GroupIcon icon={group.icon} className="size-10 rounded-xl" />}
                        actions={
                          <>
                            {members(group)}
                            {canManage && management(group)}
                          </>
                        }
                      />
                    ),
                  },
                ]
              : columns
          }
          rows={visible}
          loading={isLoading}
          skeletonRows={3}
          fillHeight
          stackOnNarrow
          getRowKey={(group) => group.id}
          className="rounded-none border-0 bg-transparent @max-md/table:[&_[data-slot=stacked-column-label]]:sr-only [&_tbody>tr]:relative max-md:[&_tbody>tr]:flex max-md:[&_tbody>tr]:border-0 max-md:[&_tbody>tr+tr]:mt-2 max-md:[&_thead]:hidden"
        />
      )}
    </ListCard>
  );
}
