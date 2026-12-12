"use client";

import { useTranslations } from "next-intl";

import { PeopleFaces } from "@/components/people/people-faces";
import { useTableViewers } from "@/hooks/use-table-viewers";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { ColumnDef } from "@/types/tables";

interface TableViewersBarProps {
  tableId: string;
  /** In an open record, only the people on that record. */
  recordId?: string;
  /** The columns the reader can see, to name the cell somebody is editing. */
  columns: ColumnDef[];
  className?: string;
}

/**
 * Who else is on this table or record right now, in one line (#3902).
 *
 * Somebody editing a cell comes first, because that is the one a reader is about
 * to collide with; otherwise how many are looking. Never a toast, and nothing at
 * all when the reader is alone. A cell is named only by a column the reader can
 * see, so a hidden column's name never reaches them this way.
 */
export function TableViewersBar({ tableId, recordId, columns, className }: TableViewersBarProps) {
  const t = useTranslations("tables.viewers");
  const meId = useAuthStore((state) => state.user?.id);
  const { data } = useTableViewers(tableId);
  const others = (data ?? []).filter(
    (person) =>
      person.user_id !== meId && (recordId === undefined || person.record_id === recordId),
  );
  const [first] = others;
  if (first === undefined) return null;

  const editors = others.flatMap((person) => {
    const column = columns.find((known) => known.id === person.column_id);
    return column ? [{ name: person.name, column: column.label }] : [];
  });
  const editor = editors[0];
  const sentence = editor
    ? t("editing", editor)
    : recordId === undefined
      ? t("viewingTable", { count: others.length, name: first.name })
      : t("viewingRecord", { count: others.length, name: first.name });

  return (
    <div className={cn("flex min-w-0 items-center gap-2", className)}>
      <PeopleFaces people={others} />
      <span
        className="text-muted-foreground min-w-0 truncate text-xs"
        title={others.map((person) => person.name).join(", ")}
      >
        {sentence}
      </span>
    </div>
  );
}
