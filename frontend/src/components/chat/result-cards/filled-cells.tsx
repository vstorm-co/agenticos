"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { MousePointer2 } from "lucide-react";

import { useReducedMotion } from "@/hooks/use-reduced-motion";
import type { ColumnDef, RecordRead } from "@/types/tables";
import { useFreshAnswer } from "../fresh-answer";
import { RecordsTable } from "./records-table";

const CELL_MS = 700;

/**
 * Cells the turn filled in, written one by one under the agent's own pointer.
 *
 * Only while the answer is new; opened later, the values are simply there.
 */
export function FilledCells({
  columns,
  records,
  filled,
}: {
  columns: ColumnDef[];
  records: RecordRead[];
  /** The cells the turn wrote, as `record:column`, in the order they are filled. */
  filled: string[];
}) {
  const { fresh, agent } = useFreshAnswer();
  const reduced = useReducedMotion();
  const [done, setDone] = useState(fresh && !reduced ? 0 : filled.length);
  const writing = done < filled.length;
  const box = useRef<HTMLDivElement>(null);
  const pointer = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!writing) return;
    const id = window.setTimeout(() => setDone((count) => count + 1), CELL_MS);
    return () => window.clearTimeout(id);
  }, [writing, done]);

  useLayoutEffect(() => {
    const cell = box.current?.querySelector(`[data-filling]`);
    if (!cell || !box.current || !pointer.current) return;
    const from = box.current.getBoundingClientRect();
    const to = cell.getBoundingClientRect();
    pointer.current.style.transform = `translate(${to.left - from.left + 20}px, ${to.top - from.top + 8}px)`;
  }, [done]);

  return (
    <div ref={box} className="relative">
      <RecordsTable
        columns={columns}
        records={records}
        cell={(record, column) => {
          const at = filled.indexOf(`${record.id}:${column.id}`);
          if (at === -1 || at < done) return null;
          return (
            <span
              aria-hidden
              data-filling={at === done || undefined}
              className="bg-muted data-filling:bg-foreground/15 block h-5 w-24 rounded transition-colors"
            />
          );
        }}
      />
      {writing && (
        <span
          ref={pointer}
          aria-hidden
          data-agent-pointer
          className="text-foreground pointer-events-none absolute top-0 left-0 z-10 flex items-start transition-transform duration-500 ease-out"
        >
          <MousePointer2 className="size-4 fill-current" />
          {agent && (
            <span className="bg-foreground text-background mt-3 rounded-md px-2 py-0.5 text-xs font-medium whitespace-nowrap">
              {agent.name}
            </span>
          )}
        </span>
      )}
    </div>
  );
}
