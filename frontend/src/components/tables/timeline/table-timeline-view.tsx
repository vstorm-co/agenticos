"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronRight } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { ErrorState } from "@/components/states";
import type { WorkingQuery } from "@/lib/table-views-api";
import { useTableTimeline } from "@/hooks/use-table-timeline";
import { getErrorMessage } from "@/lib/api-error";
import { dayKey, fromDayKey, shiftCell, type DateKind } from "@/lib/calendar-dates";
import {
  TIMELINE_SCALES,
  dayOffset,
  headerCells,
  headerTicks,
  stepTimeline,
  timelineWindow,
} from "@/lib/timeline-scale";
import { cn, formatDate } from "@/lib/utils";
import type {
  CellValue,
  ColumnDef,
  RecordRead,
  TimelineConfig,
  TimelineItem,
  TimelineScale,
} from "@/types/tables";

import { DatedConflictAlert, useDatedWrite, type DatedRecord } from "../dated-write";
import { selectChips } from "../option-chip";
import { PrincipalBadges } from "../principal-cell";
import { TimelineBar, type BarEdit } from "./timeline-bar";
import {
  ROW_HEIGHT,
  dependencyArrows,
  groupItems,
  place,
  earlier,
  type Placed,
} from "./timeline-layout";
import { TimelineToolbar } from "./timeline-toolbar";

/** The width of the rows' names on the left. */
const SIDE = 256;
/** One of the header's two rows: the periods, and the days or weeks under them. */
const BAND = 26;

interface Moved extends DatedRecord {
  record: RecordRead;
}

type Row =
  | { kind: "group"; key: string; label: string; count: number; collapsed: boolean }
  | { kind: "item"; key: string; placed: Placed };

/**
 * A table's records as bars over weeks, months or quarters, by a start and an end
 * column, in groups, with what blocks what drawn as arrows. Dragging a bar or one
 * of its edges writes its dates through the ordinary record update; nothing moves
 * any other bar. Records with no end are listed under the rows, with no bar.
 */
