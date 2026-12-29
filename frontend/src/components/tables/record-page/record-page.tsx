"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Check, Rows3 } from "lucide-react";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { useDurableTasks, useLiveTasks } from "@/hooks/use-durable-tasks";
import { useTable, useTableRecord } from "@/hooks/use-tables";
import { useViewing } from "@/hooks/use-table-viewers";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { recordCellText } from "@/lib/format-cell-value";
import type { RecordRead } from "@/types/tables";
import { cardHeading } from "../kanban-card";
import { RecordFieldList, useRecordEditing } from "../record-fields";
import { TableViewersBar } from "../table-viewers-bar";
import { RecordActivity } from "./record-activity";
import { RecordComments } from "./record-comments";
import { RecordLinkedFrom } from "./record-linked-from";

/** Whichever copy of the record is newer: the one read, or the one the last write returned. */
function newest(read: RecordRead | undefined, written: RecordRead | null): RecordRead | null {
  if (!read) return written;
  if (!written || written.id !== read.id) return read;
  return written.revision >= read.revision ? written : read;
}

/**
 * One record as a page of its own: its fields with the document last, the
 * conversation about it, what changed and who changed it, and what links here.
 * Fields commit one by one against the record's revision, exactly as in the
 * table's sheet, so a field someone changed meanwhile says so instead of being
 * overwritten.
 */
export function RecordPage({ tableId, recordId }: { tableId: string; recordId: string }) {
  const t = useTranslations("pages.tables.record");
  const tp = useTranslations("pages.tables");
  const tCells = useTranslations("tables.cells");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const locale = useLocale();
  const router = useRouter();
  const { table, isLoading: tableLoading, error: tableError, invalidate } = useTable(tableId);
  const {
    record: read,
    isLoading: recordLoading,
    error: recordError,
    refetch: refetchRecord,
  } = useTableRecord(tableId, recordId);
  const [written, setWritten] = useState<RecordRead | null>(null);
  const record = newest(read, written);
  const tableHref = ROUTES.TABLE_DETAIL(tableId);
  const editing = useRecordEditing({
    tableId,
    record,
    open: true,
    onRecordUpdated: (updated) =>
      setWritten((current) =>
        current && current.id === updated.id && current.revision > updated.revision
          ? current
          : updated,
      ),
    onGone: () => router.push(tableHref),
  });
  // Opened as a page, the table's own view is gone, so this page says where the
  // reader is; otherwise colleagues are told they left while they keep editing.
  useViewing({ tableId, recordId, columnId: null });

  if (tableLoading || recordLoading) return <LoadingState variant="pending" />;
  if (tableError || !table || recordError || !record)
    return (
      <ErrorState
        description={getErrorMessage(tableError ?? recordError, tErrors)}
        // Either read can be the one that failed: retry both.
        cta={{
          label: tc("retry"),
          onClick: () => void Promise.all([invalidate(), refetchRecord()]),
        }}
      />
    );

  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  const live = table.columns.filter((column) => !column.archived);
  // Named as a card names it: a numbered record by its first text, its key aside.
  const heading = live[0] ? cardHeading(record, live[0], live.slice(1)) : null;
  const text = (column: (typeof live)[number] | null | undefined) =>
    column ? recordCellText(column, record, boolLabel, locale) : "";
  const title = text(heading?.headline) || t("untitled");
  const key = text(heading?.keyColumn);

  return (
    <div className="mx-auto w-full max-w-4xl">
      <PageHeader
        className="mb-4"
        title={title}
        icon={<ResourceIcon kind="table" icon={table.icon} />}
        breadcrumbs={[
          { label: tp("title"), href: ROUTES.TABLES },
          { label: table.name, href: tableHref },
          { label: key || title },
        ]}
        secondaryActions={
          <Button variant="outline" asChild>
            <Link href={`${tableHref}?record=${recordId}`}>
              <Rows3 className="size-4" aria-hidden /> {t("openAsRow")}
            </Link>
          </Button>
        }
        actions={<MarkDone tableId={tableId} recordId={recordId} />}
      />
      <TableViewersBar
        tableId={tableId}
        recordId={record.id}
        columns={table.columns}
        className="mb-3"
      />
      {/* The page is the document: its properties on top, then the conversation, the
          history and what links here as its sections, each to the page's own edge. */}
      <div className="divide-y [--card-pad:0rem]">
        <div className="pb-6">
          <RecordFieldList
            tableId={tableId}
            columns={table.columns}
            record={record}
            canEdit={table.can_edit}
            editing={editing}
            layout="properties"
          />
        </div>
        <RecordComments tableId={tableId} recordId={record.id} />
        <div data-tour="record-activity">
          <RecordActivity
            tableId={tableId}
            record={record}
            columns={table.columns}
            canEdit={table.can_edit}
          />
        </div>
        <RecordLinkedFrom tableId={tableId} recordId={record.id} />
      </div>
    </div>
  );
}

/** The one step a task's page leads with, on a board the reader may edit. */
function MarkDone({ tableId, recordId }: { tableId: string; recordId: string }) {
  const { boards } = useDurableTasks();
  const board = boards.data?.find((candidate) => candidate.table_id === tableId);
  return board?.can_edit ? <MarkTaskDone tableId={tableId} recordId={recordId} /> : null;
}

function MarkTaskDone({ tableId, recordId }: { tableId: string; recordId: string }) {
  const t = useTranslations("pages.tables.record");
  const { update } = useDurableTasks();
  const task = useLiveTasks(tableId, [recordId]).get(recordId);
  if (!task || task.status === "done" || task.status === "cancelled") return null;
  return (
    <Button loading={update.isPending} onClick={() => update.mutate({ task, status: "done" })}>
      <Check className="size-4" aria-hidden />
      {t("markDone")}
    </Button>
  );
}
