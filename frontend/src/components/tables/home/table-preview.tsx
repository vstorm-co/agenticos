"use client";

import { useLocale, useTranslations } from "next-intl";

import { formatCellValue } from "@/lib/format-cell-value";
import { colorByPlace, OPTION_TONES } from "@/lib/table-option-colors";
import { cn } from "@/lib/utils";
import type { CellValue, ColumnTypeName, TablePreview } from "@/types/tables";

const ROWS = [0, 1, 2];

/** The stored value behind a preview's text, which the server sends as characters only. */
function storedValue(type: ColumnTypeName, text: string): CellValue {
  if (type === "number" || type === "integer" || type === "rating") return Number(text);
  if (type === "boolean") return text === "true";
  return text;
}

/**
 * The corner of a table: its first columns and newest records, or empty lines
 * where it holds none yet, so an empty table still looks like one.
 */
export function TableCorner({ preview }: { preview: TablePreview | null | undefined }) {
  const t = useTranslations("tables.cells");
  const locale = useLocale();
  const columns = preview?.columns ?? [];
  const row =
    "border-border grid h-6.75 grid-cols-[1.25fr_1fr_1fr_2.5rem] items-center gap-2 border-b px-3"; // i18n-exempt: class names, not copy
  return (
    <div className="bg-card absolute start-5 -end-5 top-5 overflow-hidden rounded-ss-xl text-[0.71875rem] leading-none">
      <div className={cn(row, "text-muted-foreground font-semibold")}>
        {ROWS.map((column) =>
          columns[column] ? (
            <span key={column} className="truncate leading-normal">
              {columns[column].label}
            </span>
          ) : (
            <Line key={column} />
          ),
        )}
      </div>
      {ROWS.map((index) => (
        <div key={index} className={row}>
          {ROWS.map((column) => {
            const cell = preview?.rows[index]?.[column];
            const type = columns[column]?.type;
            if (!cell || !type) return <Line key={column} muted />;
            if (cell.text === null) return <span key={column} />;
            const text = formatCellValue(
              { type: type === "single_select" ? "text" : type, options: [] },
              storedValue(type, cell.text),
              (value) => t(value ? "true" : "false"),
              locale,
            );
            return (
              <span
                key={column}
                className={cn(
                  "truncate leading-normal",
                  type === "single_select" &&
                    cn(
                      "justify-self-start rounded-md px-1.5 py-px font-semibold",
                      OPTION_TONES[cell.color ?? colorByPlace(cell.choice ?? 0)],
                    ),
                )}
              >
                {text}
              </span>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function Line({ muted = false }: { muted?: boolean }) {
  return <span className={cn("bg-accent h-[5px] w-3/5 rounded-full", muted && "opacity-60")} />;
}
