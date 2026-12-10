"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Pin, PinOff } from "lucide-react";

import { RecordSourceBadge } from "@/components/tables/record-source-badge";
import { VIEW_KIND_ICON } from "@/components/tables/view-kind-icon";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { Button } from "@/components/ui";
import { DataTable, type Column } from "@/components/ui/data-table";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import type { TableBelonging, TableListItem } from "@/types/tables";

/** What a table belongs to, in words: a kind, and the name where it has one. */
function BelongsTo({ belonging }: { belonging: TableBelonging }) {
  const t = useTranslations("pages.tables.home.belongs");
  const label =
    belonging.kind === "me" || belonging.kind === "organization"
      ? t(belonging.kind)
      : belonging.kind === "person"
        ? (belonging.name ?? t("someone"))
        : t(belonging.kind, { name: belonging.name ?? "" });
  return (
    <span className="bg-muted inline-flex max-w-full truncate rounded-full px-2.5 py-0.5 text-xs font-medium">
      {label}
    </span>
  );
}

function ViewKinds({ table }: { table: TableListItem }) {
  const t = useTranslations("pages.tables.detail.tabs");
  const kinds = [...new Set(table.view_kinds)];
  if (kinds.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="text-muted-foreground flex items-center gap-1.5">
      {kinds.map((kind) => {
        const Icon = VIEW_KIND_ICON[kind];
        return (
          <span key={kind} role="img" aria-label={t(kind)} title={t(kind)} className="inline-flex">
            <Icon className="size-4" aria-hidden />
          </span>
        );
      })}
    </span>
  );
}

function LastChange({ table }: { table: TableListItem }) {
  const tTime = useTranslations("time");
  const locale = useLocale();
  const change = table.last_change;
  if (!change) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="min-w-0 truncate">
        <RecordSourceBadge source={change.source} />
      </span>
      <span className="text-muted-foreground shrink-0">· {timeAgo(change.at, tTime, locale)}</span>
    </span>
  );
}

/**
 * Everything the person can open in the chosen tab, newest change first: what each
 * table belongs to, the kinds of its views, its size and who last wrote to it -
 * in the console's own list table, a row opening its table.
 */
export function RecentTables({
  tables,
  isPinned,
  canPin,
  onPin,
  onUnpin,
}: {
  tables: TableListItem[];
  isPinned: (tableId: string) => boolean;
  canPin: boolean;
  onPin: (tableId: string) => void;
  onUnpin: (tableId: string) => void;
}) {
  const t = useTranslations("pages.tables.home");
  const tt = useTranslations("pages.tables");
  const tc = useTranslations("common");
  const router = useRouter();
  const columns: Column<TableListItem>[] = [
    {
      key: "name",
      header: t("column.name"),
      className: "md:w-[34%]",
      cell: (table) => (
        <span className="flex min-w-0 items-center gap-3">
          <ResourceIcon
            kind="table"
            icon={table.icon}
            className="size-8 rounded-lg sm:size-8 [&>svg]:size-4 sm:[&>svg]:size-4"
          />
          <span className="min-w-0">
            <Link
              href={ROUTES.TABLE_DETAIL(table.id)}
              onClick={(event) => event.stopPropagation()}
              className="block truncate font-medium focus-visible:underline focus-visible:outline-none"
              aria-label={tc("openNamed", { name: table.name })}
            >
              {table.name}
            </Link>
            {/* On a phone the size stands under the name, the columns being gone. */}
            <span className="text-muted-foreground block truncate text-xs md:hidden">
              {t("records", { count: table.record_count })}
            </span>
          </span>
          {table.archived_at && (
            <span className="text-muted-foreground shrink-0 text-xs">{tt("archivedBadge")}</span>
          )}
        </span>
      ),
    },
    {
      key: "belongs",
      header: t("column.belongsTo"),
      hideBelow: "md",
      className: "md:w-[16%]",
      cell: (table) => <BelongsTo belonging={table.belongs_to} />,
    },
    {
      key: "views",
      header: t("column.views"),
      hideBelow: "lg",
      className: "lg:w-[12%]",
      cell: (table) => <ViewKinds table={table} />,
    },
    {
      key: "size",
      header: t("column.size"),
      hideBelow: "md",
      className: "md:w-[12%] text-muted-foreground tabular-nums",
      cell: (table) => t("records", { count: table.record_count }),
    },
    {
      key: "last",
      header: t("column.lastChange"),
      hideBelow: "sm",
      cell: (table) => <LastChange table={table} />,
    },
    {
      key: "pin",
      header: <span className="sr-only">{t("column.pin")}</span>,
      align: "right",
      className: "w-14",
      cell: (table) => {
        const pinned = isPinned(table.id);
        return (
          (pinned || canPin) && (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-pressed={pinned}
              aria-label={
                pinned ? t("unpinNamed", { name: table.name }) : t("pinNamed", { name: table.name })
              }
              title={pinned ? t("unpin") : t("pin")}
              onClick={(event) => {
                event.stopPropagation();
                if (pinned) onUnpin(table.id);
                else onPin(table.id);
              }}
            >
              {pinned ? <PinOff aria-hidden /> : <Pin aria-hidden />}
            </Button>
          )
        );
      },
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={tables}
      getRowKey={(table) => table.id}
      onRowClick={(table) => router.push(ROUTES.TABLE_DETAIL(table.id))}
    />
  );
}
