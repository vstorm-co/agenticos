"use client";

import { cn } from "@/lib/utils";
import { KANBAN_GRID, KANBAN_LANE, KANBAN_HEADER } from "./table-layout";
import { useTableDisplay } from "./table-display-context";

import { useState, type HTMLAttributes } from "react";
import { createPortal } from "react-dom";
import { LayoutGroup, MotionConfig, useReducedMotion } from "motion/react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button, Skeleton } from "@/components/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { qk } from "@/lib/query-keys";
import { queryRecords } from "@/lib/tables-api";
import { isRecordGone, isRevisionConflict, useRecordMutation } from "@/hooks/use-record-mutation";
import { getErrorMessage } from "@/lib/api-error";
import { recordCellText } from "@/lib/format-cell-value";
import type { AgentPresence } from "@/lib/agent-presence-api";
import { useTableSprint } from "@/hooks/use-table-sprint";
import { useTableViewStore } from "@/stores";
import type { RecordConflict } from "@/stores/table-view-store";
import {
  KANBAN_CARD,
  KanbanCard,
  KanbanFields,
  cardHeading,
  LaneCount,
  LaneSum,
  useAgentsAtWork,
  type MoveTarget,
} from "./kanban-card";
import { OptionChip } from "./option-chip";
import { SprintHeader } from "./sprint-header";
import { KanbanSwimlanes, parseCellKey, rowOf } from "./table-kanban-swimlanes";
import { useKanbanDrag } from "./use-kanban-drag";
import type {
  CellValue,
  ColumnDef,
  KanbanConfig,
  OptionDef,
  RecordFilter,
  RecordRead,
  RecordSort,
} from "@/types/tables";

const LANE_PAGE_SIZE = 25;
const NONE = "__none__";
type PendingMove = { record: RecordRead; values: Record<string, CellValue> };

interface Lane {
  /** `null` for the "no value" lane; a live option's id for a normal lane. */
  optionId: string | null;
  label: string;
  /** The read-only catch-all lane a record holding an archived option lands in. */
  archived?: boolean;
}

function laneFilter(groupBy: string, lane: Lane, archivedOptionIds: string[]): RecordFilter | null {
  if (lane.archived) {
    return archivedOptionIds.length > 0
      ? { column_id: groupBy, op: "in", value: archivedOptionIds }
      : null; // No archived options exist - the lane below skips fetching entirely.
  }
  return lane.optionId === null
    ? { column_id: groupBy, op: "is_null", value: true }
    : { column_id: groupBy, op: "eq", value: lane.optionId };
}

