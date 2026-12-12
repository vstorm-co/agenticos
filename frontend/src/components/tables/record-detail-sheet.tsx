"use client";

import { Fragment, useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { AlertTriangle, Trash2 } from "lucide-react";
import { toast } from "sonner";
import {
  Button,
  ConfirmDialog,
  Label,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import { useDeferredDelete } from "@/hooks/use-deferred-delete";
import {
  cellProblem,
  isRecordGone,
  isRevisionConflict,
  useRecordMutation,
} from "@/hooks/use-record-mutation";
import { getErrorMessage } from "@/lib/api-error";
import { useTableViewStore } from "@/stores";
import type { RecordConflict } from "@/stores/table-view-store";
import { RecordCellEditor } from "./record-cell-editor";
import { RecordConflictNow } from "./record-conflict-now";
import { TableViewersBar } from "./table-viewers-bar";
import type { CellValue, ColumnDef, RecordRead } from "@/types/tables";
import { recordCellText } from "@/lib/format-cell-value";
import { cn } from "@/lib/utils";
import { DocumentProperties } from "./document-properties";

import { ColumnTypeIcon } from "./column-type-icon";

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
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  const { commit, fetchRecord, readForComparison } = useRecordMutation(tableId);
  const deleteLater = useDeferredDelete(tableId);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  // Why the server refused a field's last value, by `record:column`, shown under it.
  const [refused, setRefused] = useState<Record<string, string>>({});
  const refuse = (key: string, problem: string | null) =>
    setRefused((current) => {
      if (problem === null) {
        if (!(key in current)) return current;
        const { [key]: _gone, ...rest } = current;
        return rest;
      }
      return { ...current, [key]: problem };
    });
  const conflicts = useTableViewStore((state) => state.conflicts);
  const setConflict = useTableViewStore((state) => state.setConflict);
  const clearConflict = useTableViewStore((state) => state.clearConflict);
  // Whether the sheet is open when a write answers - it may have been closed
  // while the write was in flight.
  const openRef = useRef(open);
  useEffect(() => {
    openRef.current = open;
  }, [open]);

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

  function commitField(targetRecord: RecordRead, columnId: string, value: CellValue) {
    const key = `${targetRecord.id}:${columnId}`;
    commit(targetRecord, { [columnId]: value }, { inline: true }).then(
      (updated) => {
        clearConflict(targetRecord.id, columnId);
        refuse(key, null);
        onRecordUpdated(updated);
      },
      (error: unknown) => {
        const problem = cellProblem(error, columnId);
        if (problem !== null) {
          refuse(key, problem);
          return;
        }
        // Anything else but a conflict was already toasted by `useRecordMutation`.
        if (isRevisionConflict(error)) {
          setConflict({
            recordId: targetRecord.id,
            pendingValues: { [columnId]: value },
            fieldId: columnId,
          });
          // A field committed by closing the sheet has no banner left to show
          // this; the edit waits in the store for the record to be reopened.
          if (!openRef.current) toast.error(t("conflictAfterClose"));
        }
      },
    );
  }

  /**
   * The record as the server holds it now, or `null` when reading it failed -
   * which is said, never swallowed. A record that is gone takes its pending
   * edit and the sheet with it: there is nothing left to write it to.
   */
  async function refetch(targetRecord: RecordRead, columnId: string): Promise<RecordRead | null> {
    try {
      const fresh = await fetchRecord(targetRecord.id);
      onRecordUpdated(fresh);
      return fresh;
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      if (isRecordGone(error)) {
        clearConflict(targetRecord.id, columnId);
        onOpenChange(false);
      }
      return null;
    }
  }

  const recordId = record?.id;
  const recordConflicts = recordId ? conflicts[recordId] : undefined;
  const [known, setKnown] = useState<{
    conflicts: Record<string, RecordConflict>;
    record: RecordRead;
  } | null>(null);
  // Reading comparison values must not advance the editors' revision or replace
  // another field's unsubmitted buffer. Only an explicit reload updates the caller.
  const readAgain = useEffectEvent(
    (id: string, pending: Record<string, RecordConflict>, active: () => boolean) => {
      void readForComparison(id).then(
        (fresh) => {
          if (active()) setKnown({ conflicts: pending, record: fresh });
        },
        (error: unknown) => {
          if (!active()) return;
          toast.error(getErrorMessage(error, tErrors));
          if (isRecordGone(error)) {
            for (const fieldId of Object.keys(pending)) clearConflict(id, fieldId);
            onOpenChange(false);
          }
        },
      );
    },
  );
  useEffect(() => {
    if (!open || !recordId || !recordConflicts || !Object.keys(recordConflicts).some(Boolean))
      return;
    let active = true;
    void readAgain(recordId, recordConflicts, () => active);
    return () => {
      active = false;
    };
  }, [open, recordId, recordConflicts]);
  const comparison = known?.conflicts === recordConflicts ? known?.record : undefined;

  /**
   * "Reload and reapply": fetch the record's current state and retry the same
   * edit against its fresh revision. The conflict is cleared only once the
   * retry write has actually landed - `commitField` does that, and re-raises
   * the banner if the retry hits another conflict. A failed refetch leaves the
   * banner (and the typed value) where it was, so the retry is still there.
   */
  async function reloadAndReapply(targetRecord: RecordRead, columnId: string, pending: CellValue) {
    const fresh = await refetch(targetRecord, columnId);
    if (fresh) commitField(fresh, columnId, pending);
  }

  /**
   * Drop the pending edit and let the field land wherever the record's
   * current server value actually places it, rather than the value this
   * sheet's `record` prop was still holding.
   */
  async function discardConflict(targetRecord: RecordRead, columnId: string) {
    clearConflict(targetRecord.id, columnId);
    await refetch(targetRecord, columnId);
  }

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
  const detailColumns = columns
    .filter((column) => !column.archived)
    .toSorted((a, b) => Number(a.type === "rich_text") - Number(b.type === "rich_text"));
  const documentIndex = detailColumns.findIndex((column) => column.type === "rich_text");

  // The shared sheet owns focus and keyboard dismissal; closing still commits the focused field.
  return (
    <Sheet open={open} onOpenChange={close}>
      <SheetContent side="right" className="w-full sm:w-[44rem]">
        <SheetHeader>
          <SheetTitle className="truncate">{heading || t("title")}</SheetTitle>
          <SheetClose onClick={close} />
        </SheetHeader>
        {record && (
          <TableViewersBar
            tableId={tableId}
            recordId={record.id}
            columns={columns}
            className="px-5 pt-3 sm:px-6"
          />
        )}
        {record && (
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain p-5 sm:p-6">
            {detailColumns.map((column, index) => {
              // Keyed per record *and* field: two fields of the same record can
              // each be mid-write, and one landing (or one refusing) must not
              // touch the other's own pending value or banner.
              const conflict = conflicts[record.id]?.[column.id];
              const isConflicted = conflict !== undefined;
              const value = isConflicted
                ? (conflict.pendingValues[column.id] as CellValue)
                : (record.values[column.id] ?? null);
              return (
                <Fragment key={column.id}>
                  {index === documentIndex && <DocumentProperties metadata={record} />}
                  <div
                    className={cn(
                      "space-y-2",
                      column.type === "rich_text"
                        ? "border-t pt-6"
                        : "grid gap-3 sm:grid-cols-[10rem_minmax(0,1fr)] sm:items-start",
                    )}
                  >
                    <Label htmlFor={`cell-${column.id}`} className="flex items-center gap-1.5">
                      <ColumnTypeIcon type={column.type} className="text-muted-foreground" />
                      {column.label}
                    </Label>
                    <RecordCellEditor
                      key={`${record.id}:${column.id}`}
                      tableId={tableId}
                      column={column}
                      metadata={record}
                      showDocumentMetadata={false}
                      value={value}
                      links={record.links?.[column.id]}
                      disabled={!canEdit}
                      error={refused[`${record.id}:${column.id}`]}
                      onChange={(next) => commitField(record, column.id, next)}
                    />
                    {isConflicted && (
                      <div className="bg-destructive/10 text-destructive space-y-1.5 rounded-md p-2 text-xs">
                        <div className="flex items-center gap-1.5">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                          <span>{t("conflict")}</span>
                        </div>
                        {comparison !== undefined && (
                          <RecordConflictNow column={column} record={comparison} />
                        )}
                        <div className="flex gap-2">
                          <Button
                            type="button"
                            variant="link"
                            size="sm"
                            className="h-auto p-0 text-xs"
                            onClick={() => {
                              const pending = conflict.pendingValues[column.id] as CellValue;
                              void reloadAndReapply(record, column.id, pending);
                            }}
                          >
                            {t("reloadAndReapply")}
                          </Button>
                          <Button
                            type="button"
                            variant="link"
                            size="sm"
                            className="h-auto p-0 text-xs"
                            onClick={() => void discardConflict(record, column.id)}
                          >
                            {t("discard")}
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>
                </Fragment>
              );
            })}
            {documentIndex < 0 && <DocumentProperties metadata={record} />}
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
