"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowRight, Table2, Undo2 } from "lucide-react";

import { useCellText } from "@/components/chat/tool-results/table-call-data";
import { selectChips } from "@/components/tables/option-chip";
import { Badge, Button } from "@/components/ui";
import { useTable, useTableRecord } from "@/hooks";
import { useRecordRevisions, useUndoRecordChanges } from "@/hooks/use-record-page";
import { ROUTES } from "@/lib/constants";
import type { CellValue, ColumnDef, TableRead } from "@/types/tables";
import { ResultCard, ResultHeader, ResultMark, ResultRow, ResultRows } from "./result-card";
import { ResultGate } from "./result-gate";

/** A record's span of revisions one turn wrote: `from` is the first of them, `to` the last. */
export interface RecordChange {
  id: string;
  from: number;
  to: number;
}

/** The records one turn added to or changed in a table: each cell as it was and as it is. */
export function RecordResult({ tableId, changes }: { tableId: string; changes: RecordChange[] }) {
  const { table, isLoading, error, refetch } = useTable(tableId);
  return (
    <ResultGate
      data={table}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={null}
      href={ROUTES.TABLE_DETAIL(tableId)}
    >
      {(loaded) => <RecordCard table={loaded} changes={changes} />}
    </ResultGate>
  );
}

function RecordCard({ table, changes }: { table: TableRead; changes: RecordChange[] }) {
  const t = useTranslations("chat.resultCards");
  const undo = useUndoRecordChanges(table.id);
  // A record the turn created has nothing to go back to; deleting it is not an undo.
  const added = changes.filter((change) => change.from === 1).length;
  const changed = changes.filter((change) => change.from > 1);
  return (
    <ResultCard label={table.name}>
      <ResultHeader
        mark={<ResultMark icon={Table2} />}
        title={table.name}
        subtitle={
          added === changes.length
            ? t("record.added", { count: added })
            : added === 0
              ? t("record.changed", { count: changed.length })
              : t("record.both", { changed: changed.length, added })
        }
        action={
          <div className="flex items-center gap-1">
            {table.can_edit && changed.length > 0 && !undo.isSuccess && (
              <Button
                size="sm"
                variant="ghost"
                disabled={undo.isPending}
                onClick={() => undo.mutate(changed)}
              >
                <Undo2 aria-hidden />
                {t("undo")}
              </Button>
            )}
            <Button asChild size="sm" variant="secondary">
              <Link href={ROUTES.TABLE_DETAIL(table.id)}>{t("table.open")}</Link>
            </Button>
          </div>
        }
      />
      <ResultRows>
        {changes.map((change) => (
          <RecordRow key={change.id} table={table} change={change} />
        ))}
      </ResultRows>
    </ResultCard>
  );
}

function RecordRow({ table, change }: { table: TableRead; change: RecordChange }) {
  const t = useTranslations("chat.resultCards");
  const text = useCellText();
  const { record } = useTableRecord(table.id, change.id);
  const { revisions } = useRecordRevisions(table.id, change.id);
  const live = table.columns.filter((column) => !column.archived);
  const primary = live.find((column) => column.type === "text") ?? live[0];
  const name = record && primary ? text(primary, record.values[primary.id] ?? null) : "";
  const created = change.from === 1;
  const cells = created
    ? live
        .filter((column) => column.id !== primary?.id && record?.values[column.id] != null)
        .slice(0, 2)
        .map((column) => ({ column, before: null, after: record?.values[column.id] ?? null }))
    : changedCells(revisions, change, live);

  return (
    <ResultRow className="flex-wrap gap-y-1.5">
      <Link
        href={ROUTES.TABLE_RECORD(table.id, change.id)}
        className="min-w-0 flex-1 basis-32 truncate font-medium underline-offset-2 hover:underline"
      >
        {name || t("untitled")}
      </Link>
      {created && (
        <Badge variant="success" className="sm:order-last">
          {t("record.new")}
        </Badge>
      )}
      <span className="flex min-w-0 flex-col items-end gap-1.5 max-sm:w-full max-sm:items-start">
        {cells.map(({ column, before, after }) => (
          <span key={column.id} className="flex max-w-full min-w-0 items-center gap-2 text-[13px]">
            <span className="text-muted-foreground shrink-0">{column.label}</span>
            {!created && before !== null && before !== "" && (
              <>
                <del className="text-muted-foreground max-w-32 truncate">
                  {text(column, before)}
                </del>
                <ArrowRight className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
              </>
            )}
            <CellNow column={column} value={after} plain={created} />
          </span>
        ))}
      </span>
    </ResultRow>
  );
}

function CellNow({
  column,
  value,
  plain,
}: {
  column: ColumnDef;
  value: CellValue;
  plain: boolean;
}) {
  const t = useTranslations("chat.resultCards");
  const text = useCellText();
  if (value === null || value === "")
    return <span className="text-muted-foreground">{t("record.emptied")}</span>;
  const chips = selectChips(column, value);
  if (chips) return <span className="min-w-0">{chips}</span>;
  if (plain) return <span className="max-w-48 truncate">{text(column, value)}</span>;
  return (
    <ins className="bg-success/12 text-success-ink max-w-48 truncate rounded-md px-1.5 py-0.5 font-medium no-underline">
      {text(column, value)}
    </ins>
  );
}

/** Each cell the turn's revisions touched: its first value before them, its last after. */
function changedCells(
  revisions: {
    revision: number;
    before: Record<string, CellValue>;
    after: Record<string, CellValue>;
  }[],
  change: RecordChange,
  columns: ColumnDef[],
) {
  const mine = revisions
    .filter((entry) => entry.revision >= change.from && entry.revision <= change.to)
    .sort((a, b) => a.revision - b.revision);
  return columns.flatMap((column) => {
    const touched = mine.filter((entry) => column.id in entry.after || column.id in entry.before);
    const first = touched[0];
    const last = touched.at(-1);
    if (!first || !last) return [];
    return [
      { column, before: first.before[column.id] ?? null, after: last.after[column.id] ?? null },
    ];
  });
}
