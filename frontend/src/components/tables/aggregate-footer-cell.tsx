"use client";

import { useLocale, useTranslations } from "next-intl";

import { AGGREGATE_KINDS, aggregate, aggregatesFor, type AggregateKind } from "./aggregates";
import { isNumeric } from "./column-type-icon";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import { formatCellValue } from "@/lib/format-cell-value";
import { cn } from "@/lib/utils";
import type { ColumnDef, RecordRead } from "@/types/tables";

/** The radio value for "no aggregate", which is not a kind the helper works out. */
const NONE = "none";

function asKind(value: string): AggregateKind | null {
  return AGGREGATE_KINDS.find((kind) => kind === value) ?? null;
}

/**
 * One column's cell in the grid's footer: "Calculate" until the reader picks an
 * aggregate, then that aggregate over the rows the grid holds.
 *
 * `partial` says the grid has not loaded every matching record - it scrolls a
 * page at a time - so the figure is over what is loaded, and the cell says so
 * rather than passing a page's sum off as the table's.
 */
export function AggregateFooterCell({
  column,
  name,
  records,
  kind,
  partial,
  onChoose,
}: {
  column: ColumnDef;
  /** The column's heading as the grid shows it. */
  name: string;
  records: readonly RecordRead[];
  kind: AggregateKind | undefined;
  partial: boolean;
  onChoose: (kind: AggregateKind | null) => void;
}) {
  const t = useTranslations("tables.grid.aggregate");
  const locale = useLocale();
  const offered = aggregatesFor(column);
  // A choice the column no longer offers - its type changed since - is no choice.
  const active = kind !== undefined && offered.includes(kind) ? kind : null;
  const numeric = !column.system && isNumeric(column.type);

  let figure: string | null = null;
  let label = t("trigger", { column: name });
  if (active) {
    const result = aggregate(column, records, active);
    figure =
      "tally" in result
        ? new Intl.NumberFormat(locale).format(result.tally)
        : result.number === null
          ? "—"
          : // A number never reaches the yes/no branch, so the label is never read.
            formatCellValue(column, result.number, String, locale);
    label = t("chosen", { column: name, kind: t(`kinds.${active}`), value: figure });
  }
  const note = t("partial", { loaded: records.length });

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={label}
        title={active && partial ? note : undefined}
        className={cn(
          "group/aggregate hover:bg-accent/60 focus-visible:ring-ring data-[state=open]:bg-accent/60 -mx-3 flex h-9 w-[calc(100%+1.5rem)] items-center gap-1.5 px-3 text-xs whitespace-nowrap outline-none focus-visible:ring-1 focus-visible:ring-inset",
          numeric ? "justify-end" : "justify-start",
        )}
      >
        {active ? (
          <>
            <span className="text-muted-foreground">{t(`kinds.${active}`)}</span>
            <span
              className={cn(
                "text-foreground font-medium tabular-nums",
                // Dotted, the way a term with a definition behind it reads: the
                // figure is over the rows loaded, and hovering says so.
                partial &&
                  "decoration-muted-foreground underline decoration-dotted underline-offset-2",
              )}
            >
              {figure}
            </span>
          </>
        ) : (
          <span className="text-muted-foreground/70 group-hover/aggregate:text-muted-foreground group-focus-visible/aggregate:text-muted-foreground">
            {t("calculate")}
          </span>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align={numeric ? "end" : "start"} side="top" className="w-52">
        {/* In the menu as well as the tooltip: a touch screen has no hover. */}
        {partial && (
          <DropdownMenuLabel className="text-muted-foreground text-xs font-normal">
            {note}
          </DropdownMenuLabel>
        )}
        <DropdownMenuRadioGroup
          value={active ?? NONE}
          onValueChange={(value) => onChoose(asKind(value))}
        >
          <DropdownMenuRadioItem value={NONE} indicator="check">
            {t("none")}
          </DropdownMenuRadioItem>
          <DropdownMenuSeparator />
          {offered.map((option) => (
            <DropdownMenuRadioItem key={option} value={option} indicator="check">
              {t(`kinds.${option}`)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
