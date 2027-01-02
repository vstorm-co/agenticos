"use client";

import { useEffect, type HTMLAttributes } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { Button, Skeleton } from "@/components/ui";
import type { AgentPresence } from "@/lib/agent-presence-api";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { queryRecords } from "@/lib/tables-api";
import { useTablePrincipals } from "@/hooks/use-table-principals";
import { useTableViewStore } from "@/stores";
import type { CellValue, ColumnDef, RecordFilter, RecordRead, RecordSort } from "@/types/tables";
import { KanbanCard, LaneCount, LaneSum, type MoveTarget } from "./kanban-card";
import { OptionChip, selectChips } from "./option-chip";

/** Records a board with rows reads in one go: every lane and row is counted from them. */
export const MAX_SWIMLANE_RECORDS = 500;
const PAGE = 100;
const NONE = "__none__";
/** Where a record holding an archived option shows: seen, never dropped into. */
const ARCHIVED = "__archived__";
const SEPARATOR = "\u001f";

/** The drop key of one cell: a lane's option and a row's value, `null` for "no value". */
export function cellKey(lane: string | null, row: string | null): string {
  return `${lane ?? NONE}${SEPARATOR}${row ?? NONE}`;
}

/** A cell's key read back as its lane and row. */
export function parseCellKey(key: string): { lane: string | null; row: string | null } {
  const [lane = NONE, row = NONE] = key.split(SEPARATOR);
  return { lane: lane === NONE ? null : lane, row: row === NONE ? null : row };
}

export interface BoardLane {
  /** A live option's id; `null` for "no value" and for the archived lane. */
  optionId: string | null;
  label: string;
  /** The read-only lane every archived option's records show in. */
  archived?: boolean;
}

function laneKey(lane: BoardLane): string | null {
  return lane.archived ? ARCHIVED : lane.optionId;
}

/** A row's value: one choice, person or agent, the first a multi-value cell names. */
export function rowOf(record: RecordRead, swimColumn: ColumnDef): string | null {
  const value: CellValue | undefined = record.values[swimColumn.id];
  return typeof value === "string" ? value : null;
}

/** The rows a board splits into: each live option, or each person or agent the records name. */
function rowsOf(records: RecordRead[], swimColumn: ColumnDef): (string | null)[] {
  const named =
    swimColumn.type === "single_select"
      ? swimColumn.options.filter((option) => !option.archived).map((option) => option.id)
      : [];
  for (const record of records) {
    const row = rowOf(record, swimColumn);
    if (row !== null && !named.includes(row)) named.push(row);
  }
  return [...named, null];
}

/**
 * A kanban board split into rows by a second column: every lane of every row
 * is a drop target, and a card dropped in another row and lane moves on both
 * columns in one write.
 *
 * Its records are read in one go, up to `MAX_SWIMLANE_RECORDS`, so each row's
 * and lane's count and sum covers the whole board rather than a page of it.
 */
