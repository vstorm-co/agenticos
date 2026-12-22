"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import {
  Bot,
  Building2,
  ArrowUpRight,
  FolderKanban,
  MessagesSquare,
  User,
  Users,
  type LucideIcon,
} from "lucide-react";

import { RecordSourceBadge } from "@/components/tables/record-source-badge";
import { TableCorner } from "@/components/tables/home/table-preview";
import { VIEW_KIND_ICON } from "@/components/tables/view-kind-icon";
import { PreviewBand, PreviewBandLoading } from "@/components/ui/preview-band";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { ResourceCard, ResourceCardFooter, ResourceCardHeader, Skeleton } from "@/components/ui";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import type { TableBelonging, TableListItem } from "@/types/tables";

const BELONGING_ICON: Record<TableBelonging["kind"], LucideIcon> = {
  me: User,
  person: User,
  organization: Building2,
  group: Users,
  agent: Bot,
  project: FolderKanban,
  room: MessagesSquare,
};

/**
 * What a table belongs to: an icon for the kind and the name, as the runs
 * list draws a surface - the kind spelled out for a screen reader and on hover.
 */
function useBelonging(belonging: TableBelonging) {
  const t = useTranslations("pages.tables.home.belongs");
  const Icon = BELONGING_ICON[belonging.kind];
  const named =
    belonging.kind === "me" || belonging.kind === "organization"
      ? t(belonging.kind)
      : belonging.kind === "person"
        ? (belonging.name ?? t("someone"))
        : t(belonging.kind, { name: belonging.name ?? "" });
  return { icon: Icon, label: named };
}

function BelongsTo({ belonging }: { belonging: TableBelonging }) {
  const { icon: Icon, label: named } = useBelonging(belonging);
  const shown =
    belonging.kind === "group" ||
    belonging.kind === "agent" ||
    belonging.kind === "project" ||
    belonging.kind === "room"
      ? (belonging.name ?? named)
      : named;
  return (
    <span className="flex min-w-0 items-center gap-1.5" title={named}>
      <Icon className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
      <span className="sr-only">{named}</span>
      <span className="min-w-0 truncate" aria-hidden>
        {shown}
      </span>
    </span>
  );
}

function TableRow({ table }: { table: TableListItem }) {
  const tc = useTranslations("common");
  const tt = useTranslations("pages.tables");
  const access = useBelonging(table.belongs_to);
  return (
    <PhoneResourceRow
      name={table.name}
      href={ROUTES.TABLE_DETAIL(table.id)}
      label={tc("openNamed", { name: table.name })}
      access={access}
      avatar={
        <ResourceIcon
          kind="table"
          icon={table.icon}
          className="size-10 border-0 bg-(--domain-knowledge-subtle) text-(--domain-knowledge)"
        />
      }
      archived={table.archived_at ? tt("archivedBadge") : undefined}
    />
  );
}

function ViewKinds({ table }: { table: TableListItem }) {
  const t = useTranslations("pages.tables.detail.tabs");
  const kinds = [...new Set(table.view_kinds)];
  if (kinds.length === 0) return null;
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

function LastChange({ change }: { change: NonNullable<TableListItem["last_change"]> }) {
  const tTime = useTranslations("time");
  const locale = useLocale();
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="min-w-0 truncate">
        <RecordSourceBadge source={change.source} />
      </span>
      <span className="text-muted-foreground min-w-0 truncate">
        · {timeAgo(change.at, tTime, locale)}
      </span>
    </span>
  );
}

const CARD = "min-w-0 gap-3 [&>[data-slot=preview-band]]:mb-1";

export function RecentTables({
  tables,
  loading = false,
}: {
  tables: TableListItem[];
  loading?: boolean;
}) {
  const t = useTranslations("pages.tables.home");
  const tt = useTranslations("pages.tables");
  const tc = useTranslations("common");
  const onPhone = usePhoneLayout();
  if (onPhone) {
    return (
      <ul className="phone-catalog grid" aria-label={t("recent")} aria-busy={loading}>
        {loading
          ? [0, 1, 2].map((key) => (
              <li key={key} aria-hidden className="flex items-center gap-3 py-3">
                <Skeleton className="size-9 rounded-xl" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-3 w-1/3" />
                </div>
              </li>
            ))
          : tables.map((table) => (
              <li key={table.id}>
                <TableRow table={table} />
              </li>
            ))}
      </ul>
    );
  }
  return (
    <ul
      className="grid auto-rows-fr grid-cols-1 gap-4 pb-2 sm:grid-cols-2 md:min-h-0 md:overflow-y-auto lg:grid-cols-3"
      aria-label={t("recent")}
      aria-busy={loading}
    >
      {loading
        ? [0, 1, 2].map((key) => (
            <li key={key} aria-hidden className="min-w-0">
              <ResourceCard className={CARD}>
                <PreviewBandLoading />
                <ResourceCardHeader>
                  <Skeleton className="size-10 rounded-xl" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-4 w-3/4" />
                    <Skeleton className="h-3 w-1/2" />
                  </div>
                </ResourceCardHeader>
                <Skeleton className="h-4 w-24" />
                <ResourceCardFooter className="pt-3">
                  <Skeleton className="h-6 w-1/2" />
                </ResourceCardFooter>
              </ResourceCard>
            </li>
          ))
        : tables.map((table) => (
            <li key={table.id} className="min-w-0">
              <ResourceCard className={CARD}>
                <Link
                  href={ROUTES.TABLE_DETAIL(table.id)}
                  aria-label={tc("openNamed", { name: table.name })}
                  className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] focus-visible:ring-2 focus-visible:outline-none"
                />
                <PreviewBand tint={seedPastel(table.id)}>
                  <TableCorner preview={table.preview} />
                </PreviewBand>
                <ResourceCardHeader className="pointer-events-none">
                  <ResourceIcon
                    kind="table"
                    icon={table.icon}
                    className="size-10 rounded-xl sm:size-10"
                  />
                  <div className="min-w-0 flex-1 space-y-1">
                    <h3 className="line-clamp-2 text-[1.0625rem] font-[650] wrap-anywhere">
                      {table.name}
                    </h3>
                    <div className="text-muted-foreground text-xs">
                      <BelongsTo belonging={table.belongs_to} />
                    </div>
                  </div>
                  <ArrowUpRight aria-hidden className="text-muted-foreground size-4 shrink-0" />
                </ResourceCardHeader>
                <p className="text-muted-foreground pointer-events-none line-clamp-2 min-h-[2lh] text-sm wrap-anywhere">
                  {table.description}
                </p>
                <div className="text-muted-foreground pointer-events-none mt-auto flex flex-wrap items-center gap-2 text-xs">
                  <span className="me-auto">{t("records", { count: table.record_count })}</span>
                  {table.archived_at && (
                    <span className="bg-muted rounded-md px-2 py-1">{tt("archivedBadge")}</span>
                  )}
                  <ViewKinds table={table} />
                </div>
                <ResourceCardFooter className="text-muted-foreground pointer-events-none mt-0 flex-nowrap justify-between pt-3 text-xs">
                  <span className="shrink-0">{t("column.lastChange")}</span>
                  <span className="flex min-h-6 min-w-0 items-center">
                    {table.last_change ? <LastChange change={table.last_change} /> : "—"}
                  </span>
                </ResourceCardFooter>
              </ResourceCard>
            </li>
          ))}
    </ul>
  );
}
