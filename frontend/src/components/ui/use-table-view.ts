"use client";

import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";

import {
  DATE_RANGES,
  MISSING,
  columnLabel,
  columnOptions,
  hasValues,
  groupRows,
  matches,
  sortDirections,
  sortRows,
  valueKey,
  type Column,
  type ColumnOption,
  type Filter,
  type TableSort,
} from "./data-table-model";

/** Fewer named columns than this and there is nothing worth hiding. */
const COLUMNS_TO_CHOOSE = 3;

interface TableViewOptions<T> {
  columns: Column<T>[];
  rows: T[] | undefined;
  /** Rows are on their way: every column keeps its place until they are here. */
  loading?: boolean;
  sort?: TableSort;
  onSort?: (sort: TableSort) => void;
  defaultSort?: TableSort;
  /** The rows on screen changed: back to the first page. */
  onChange: () => void;
}

/**
 * What a person has asked of one table: its order, filters, grouping and which
 * columns it shows. A column the server answers for keeps its state with the
 * caller; everything else lives here, over rows the table holds whole.
 */
export function useTableView<T>({
  columns,
  rows,
  loading = false,
  sort: serverSort,
  onSort,
  defaultSort,
  onChange,
}: TableViewOptions<T>) {
  const t = useTranslations("ui.table");
  const locale = useLocale();
  const [clientSort, setClientSort] = useState<TableSort | null>(defaultSort ?? null);
  const [filters, setFilters] = useState<Readonly<Record<string, Filter>>>({});
  const [groupBy, setGroupBy] = useState<string | null>(null);
  const [shown, setShown] = useState<Readonly<Record<string, boolean>>>({});
  // "Last 7 days" counts back from when it was chosen, so a render never moves it.
  const [now, setNow] = useState(() => Date.now());

  const serverSorted = onSort !== undefined;
  const sort = serverSorted ? (serverSort ?? null) : clientSort;
  const named = columns.filter((column) => column.kind !== undefined);
  const choosable = named.length >= COLUMNS_TO_CHOOSE;
  const primary = named[0]?.key;
  const group = columns.find((column) => column.key === groupBy) ?? null;

  // Nothing in any row is no reason to show a column, unless the caller named what
  // the absence means: "Never" and "No expiry" are answers.
  const startsShown = (column: Column<T>) =>
    !column.startsHidden &&
    (loading || !rows?.length || column.missingLabel !== undefined || hasValues(column, rows));
  const isShown = (column: Column<T>) =>
    !choosable ||
    column.kind === undefined ||
    column.key === primary ||
    (shown[column.key] ?? startsShown(column));

  const visible = useMemo(() => {
    if (!rows) return rows;
    let result = rows;
    for (const column of columns) {
      const filter = column.value && filters[column.key];
      if (filter?.length) result = result.filter((row) => matches(column, filter, row, now));
    }
    const sorted = serverSorted ? undefined : columns.find((one) => one.key === clientSort?.by);
    if (sorted?.value && clientSort) result = sortRows(result, sorted, clientSort.dir, locale);
    // The rows of one group keep the order they were sorted in.
    const grouped = columns.find((column) => column.key === groupBy);
    if (grouped) result = groupRows(result, grouped, locale);
    return result;
  }, [rows, columns, filters, now, serverSorted, clientSort, groupBy, locale]);

  const missing = (column: Column<T>) => column.missingLabel ?? t("none");

  const filterOf = (column: Column<T>): Filter =>
    column.filter ? column.filter.value : (filters[column.key] ?? []);

  const setFilter = (column: Column<T>, next: Filter) => {
    onChange();
    if (column.filter) {
      column.filter.onChange(typeof next === "string" ? [next] : [...next]);
      return;
    }
    if (column.kind === "date") setNow(Date.now());
    setFilters((current) => ({ ...current, [column.key]: next }));
  };

  /** The values the menu lists, or none where the column is not filtered by value. */
  const optionsOf = (column: Column<T>): readonly ColumnOption[] => {
    if (column.filter) return column.filter.options;
    if (!column.value || !rows || rows.length < 2) return [];
    if (column.kind === "date") {
      const ranges = DATE_RANGES.map((value) => ({ value, label: t(`range.${value}`) }));
      return rows.some((row) => valueKey(column, row) === MISSING)
        ? [...ranges, { value: MISSING, label: missing(column) }]
        : ranges;
    }
    if (column.kind !== "choice" && column.kind !== "status") return [];
    const options = columnOptions(column, rows, missing(column), locale);
    return options.length > 1 ? options : [];
  };

  const toggleOption = (column: Column<T>, value: string) => {
    const current = filterOf(column);
    const chosen = typeof current === "string" ? [] : current;
    const single = column.filter ? !column.filter.multiple : column.kind === "date";
    if (chosen.includes(value))
      setFilter(
        column,
        chosen.filter((entry) => entry !== value),
      );
    else setFilter(column, single ? [value] : [...chosen, value]);
  };

  const canSort = (column: Column<T>) =>
    serverSorted
      ? column.sortable === true
      : column.value !== undefined && hasValues(column, rows ?? []);

  /** Asking again for the order already on screen puts the table's own order back. */
  const toggleSort = (column: Column<T>, dir: TableSort["dir"]) => {
    const active = sort?.by === column.key && sort.dir === dir;
    onChange();
    if (onSort) {
      if (!active) onSort({ by: column.key, dir });
    } else setClientSort(active ? null : { by: column.key, dir });
  };

  const sortWord = (column: Column<T>, dir: TableSort["dir"]) => {
    switch (column.kind) {
      case "status":
        return t("sort.attention");
      case "date":
        return t(dir === "desc" ? "sort.newest" : "sort.oldest");
      case "duration":
        return t(dir === "desc" ? "sort.longest" : "sort.shortest");
      case "number":
        return t(dir === "desc" ? "sort.highest" : "sort.lowest");
      default: {
        const end = dir === "asc" ? column.order?.[0] : column.order?.at(-1);
        return end === undefined
          ? t(dir === "asc" ? "sort.az" : "sort.za")
          : t("sort.first", { value: column.optionLabel?.(end) ?? end });
      }
    }
  };

  const canGroup = (column: Column<T>) => {
    if (!rows || column.filter || (column.kind !== "choice" && column.kind !== "status"))
      return false;
    const count = optionsOf(column).length;
    return count > 1 && count < rows.length;
  };

  const show = (column: Column<T>, on: boolean) => {
    setShown((current) => ({ ...current, [column.key]: on }));
    if (on) return;
    // A hidden column that still sorts or filters would act with nothing on screen saying so.
    if (filterOf(column).length > 0) setFilter(column, []);
    if (groupBy === column.key) setGroupBy(null);
    if (sort?.by !== column.key) return;
    if (!onSort) setClientSort(defaultSort ?? null);
    else if (defaultSort) onSort(defaultSort);
  };

  const filtered = columns.filter((column) => filterOf(column).length > 0);
  const clear = () => {
    for (const column of filtered) if (column.filter) column.filter.onChange([]);
    setFilters({});
    setGroupBy(null);
    onChange();
  };

  const groupLabel = (row: T) => {
    if (!group) return null;
    const value = valueKey(group, row);
    return value === MISSING
      ? { value, label: missing(group), icon: null }
      : {
          value,
          label: group.optionLabel?.(value) ?? value,
          icon: group.optionIcon?.(value) ?? null,
        };
  };

  // A server's order without a default to go back to is the caller's own business.
  const sortedElsewhere =
    (!serverSorted || defaultSort !== undefined) &&
    (sort?.by !== defaultSort?.by || sort?.dir !== defaultSort?.dir);

  return {
    /** Columns with a menu, whether or not they are on screen. */
    named,
    columns: columns
      .filter((column) => isShown(column) && column.key !== group?.key)
      // Asked for by name, a column is drawn at any width.
      .map((column) => (shown[column.key] ? { ...column, hideBelow: undefined } : column)),
    rows: visible,
    sort,
    group,
    filtered,
    choosable,
    changed:
      sortedElsewhere || group !== null || filtered.length > 0 || Object.keys(shown).length > 0,
    label: columnLabel,
    isShown,
    canHide: (column: Column<T>) => choosable && column.key !== primary,
    show,
    canSort,
    sortDirections,
    sortWord,
    toggleSort,
    filterOf,
    setFilter,
    optionsOf,
    toggleOption,
    canContain: (column: Column<T>) =>
      column.kind === "text" && column.value !== undefined && (rows?.length ?? 0) > 1,
    canGroup,
    setGroup: (column: Column<T> | null) => {
      setGroupBy(column?.key ?? null);
      onChange();
    },
    groupLabel,
    totalOf: (column: Column<T>) => column.total?.(visible ?? []) ?? null,
    clear,
    reset: () => {
      clear();
      setShown({});
      if (!onSort) setClientSort(defaultSort ?? null);
      else if (defaultSort && sortedElsewhere) onSort(defaultSort);
    },
  };
}

export type TableView<T> = ReturnType<typeof useTableView<T>>;