function KanbanLane({
  groupColumn,
  tableId,
  lane,
  baseFilters,
  search,
  groupBy,
  sort,
  archivedOptionIds,
  titleColumn,
  properties,
  boolLabel,
  cardProps,
  laneDropProps,
  pendingMoves,
  onOpenRecord,
  moveTargets,
  onMoveTo,
  onReload,
  onDiscard,
  canEdit,
  limit,
  sumColumn,
  agentColumns,
  presence,
}: {
  groupColumn: ColumnDef;
  tableId: string;
  lane: Lane;
  baseFilters: RecordFilter[];
  search: string | null;
  groupBy: string;
  sort: RecordSort;
  archivedOptionIds: string[];
  titleColumn: ColumnDef;
  properties: ColumnDef[];
  boolLabel: (value: boolean) => string;
  cardProps: (record: RecordRead) => HTMLAttributes<HTMLDivElement>;
  laneDropProps: HTMLAttributes<HTMLDivElement>;
  pendingMoves: ReadonlyMap<string, PendingMove>;
  onOpenRecord: (record: RecordRead) => void;
  moveTargets: MoveTarget[];
  onMoveTo: (record: RecordRead, key: string) => void;
  onReload: (recordId: string) => void;
  onDiscard: (recordId: string) => void;
  canEdit: boolean;
  /** How many records the lane holds before it is marked, when the view sets one. */
  limit?: number;
  sumColumn: ColumnDef | null;
  agentColumns: ColumnDef[];
  presence: ReadonlyMap<string, AgentPresence>;
}) {
  const filter = laneFilter(groupBy, lane, archivedOptionIds);
  const skipLane = lane.archived === true && filter === null;
  const filters = filter ? [...baseFilters, filter] : baseFilters;
  const query = { filters, search, sort, limit: LANE_PAGE_SIZE };
  const { data, isLoading, error, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useInfiniteQuery({
      queryKey: qk.tables.recordsInfinite(tableId, query),
      queryFn: ({ pageParam }) => queryRecords(tableId, { ...query, skip: pageParam }),
      enabled: !skipLane,
      initialPageParam: 0,
      getNextPageParam: (last) =>
        last.has_more && last.skip + LANE_PAGE_SIZE <= 10_000
          ? last.skip + LANE_PAGE_SIZE
          : undefined,
    });
  const deleting = useTableViewStore((state) => state.deleting);
  const records = (data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((record) => !deleting[record.id] && !pendingMoves.has(record.id));
  for (const { record, values } of pendingMoves.values()) {
    if (!lane.archived && values[groupBy] === lane.optionId && !deleting[record.id])
      records.push({ ...record, values: { ...record.values, ...values } });
  }
  const truncated = data?.pages.at(-1)?.has_more && !hasNextPage;
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const t = useTranslations("tables.kanban");
  // The store keys conflicts by record and field, shared with the record
  // detail sheet. Only a conflict on *this* grouping column is the board's to
  // show or reload; one on any other field belongs to the sheet.
  const conflicts = useTableViewStore((state) => state.conflicts);
  const isGroupingConflict = (recordId: string) => conflicts[recordId]?.[groupBy] !== undefined;

  const noDrag = { draggable: false };

  return (
    <div
      className={cn(
        KANBAN_LANE,
        "data-[drag-over=true]:bg-accent/70 data-[drag-over=true]:ring-ring/40 transition-colors data-[drag-over=true]:ring-2 data-[drag-over=true]:ring-inset",
      )}
      {...laneDropProps}
    >
      <div className={KANBAN_HEADER}>
        {lane.optionId !== null && !lane.archived ? (
          <OptionChip column={groupColumn} optionId={lane.optionId} />
        ) : (
          <span className="text-muted-foreground text-xs font-medium">{lane.label}</span>
        )}
        <span className="flex items-center gap-2">
          {sumColumn && (
            <LaneSum
              records={records}
              column={sumColumn}
              partial={data?.pages.at(-1)?.has_more === true}
            />
          )}
          <LaneCount
            count={records.length}
            limit={lane.archived ? undefined : limit}
            more={data?.pages.at(-1)?.has_more === true}
          />
        </span>
      </div>
      <div className="min-h-24 grow space-y-2.5">
        {isLoading && records.length === 0 && <Skeleton className="h-16 w-full" />}
        {!isLoading && !error && records.length === 0 && (
          <p className="text-muted-foreground border-border/60 flex min-h-24 items-center justify-center rounded-xl border border-dashed px-3 text-xs">
            {t("empty")}
          </p>
        )}
        {records.map((record) => (
          <KanbanCard
            key={record.id}
            record={record}
            titleColumn={titleColumn}
            properties={properties}
            boolLabel={boolLabel}
            dragProps={canEdit && !lane.archived ? cardProps(record) : noDrag}
            onOpen={() => onOpenRecord(record)}
            conflict={isGroupingConflict(record.id)}
            onReload={() => onReload(record.id)}
            onDiscard={() => onDiscard(record.id)}
            moveTargets={moveTargets.filter(
              (target) => target.key !== (lane.optionId ?? NONE) || lane.archived,
            )}
            onMoveTo={(target) => onMoveTo(record, target)}
            canEdit={canEdit}
            agentColumns={agentColumns}
            presence={presence}
          />
        ))}
      </div>
      {error && (
        <p role="alert" className="text-destructive px-1 text-xs">
          {getErrorMessage(error, tErrors)}
        </p>
      )}
      {error && (
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void (data ? fetchNextPage() : refetch());
          }}
        >
          {tc("retry")}
        </Button>
      )}
      {!error && hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          disabled={isFetchingNextPage}
          onClick={() => {
            void fetchNextPage();
          }}
        >
          {isFetchingNextPage ? tc("loading") : t("loadMore")}
        </Button>
      )}
      {truncated && <p className="text-muted-foreground px-1 text-xs">{t("moreAvailable")}</p>}
    </div>
  );
}

