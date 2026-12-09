"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Rows3 } from "lucide-react";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Card, CardContent } from "@/components/ui";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { useTable, useTableRecord } from "@/hooks/use-tables";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { recordCellText } from "@/lib/format-cell-value";
import type { RecordRead } from "@/types/tables";
import { RecordFieldList, useRecordEditing } from "../record-fields";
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

  if (tableLoading || recordLoading) return <LoadingState variant="pending" />;
  if (tableError || !table || recordError || !record)
    return (
      <ErrorState
        description={getErrorMessage(tableError ?? recordError, tErrors)}
        cta={{ label: tc("retry"), onClick: () => void invalidate() }}
      />
    );

  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  const first = table.columns.find((column) => !column.archived);
  const title = (first && recordCellText(first, record, boolLabel, locale)) || t("untitled");

  return (
    <div className="mx-auto w-full max-w-6xl">
      <PageHeader
        className="mb-4"
        title={title}
        icon={<ResourceIcon kind="table" icon={table.icon} />}
        breadcrumbs={[
          { label: tp("title"), href: ROUTES.TABLES },
          { label: table.name, href: tableHref },
          { label: title },
        ]}
        actions={
          <Button variant="outline" size="sm" asChild>
            <Link href={`${tableHref}?record=${recordId}`}>
              <Rows3 className="size-3.5" /> {t("openAsRow")}
            </Link>
          </Button>
        }
      />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-4">
          <Card>
            <CardContent className="space-y-5 p-5 sm:p-6">
              <RecordFieldList
                tableId={tableId}
                columns={table.columns}
                record={record}
                canEdit={table.can_edit}
                editing={editing}
              />
            </CardContent>
          </Card>
          <RecordComments tableId={tableId} recordId={record.id} />
        </div>
        <div className="min-w-0 space-y-4">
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
    </div>
  );
}