export function KanbanSwimlanes({
  tableId,
  groupColumn,
  swimColumn,
  lanes: offered,
  baseFilters,
  search,
  sort,
  titleColumn,
  properties,
  boolLabel,
  limits,
  sumColumn,
  cardProps,
  cellProps,
  pending,
  onOpenRecord,
  onMoveTo,
  onReload,
  onDiscard,
  canEdit,
  agentColumns,
  presence,
  noValueLabel,
}: {
  tableId: string;
  groupColumn: ColumnDef;
  swimColumn: ColumnDef;
  lanes: BoardLane[];
  baseFilters: RecordFilter[];
  search: string | null;
  sort: RecordSort;
  titleColumn: ColumnDef;
  properties: ColumnDef[];
  boolLabel: (value: boolean) => string;
  limits: Record<string, number>;
  sumColumn: ColumnDef | null;
  cardProps: (record: RecordRead) => HTMLAttributes<HTMLDivElement>;
  cellProps: (key: string) => HTMLAttributes<HTMLDivElement>;
  /** Moves on their way to the server: where each record shows until they land. */
  pending: ReadonlyMap<string, Record<string, CellValue>>;
  onOpenRecord: (record: RecordRead) => void;
  onMoveTo: (record: RecordRead, key: string) => void;
  onReload: (recordId: string) => void;
  onDiscard: (recordId: string) => void;
  canEdit: boolean;
  agentColumns: ColumnDef[];
  presence: ReadonlyMap<string, AgentPresence>;
  noValueLabel: string;
}) {
  const t = useTranslations("tables.kanban");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const query = { filters: baseFilters, search, sort, limit: PAGE };
  const {
    data,
    isLoading,
    error,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
  } = useInfiniteQuery({
    queryKey: qk.tables.recordsInfinite(tableId, query),
    queryFn: ({ pageParam }) => queryRecords(tableId, { ...query, skip: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.has_more && last.skip + PAGE < MAX_SWIMLANE_RECORDS ? last.skip + PAGE : undefined,
  });
  const loaded = data?.pages.length ?? 0;
  // A page that failed stops the walk: the board says what it holds and offers
  // the rest again, rather than asking for it after every exhausted retry.
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && !isFetchNextPageError) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage, loaded]);
  const deleting = useTableViewStore((state) => state.deleting);
  const conflicts = useTableViewStore((state) => state.conflicts);
  const records = (data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((record) => !deleting[record.id])
    .map((record) => {
      const moved = pending.get(record.id);
      return moved ? { ...record, values: { ...record.values, ...moved } } : record;
    });
  // Until the walk ends, and for good once it stops short, every count is only a floor.
  const incomplete = data?.pages.at(-1)?.has_more === true;
  const truncated = incomplete && !hasNextPage;
  const archivedIds = new Set(
    groupColumn.options.filter((option) => option.archived).map((option) => option.id),
  );
  const laneOf = (record: RecordRead) => {
    const value = record.values[groupColumn.id];
    if (typeof value !== "string") return null;
    return archivedIds.has(value) ? ARCHIVED : value;
  };
  // The archived lane shows only while a record is in it, as the board without rows does.
  const lanes = offered.filter(
    (lane) => !lane.archived || records.some((record) => laneOf(record) === ARCHIVED),
  );
  const rows = rowsOf(records, swimColumn);
  // An archived option's row stays while a record holds it, but nothing new may
  // be moved into it: the server refuses an archived option on a write.
  const closedRows = new Set(
    swimColumn.type === "single_select"
      ? swimColumn.options.filter((option) => option.archived).map((option) => option.id)
      : [],
  );
  const { items: principals } = useTablePrincipals(
    swimColumn.type === "agent" ? "agent" : "user",
    swimColumn.type !== "single_select",
  );
  const rowLabel = (row: string) =>
    swimColumn.type === "single_select"
      ? (swimColumn.options.find((option) => option.id === row)?.label ?? row)
      : (principals.find((item) => item.id === row)?.name ?? row);
  const moveTargets = (record: RecordRead): MoveTarget[] =>
    rows
      .filter((row) => row === null || !closedRows.has(row) || row === rowOf(record, swimColumn))
      .flatMap((row) =>
        lanes
          .filter(
            (lane) =>
              !lane.archived &&
              (lane.optionId !== laneOf(record) || row !== rowOf(record, swimColumn)),
          )
          .map((lane) => ({
            key: cellKey(lane.optionId, row),
            label: t("moveToCell", {
              lane: lane.label,
              row: row === null ? noValueLabel : rowLabel(row),
            }),
          })),
      );

  if (isLoading) return <Skeleton className="m-4 h-40 w-[calc(100%-2rem)]" />;
  if (error && records.length === 0) {
    return (
      <div className="space-y-2 p-4">
        <p role="alert" className="text-destructive-ink text-sm">
          {getErrorMessage(error, tErrors)}
        </p>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>
          {tc("retry")}
        </Button>
      </div>
    );
  }

  return (
    <div data-kanban-board className="min-h-0 flex-1 overflow-auto p-4">
      <div
        className="grid gap-x-4 gap-y-2"
        // i18n-exempt: a CSS grid template, not copy
        style={{ gridTemplateColumns: `repeat(${lanes.length}, minmax(18rem, 20rem))` }}
      >
        {lanes.map((lane) => {
          const inLane = records.filter((record) => laneOf(record) === laneKey(lane));
          return (
            <div
              key={laneKey(lane) ?? NONE}
              className="bg-background sticky top-0 z-10 flex items-center justify-between gap-3 px-1 py-1.5"
              data-kanban-lane-header
            >
              {lane.optionId !== null && !lane.archived ? (
                <OptionChip column={groupColumn} optionId={lane.optionId} />
              ) : (
                <span className="text-muted-foreground text-xs font-medium">{lane.label}</span>
              )}
              <span className="flex items-center gap-2">
                {sumColumn && <LaneSum records={inLane} column={sumColumn} partial={incomplete} />}
                <LaneCount
                  count={inLane.length}
                  partial={incomplete}
                  limit={
                    lane.optionId === null || lane.archived ? undefined : limits[lane.optionId]
                  }
                />
              </span>
            </div>
          );
        })}
        {rows.map((row) => {
          const inRow = records.filter((record) => rowOf(record, swimColumn) === row);
          return (
            <section
              key={row ?? NONE}
              className="contents"
              aria-label={row === null ? noValueLabel : rowLabel(row)}
              data-kanban-row={row ?? NONE}
            >
              <div className="border-border/60 col-span-full flex items-center gap-3 border-t px-1 pt-3">
                <span className="min-w-0 text-sm font-medium">
                  {row === null ? (
                    <span className="text-muted-foreground">{noValueLabel}</span>
                  ) : (
                    (selectChips(swimColumn, row) ?? row)
                  )}
                </span>
                <LaneCount count={inRow.length} partial={incomplete} />
                {sumColumn && <LaneSum records={inRow} column={sumColumn} partial={incomplete} />}
              </div>
              {lanes.map((lane) => {
                const key = cellKey(laneKey(lane), row);
                const cell = inRow.filter((record) => laneOf(record) === laneKey(lane));
                return (
                  <div
                    key={key}
                    className="bg-foreground/[0.025] data-[drag-over=true]:bg-accent/70 data-[drag-over=true]:ring-ring/40 min-h-20 space-y-2.5 rounded-2xl p-3 transition-colors data-[drag-over=true]:ring-2 data-[drag-over=true]:ring-inset"
                    data-kanban-archived={lane.archived || undefined}
                    {...(lane.archived || (row !== null && closedRows.has(row))
                      ? {}
                      : cellProps(key))}
                  >
                    {cell.map((record) => (
                      <KanbanCard
                        key={record.id}
                        record={record}
                        titleColumn={titleColumn}
                        properties={properties}
                        boolLabel={boolLabel}
                        dragProps={
                          canEdit && !lane.archived ? cardProps(record) : { draggable: false }
                        }
                        onOpen={() => onOpenRecord(record)}
                        conflict={conflicts[record.id]?.[groupColumn.id] !== undefined}
                        onReload={() => onReload(record.id)}
                        onDiscard={() => onDiscard(record.id)}
                        moveTargets={moveTargets(record)}
                        onMoveTo={(target) => onMoveTo(record, target)}
                        canEdit={canEdit}
                        agentColumns={agentColumns}
                        presence={presence}
                      />
                    ))}
                  </div>
                );
              })}
            </section>
          );
        })}
      </div>
      {truncated && (
        <p className="text-muted-foreground mt-3 px-1 text-xs">
          {t("rowsTruncated", { count: MAX_SWIMLANE_RECORDS })}
        </p>
      )}
      {isFetchNextPageError && records.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2 px-1">
          <p role="alert" className="text-destructive-ink text-xs">
            {t("rowsPartial", { count: records.length })}
          </p>
          <Button variant="outline" size="sm" onClick={() => void fetchNextPage()}>
            {tc("retry")}
          </Button>
        </div>
      )}
    </div>
  );
}
