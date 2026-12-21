"use client";

import { useCallback, useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Maximize2, Trash2 } from "lucide-react";
import {
  Button,
  ConfirmDialog,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import { useDeferredDelete } from "@/hooks/use-deferred-delete";
import { ROUTES } from "@/lib/constants";
import { TableViewersBar } from "./table-viewers-bar";
import { recordCellText } from "@/lib/format-cell-value";
import type { ColumnDef, RecordRead } from "@/types/tables";
import { RecordFieldList, useRecordEditing } from "./record-fields";

/**
 * The one editing surface every view type shares: a full-row form, one
 * `RecordCellEditor` per live column. Each field commits on its own - not one
 * "Save" for the whole row - so a stale revision refuses (and is offered a
 * retry) scoped to the one field that changed, per the acceptance criterion
 * that a refused write must not lose an edit sitting beside it in the same
 * sheet.
 */
export function RecordDetailSheet({
  tableId,
  columns,
  record,
  open,
  onOpenChange,
  canEdit,
  onRecordUpdated,
}: {
  tableId: string;
  columns: ColumnDef[];
  record: RecordRead | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  canEdit: boolean;
  /**
   * Called with the record as the server now holds it - after every successful
   * field commit, and after a reload - so the caller can advance its own copy
   * of `record` (typically the same state `onOpenRecord` seeded). A commit can
   * land after the sheet closed, so the caller must not treat this as "open".
   */
  onRecordUpdated: (record: RecordRead) => void;
}) {
  const t = useTranslations("tables.sheet");
  const tCells = useTranslations("tables.cells");
  const locale = useLocale();
  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  const deleteLater = useDeferredDelete(tableId);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  /**
   * Close the sheet, committing a focused field first. Text and number fields
   * commit on blur, so blurring the focused one queues its write through the
   * same per-record chain every other commit takes - it is not lost with the
   * field when the sheet unmounts it.
   */
  const close = useCallback(() => {
    const focused = document.activeElement;
    if (focused instanceof HTMLElement) focused.blur();
    onOpenChange(false);
  }, [onOpenChange]);

  const editing = useRecordEditing({
    tableId,
    record,
    open,
    onRecordUpdated,
    onGone: () => onOpenChange(false),
  });
  const { comparison } = editing;

  /**
   * Delete the open record, with a few seconds to undo: sent against the
   * revision on screen, so a record someone changed meanwhile is kept.
   */
  function deleteRecord(targetRecord: RecordRead) {
    setConfirmingDelete(false);
    deleteLater([targetRecord]);
    onOpenChange(false);
  }

  // Named by what its first column holds - "Northwind" - the way a row is read.
  const first = columns.find((column) => !column.archived);
  const headingRecord = comparison ?? record;
  const heading =
    headingRecord && first ? recordCellText(first, headingRecord, boolLabel, locale) : "";

  // The shared sheet owns focus and keyboard dismissal; closing still commits the focused field.
  return (
    <Sheet open={open} onOpenChange={close}>
      <SheetContent side="right" className="w-full sm:w-[44rem]">
        <SheetHeader>
          <SheetTitle className="truncate">{heading || t("title")}</SheetTitle>
          {record && (
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto shrink-0 max-sm:size-11 max-sm:rounded-full max-sm:p-0"
              asChild
            >
              <Link href={ROUTES.TABLE_RECORD(tableId, record.id)} onClick={close}>
                <Maximize2 aria-hidden className="size-4 sm:size-3.5" />{" "}
                <span className="max-sm:sr-only">{t("openAsPage")}</span>
              </Link>
            </Button>
          )}
          <SheetClose onClick={close} />
        </SheetHeader>
        {record && (
          <TableViewersBar
            tableId={tableId}
            recordId={record.id}
            columns={columns}
            className="px-4 pt-3 sm:px-6"
          />
        )}
        {record && (
          <div className="min-h-0 w-full min-w-0 flex-1 space-y-5 overflow-y-auto overscroll-contain p-4 sm:p-6">
            <RecordFieldList
              tableId={tableId}
              columns={columns}
              record={record}
              canEdit={canEdit}
              editing={editing}
            />
          </div>
        )}
        {record && canEdit && (
          <div className="border-border mt-auto border-t px-4 py-3">
            <Button variant="destructive-ghost" size="sm" onClick={() => setConfirmingDelete(true)}>
              <Trash2 className="size-3.5" /> {t("delete")}
            </Button>
            <ConfirmDialog
              open={confirmingDelete}
              onOpenChange={setConfirmingDelete}
              title={t("deleteTitle")}
              description={t("deleteDescription")}
              confirmLabel={t("delete")}
              destructive
              onConfirm={() => deleteRecord(record)}
            />
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
