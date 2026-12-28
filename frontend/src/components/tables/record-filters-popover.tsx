"use client";
import { FilterPanel } from "@/components/ui/filter-panel";

import { useLayoutEffect, useRef } from "react";
import { useTranslations } from "next-intl";
import { ListFilter, Plus, X } from "lucide-react";

import {
  type FilterChoice,
  choiceOf,
  choicesFor,
  isComplete,
  newFilter,
  withChoice,
} from "./record-filters";
import { MultiSelectCell } from "./multi-select-cell";
import { RecordCellEditor } from "./record-cell-editor";
import {
  Button,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import type { CellValue, ColumnDef, RecordFilter } from "@/types/tables";

const DATED = new Set(["date", "datetime"]);

/** The operand control a condition needs, or nothing for "is empty" and "is not empty". */
function Operand({
  id,
  column,
  filter,
  onChange,
}: {
  id: string;
  column: ColumnDef;
  filter: RecordFilter;
  onChange: (value: CellValue | CellValue[]) => void;
}) {
  const t = useTranslations("tables.cells");
  if (filter.op === "is_null") return null;
  if (filter.op === "in") {
    return (
      <MultiSelectCell
        id={id}
        options={column.options}
        value={Array.isArray(filter.value) ? (filter.value as string[]) : []}
        onChange={onChange}
      />
    );
  }
  if (column.type === "boolean") {
    return (
      <Select
        value={String(filter.value === true)}
        onValueChange={(next) => onChange(next === "true")}
      >
        <SelectTrigger size="sm" aria-label={column.label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="true">{t("true")}</SelectItem>
          <SelectItem value="false">{t("false")}</SelectItem>
        </SelectContent>
      </Select>
    );
  }
  // A multi-select's `contains` names one option, so it is picked like a single one;
  // an automatic number is compared as the whole number it holds.
  const asColumn: ColumnDef = {
    ...column,
    type:
      column.type === "autonumber"
        ? "integer"
        : column.type === "multi_select"
          ? "single_select"
          : column.type === "multi_user"
            ? "user"
            : column.type === "multi_agent"
              ? "agent"
              : column.type,
    nullable: true,
  };
  return (
    <RecordCellEditor
      column={asColumn}
      value={(filter.value ?? null) as CellValue}
      onChange={onChange}
      placeholder={t("value")}
    />
  );
}

/**
 * The conditions a view narrows its records by, all of which must hold: a
 * column, an operator its type supports, and an operand typed as the column is.
 *
 * Every row is kept while it is being written; only a complete one is sent, so
 * picking a column does not empty the grid before the value is typed.
 */
export function RecordFiltersPopover({
  columns,
  filters,
  onChange,
}: {
  /** The table's live columns - the ones a condition may name. */
  columns: ColumnDef[];
  filters: RecordFilter[];
  onChange: (filters: RecordFilter[]) => void;
}) {
  const t = useTranslations("tables.filters");
  const byId = new Map(columns.map((column) => [column.id, column]));
  const active = filters.filter(isComplete).length;
  const first = columns[0];
  const addButton = useRef<HTMLButtonElement>(null);
  const previousCount = useRef(filters.length);

  // On a phone a new row pushes the focused button below the sheet footer.
  // Leave the scroll position alone when editing, removing or reopening.
  useLayoutEffect(() => {
    if (filters.length > previousCount.current) {
      addButton.current?.scrollIntoView({ block: "nearest" });
    }
    previousCount.current = filters.length;
  }, [filters.length]);

  const replace = (index: number, next: RecordFilter) =>
    onChange(filters.map((filter, at) => (at === index ? next : filter)));
  const opLabel = (column: ColumnDef, choice: FilterChoice) =>
    DATED.has(column.type) && t.has(`opDated.${choice}`)
      ? t(`opDated.${choice}`)
      : t(`op.${choice}`);

  return (
    <FilterPanel
      title={t("title")}
      trigger={
        <Button variant="outline" size="sm" className="touch-hit max-sm:size-9 max-sm:px-0">
          <ListFilter className="h-4 w-4" aria-hidden />
          <span className="max-sm:sr-only">{t("button")}</span>
          {active > 0 && (
            <span className="bg-foreground text-background rounded-full px-1.5 text-[11px] font-medium tabular-nums">
              {active}
            </span>
          )}
        </Button>
      }
      className="flex w-[min(40rem,calc(100vw-2rem))] flex-col p-0"
    >
      <div className="border-border shrink-0 border-b px-4 py-3">
        <p className="text-sm font-medium max-md:hidden">{t("title")}</p>
        <p className="text-muted-foreground text-xs">{t("hint")}</p>
      </div>
      <div className="min-h-0 space-y-2 p-3 md:max-h-[50dvh] md:overflow-y-auto">
        {filters.length === 0 && (
          <p className="text-muted-foreground px-1 py-3 text-center text-sm">{t("none")}</p>
        )}
        {filters.map((filter, index) => {
          const column = byId.get(filter.column_id);
          // A condition on a column since archived cannot be edited, only removed.
          if (!column) return null;
          return (
            <div
              key={index}
              className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-2 rounded-lg border p-3 sm:flex sm:border-0 sm:p-0"
            >
              <span className="text-muted-foreground self-center text-xs sm:w-10 sm:shrink-0 sm:self-start sm:pt-2 sm:text-right">
                {index === 0 ? t("where") : t("and")}
              </span>
              <Select
                value={column.id}
                onValueChange={(id) => replace(index, newFilter(byId.get(id) as ColumnDef))}
              >
                <SelectTrigger
                  size="sm"
                  className="col-span-2 w-full min-w-0 sm:w-40 sm:shrink-0"
                  aria-label={t("column")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {columns.map((option) => (
                    <SelectItem key={option.id} value={option.id}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select
                value={choiceOf(filter)}
                onValueChange={(choice) =>
                  replace(index, withChoice(filter, column, choice as FilterChoice))
                }
              >
                <SelectTrigger
                  size="sm"
                  className="col-span-2 w-full min-w-0 sm:w-36 sm:shrink-0"
                  aria-label={t("operator")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {choicesFor(column).map((choice) => (
                    <SelectItem key={choice} value={choice}>
                      {opLabel(column, choice)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <div className="col-span-2 min-w-0 sm:flex-1">
                <Operand
                  id={`filter-${index}`}
                  column={column}
                  filter={filter}
                  onChange={(value) => replace(index, { ...filter, value })}
                />
              </div>
              <Button
                variant="ghost"
                size="icon"
                className="text-muted-foreground touch:size-11 col-start-2 row-start-1 size-9 shrink-0"
                aria-label={t("remove")}
                onClick={() => onChange(filters.filter((_, at) => at !== index))}
              >
                <X className="size-4" />
              </Button>
            </div>
          );
        })}
      </div>
      <div className="border-border flex shrink-0 flex-wrap items-center justify-between border-t px-3 py-2">
        <Button
          variant="ghost"
          size="sm"
          ref={addButton}
          className="touch:min-h-11 scroll-mb-2"
          disabled={!first}
          onClick={() => first && onChange([...filters, newFilter(first)])}
        >
          <Plus className="h-4 w-4" /> {t("add")}
        </Button>
        {filters.length > 0 && (
          <Button variant="ghost" size="sm" className="touch:min-h-11" onClick={() => onChange([])}>
            {t("clear")}
          </Button>
        )}
      </div>
    </FilterPanel>
  );
}
