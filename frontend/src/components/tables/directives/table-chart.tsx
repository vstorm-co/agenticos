"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { ChartMessage } from "@/components/chat/chart-message";
import { useTable } from "@/hooks/use-tables";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { formatCellValue } from "@/lib/format-cell-value";
import { qk } from "@/lib/query-keys";
import type { ChartDirective } from "@/lib/table-directives";
import { queryRecords } from "@/lib/tables-api";
import type { CellValue, ColumnDef, RecordRead } from "@/types/tables";
import type { ChartSpec } from "@/types";
import { BlockFrame, DirectivePlaceholder, unreadable } from "./linked-table-view";

/** Records a chart reads at most, a page of the API at a time. */
export const MAX_CHART_RECORDS = 500;
const PAGE = 100;
/** Groups a chart draws; the rest are added up as one. */
const MAX_GROUPS = 12;
const REFRESH_MS = 60_000;

async function chartRecords(tableId: string, columns: string[]) {
  const items: RecordRead[] = [];
  for (let skip = 0; skip < MAX_CHART_RECORDS; skip += PAGE) {
    const page = await queryRecords(tableId, { columns, skip, limit: PAGE });
    items.push(...page.items);
    if (!page.has_more) return { items, complete: true };
  }
  return { items, complete: false };
}

/** The labels a cell falls under: one per option of a multi-select, one otherwise. */
function groupsOf(value: CellValue | undefined, label: (value: CellValue) => string): string[] {
  if (Array.isArray(value) && value.length > 0)
    return value.map((item) => label([item] as CellValue));
  return [label(value ?? null)];
}

/** Count or sum `value` per label of `group`, the largest first, the tail folded into one. */
export function chartRows(
  records: RecordRead[],
  group: ColumnDef,
  value: ColumnDef | null,
  label: (value: CellValue) => string,
  other: string,
): { group: string; value: number }[] {
  const dated = group.type === "date" || group.type === "datetime";
  const totals = new Map<string, number>();
  // When each label's day or instant is, for dates: the labels are localized words.
  const when = new Map<string, number>();
  for (const record of records) {
    const amount = value ? Number(record.values[value.id] ?? 0) : 1;
    if (!Number.isFinite(amount)) continue;
    const cell = record.values[group.id];
    for (const key of groupsOf(cell, label)) {
      totals.set(key, (totals.get(key) ?? 0) + amount);
      if (dated && typeof cell === "string" && !when.has(key)) when.set(key, Date.parse(cell));
    }
  }
  const ordered = [...totals].map(([key, total]) => ({ group: key, value: total }));
  // Dates in time order, the empty group last; anything else largest first.
  if (dated)
    ordered.sort(
      (a, b) =>
        (when.get(a.group) ?? Number.POSITIVE_INFINITY) -
        (when.get(b.group) ?? Number.POSITIVE_INFINITY),
    );
  else ordered.sort((a, b) => b.value - a.value);
  if (ordered.length <= MAX_GROUPS) return ordered;
  const rest = ordered.slice(MAX_GROUPS - 1).reduce((sum, row) => sum + row.value, 0);
  return [...ordered.slice(0, MAX_GROUPS - 1), { group: other, value: rest }];
}

/**
 * A chart of another table drawn in a document: its records counted, or one
 * number column summed, per value of another column. Read live with the
 * reader's own access; a reader who may not open the table sees a placeholder.
 */
export function TableChart({ directive }: { directive: ChartDirective }) {
  const t = useTranslations("tables.directives");
  const tCells = useTranslations("tables.cells");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { table, isLoading, error } = useTable(directive.table);
  const group = table?.columns.find((column) => column.id === directive.group && !column.archived);
  const value = directive.value
    ? (table?.columns.find((column) => column.id === directive.value && !column.archived) ?? null)
    : null;
  const read = [directive.group, ...(directive.value ? [directive.value] : [])];
  const records = useQuery({
    queryKey: qk.tables.records(directive.table, { chart: read }),
    queryFn: () => chartRecords(directive.table, read),
    enabled: !!group && (directive.value === null || !!value),
    refetchInterval: REFRESH_MS,
  });

  if (isLoading)
    return <div aria-busy="true" className="bg-muted/40 my-4 h-48 animate-pulse rounded-xl" />;
  if (unreadable(error) || unreadable(records.error)) return <DirectivePlaceholder />;
  if (error || !table)
    return (
      <p role="alert" className="text-destructive my-4 text-sm">
        {getErrorMessage(error, tErrors)}
      </p>
    );
  const title =
    directive.title ||
    (group
      ? t(value ? "chartSum" : "chartCount", { value: value?.label ?? "", group: group.label })
      : table.name);
  const boolLabel = (cell: boolean) => (cell ? tCells("true") : tCells("false"));
  const rows =
    group && records.data
      ? chartRows(
          records.data.items,
          group,
          value,
          (cell) => (group ? formatCellValue(group, cell, boolLabel, locale) : "") || t("empty"),
          t("other"),
        )
      : [];
  const spec: ChartSpec = {
    kind: "chart",
    chart_type: directive.type,
    title,
    data: rows,
    x_key: "group",
    series: [{ key: "value", label: value?.label ?? t("records") }],
    style: { legend: directive.type === "pie" },
  };

  return (
    <BlockFrame title={table.name} href={ROUTES.TABLE_DETAIL(table.id)} icon={table.icon}>
      {!group || (directive.value && !value) ? (
        <p className="text-muted-foreground px-3 py-4 text-sm">{t("columnGone")}</p>
      ) : records.error ? (
        <p role="alert" className="text-destructive px-3 py-4 text-sm">
          {getErrorMessage(records.error, tErrors)}
        </p>
      ) : records.isLoading ? (
        <div aria-busy="true" className="bg-muted/40 m-3 h-48 animate-pulse rounded-lg" />
      ) : rows.length === 0 ? (
        <p className="text-muted-foreground px-3 py-4 text-sm">{t("noRows")}</p>
      ) : (
        <div className="p-2">
          <ChartMessage spec={spec} />
        </div>
      )}
      {records.data && !records.data.complete && (
        <p className="text-muted-foreground border-t px-3 py-2 text-xs">
          {t("chartFirst", { count: MAX_CHART_RECORDS })}
        </p>
      )}
    </BlockFrame>
  );
}
