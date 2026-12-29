"use client";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails, PhoneTableDetails } from "@/components/ui/phone-resource-details";

import { useState } from "react";
import { Network, Plus, Search, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { RowActions } from "@/components/ui/row-actions";

import { ErrorState } from "@/components/states";
import {
  Badge,
  Button,
  DataTable,
  ListCard,
  ListCardEmpty,
  SearchInput,
  type Column,
} from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import { getErrorMessage } from "@/lib/api-error";
import type { DirectoryMapping } from "@/types/directory";

interface DirectoryMappingListProps {
  mappings: DirectoryMapping[];
  isLoading: boolean;
  error: Error | null;
  onRetry: () => void;
  /** `members:manage` and `roles:manage` both - what adding or deleting one takes. */
  canEdit: boolean;
  onAdd: () => void;
  onDelete: (mapping: DirectoryMapping) => void;
}

/** An organization's directory group mappings: which directory group becomes what here. */
export function DirectoryMappingList({
  mappings,
  isLoading,
  error,
  onRetry,
  canEdit,
  onAdd,
  onDelete,
}: DirectoryMappingListProps) {
  const t = useTranslations("directory");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const visible = mappings.filter((mapping) =>
    [
      mapping.external_group,
      mapping.custom_role_name ?? mapping.role,
      mapping.group_name ?? mapping.group_id,
    ].some((field) => field?.toLowerCase().includes(needle)),
  );

  const columns: Column<DirectoryMapping>[] = [
    {
      key: "external",
      kind: "text",
      value: (mapping) => mapping.external_group,
      className: "pl-6 @max-md/table:w-full @max-md/table:pe-14 @max-md/table:pb-1",
      header: t("externalGroup"),
      cell: (mapping) => (
        <span className="text-foreground font-mono text-xs [overflow-wrap:anywhere]">
          {mapping.external_group}
        </span>
      ),
    },
    {
      key: "role",
      kind: "choice",
      value: (mapping) => mapping.custom_role_name ?? mapping.role,
      optionLabel: (value) => value.charAt(0).toUpperCase() + value.slice(1),
      header: t("role"),
      className: "@max-md/table:w-2/5 @max-md/table:ps-6 @max-md/table:pt-1",
      cell: (mapping) => (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <Badge
            variant="secondary"
            className={mapping.custom_role_name ? undefined : "capitalize"}
          >
            {mapping.custom_role_name ?? mapping.role}
          </Badge>
          <span className="text-muted-foreground text-xs tabular-nums">
            {t("priority")} {mapping.priority ?? 0}
          </span>
        </div>
      ),
    },
    {
      key: "group",
      kind: "choice",
      value: (mapping) =>
        mapping.group_id === null ? null : (mapping.group_name ?? mapping.group_id),
      missingLabel: t("noGroup"),
      header: t("group"),
      className: "@max-md/table:w-3/5 @max-md/table:pt-1",
      cell: (mapping) =>
        mapping.group_id === null ? (
          <span className="text-muted-foreground text-sm">{t("noGroup")}</span>
        ) : (
          // The name is resolved by the server; a group it could not name is shown by id.
          <span className="text-sm [overflow-wrap:anywhere]">
            {mapping.group_name ?? mapping.group_id}
          </span>
        ),
    },
  ];
  if (canEdit || isLoading) {
    columns.push({
      key: "actions",
      header: "",
      align: "right",
      className:
        "w-0 pe-6 @max-md/table:absolute @max-md/table:end-2 @max-md/table:top-2 @max-md/table:w-auto @max-md/table:p-0",
      cell: (mapping) => (
        <RowActions
          name={mapping.external_group}
          actions={[
            {
              key: "remove",
              label: tc("remove"),
              icon: Trash2,
              destructive: true,
              onSelect: () => onDelete(mapping),
            },
          ]}
        />
      ),
    });
  }

  return (
    <ListCard
      data-tour="org-directory"
      title={t("listTitle")}
      namedByPage
      fill
      empty={!isLoading && !error && mappings.length === 0}
      contentClassName="p-0"
      action={
        canEdit &&
        !isLoading &&
        !error &&
        mappings.length > 0 && (
          <Button data-phone-create onClick={onAdd} data-tour="org-directory-new">
            <Plus aria-hidden />
            <span className="max-md:sr-only">{t("addMapping")}</span>
          </Button>
        )
      }
      controls={
        !error && (isLoading || mappings.length > 0) ? (
          <div data-phone-search className="flex min-w-0 flex-1 items-center gap-2 md:contents">
            <search className="min-w-0 flex-1 md:max-w-sm">
              <SearchInput
                value={query}
                onChange={setQuery}
                placeholder={t("searchMappings")}
                className="w-full"
              />
            </search>
            <ContextHelp>
              <div className="space-y-2">
                <p>{t("howItWorks")}</p>
                <p>{t("priorityHint")}</p>
                <p>{t("precedence")}</p>
                <p>{t("removal")}</p>
              </div>
            </ContextHelp>
          </div>
        ) : null
      }
    >
      {error ? (
        <ErrorState
          description={getErrorMessage(error, tErrors)}
          cta={{ label: tc("retry"), onClick: onRetry }}
          className="my-6"
        />
      ) : (
        <DataTable<DirectoryMapping>
          key={needle}
          clientPagination
          empty={
            mappings.length > 0 ? (
              <ListCardEmpty
                icon={Search}
                title={t("noMatchingMappings")}
                onClearFilters={() => setQuery("")}
              />
            ) : (
              <ListCardEmpty
                icon={Network}
                title={t("emptyTitle")}
                description={t("emptyBody")}
                cta={
                  canEdit
                    ? {
                        label: <span data-tour="org-directory-new">{t("addMapping")}</span>,
                        onClick: onAdd,
                      }
                    : undefined
                }
              />
            )
          }
          columns={columns}
          phoneRow={(mapping) => (
            <PhoneResourceDetails
              name={mapping.external_group}
              subtitle={mapping.custom_role_name ?? mapping.role}
              avatar={
                <PhoneResourceIcon>
                  <Network />
                </PhoneResourceIcon>
              }
            >
              <PhoneTableDetails row={mapping} columns={columns} />
            </PhoneResourceDetails>
          )}
          rows={visible}
          query={query}
          loading={isLoading}
          skeletonRows={3}
          fillHeight
          stackOnNarrow
          getRowKey={(mapping) => mapping.id}
          className="[&_tbody>tr]:relative"
        />
      )}
    </ListCard>
  );
}
