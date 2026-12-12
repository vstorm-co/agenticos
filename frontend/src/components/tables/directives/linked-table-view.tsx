"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { Lock } from "lucide-react";
import { Button } from "@/components/ui";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { useTable } from "@/hooks/use-tables";
import { useTableViews } from "@/hooks/use-table-views";
import { ApiError } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { recordCellText } from "@/lib/format-cell-value";
import { qk } from "@/lib/query-keys";
import type { ViewDirective } from "@/lib/table-directives";
import type { ResourceIconName } from "@/types/resource-icons";
import { queryRecords } from "@/lib/tables-api";
import type {
  CalendarMode,
  ColumnDef,
  RecordFilter,
  RecordRead,
  RecordSort,
  TableViewRead,
} from "@/types/tables";
import { TableCalendarView } from "../calendar/table-calendar-view";
import { TableKanbanView } from "../table-kanban-view";
import { TableListView } from "../table-list-view";

/** How often live rows are read again while the page stays open. */
const REFRESH_MS = 30_000;
/** Columns a linked table shows beside its first: enough to read a row, not the whole table. */
const SHOWN_COLUMNS = 5;
const CREATED_FIRST: RecordSort = { by: "created_at", direction: "asc" };

/** A refusal that means "not yours to read" rather than "something broke". */
export function unreadable(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}

/** The frame every block shares: what it shows, and where to open it in full. */
export function BlockFrame({
  title,
  href,
  icon,
  children,
}: {
  title: string;
  href?: string;
  icon?: ResourceIconName | null;
  children: ReactNode;
}) {
  const t = useTranslations("tables.directives");
  return (
    <figure className="not-prose border-border my-4 overflow-hidden rounded-xl border">
      <figcaption className="bg-muted/40 flex items-center gap-2 border-b px-3 py-2 text-sm">
        <ResourceIcon kind="table" icon={icon ?? null} />
        <span className="min-w-0 flex-1 truncate font-medium">{title}</span>
        {href && (
          <Button variant="ghost" size="sm" className="h-7" asChild>
            <Link href={href}>{t("open")}</Link>
          </Button>
        )}
      </figcaption>
      {children}
    </figure>
  );
}

/** What a reader who may not open the table sees: that something is there, not what. */
export function DirectivePlaceholder({ view = false }: { view?: boolean }) {
  const t = useTranslations("tables.directives");
  return (
    <div className="not-prose border-border text-muted-foreground my-4 flex items-center gap-2 rounded-xl border border-dashed px-3 py-3 text-sm">
      <Lock className="size-4 shrink-0" aria-hidden />
      {t(view ? "viewUnreadable" : "unreadable")}
    </div>
  );
}

