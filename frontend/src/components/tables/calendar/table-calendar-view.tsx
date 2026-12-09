"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ErrorState } from "@/components/states";
import { Alert, AlertDescription, Button } from "@/components/ui";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { isRevisionConflict, useRecordMutation } from "@/hooks/use-record-mutation";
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

import { RecordConflictNow } from "../record-conflict-now";
import { useKanbanDrag } from "../use-kanban-drag";
import { AgentRunCard } from "./agent-run-card";
import type { CalendarEntryModel } from "./calendar-entry";
import { CalendarGrid } from "./calendar-grid";
import { CalendarToolbar } from "./calendar-toolbar";

interface Placed extends CalendarEntryModel {
  record?: CalendarRecord;
  target?: { tableId: string; recordId: string };
}

/** A layer item's start written as a day rather than an instant. */
const kindOf = (start: string): DateKind => (start.length === 10 ? "date" : "datetime");

interface Conflict {
  record: CalendarRecord;
  values: Record<string, CellValue>;
  now: RecordRead | null;
}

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
}) {
  const t = useTranslations("tables.calendar");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const router = useConsoleRouter();
  const [anchor, setAnchor] = useState(() => new Date());
  const [hiddenLayers, setHiddenLayers] = useState<ReadonlySet<string>>(new Set());
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const days = useMemo(() => visibleDays(config.mode, anchor), [config.mode, anchor]);
  const calendar = useTableCalendar(tableId, viewId, days);
  const { commit, fetchRecord } = useRecordMutation(tableId);
  const startColumn = columns.find((column) => column.id === config.date_field);
  const kind: DateKind = startColumn?.type === "date" ? "date" : "datetime";
  const data = calendar.data;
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
  const move = (record: CalendarRecord, day: string | null) => {
    const delta = day === null ? 0 : daysBetween(cellDay(record.start, kind), day);
    if (delta === 0) return;
    const values: Record<string, CellValue> = {
      [config.date_field]: shiftCell(record.start, delta, kind),
    };
    if (config.end_field && record.end)
      values[config.end_field] = shiftCell(record.end, delta, kind);
    write(record, values);
  };
  const write = (record: CalendarRecord, values: Record<string, CellValue>) => {
    commit(record, values).then(
      () => setConflict((current) => (current?.record.id === record.id ? null : current)),
      async (error: unknown) => {
        if (!isRevisionConflict(error)) return;
        setConflict({ record, values, now: null });
        // Without the record as it is now there is nothing to move again from;
        // the notice stays, offering only to keep the other change.
        const now = await fetchRecord(record.id).catch((reason: unknown) => {
          toast.error(getErrorMessage(reason, tErrors));
          return null;
        });
        setConflict((current) =>
          current?.record.id === record.id ? { ...current, now } : current,
        );
      },
    );
  };
  const drag = useKanbanDrag<CalendarRecord>(move);

  const entriesByDay = useMemo(() => {
    const byDay = new Map<string, Placed[]>();
    const place = (entry: Placed, start: string, end: string | null, entryKind: DateKind) => {
      const covered = coveredDays(start, end, entryKind, days);
      covered.forEach((day, index) => {
        const list = byDay.get(day) ?? [];
        list.push({
          ...entry,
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
    for (const list of byDay.values()) list.sort((a, b) => a.time.localeCompare(b.time));
    return byDay;
  }, [data, days, layers, shown, kind, locale, tableId]);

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
      {(data?.undated ?? 0) > 0 || data?.capped ? (
        <p className="text-muted-foreground border-b px-3 py-1.5 text-xs sm:px-5">
          {data?.undated ? t("undated", { count: data.undated, column: startName }) : null}
          {data?.undated && data.capped ? " · " : null}
          {data?.capped ? t("capped") : null}
        </p>
      ) : null}
      {conflict && (
        <Alert className="m-3 flex flex-col gap-2" data-calendar-conflict>
          <AlertDescription className="flex items-center gap-1.5">
            <AlertTriangle className="size-4 shrink-0" aria-hidden />
            {t("conflict", { title: conflict.record.title || t("untitled") })}
          </AlertDescription>
          {conflict.now && startColumn && (
            <RecordConflictNow column={startColumn} record={conflict.now} />
          )}
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={!conflict.now}
              onClick={() =>
                conflict.now &&
                write({ ...conflict.record, revision: conflict.now.revision }, conflict.values)
              }
            >
              {t("reapply")}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConflict(null)}>
              {t("discard")}
            </Button>
          </div>
        </Alert>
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
            return canEdit && placed.record ? drag.cardProps(placed.record) : undefined;
          },
          laneProps: (day) => drag.laneProps(day, canEdit),
          onCreate: onAddRecord
            ? (day) => onAddRecord({ [config.date_field]: cellForDay(day, kind) })
            : undefined,
        }}
      />
      {drag.draggingItem && drag.position && drag.preview && (
        <div
          data-kanban-drag-preview
          inert
          aria-hidden="true"
          className="pointer-events-none fixed z-50 opacity-90"
          style={{
            left: drag.position.x - drag.preview.offsetX,
            top: drag.position.y - drag.preview.offsetY,
            width: drag.preview.width,
          }}
        >
          <div
            className={cn(
              "truncate rounded-md px-1.5 py-0.5 text-xs shadow-md",
              drag.draggingItem.color ? OPTION_TONES[drag.draggingItem.color] : "bg-muted",
            )}
          >
            {drag.draggingItem.title || t("untitled")}
          </div>
        </div>
      )}
    </div>
  );
}
