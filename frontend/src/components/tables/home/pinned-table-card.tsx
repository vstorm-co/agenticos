"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useLocale, useTranslations } from "next-intl";
import { PinOff } from "lucide-react";

import { Button } from "@/components/ui";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { VIEW_KIND_ICON } from "@/components/tables/view-kind-icon";
import { useTable } from "@/hooks/use-tables";
import { useTableCalendar } from "@/hooks/use-table-calendar";
import { useTableRecords } from "@/hooks/use-table-records";
import { useTableViews } from "@/hooks/use-table-views";
import { cellDay, dayKey, fromDayKey, visibleDays } from "@/lib/calendar-dates";
import { ROUTES } from "@/lib/constants";
import { OPTION_TONES } from "@/lib/table-option-colors";
import { titleColumn } from "@/lib/table-tool-calls";
import { cn, timeAgo } from "@/lib/utils";
import type { ColumnDef, RecordRead, TableListItem, TableViewRead } from "@/types/tables";

const LANES = 3;
const PER_LANE = 3;
const LATEST = 4;

function titleOf(record: RecordRead, title: ColumnDef | null, untitled: string): string {
  const value = title ? record.values[title.id] : null;
  return typeof value === "string" && value.trim() ? value : untitled;
}

/** The board's first lanes, each with its count and its newest cards. */
function BoardPreview({
  table,
  view,
  columns,
}: {
  table: TableListItem;
  view: TableViewRead;
  columns: ColumnDef[];
}) {
  const t = useTranslations("pages.tables.home");
  const lane = columns.find((column) => column.id === view.config.group_by);
  const title = titleColumn(columns);
  const { records } = useTableRecords(table.id, {
    sort: { by: "updated_at", direction: "desc" },
    limit: 60,
  });
  const lanes = (lane?.options ?? []).filter((option) => !option.archived).slice(0, LANES);
  return (
    <div className="grid grid-cols-3 gap-2">
      {lanes.map((option) => {
        const cards = records.filter((record) => record.values[lane?.id ?? ""] === option.id);
        return (
          <div key={option.id} className="bg-muted/60 min-w-0 rounded-lg p-2">
            <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium">
              <span className="truncate">{option.label}</span>
              <span className="text-muted-foreground">{cards.length}</span>
            </p>
            <ul className="space-y-1">
              {cards.slice(0, PER_LANE).map((record) => (
                <li
                  key={record.id}
                  className="bg-card truncate rounded-md border px-2 py-1 text-xs shadow-xs"
                >
                  {titleOf(record, title, t("untitled"))}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

/** This week, each day with the first of its records. */
function WeekPreview({ table, view }: { table: TableListItem; view: TableViewRead }) {
  const t = useTranslations("pages.tables.home");
  const locale = useLocale();
  const days = useMemo(() => visibleDays("week", new Date()), []);
  const today = dayKey(new Date());
  const { data } = useTableCalendar(table.id, view.id, days);
  return (
    <div className="grid grid-cols-7 gap-1 text-center" aria-label={t("thisWeek")}>
      {days.map((day) => {
        const date = fromDayKey(day);
        const records = (data?.records ?? []).filter(
          (record) =>
            cellDay(record.start, record.start.length === 10 ? "date" : "datetime") === day,
        );
        return (
          <div key={day} className="min-w-0 space-y-1">
            <p className="text-muted-foreground text-[11px]">
              {date.toLocaleDateString(locale, { weekday: "short" })}
            </p>
            <p
              className={cn(
                "mx-auto flex size-6 items-center justify-center rounded-full text-xs font-medium",
                day === today && "bg-foreground text-background",
              )}
            >
              {date.getDate()}
            </p>
            {records.slice(0, 2).map((record) => (
              <p
                key={record.id}
                title={record.title}
                className={cn(
                  "truncate rounded px-1 py-0.5 text-[11px]",
                  OPTION_TONES[record.color ?? "gray"],
                )}
              >
                {record.title || t("untitled")}
              </p>
            ))}
          </div>
        );
      })}
    </div>
  );
}

/** The latest records by their last change, for a list, a table or a timeline. */
function LatestPreview({ table, columns }: { table: TableListItem; columns: ColumnDef[] }) {
  const t = useTranslations("pages.tables.home");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const title = titleColumn(columns);
  const { records } = useTableRecords(table.id, {
    sort: { by: "updated_at", direction: "desc" },
    limit: LATEST,
  });
  if (records.length === 0) {
    return <p className="text-muted-foreground py-4 text-center text-xs">{t("noRecords")}</p>;
  }
  return (
    <ul className="divide-y">
      {records.map((record) => (
        <li key={record.id} className="flex items-center gap-2 py-1.5 text-sm">
          <span className="min-w-0 flex-1 truncate">{titleOf(record, title, t("untitled"))}</span>
          <span className="text-muted-foreground shrink-0 text-xs">
            {timeAgo(record.updated_at ?? record.created_at, tTime, locale)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * A pinned table, with a small live preview in the shape of its default view: a
 * board's first lanes, a calendar's week, or the latest records of anything else.
 */
export function PinnedTableCard({ table, onUnpin }: { table: TableListItem; onUnpin: () => void }) {
  const t = useTranslations("pages.tables.home");
  const tc = useTranslations("common");
  const { table: detail } = useTable(table.id);
  const { views } = useTableViews(table.id);
  const view = views.find((candidate) => candidate.id === table.default_view_id);
  const kind = view?.kind ?? "table";
  const Icon = VIEW_KIND_ICON[kind];
  const columns = detail?.columns ?? [];

  return (
    <article className="bg-card relative flex min-h-56 flex-col gap-3 rounded-xl border p-4">
      <header className="flex items-center gap-2">
        <ResourceIcon
          kind="table"
          icon={table.icon}
          className="size-7 rounded-lg sm:size-7 [&>svg]:size-3.5 sm:[&>svg]:size-3.5"
        />
        <Link
          href={ROUTES.TABLE_DETAIL(table.id)}
          className="min-w-0 flex-1 truncate font-semibold after:absolute after:inset-0 after:rounded-[inherit] focus-visible:outline-none"
          aria-label={tc("openNamed", { name: table.name })}
        >
          {table.name}
        </Link>
        <span className="text-muted-foreground flex shrink-0 items-center gap-1.5 text-xs">
          <Icon className="size-3.5" aria-hidden />
          {t("records", { count: table.record_count })}
        </span>
        <Button
          variant="ghost"
          size="icon-sm"
          className="relative z-10 shrink-0"
          aria-label={t("unpinNamed", { name: table.name })}
          title={t("unpin")}
          onClick={onUnpin}
        >
          <PinOff className="size-3.5" aria-hidden />
        </Button>
      </header>
      <div className="pointer-events-none min-h-0 flex-1">
        {view?.kind === "kanban" && detail ? (
          <BoardPreview table={table} view={view} columns={columns} />
        ) : view?.kind === "calendar" ? (
          <WeekPreview table={table} view={view} />
        ) : (
          <LatestPreview table={table} columns={columns} />
        )}
      </div>
    </article>
  );
}
