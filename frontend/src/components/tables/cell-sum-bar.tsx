"use client";

import { useLocale, useTranslations } from "next-intl";

import { formatCellValue } from "@/lib/format-cell-value";
import type { ColumnDef, RecordRead } from "@/types/tables";
import { aggregate } from "./aggregates";
import { SelectionBar } from "./selection-bar";

/** What the picked cells come to, in the column's own terms. */
export function CellSumBar({
  column,
  records,
  onClear,
}: {
  column: ColumnDef;
  records: readonly RecordRead[];
  onClear: () => void;
}) {
  const t = useTranslations("tables.grid.aggregate.kinds");
  const locale = useLocale();
  return (
    <SelectionBar count={records.length} onClear={onClear}>
      <dl className="flex items-center gap-4 px-2" aria-live="polite">
        {(["sum", "average"] as const).map((kind) => {
          const result = aggregate(column, records, kind);
          const value = "number" in result ? result.number : null;
          return (
            <div key={kind} className="flex items-baseline gap-1.5">
              <dt className="text-muted-foreground text-xs">{t(kind)}</dt>
              <dd className="font-medium tabular-nums">
                {/* A number never reaches the yes/no branch, so the label is never read. */}
                {value === null ? "—" : formatCellValue(column, value, String, locale)}
              </dd>
            </div>
          );
        })}
      </dl>
    </SelectionBar>
  );
}
