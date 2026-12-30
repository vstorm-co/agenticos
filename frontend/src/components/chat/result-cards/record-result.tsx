"use client";

import { useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowRight, ChevronDown, Table2, Undo2 } from "lucide-react";

import { useCellText } from "@/components/chat/tool-results/table-call-data";
import { selectChips } from "@/components/tables/option-chip";
import { Badge, Button } from "@/components/ui";
import { useTable } from "@/hooks";
import {
  useChangedRecords,
  useUndoRecordChanges,
  type ChangedRecord,
} from "@/hooks/use-record-page";
import { useTableRecords } from "@/hooks/use-table-records";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { CellValue, ColumnDef, RecordRead, TableRead } from "@/types/tables";
import { FilledCells } from "./filled-cells";
import { RecordsTable } from "./records-table";
import {
  ResultCard,
  ResultCardLoading,
  ResultHeader,
  ResultMark,
  ResultRow,
  ResultRows,
} from "./result-card";
import { ResultGate } from "./result-gate";

/** A record's span of revisions one turn wrote: `from` is the first of them, `to` the last. */
export interface RecordChange {
  id: string;
  from: number;
  to: number;
}

/** Past this, or when some were added and some changed, one line with the counts says it. */
const SHOWN = 3;
/** The most rows the agent is watched filling in. */
const FILLED = 6;
const COLUMNS = 4;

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

interface Cell {
  column: ColumnDef;
  before: CellValue;
  after: CellValue;
}

const blank = (value: CellValue) => value === null || value === "";

function RecordCard({ table, changes }: { table: TableRead; changes: RecordChange[] }) {
  const t = useTranslations("chat.resultCards");
  const undo = useUndoRecordChanges(table.id);
  const [open, setOpen] = useState(false);
  // Any number may be behind one line; they are read once somebody opens it.
  const { items, isLoading } = useChangedRecords(
    table.id,
    changes,
    open || changes.length <= FILLED,
  );
  const live = table.columns.filter((column) => !column.archived);
  const primary = live.find((column) => column.type === "text") ?? live[0];
  // A record the turn created has nothing to go back to; deleting it is not an undo.
  const added = changes.filter((change) => change.from === 1).length;
  const changed = changes.filter((change) => change.from > 1);
  const rows = items.map((item) => ({ ...item, cells: changedCells(item.revisions, live) }));
  const filling = !isLoading && added === 0 ? filledCells(rows, primary) : null;
  const brief = filling === null && (changes.length > SHOWN || (added > 0 && changed.length > 0));
  const piece = added === changes.length && !brief;
  const what =
    added === changes.length
      ? t("record.added", { count: added })
      : added === 0
        ? t("record.changed", { count: changed.length })
        : t("record.both", { changed: changed.length, added });
  const undoButton = table.can_edit && changed.length > 0 && !undo.isSuccess && (
    <Button
      size="sm"
      variant="ghost"
      disabled={undo.isPending}
      onClick={() => undo.mutate(changed)}
    >
      <Undo2 aria-hidden />
      {t("undo")}
    </Button>
  );
  const list = (
    <ResultRows>
      {rows.map((row) => (
        <RecordRow key={row.change.id} table={table} row={row} columns={live} primary={primary} />
      ))}
    </ResultRows>
  );

  // Whether the agent filled cells in or changed them is known once they are read.
  if (isLoading && added === 0 && changes.length > 1 && changes.length <= FILLED)
    return <ResultCardLoading label={t("loading")} />;
  if (brief)
    return (
      <section
        aria-label={table.name}
        className={cn("w-full max-w-xl min-w-0", open && "bg-card rounded-2xl border")}
      >
        <div className={cn("flex min-h-11 items-center gap-3 text-sm", open && "px-4 py-2")}>
          <Table2 className="text-muted-foreground size-4.5 shrink-0" aria-hidden />
          <p className="min-w-0 flex-1">
            <Link
              href={ROUTES.TABLE_DETAIL(table.id)}
              className="font-medium underline-offset-2 hover:underline"
            >
              {table.name}
            </Link>
            <span className="text-muted-foreground"> · {what}</span>
          </p>
          {undoButton}
          <Button
            size="sm"
            variant="ghost"
            aria-expanded={open}
            onClick={() => setOpen((shown) => !shown)}
          >
            {t(open ? "record.hide" : "record.show")}
            <ChevronDown
              className={cn(
                "transition-transform motion-reduce:transition-none",
                open && "rotate-180",
              )}
              aria-hidden
            />
          </Button>
        </div>
        {open && list}
      </section>
    );

  return (
    <ResultCard label={table.name}>
      <ResultHeader
        mark={<ResultMark icon={Table2} />}
        title={table.name}
        subtitle={what}
        action={
          <div className="flex items-center gap-1">
            {undoButton}
            <Button asChild size="sm" variant="secondary">
              <Link href={ROUTES.TABLE_DETAIL(table.id)}>{t("table.open")}</Link>
            </Button>
          </div>
        }
      />
      {piece ? (
        <AddedRows
          table={table}
          columns={live.slice(0, COLUMNS)}
          records={rows.flatMap(({ record }) => (record ? [record] : []))}
        />
      ) : filling ? (
        <div className="overflow-x-auto border-t">
          <FilledCells {...filling} />
        </div>
      ) : (
        list
      )}
    </ResultCard>
  );
}