export function TableTimelineView({
  tableId,
  viewId,
  columns,
  config,
  canEdit,
  onScaleChange,
  onOpenRecord,
  working,
}: {
  tableId: string;
  viewId: string;
  columns: ColumnDef[];
  config: TimelineConfig;
  canEdit: boolean;
  onScaleChange: (scale: TimelineScale) => void;
  onOpenRecord: (record: RecordRead) => void;
  /** The filters and search on screen, read in place of the view's saved ones. */
  working?: WorkingQuery;
}) {
  const t = useTranslations("tables.timeline");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const [anchor, setAnchor] = useState(() => new Date());
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const scroller = useRef<HTMLDivElement>(null);
  const window = useMemo(() => timelineWindow(config.scale, anchor), [config.scale, anchor]);
  const { dayWidth, unit } = TIMELINE_SCALES[config.scale];
  const timeline = useTableTimeline(tableId, viewId, window, working);
  const { conflict, write, dismiss, fetchRecord } = useDatedWrite<Moved>(tableId);
  // Dates written but not yet read back, by record: a second arrow press before the
  // first write settles moves on from them, not from the record still drawn.
  const unsettled = useRef(
    new Map<string, { values: Record<string, CellValue>; writes: number }>(),
  );
  const startColumn = columns.find((column) => column.id === config.start_field);
  const endName = columns.find((column) => column.id === config.end_field)?.label ?? "";
  const statusColumn = columns.find((column) => column.id === config.status_field);
  const ownerColumn = columns.find((column) => column.id === config.owner_field);
  const kind: DateKind = startColumn?.type === "date" ? "date" : "datetime";
  const data = timeline.data;
  const width = window.count * dayWidth;
  const today = dayOffset(window, dayKey(new Date()));
  const ticks = useMemo(
    () => headerTicks(config.scale, window, locale),
    [config.scale, window, locale],
  );

  const { rows, placedById } = useMemo(() => {
    const placedById = new Map<string, Placed>();
    const rows: Row[] = [];
    // A new End is shown at once while the rows answering it are still read: rows
    // with no value there are the previous answer's, kept until the new one lands.
    const placeable = (data?.items ?? []).filter(
      (item) => typeof item.record.values[config.end_field] === "string",
    );
    for (const group of groupItems(placeable, config, columns)) {
      const shut = collapsed.has(group.key);
      if (group.label !== null)
        rows.push({
          kind: "group",
          key: group.key,
          label: group.label || t("noGroup", { column: group.column }),
          count: group.items.length,
          collapsed: shut,
        });
      if (shut) continue;
      for (const item of group.items) {
        const placed = place(item, config, columns, kind, window, dayWidth);
        placedById.set(item.record.id, placed);
        rows.push({ kind: "item", key: item.record.id, placed });
      }
    }
    return { rows, placedById };
  }, [data, config, columns, collapsed, kind, window, dayWidth, t]);
  const { arrows, early } = useMemo(() => {
    const index = new Map<string, number>();
    rows.forEach((row, at) => {
      if (row.kind === "item") index.set(row.key, at);
    });
    return dependencyArrows(placedById, index, config, kind);
  }, [rows, placedById, config, kind]);

  // A new window - stepped, rescaled or Today pressed - opens on today when it holds it.
  useEffect(() => {
    const element = scroller.current as HTMLDivElement;
    const at = dayOffset(window, dayKey(new Date()));
    if (at >= 0 && at < window.count)
      element.scrollLeft = Math.max(0, at * dayWidth - element.clientWidth / 3);
  }, [window, dayWidth]);

  if (timeline.error && !data)
    return <ErrorState cta={{ label: t("retry"), onClick: () => void timeline.refetch() }} />;

  const open = (record: RecordRead) =>
    fetchRecord(record.id).then(onOpenRecord, (error: unknown) =>
      toast.error(getErrorMessage(error, tErrors)),
    );
  const edit = (placed: Placed, change: BarEdit, days: number) => {
    const record = placed.item.record;
    const sent = unsettled.current.get(record.id);
    const current = { ...record.values, ...sent?.values };
    const start = current[config.start_field];
    const end = current[config.end_field] as string;
    const nextStart =
      change !== "end" && typeof start === "string" ? shiftCell(start, days, kind) : start;
    const nextEnd = change !== "start" ? shiftCell(end, days, kind) : end;
    // An end never moves before its start, nor a start past its end - compared as the
    // values written, since a day apart on screen can be hours apart in time.
    if (typeof nextStart === "string" && earlier(nextEnd, nextStart, kind)) return;
    const values: Record<string, CellValue> = {};
    if (nextStart !== start) values[config.start_field] = nextStart as string;
    if (nextEnd !== end) values[config.end_field] = nextEnd;
    unsettled.current.set(record.id, {
      values: { ...sent?.values, ...values },
      writes: (sent?.writes ?? 0) + 1,
    });
    void write(
      { id: record.id, revision: record.revision, title: placed.item.title, record },
      values,
    ).then(() => {
      const left = unsettled.current.get(record.id);
      if (left && left.writes > 1) left.writes -= 1;
      else unsettled.current.delete(record.id);
    });
  };
  const label = (item: TimelineItem) => {
    const start = item.record.values[config.start_field];
    const end = item.record.values[config.end_field] as string;
    const title = item.title || t("untitled");
    // A date names a day, so it is shown as that day wherever the viewer is.
    const shown = (value: string) =>
      formatDate(kind === "date" ? fromDayKey(value.slice(0, 10)) : value, locale);
    return typeof start === "string"
      ? t("barLabel", { title, start: shown(start), end: shown(end) })
      : t("markerLabel", { title, end: shown(end) });
  };
  const toggle = (key: string) =>
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const lines = [...placedById.values()].filter((placed) => placed.line);

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-table-timeline>
      <TimelineToolbar
        scale={config.scale}
        window={window}
        onScale={onScaleChange}
        onStep={(step) => setAnchor((current) => stepTimeline(config.scale, current, step))}
        onToday={() => setAnchor(new Date())}
      />
      {data?.capped && (
        <p className="text-muted-foreground border-b px-3 py-1.5 text-xs sm:px-5">{t("capped")}</p>
      )}
      {conflict && (
        <DatedConflictAlert
          conflict={conflict}
          column={startColumn}
          untitled={t("untitled")}
          onWrite={write}
          onDismiss={dismiss}
        />
      )}
      <div ref={scroller} className="relative min-h-0 flex-1 overflow-auto" data-timeline-scroll>
        <div style={{ width: SIDE + width }}>
          <div
            className="bg-background sticky top-0 z-20 flex border-b"
            style={{ height: BAND * 2 }}
          >
            <div
              className="bg-background sticky left-0 z-10 shrink-0 border-r"
              style={{ width: SIDE }}
            />
            <div className="relative" style={{ width }}>
              {headerCells(config.scale, window, locale).map((cell) => (
                <div
                  key={cell.key}
                  className="text-foreground absolute top-0 truncate border-l px-2 text-xs font-medium"
                  style={{
                    left: cell.offset * dayWidth,
                    width: cell.length * dayWidth,
                    height: BAND,
                    lineHeight: `${BAND}px`,
                  }}
                >
                  {cell.label}
                </div>
              ))}
              {ticks.map((tick) => {
                const isToday = today >= tick.offset && today < tick.offset + tick.length;
                return (
                  <div
                    key={tick.key}
                    data-timeline-tick={tick.key}
                    className={cn(
                      "text-muted-foreground absolute flex items-center text-[11px] tabular-nums",
                      config.scale === "week" ? "justify-center" : "border-l pl-1.5",
                    )}
                    style={{
                      top: BAND,
                      left: tick.offset * dayWidth,
                      width: tick.length * dayWidth,
                      height: BAND,
                    }}
                  >
                    <span
                      className={cn(
                        config.scale === "week" &&
                          isToday &&
                          "bg-foreground text-background rounded-full px-1.5 font-medium",
                      )}
                    >
                      {tick.label}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
          <div className="relative">
            <div
              aria-hidden
              className="pointer-events-none absolute inset-y-0"
              style={{ left: SIDE, width }}
            >
              {/* The scale's grid down the bars, weekends shaded on the week scale. */}
              {ticks.map((tick) =>
                tick.weekend ? (
                  <div
                    key={tick.key}
                    className="bg-muted/40 absolute inset-y-0"
                    style={{ left: tick.offset * dayWidth, width: tick.length * dayWidth }}
                  />
                ) : (
                  config.scale !== "week" && (
                    <div
                      key={tick.key}
                      className="border-border/50 absolute inset-y-0 border-l"
                      style={{ left: tick.offset * dayWidth }}
                    />
                  )
                ),
              )}
            </div>
            {rows.length === 0 && (
              <p
                className="text-muted-foreground sticky left-0 px-5 py-10 text-sm"
                style={{ width: SIDE + 240 }}
              >
                {t("empty")}
              </p>
            )}
            {rows.map((row) =>
              row.kind === "group" ? (
                <div
                  key={`group:${row.key}`}
                  className="bg-muted/40 flex border-b"
                  style={{ height: ROW_HEIGHT }}
                >
                  <button
                    type="button"
                    aria-expanded={!row.collapsed}
                    onClick={() => toggle(row.key)}
                    className="bg-muted/40 sticky left-0 z-10 flex shrink-0 items-center gap-1.5 border-r px-3 text-left text-xs font-medium"
                    style={{ width: SIDE }}
                  >
                    {row.collapsed ? (
                      <ChevronRight className="size-3.5" aria-hidden />
                    ) : (
                      <ChevronDown className="size-3.5" aria-hidden />
                    )}
                    <span className="truncate">{row.label}</span>
                    <span className="text-muted-foreground ml-auto tabular-nums">{row.count}</span>
                  </button>
                </div>
              ) : (
                <div
                  key={row.key}
                  className="flex border-b"
                  style={{ height: ROW_HEIGHT }}
                  data-timeline-row={row.key}
                >
                  <div
                    className="bg-background sticky left-0 z-10 flex shrink-0 items-center gap-2 border-r px-3 text-xs"
                    style={{ width: SIDE }}
                  >
                    {early.has(row.key) && (
                      <AlertTriangle
                        className="text-destructive size-3.5 shrink-0"
                        role="img"
                        aria-label={t("startsEarly", {
                          title: early.get(row.key) || t("untitled"),
                        })}
                      />
                    )}
                    <button
                      type="button"
                      className="min-w-0 flex-1 truncate text-left hover:underline"
                      onClick={() => void open(row.placed.item.record)}
                    >
                      {row.placed.item.title || t("untitled")}
                    </button>
                    {ownerColumn && (
                      <PrincipalBadges
                        value={row.placed.item.record.values[ownerColumn.id] ?? null}
                        kind={ownerColumn.type.endsWith("agent") ? "agent" : "user"}
                      />
                    )}
                    {statusColumn &&
                      selectChips(statusColumn, row.placed.item.record.values[statusColumn.id])}
                  </div>
                  <div className="relative" style={{ width }}>
                    <TimelineBar
                      placed={row.placed}
                      dayWidth={dayWidth}
                      unit={unit}
                      canEdit={canEdit}
                      label={label(row.placed.item)}
                      onEdit={edit}
                      onOpen={(placed) => void open(placed.item.record)}
                    />
                  </div>
                </div>
              ),
            )}
            <div
              aria-hidden
              className="pointer-events-none absolute inset-y-0"
              style={{ left: SIDE, width }}
            >
              {today >= 0 && today < window.count && (
                <div
                  data-timeline-today
                  className="bg-destructive absolute inset-y-0 w-px"
                  style={{ left: (today + 0.5) * dayWidth }}
                >
                  <span className="bg-destructive absolute -top-1 -left-[3px] size-[7px] rounded-full" />
                </div>
              )}
              {lines.map((placed) => (
                <div
                  key={placed.item.record.id}
                  data-timeline-line
                  className="border-foreground/40 absolute inset-y-0 border-l border-dashed"
                  style={{ left: placed.left }}
                />
              ))}
              <svg
                className="absolute inset-0 overflow-visible"
                width={width}
                height={rows.length * ROW_HEIGHT}
              >
                <defs>
                  <marker
                    id={`timeline-arrow-${viewId}`}
                    viewBox="0 0 6 6"
                    refX="5"
                    refY="3"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto"
                  >
                    <path d="M0,0 L6,3 L0,6 z" fill="currentColor" />
                  </marker>
                </defs>
                {arrows.map((arrow) => (
                  <path
                    key={arrow.key}
                    data-timeline-arrow={arrow.violated ? "violated" : "kept"}
                    d={`M${arrow.from.x},${arrow.from.y} h6 V${arrow.to.y} H${arrow.to.x}`}
                    fill="none"
                    strokeWidth={1.25}
                    markerEnd={`url(#timeline-arrow-${viewId})`}
                    className={cn(
                      arrow.violated
                        ? "text-destructive stroke-destructive"
                        : "text-muted-foreground stroke-muted-foreground",
                    )}
                  />
                ))}
              </svg>
            </div>
          </div>
          {data && data.unscheduled_total > 0 && (
            <div className="sticky left-0 border-t" style={{ width: SIDE + Math.min(width, 480) }}>
              <p className="text-muted-foreground px-3 pt-3 pb-1 text-xs font-medium">
                {t("unscheduled", {
                  count: data.unscheduled_total,
                  column: endName,
                })}
              </p>
              <ul>
                {data.unscheduled.map((item) => (
                  <li key={item.record.id} className="flex items-baseline gap-2 px-3 py-1 text-xs">
                    <button
                      type="button"
                      className="truncate text-left hover:underline"
                      onClick={() => void open(item.record)}
                    >
                      {item.title || t("untitled")}
                    </button>
                    <span className="text-muted-foreground shrink-0">
                      {t("unscheduledHint", { column: endName })}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
