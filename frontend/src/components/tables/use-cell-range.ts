"use client";

import { useCallback, useRef, useState, type MouseEvent, type PointerEvent } from "react";

import type { ColumnDef, RecordRead } from "@/types/tables";

interface CellRange {
  columnId: string;
  /** The row it started on, and the one it reaches: records, so a new order keeps them. */
  from: string;
  to: string;
}

/**
 * A run of cells in one column, picked the way a spreadsheet's are: drag over
 * them, click one and Shift-click another, or Shift with the arrow keys.
 *
 * One column at a time, because what it is picked for is a sum, and a sum over
 * two columns adds unlike things. A mouse only: a finger dragged over a sheet
 * scrolls it.
 */
export function useCellRange(records: readonly RecordRead[]) {
  const [range, setRange] = useState<CellRange | null>(null);
  const [column, setColumn] = useState<ColumnDef | null>(null);
  const anchor = useRef<{ columnId: string; recordId: string } | null>(null);
  const clear = useCallback(() => setRange(null), []);

  const reach = (over: ColumnDef, from: string, to: string) => {
    setColumn(over);
    setRange({ columnId: over.id, from, to });
  };

  let rows: readonly RecordRead[] = [];
  if (range) {
    const ends = [range.from, range.to]
      .map((id) => records.findIndex((record) => record.id === id))
      .sort((a, b) => a - b) as [number, number];
    // A picked row the grid no longer holds takes the range with it.
    if (ends[0] >= 0) rows = records.slice(ends[0], ends[1] + 1);
  }
  const picked = column !== null && rows.length > 1 ? { column, records: rows } : null;

  return {
    picked,
    clear,
    /** Shift with an arrow: from where the range began, or the cell being left. */
    extend(over: ColumnDef, here: RecordRead, next: RecordRead) {
      reach(over, range?.columnId === over.id ? range.from : here.id, next.id);
    },
    cell(over: ColumnDef, record: RecordRead) {
      return {
        "data-picked": picked?.column.id === over.id && rows.includes(record) ? "" : undefined,
        onPointerDown(event: PointerEvent) {
          if (event.pointerType === "touch" || event.button !== 0 || event.shiftKey) return;
          anchor.current = { columnId: over.id, recordId: record.id };
          clear();
        },
        onPointerEnter(event: PointerEvent) {
          const start = anchor.current;
          if (event.buttons !== 1 || start?.columnId !== over.id) return;
          reach(over, start.recordId, record.id);
        },
        onClickCapture(event: MouseEvent) {
          const start = anchor.current;
          if (!event.shiftKey || start?.columnId !== over.id) return;
          // The click is spent on the range, not on opening the cell under it.
          event.preventDefault();
          event.stopPropagation();
          reach(over, start.recordId, record.id);
        },
      };
    },
  };
}