/** The piece of the table the new rows went into, between rows that were already there. */
function AddedRows({
  table,
  columns,
  records,
}: {
  table: TableRead;
  columns: ColumnDef[];
  records: RecordRead[];
}) {
  const added = new Set(records.map(({ id }) => id));
  const { records: around } = useTableRecords(table.id, {
    columns: columns.map((column) => column.id),
    limit: 2 + records.length,
  });
  const others = around.filter(({ id }) => !added.has(id)).slice(0, 2);
  return (
    <div className="overflow-x-auto border-t">
      <RecordsTable
        columns={columns}
        records={[...others.slice(0, 1), ...records, ...others.slice(1)]}
        added={added}
      />
    </div>
  );
}

type Row = ChangedRecord & { cells: Cell[] };

/**
 * The rows as a table with its empty cells written in, when that is all the turn did:
 * two rows or more, and nothing in those cells before it.
 */
function filledCells(rows: Row[], primary: ColumnDef | undefined) {
  if (!primary || rows.length < 2 || rows.length > FILLED) return null;
  const records: RecordRead[] = [];
  const columns = new Map<string, ColumnDef>();
  const filled: string[] = [];
  for (const { record, cells } of rows) {
    if (!record || cells.length === 0) return null;
    records.push(record);
    for (const { column, before, after } of cells) {
      if (!blank(before) || blank(after) || column.id === primary.id) return null;
      columns.set(column.id, column);
      filled.push(`${record.id}:${column.id}`);
    }
  }
  return columns.size < COLUMNS
    ? { columns: [primary, ...columns.values()], records, filled }
    : null;
}

function RecordRow({
  table,
  row: { change, record, cells },
  columns,
  primary,
}: {
  table: TableRead;
  row: Row;
  columns: ColumnDef[];
  primary: ColumnDef | undefined;
}) {
  const t = useTranslations("chat.resultCards");
  const text = useCellText();
  const name = record && primary ? text(primary, record.values[primary.id] ?? null) : "";
  const created = change.from === 1;
  const shown = created
    ? columns
        .filter((column) => column.id !== primary?.id && record?.values[column.id] != null)
        .slice(0, 2)
        .map((column) => ({ column, before: null, after: record?.values[column.id] ?? null }))
    : cells;

  return (
    <ResultRow className="flex-wrap gap-y-2">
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
      <span className="flex min-w-0 flex-col items-end gap-2 max-sm:w-full max-sm:items-start">
        {shown.map(({ column, before, after }) => (
          <span key={column.id} className="flex max-w-full min-w-0 items-center gap-2 text-sm">
            <span className="text-muted-foreground shrink-0">{column.label}</span>
            {!created && !blank(before) && (
              <>
                <del
                  data-value-was
                  className="text-muted-foreground max-w-32 truncate line-through"
                >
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
  if (blank(value)) return <span className="text-muted-foreground">{t("record.emptied")}</span>;
  const chips = selectChips(column, value);
  if (chips)
    return (
      <span data-value-now={!plain || undefined} className="min-w-0">
        {chips}
      </span>
    );
  if (plain) return <span className="max-w-48 truncate">{text(column, value)}</span>;
  return (
    <ins
      data-value-now
      className="bg-success/12 text-success-ink max-w-48 truncate rounded-md px-1.5 py-0.5 font-medium no-underline"
    >
      {text(column, value)}
    </ins>
  );
}

/** Each cell the turn's revisions touched: its first value before them, its last after. */
function changedCells(revisions: ChangedRecord["revisions"], columns: ColumnDef[]): Cell[] {
  const mine = revisions.toSorted((a, b) => a.revision - b.revision);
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
