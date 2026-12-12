"use client";

import { useEffect, useMemo, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ErrorState } from "@/components/states";
import { useConsoleRouter } from "@/hooks/use-console-router";
import type { WorkingQuery } from "@/lib/table-views-api";
import { useTableCalendar } from "@/hooks/use-table-calendar";
import { getErrorMessage } from "@/lib/api-error";
import {
  cellDay,
  cellForDay,
  coveredDays,
  daysBetween,
  shiftCell,
  stepAnchor,
  timeOf,
  visibleDays,
  type DateKind,
} from "@/lib/calendar-dates";
import { ROUTES } from "@/lib/constants";
import { OPTION_TONES } from "@/lib/table-option-colors";
import { cn } from "@/lib/utils";
import type {
  CalendarConfig,
  CalendarMode,
  CalendarRecord,
  CellValue,
  ColumnDef,
  RecordRead,
} from "@/types/tables";

import { DatedConflictAlert, useDatedWrite } from "../dated-write";
import { useKanbanDrag } from "../use-kanban-drag";
import { AgentRunCard } from "./agent-run-card";
import type { CalendarEntryModel } from "./calendar-entry";
import { CalendarGrid } from "./calendar-grid";
import { CalendarToolbar } from "./calendar-toolbar";

interface Placed extends CalendarEntryModel {
  /**
   * When it starts, to order a day by: the instant, or before every timed entry
   * for a day-long one. Never the shown time, which a 12-hour clock sorts wrong.
   */
  at?: number;
  record?: CalendarRecord;
  /** The record as held from this day's copy of it, made once per placement. */
  grab?: Grab;
  target?: { tableId: string; recordId: string };
}

/**
 * A record picked up from one of the days it covers. A multi-day entry has a
 * copy on each, and the move counts from the copy held: its last day dropped
 * on the next moves it one day, not by its whole length.
 */
interface Grab {
  record: CalendarRecord;
  day: string;
  /** The fields and type the card was drawn from: a refetch mid-drag that moved the
   * view to other fields must not write this record's times into them. */
  startField: string;
  endField: string | null;
  kind: DateKind;
}

/** A layer item's start written as a day rather than an instant. */
const kindOf = (start: string): DateKind => (start.length === 10 ? "date" : "datetime");

/**
 * A table's records on a month, week or day, by a date column; other tables,
 * the viewer's tasks and agent runs drawn under them, read-only. Dragging a
 * record to another day writes its dates through the ordinary record update, so
 * a concurrent edit surfaces as the same conflict notice a cell shows.
 */