function CompactTable({
  columns,
  records,
  onOpen,
}: {
  columns: ColumnDef[];
  records: RecordRead[];
  onOpen: (record: RecordRead) => void;
}) {
  const t = useTranslations("tables.cells");
  const tBlock = useTranslations("tables.directives");
  const locale = useLocale();
  const boolLabel = (value: boolean) => (value ? t("true") : t("false"));
  if (records.length === 0)
    return <p className="text-muted-foreground px-3 py-4 text-sm">{tBlock("noRows")}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-muted-foreground text-left text-xs">
            {columns.map((column) => (
              <th key={column.id} className="px-3 py-2 font-medium whitespace-nowrap">
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-border divide-y border-t">
          {records.map((record) => (
            <tr
              key={record.id}
              className="hover:bg-muted/40 cursor-pointer"
              onClick={() => onOpen(record)}
            >
              {columns.map((column, index) => {
                const text = recordCellText(column, record, boolLabel, locale);
                return (
                  <td key={column.id} className="max-w-56 truncate px-3 py-2">
                    {index === 0 ? (
                      <button
                        type="button"
                        className="hover:text-primary truncate text-left font-medium"
                        onClick={(event) => {
                          event.stopPropagation();
                          onOpen(record);
                        }}
                      >
                        {text || tBlock("untitled")}
                      </button>
                    ) : (
                      text
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Rows of another table drawn live in a document: as a table, a list, a board
 * or a calendar, read with the reader's own access - a reader who may not open
 * that table sees a placeholder, never its rows or its name.
 */
export function LinkedTableView({
  directive,
  recordId,
}: {
  directive: ViewDirective;
  /** The record the document belongs to, for `links-here`; none outside a record. */
  recordId: string | null;
}) {
  const t = useTranslations("tables.directives");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const router = useConsoleRouter();
  const { table, isLoading, error } = useTable(directive.table);
  // The calendar's month, week or day, switched here without rewriting its view.
  const [mode, setMode] = useState<CalendarMode | null>(null);
  const {
    views,
    isLoading: viewsLoading,
    error: viewsError,
    refetch: refetchViews,
  } = useTableViews(table ? directive.table : null);
  // A block naming a saved view reads nothing until that view is known: read
  // without it, a filtered view would show every row of the table.
  const awaitingView = !!directive.view && (viewsLoading || !!viewsError);
  const view: TableViewRead | undefined = directive.view
    ? views.find((candidate) => candidate.id === directive.view)
    : undefined;
  // Named but not among the reader's views - another person's private view, or one
  // deleted: never read as the whole table (Codex on #3959).
  const viewHidden = !!directive.view && !awaitingView && !!table && view === undefined;
  const linked: RecordFilter[] =
    directive.linksHere && recordId
      ? [{ column_id: directive.linksHere, op: "contains", value: recordId }]
      : [];
  const filters = [...(view?.config.filters ?? []), ...linked];
  const sort = view?.config.sort ?? CREATED_FIRST;
  const search = view?.config.search ?? null;
  const live = (table?.columns ?? []).filter((column) => !column.archived);
  const groupBy =
    view?.config.group_by ?? live.find((column) => column.type === "single_select")?.id ?? null;
  const calendar = view?.kind === "calendar" ? (view.config.calendar ?? null) : null;
  // A board needs a single-select to group by and a calendar its saved view;
  // without one the rows are still worth showing, as a list. A calendar reads its
  // view on the server, which cannot narrow it to the records linking here, so a
  // narrowed calendar is a list too rather than showing every record (Codex on #3959).
  const layout =
    (directive.layout === "board" && !groupBy) ||
    (directive.layout === "calendar" && (!calendar || linked.length > 0))
      ? "list"
      : directive.layout;
  const query = { filters, sort, search, limit: directive.limit };
  const rows = useQuery({
    queryKey: qk.tables.records(directive.table, { block: query }),
    queryFn: () => queryRecords(directive.table, query),
    enabled: !!table && !awaitingView && !viewHidden && (layout === "table" || layout === "list"),
    refetchInterval: REFRESH_MS,
  });
  // A board's lanes and a calendar's range are their own queries, all under the
  // table's records: refresh them on the same beat as the list (Codex on #3959).
  const client = useQueryClient();
  const delegated = !!table && (layout === "board" || layout === "calendar");
  useEffect(() => {
    if (!delegated) return;
    const timer = window.setInterval(
      () => void client.invalidateQueries({ queryKey: qk.tables.recordsAll(directive.table) }),
      REFRESH_MS,
    );
    return () => window.clearInterval(timer);
  }, [client, delegated, directive.table]);

  if (isLoading || (table && directive.view && viewsLoading))
    return <div aria-busy="true" className="bg-muted/40 my-4 h-24 animate-pulse rounded-xl" />;
  if (unreadable(error)) return <DirectivePlaceholder />;
  if (error || !table)
    return (
      <p role="alert" className="text-destructive my-4 text-sm">
        {getErrorMessage(error, tErrors)}
      </p>
    );
  if (viewHidden) return <DirectivePlaceholder view />;
  if (awaitingView)
    return (
      <div role="alert" className="my-4 flex items-center gap-3 text-sm">
        <span className="text-destructive">{getErrorMessage(viewsError, tErrors)}</span>
        <Button variant="outline" size="sm" onClick={() => void refetchViews()}>
          {tc("retry")}
        </Button>
      </div>
    );

  const open = (record: RecordRead) => router.push(ROUTES.TABLE_RECORD(table.id, record.id));
  const tableHref = view
    ? `${ROUTES.TABLE_DETAIL(table.id)}?viewId=${view.id}`
    : ROUTES.TABLE_DETAIL(table.id);
  const records = rows.data?.items ?? [];
  return (
    <BlockFrame
      title={view ? `${table.name} · ${view.name}` : table.name}
      href={tableHref}
      icon={table.icon}
    >
      {rows.error && !unreadable(rows.error) ? (
        <p role="alert" className="text-destructive px-3 py-4 text-sm">
          {getErrorMessage(rows.error, tErrors)}
        </p>
      ) : layout === "board" && groupBy ? (
        <div className="max-h-[28rem] overflow-auto p-2">
          <TableKanbanView
            tableId={table.id}
            columns={table.columns}
            groupByColumnId={groupBy}
            baseFilters={filters}
            search={search}
            sort={sort}
            // The saved view's sprint, swimlanes, lane limits and sums, as opening it shows.
            kanban={view?.config.kanban ?? null}
            viewId={view?.id ?? null}
            onOpenRecord={open}
            canEdit={false}
          />
        </div>
      ) : layout === "calendar" && view && calendar ? (
        <div className="p-2">
          <TableCalendarView
            tableId={table.id}
            viewId={view.id}
            columns={live}
            config={{ ...calendar, mode: mode ?? calendar.mode }}
            canEdit={false}
            onModeChange={setMode}
            onOpenRecord={open}
          />
        </div>
      ) : layout === "list" ? (
        <TableListView
          columns={live}
          records={records}
          isLoading={rows.isLoading}
          onOpenRecord={open}
        />
      ) : (
        <CompactTable
          columns={live.filter((column) => column.type !== "rich_text").slice(0, SHOWN_COLUMNS + 1)}
          records={records}
          onOpen={open}
        />
      )}
      {rows.data?.has_more && (
        <p className="text-muted-foreground border-t px-3 py-2 text-xs">
          {t("firstRows", { count: records.length })}
        </p>
      )}
    </BlockFrame>
  );
}
