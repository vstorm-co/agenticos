"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Pin, PinOff } from "lucide-react";

import { RecordSourceBadge } from "@/components/tables/record-source-badge";
import { VIEW_KIND_ICON } from "@/components/tables/view-kind-icon";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { Button } from "@/components/ui";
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
 * table belongs to, the kinds of its views, its size and who last wrote to it.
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
  return (
    <table className="w-full table-fixed text-sm">
      <thead className="text-muted-foreground text-left text-xs font-medium tracking-wide uppercase">
        <tr className="border-b">
          <th className="py-2 pr-3 pl-4 font-medium md:w-[34%]">{t("column.name")}</th>
          <th className="hidden px-3 py-2 font-medium md:table-cell md:w-[16%]">
            {t("column.belongsTo")}
          </th>
          <th className="hidden px-3 py-2 font-medium lg:table-cell lg:w-[12%]">
            {t("column.views")}
          </th>
          <th className="hidden px-3 py-2 font-medium md:table-cell md:w-[12%]">
            {t("column.size")}
          </th>
          <th className="hidden px-3 py-2 font-medium sm:table-cell">{t("column.lastChange")}</th>
          <th className="w-12 py-2 pr-4">
            <span className="sr-only">{t("column.pin")}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {tables.map((table) => {
          const pinned = isPinned(table.id);
          return (
            <tr key={table.id} className="hover:bg-muted/40 relative border-b last:border-0">
              <td className="py-2.5 pr-3 pl-4">
                <span className="flex min-w-0 items-center gap-2.5">
                  <ResourceIcon
                    kind="table"
                    icon={table.icon}
                    className="size-7 rounded-lg sm:size-7 [&>svg]:size-3.5 sm:[&>svg]:size-3.5"
                  />
                  <Link
                    href={ROUTES.TABLE_DETAIL(table.id)}
                    className="min-w-0 truncate font-medium after:absolute after:inset-0 focus-visible:underline focus-visible:outline-none"
                    aria-label={tc("openNamed", { name: table.name })}
                  >
                    {table.name}
                  </Link>
                  {table.archived_at && (
                    <span className="text-muted-foreground shrink-0 text-xs">
                      {tt("archivedBadge")}
                    </span>
                  )}
                </span>
              </td>
              <td className="hidden px-3 py-2.5 md:table-cell">
                <BelongsTo belonging={table.belongs_to} />
              </td>
              <td className="hidden px-3 py-2.5 lg:table-cell">
                <ViewKinds table={table} />
              </td>
              <td className="text-muted-foreground hidden px-3 py-2.5 md:table-cell">
                {t("records", { count: table.record_count })}
              </td>
              <td className="hidden px-3 py-2.5 sm:table-cell">
                <LastChange table={table} />
              </td>
              <td className="py-2.5 pr-4 text-right">
                {(pinned || canPin) && (
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    className="relative z-10"
                    aria-pressed={pinned}
                    aria-label={
                      pinned
                        ? t("unpinNamed", { name: table.name })
                        : t("pinNamed", { name: table.name })
                    }
                    title={pinned ? t("unpin") : t("pin")}
                    onClick={() => (pinned ? onUnpin(table.id) : onPin(table.id))}
                  >
                    {pinned ? <PinOff aria-hidden /> : <Pin aria-hidden />}
                  </Button>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