/**
 * The kanban view: one lane per live `single_select` option of `groupBy`, a
 * "no value" lane, and a read-only "Archived" catch-all a record holding an
 * archived option still shows up in - unreachable by drag (dropping there is
 * refused client-side, mirroring the server's own "archived column write
 * refused" rule) but visible, so an archived-option record never simply
 * vanishes from the board.
 *
 * A view's `kanban` block adds to any board: rows by a second column, with
 * every lane of every row a drop target, a limit per lane marked once it is
 * passed, and a number column summed per lane and row. A move writes every
 * column it changes in one update against the record's revision.
 */
export function TableKanbanView({
  tableId,
  columns,
  shownColumns,
  groupByColumnId,
  kanban = null,
  viewId = null,
  baseFilters,
  search = null,
  sort,
  onOpenRecord,
  canEdit,
}: {
  tableId: string;
  columns: ColumnDef[];
  /**
   * The columns the screen shows - its hidden ones left out - whose values a
   * card lists under its title. Every live column when absent.
   */
  shownColumns?: ColumnDef[];
  groupByColumnId: string;
  /** The view's rows, lane limits and sum; lanes only when absent. */
  kanban?: KanbanConfig | null;
  /** The saved view shown, which a board run in sprints reads its sprint through. */
  viewId?: string | null;
  baseFilters: RecordFilter[];
  /** The search box's text, narrowing every lane alike. */
  search?: string | null;
  sort: RecordSort;
  onOpenRecord: (record: RecordRead) => void;
  /** No drag, no "Move to" menu, for a caller who cannot write to this table. */
  canEdit: boolean;
}) {
  const t = useTranslations("tables.kanban");
  const tCells = useTranslations("tables.cells");
  const tErrors = useTranslations("errors");
  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  const groupByColumn = columns.find((column) => column.id === groupByColumnId);
  const live = columns.filter((column) => !column.archived);
  const swimColumn =
    live.find(
      (column) =>
        column.id === kanban?.swimlane_by &&
        column.id !== groupByColumnId &&
        (column.type === "single_select" || column.type === "user" || column.type === "agent"),
    ) ?? null;
  const sumColumn =
    live.find(
      (column) =>
        column.id === kanban?.card_sum_field &&
        (column.type === "number" || column.type === "integer" || column.type === "rating"),
    ) ?? null;
  const limits = kanban?.column_limits ?? {};
  const agentColumns = live.filter(
    (column) => column.type === "agent" || column.type === "multi_agent",
  );
  const presence = useAgentsAtWork(agentColumns.length > 0);
  const sprintConfig = kanban?.sprint ?? null;
  const sprint = useTableSprint(tableId, viewId, sprintConfig !== null);
  const running = sprint.data?.sprint ?? null;
  // A board run in sprints shows the running one's records; with none running, all of them.
  const boardFilters: RecordFilter[] =
    sprintConfig && running
      ? [
          ...baseFilters,
          { column_id: sprintConfig.link_field, op: "contains", value: running.record_id },
        ]
      : baseFilters;
  // Until the running sprint is known the board reads nothing: a lookup that
  // failed has not shown that none runs, and the unfiltered records would pass
  // for the sprint's.
  const waitingForSprint = sprintConfig !== null && viewId !== null && sprint.data === undefined;
  const { commit, fetchRecord, invalidate } = useRecordMutation(tableId);
  const setConflict = useTableViewStore((state) => state.setConflict);
  const clearConflict = useTableViewStore((state) => state.clearConflict);
  const conflicts = useTableViewStore((state) => state.conflicts);

  const [pendingMoves, setPendingMoves] = useState<ReadonlyMap<string, PendingMove>>(new Map());
  const reducedMotion = useReducedMotion();
  const { cardProps, laneProps, draggingItem, position, preview, previewRef } =
    useKanbanDrag<RecordRead>((record, key) => moveTo(record, key ?? NONE));

  const laneOf = (record: RecordRead) => record.values[groupByColumnId] ?? null;

  /** What a move to `key` - a lane, or on a board with rows a cell - changes on `record`. */
  function changesFor(record: RecordRead, key: string): Record<string, CellValue> {
    const target = swimColumn ? parseCellKey(key) : { lane: key === NONE ? null : key, row: null };
    const values: Record<string, CellValue> = {};
    if (laneOf(record) !== target.lane) values[groupByColumnId] = target.lane;
    if (swimColumn && rowOf(record, swimColumn) !== target.row) values[swimColumn.id] = target.row;
    return values;
  }

  function moveTo(record: RecordRead, key: string) {
    moveRecord(record, changesFor(record, key));
  }

  function moveRecord(record: RecordRead, values: Record<string, CellValue>) {
    // A card dropped back where it was is not a move. Writing it anyway could
    // only fail - against a revision someone else has since advanced - with a
    // conflict banner for a move the user never made.
    if (Object.keys(values).length === 0) return;
    const pending = { record, values };
    setPendingMoves((current) => new Map(current).set(record.id, pending));
    const clearPending = () =>
      setPendingMoves((current) => {
        if (current.get(record.id) !== pending) return current;
        const next = new Map(current);
        next.delete(record.id);
        return next;
      });
    commit(record, values).then(
      () => {
        clearPending();
        clearConflict(record.id, groupByColumnId);
      },
      (error: unknown) => {
        clearPending();
        // Anything but a conflict was already toasted by `useRecordMutation`.
        if (isRevisionConflict(error)) {
          setConflict({ recordId: record.id, pendingValues: values, fieldId: groupByColumnId });
        }
      },
    );
  }

  /**
   * Refetches the record and retries the same move against its fresh revision.
   * Only ever wired to a card's "reload and reapply" button, which renders only
   * while the board holds a conflict on that record - set by nothing but
   * `moveRecord`'s own conflict handler, under the lanes' column.
   *
   * The conflict is cleared only once the retry has actually landed, so a
   * failed refetch or retry keeps the pending move. A failed refetch says why;
   * a record that is gone drops the move, since there is nothing left to move.
   * A record someone else already moved where this one was going needs no retry.
   */
  async function reloadAndReapply(recordId: string) {
    const pending = conflicts[recordId]?.[groupByColumnId] as RecordConflict;
    let fresh: RecordRead;
    try {
      fresh = await fetchRecord(recordId);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      if (isRecordGone(error)) discardConflict(recordId);
      return;
    }
    const remaining = Object.fromEntries(
      Object.entries(pending.pendingValues).filter(
        ([columnId, value]) => (fresh.values[columnId] ?? null) !== value,
      ),
    ) as Record<string, CellValue>;
    if (Object.keys(remaining).length === 0) discardConflict(recordId);
    else moveRecord(fresh, remaining);
  }

  /**
   * Drops the pending move and lets the record land wherever its current
   * server value actually places it. No optimistic move was ever applied
   * client-side, so the record already sits where its last-known state put
   * it; refetching every lane's records is what brings that back in line with
   * the row the conflict itself proved had changed server-side.
   */
  function discardConflict(recordId: string) {
    clearConflict(recordId, groupByColumnId);
    void invalidate();
  }

  if (!groupByColumn || groupByColumn.type !== "single_select") {
    return <p className="text-muted-foreground text-sm">{t("needsGroupingColumn")}</p>;
  }
  // `groupByColumn` was found in `columns`, so `columns` has at least one
  // element and this index is never out of range.
  const titleColumn = columns[0] as ColumnDef;
  const properties = (shownColumns ?? live).filter(
    (column) =>
      column.id !== titleColumn.id && column.id !== groupByColumnId && column.id !== swimColumn?.id,
  );

  const liveOptions: OptionDef[] = groupByColumn.options.filter((option) => !option.archived);
  const archivedOptionIds = groupByColumn.options
    .filter((option) => option.archived)
    .map((option) => option.id);

  const lanes: Lane[] = [
    ...liveOptions.map((option): Lane => ({ optionId: option.id, label: option.label })),
    { optionId: null, label: t("noValue") },
    { optionId: null, label: t("archivedLane"), archived: true },
  ];
  const moveTargets: MoveTarget[] = [
    ...liveOptions.map((option) => ({ key: option.id, label: option.label })),
    { key: NONE, label: t("noValue") },
  ];

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup>
        {sprintConfig && viewId && (
          <SprintHeader
            tableId={tableId}
            viewId={viewId}
            read={sprint.data}
            failed={sprint.isError && sprint.data === undefined}
            onRetry={() => void sprint.refetch()}
            canEdit={canEdit}
          />
        )}
        {waitingForSprint ? null : swimColumn ? (
          <KanbanSwimlanes
            tableId={tableId}
            groupColumn={groupByColumn}
            swimColumn={swimColumn}
            lanes={lanes}
            baseFilters={boardFilters}
            search={search}
            sort={sort}
            titleColumn={titleColumn}
            properties={properties}
            boolLabel={boolLabel}
            limits={limits}
            sumColumn={sumColumn}
            cardProps={cardProps}
            cellProps={(key) => laneProps(key, canEdit)}
            pending={new Map([...pendingMoves].map(([id, move]) => [id, move.values]))}
            onOpenRecord={onOpenRecord}
            onMoveTo={moveTo}
            onReload={(recordId) => void reloadAndReapply(recordId)}
            onDiscard={discardConflict}
            canEdit={canEdit}
            agentColumns={agentColumns}
            presence={presence}
            noValueLabel={t("noValue")}
          />
        ) : (
          // A single auto-sized grid row stretches every drop target to the tallest
          // stack of cards, even when it extends below the board viewport.
          <div data-kanban-board className={KANBAN_GRID}>
            {lanes.map((lane) => (
              <KanbanLane
                key={lane.archived ? "__archived__" : (lane.optionId ?? NONE)}
                groupColumn={groupByColumn}
                tableId={tableId}
                lane={lane}
                baseFilters={boardFilters}
                search={search}
                groupBy={groupByColumnId}
                sort={sort}
                archivedOptionIds={archivedOptionIds}
                titleColumn={titleColumn}
                properties={properties}
                boolLabel={boolLabel}
                cardProps={cardProps}
                laneDropProps={laneProps(lane.optionId, canEdit && lane.archived !== true)}
                pendingMoves={pendingMoves}
                onOpenRecord={onOpenRecord}
                moveTargets={moveTargets}
                onMoveTo={moveTo}
                onReload={(recordId) => void reloadAndReapply(recordId)}
                onDiscard={discardConflict}
                canEdit={canEdit}
                limit={lane.optionId === null ? undefined : limits[lane.optionId]}
                sumColumn={sumColumn}
                agentColumns={agentColumns}
                presence={presence}
              />
            ))}
          </div>
        )}
        {draggingItem !== null &&
          position !== null &&
          preview !== null &&
          createPortal(
            <div
              ref={previewRef}
              data-kanban-drag-preview
              aria-hidden
              inert
              className={cn(
                KANBAN_CARD,
                "ring-foreground/10 pointer-events-none fixed z-[100] shadow-2xl ring-1 will-change-transform",
              )}
              style={{
                left: position.x - preview.offsetX,
                top: position.y - preview.offsetY,
                width: preview.width,
                minHeight: preview.lifted ? undefined : preview.height,
                // The hook moves the card through --drag-x/--drag-y; lifted
                // with a tilt and a little scale, unless motion is reduced.
                transform: reducedMotion
                  ? "translate3d(var(--drag-x, 0), var(--drag-y, 0), 0)"
                  : "translate3d(var(--drag-x, 0), var(--drag-y, 0), 0) rotate(2deg) scale(1.03)",
              }}
            >
              <DragPreviewBody
                lifted={preview.lifted}
                record={draggingItem}
                titleColumn={titleColumn}
                properties={properties}
                boolLabel={boolLabel}
              />
            </div>,
            document.body,
          )}
      </LayoutGroup>
    </MotionConfig>
  );
}

/** The dragged card's face: the same key, headline and fields as the card. */
function DragPreviewBody({
  lifted,
  record,
  titleColumn,
  properties,
  boolLabel,
}: {
  record: RecordRead;
  titleColumn: ColumnDef;
  lifted?: boolean;
  properties: ColumnDef[];
  boolLabel: (value: boolean) => string;
}) {
  const locale = useLocale();
  const display = useTableDisplay();
  const heading = cardHeading(record, titleColumn, properties);
  if (lifted)
    return (
      <p className="line-clamp-2 leading-5 font-medium break-words">
        {recordCellText(heading.headline, record, boolLabel, locale, display)}
      </p>
    );
  return (
    <>
      <div>
        {heading.keyColumn && (
          <p className="text-muted-foreground mb-1 font-mono text-[11px] leading-4 tracking-wide">
            {recordCellText(heading.keyColumn, record, boolLabel, locale, display)}
          </p>
        )}
        <p className="leading-5 font-medium break-words">
          {recordCellText(heading.headline, record, boolLabel, locale, display)}
        </p>
      </div>
      <KanbanFields record={record} properties={heading.rest} boolLabel={boolLabel} />
    </>
  );
}
