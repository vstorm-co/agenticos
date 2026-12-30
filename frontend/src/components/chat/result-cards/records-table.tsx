"use client";

import type { ReactNode, Ref } from "react";

import { useRecordText } from "@/components/chat/tool-results/table-call-data";
import { ColumnTypeIcon } from "@/components/tables/column-type-icon";
import { selectChips } from "@/components/tables/option-chip";
import type { ColumnDef, RecordRead } from "@/types/tables";

/** A piece of a table as the table itself draws it. */
export function RecordsTable({
  columns,
  records,
  added,
  cell,
  ref,
}: {
  columns: ColumnDef[];
  records: RecordRead[];
  /** Rows the turn put in: they push the others apart as they arrive. */
  added?: ReadonlySet<string>;
  /** A cell drawn another way; nothing to draw the value it holds. */
  cell?: (record: RecordRead, column: ColumnDef) => ReactNode;
  ref?: Ref<HTMLTableElement>;
}) {
  const text = useRecordText();
  return (
    <table ref={ref} className="w-full text-left text-sm">
      <thead>
        <tr className="bg-muted/40 border-b">
          {columns.map((column) => (
            <th key={column.id} scope="col" className="px-4 py-2 font-medium">
              <span className="text-muted-foreground flex items-center gap-2 whitespace-nowrap">
                <ColumnTypeIcon type={column.type} />
                {column.label}
              </span>
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="divide-border/70 divide-y">
        {records.map((record) => (
          <tr key={record.id} data-row-added={added?.has(record.id) || undefined}>
            {columns.map((column, index) => (
              <td key={column.id} className={index === 0 ? "px-4 py-3 font-medium" : "px-4 py-3"}>
                {cell?.(record, column) ?? (
                  <span className="block max-w-52 truncate">
                    {selectChips(column, record.values[column.id]) ?? text(column, record)}
                  </span>
                )}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
