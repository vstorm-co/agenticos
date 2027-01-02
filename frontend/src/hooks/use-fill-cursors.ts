"use client";

import { useEffect, useState } from "react";
import { useQueries } from "@tanstack/react-query";

import { fillQuery } from "@/hooks/use-column-fill";
import type { ColumnDef } from "@/types/tables";

/** How long an agent stays, pleased, on the last cell it filled. */
export const CURSOR_DONE_MS = 1600;

export interface FillCursor {
  agentId: string;
  recordId: string;
  /** The column is filled, and the agent is about to leave. */
  done: boolean;
}

/**
 * Which cell of each column an agent is filling right now, by column id.
 *
 * Between two cells it is with none of them, and stays on the last one.
 */
export function useFillCursors(
  tableId: string,
  columns: readonly ColumnDef[],
): Readonly<Record<string, FillCursor>> {
  const filled = columns.filter((column) => column.fill);
  const results = useQueries({ queries: filled.map((column) => fillQuery(tableId, column.id)) });
  const [cursors, setCursors] = useState<Readonly<Record<string, FillCursor>>>({});

  const next = { ...cursors };
  let moved = false;
  filled.forEach((column, at) => {
    const fill = results[at]?.data?.fill;
    const now = cursors[column.id];
    if (fill?.state === "running") {
      const recordId = fill.asking_record_id;
      if (recordId && (now?.recordId !== recordId || now.done)) {
        next[column.id] = { agentId: fill.agent_id, recordId, done: false };
        moved = true;
      }
    } else if (now && !now.done) {
      next[column.id] = { ...now, done: true };
      moved = true;
    }
  });
  if (moved) setCursors(next);

  useEffect(() => {
    if (!Object.values(cursors).some((cursor) => cursor.done)) return;
    const timer = setTimeout(
      () =>
        setCursors((current) =>
          Object.fromEntries(Object.entries(current).filter(([, cursor]) => !cursor.done)),
        ),
      CURSOR_DONE_MS,
    );
    return () => clearTimeout(timer);
  }, [cursors]);
  return cursors;
}