export function TableCalendarView({
  tableId,
  viewId,
  columns,
  config,
  canEdit,
  onModeChange,
  onOpenRecord,
  onAddRecord,
  onLayerNames,
  working,
}: {
  tableId: string;
  viewId: string;
  columns: ColumnDef[];
  config: CalendarConfig;
  canEdit: boolean;
  onModeChange: (mode: CalendarMode) => void;
  onOpenRecord: (record: RecordRead) => void;
  onAddRecord?: (initial: Record<string, CellValue>) => void;
  onLayerNames?: (names: ReadonlyMap<string, string>) => void;
  /** The filters and search on screen, read in place of the view's saved ones. */
  working?: WorkingQuery;
}) {
  const t = useTranslations("tables.calendar");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const router = useConsoleRouter();
  const [anchor, setAnchor] = useState(() => new Date());
  const [hiddenLayers, setHiddenLayers] = useState<ReadonlySet<string>>(new Set());
  const days = useMemo(() => visibleDays(config.mode, anchor), [config.mode, anchor]);
  const calendar = useTableCalendar(tableId, viewId, days, working);
  const { conflict, write, dismiss, fetchRecord } = useDatedWrite<CalendarRecord>(tableId);
  const data = calendar.data;
  // The fields the records on screen were read from. A Start or End chosen a moment
  // ago applies once its records arrive: a drag before then moves the dates shown
  // in the fields they came from, never one field's date into another.
  const dateField = data?.date_field ?? config.date_field;
  const endField = data ? data.end_field : config.end_field;
  const startColumn = columns.find((column) => column.id === dateField);
  const kind: DateKind = startColumn?.type === "date" ? "date" : "datetime";
  // A new record takes the field the config names now, which a refetch may not have
  // caught up with: its value follows that field's own type.
  const newKind: DateKind =
    columns.find((column) => column.id === config.date_field)?.type === "date"
      ? "date"
      : "datetime";
  const layers = useMemo(() => data?.layers ?? [], [data]);
  const shown = useMemo(
    () =>
      new Set(
        layers
          .filter((layer) => layer.available && !hiddenLayers.has(layer.key))
          .map((layer) => layer.key),
      ),
    [layers, hiddenLayers],
  );

  useEffect(() => {
    if (data) onLayerNames?.(new Map(data.layers.map((layer) => [layer.key, layer.label])));
  }, [data, onLayerNames]);

  // Every lane is a day, so a drop always names one; dropped on its own day it moves nothing.
  const move = (grab: Grab, day: string | null) => {
    const { record, day: from } = grab;
    const delta = day === null ? 0 : daysBetween(from, day);
    if (delta === 0) return;
    const values: Record<string, CellValue> = {
      [grab.startField]: shiftCell(record.start, delta, grab.kind),
    };
    if (grab.endField && record.end)
      values[grab.endField] = shiftCell(record.end, delta, grab.kind);
    write(record, values);
  };
  const { cardProps, laneProps, draggingItem, position, preview, previewRef } =
    useKanbanDrag<Grab>(move);

  const entriesByDay = useMemo(() => {
    const byDay = new Map<string, Placed[]>();
    const place = (entry: Placed, start: string, end: string | null, entryKind: DateKind) => {
      const covered = coveredDays(start, end, entryKind, days);
      covered.forEach((day, index) => {
        const list = byDay.get(day) ?? [];
        list.push({
          ...entry,
          grab: entry.record
            ? { record: entry.record, day, startField: dateField, endField, kind }
            : undefined,
          at: entryKind === "date" ? Number.NEGATIVE_INFINITY : Date.parse(start),
          key: `${entry.key}:${day}`,
          continued: index > 0 || cellDay(start, entryKind) < day,
        });
        byDay.set(day, list);
      });
    };
    for (const record of data?.records ?? []) {
      place(
        {
          key: record.id,
          title: record.title,
          time: timeOf(record.start, kind, locale),
          color: record.color,
          source: "record",
          record,
        },
        record.start,
        record.end,
        kind,
      );
    }
    for (const layer of layers) {
      if (!shown.has(layer.key)) continue;
      for (const item of layer.items) {
        const run = item.run;
        const itemKind = kindOf(item.start);
        place(
          {
            key: `${layer.key}:${item.id}`,
            title: item.title,
            time: timeOf(item.start, itemKind, locale),
            color: item.color,
            source: run ? "run" : "layer",
            target:
              item.table_id && item.record_id
                ? { tableId: item.table_id, recordId: item.record_id }
                : undefined,
            popover: run ? (
              <AgentRunCard run={run} at={item.start} title={item.title} tableId={tableId} />
            ) : undefined,
            leading: run ? (
              <AgentAvatar
                agentId={run.agent_id}
                slug={run.agent_slug ?? run.agent_id}
                hasAvatar={run.agent_has_avatar}
                colorSlot={run.agent_avatar_color ?? undefined}
                size="sm"
                className="size-4 shrink-0"
              />
            ) : undefined,
          },
          item.start,
          item.end,
          itemKind,
        );
      }
    }
    for (const list of byDay.values())
      list.sort((a, b) => (a.at as number) - (b.at as number) || a.title.localeCompare(b.title));
    return byDay;
  }, [data, days, layers, shown, kind, locale, tableId, dateField, endField]);

  if (calendar.error && !data)
    return <ErrorState cta={{ label: t("retry"), onClick: () => void calendar.refetch() }} />;

  const open = (entry: CalendarEntryModel) => {
    const placed = entry as Placed;
    if (placed.record)
      fetchRecord(placed.record.id).then(onOpenRecord, (error: unknown) =>
        toast.error(getErrorMessage(error, tErrors)),
      );
    else if (placed.target)
      router.push(`${ROUTES.TABLE_DETAIL(placed.target.tableId)}?record=${placed.target.recordId}`);
  };
  const startName = startColumn?.label ?? "";
  // A layer past its cap, an hourly routine's 63rd run, would otherwise read as days
  // with nothing scheduled.
  const cappedLayers = layers
    .filter((layer) => layer.capped && shown.has(layer.key))
    .map((layer) => layer.label);
  const notices = [
    data?.undated ? t("undated", { count: data.undated, column: startName }) : null,
    data?.capped ? t("capped") : null,
    cappedLayers.length > 0 ? t("layerCapped", { layers: cappedLayers.join(", ") }) : null,
  ].filter((notice) => notice !== null);

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-table-calendar>
      <CalendarToolbar
        mode={config.mode}
        days={days}
        anchor={anchor}
        onMode={onModeChange}
        onStep={(step) => setAnchor((current) => stepAnchor(config.mode, current, step))}
        onToday={() => setAnchor(new Date())}
        layers={layers}
        shownLayers={shown}
        onToggleLayer={(key) =>
          setHiddenLayers((current) => {
            const next = new Set(current);
            if (next.has(key)) next.delete(key);
            else next.add(key);
            return next;
          })
        }
      />
      {notices.length > 0 ? (
        <p className="text-muted-foreground border-b px-3 py-1.5 text-xs sm:px-5">
          {notices.join(" · ")}
        </p>
      ) : null}
      {conflict && (
        <DatedConflictAlert
          conflict={conflict}
          column={startColumn}
          untitled={t("untitled")}
          onWrite={write}
          onDismiss={dismiss}
        />
      )}
      <CalendarGrid
        mode={config.mode}
        days={days}
        month={anchor.getMonth()}
        entriesByDay={entriesByDay}
        actions={{
          untitled: t("untitled"),
          onOpen: open,
          dragProps: (entry) => {
            const placed = entry as Placed;
            return canEdit && placed.grab ? cardProps(placed.grab) : undefined;
          },
          laneProps: (day) => laneProps(day, canEdit),
          onCreate: onAddRecord
            ? (day) => onAddRecord({ [config.date_field]: cellForDay(day, newKind) })
            : undefined,
        }}
      />
      {draggingItem && position && preview && (
        <div
          ref={previewRef}
          data-kanban-drag-preview
          inert
          aria-hidden="true"
          className="pointer-events-none fixed z-50 opacity-90 will-change-transform"
          style={{
            left: position.x - preview.offsetX,
            top: position.y - preview.offsetY,
            width: preview.width,
            // The hook moves the preview through these, not through `position`.
            transform: "translate3d(var(--drag-x, 0), var(--drag-y, 0), 0)",
          }}
        >
          <div
            className={cn(
              "truncate rounded-md px-1.5 py-0.5 text-xs shadow-md",
              draggingItem.record.color ? OPTION_TONES[draggingItem.record.color] : "bg-muted",
            )}
          >
            {draggingItem.record.title || t("untitled")}
          </div>
        </div>
      )}
    </div>
  );
}
