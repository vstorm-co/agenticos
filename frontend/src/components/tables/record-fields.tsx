"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { AlertTriangle, ChevronDown } from "lucide-react";
import { toast } from "sonner";
import { Button, Label } from "@/components/ui";
import {
  cellProblem,
  isRecordGone,
  isRevisionConflict,
  useRecordMutation,
} from "@/hooks/use-record-mutation";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { useTableViewStore } from "@/stores";
import type { RecordConflict } from "@/stores/table-view-store";
import type { CellValue, ColumnDef, RecordRead } from "@/types/tables";
import { ColumnTypeIcon } from "./column-type-icon";
import { TableDirectiveFences } from "./directives/directive-fences";
import { RecordDraftTarget } from "./directives/agent-draft";
import { DocumentProperties } from "./document-properties";
import { RecordCellEditor } from "./record-cell-editor";
import { RecordConflictNow } from "./record-conflict-now";

/**
 * Editing one record field by field, as the record sheet and the record page share it.
 *
 * Each field commits on its own - not one "Save" for the whole row - so a stale
 * revision refuses (and is offered a retry) scoped to the one field that changed,
 * and a refused write never loses an edit sitting beside it. `open` is whether the
 * surface is still showing the record when a write answers; `onGone` is called when
 * the record turns out to be deleted.
 */
export function useRecordEditing({
  tableId,
  record,
  open,
  onRecordUpdated,
  onGone,
}: {
  tableId: string;
  record: RecordRead | null;
  open: boolean;
  onRecordUpdated: (record: RecordRead) => void;
  onGone: () => void;
}) {
  const t = useTranslations("tables.sheet");
  const tErrors = useTranslations("errors");
  const { commit, fetchRecord, readForComparison } = useRecordMutation(tableId);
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

  function commitField(
    targetRecord: RecordRead,
    columnId: string,
    value: CellValue,
    draftedByRunId?: string,
  ) {
    const key = `${targetRecord.id}:${columnId}`;
    return commit(targetRecord, { [columnId]: value }, { inline: true, draftedByRunId }).then(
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
            draftedByRunId,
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
        onGone();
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
            onGone();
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
  async function reloadAndReapply(
    targetRecord: RecordRead,
    columnId: string,
    pending: CellValue,
    draftedByRunId?: string,
  ) {
    const fresh = await refetch(targetRecord, columnId);
    // An agent's draft retried as it was is still the agent's; a person who typed
    // over it since wrote through `onChange`, which credits them (#3959 review).
    if (fresh) commitField(fresh, columnId, pending, draftedByRunId);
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

  return { comparison, conflicts, refused, commitField, reloadAndReapply, discardConflict };
}

export type RecordEditing = ReturnType<typeof useRecordEditing>;

/**
 * A record page's properties: a name and its value on one line, the value reading as
 * text until it is hovered or focused. What a value has under it - a refusal, a
 * conflict - keeps to the value's side.
 */
const PROPERTY_CELL =
  "grid min-w-0 grid-cols-[8.5rem_minmax(0,1fr)] items-start [&>:nth-child(n+3)]:col-start-2";
const PROPERTY_LABEL = "text-muted-foreground flex min-h-10 items-center gap-2 text-sm font-normal";
const QUIET_FIELDS = cn(
  "[&_:is(input,textarea,[role=combobox],[aria-haspopup])]:border-transparent",
  "[&_:is(input,textarea,[role=combobox],[aria-haspopup])]:bg-transparent",
  "[&_:is(input,textarea,[role=combobox],[aria-haspopup])]:shadow-none",
  "[&_:is(input,textarea,[role=combobox],[aria-haspopup])]:hover:bg-muted/60",
  "[&_:is(input,textarea,[role=combobox],[aria-haspopup])]:focus:border-input",
  "[&_:is(input,textarea,[role=combobox],[aria-haspopup])]:focus:bg-field",
  // A choice sits where its value ends, its chevron shown only on the row's hover.
  "[&_[role=combobox]]:w-fit [&_[role=combobox]]:max-w-full [&_[role=combobox]]:gap-2",
  "[&_[role=combobox]>svg:last-child]:opacity-0 hover:[&_[role=combobox]>svg:last-child]:opacity-60",
  // A read-only value lines up with the editable ones' text.
  "[&_p[id]]:px-3",
);

/**
 * One editor per live column, the document last, with each field's refusal and conflict.
 * As `properties`, the fields that were empty when the record opened wait behind one
 * button: a page of blanks hid the few values it was opened for.
 */
export function RecordFieldList({
  tableId,
  columns,
  record,
  canEdit,
  editing,
  layout = "form",
  titled,
}: {
  tableId: string;
  columns: ColumnDef[];
  record: RecordRead;
  canEdit: boolean;
  editing: RecordEditing;
  /** `properties` lays the short fields out as a strip, the document below it. */
  layout?: "form" | "properties";
  /** The column the page already shows as its title, and edits there. */
  titled?: string;
}) {
  const properties = layout === "properties";
  const t = useTranslations("tables.sheet");
  const { comparison, conflicts, refused, commitField, reloadAndReapply, discardConflict } =
    editing;
  const draftTarget = {
    tableId,
    recordId: record.id,
    accept: (columnId: string, value: string, runId: string) =>
      commitField(record, columnId, value, runId),
  };
  const detailColumns = columns
    .filter((column) => !column.archived)
    .toSorted((a, b) => Number(a.type === "rich_text") - Number(b.type === "rich_text"));
  const documentIndex = detailColumns.findIndex((column) => column.type === "rich_text");
  const documents = documentIndex < 0 ? [] : detailColumns.slice(documentIndex);
  const troubled = (id: string) =>
    conflicts[record.id]?.[id] !== undefined || `${record.id}:${id}` in refused;
  // A title that was refused has its field back, where the reason is.
  const short = detailColumns
    .slice(0, detailColumns.length - documents.length)
    .filter((column) => column.id !== titled || troubled(column.id));
  const isEmpty = (column: ColumnDef) => {
    const value = record.values[column.id];
    return (
      value === undefined ||
      value === null ||
      value === "" ||
      (Array.isArray(value) && !value.length)
    );
  };
  const [blank] = useState(() => new Set(short.filter(isEmpty).map((column) => column.id)));
  const [showBlank, setShowBlank] = useState(false);
  const hidden =
    properties && !showBlank
      ? short.filter((column) => blank.has(column.id) && isEmpty(column) && !troubled(column.id))
      : [];
  const field = (column: ColumnDef) => {
    // Keyed per record *and* field: two fields of the same record can
    // each be mid-write, and one landing (or one refusing) must not
    // touch the other's own pending value or banner.
    const conflict = conflicts[record.id]?.[column.id];
    const isConflicted = conflict !== undefined;
    const value = isConflicted
      ? (conflict.pendingValues[column.id] as CellValue)
      : (record.values[column.id] ?? null);
    return (
      <div
        key={column.id}
        className={cn(
          "min-w-0 [overflow-wrap:anywhere] [&_input]:max-w-full [&_input]:min-w-0 [&>*]:min-w-0",
          column.type === "rich_text"
            ? cn("group/document relative space-y-2", properties ? "mt-8" : "border-t pt-6")
            : properties
              ? cn(PROPERTY_CELL, QUIET_FIELDS, column.type === "long_text" && "col-span-full")
              : "grid grid-cols-1 gap-3 space-y-2 sm:grid-cols-[10rem_minmax(0,1fr)] sm:items-start",
        )}
      >
        <Label
          htmlFor={`cell-${column.id}`}
          className={cn(
            "flex items-center gap-2",
            properties && column.type !== "rich_text" && PROPERTY_LABEL,
          )}
        >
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
          <div className="border-border bg-card space-y-2 rounded-lg border p-2.5 text-xs">
            <div className="flex items-center gap-2">
              <AlertTriangle aria-hidden className="text-destructive h-3.5 w-3.5 shrink-0" />
              <span>{t("conflict")}</span>
            </div>
            {comparison !== undefined && <RecordConflictNow column={column} record={comparison} />}
            <div className="flex gap-2">
              <Button
                type="button"
                variant="link"
                size="sm"
                className="h-auto p-0 text-xs"
                onClick={() => {
                  const pending = conflict.pendingValues[column.id] as CellValue;
                  void reloadAndReapply(record, column.id, pending, conflict.draftedByRunId);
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
    );
  };
  return (
    <TableDirectiveFences recordId={record.id}>
      <RecordDraftTarget.Provider value={canEdit ? draftTarget : null}>
        {properties ? (
          <>
            <div className="grid gap-x-10 md:grid-cols-2">
              {short.filter((column) => !hidden.includes(column)).map(field)}
            </div>
            {hidden.length > 0 && (
              <Button
                type="button"
                variant="ghost"
                className="text-muted-foreground -ms-3 px-3 font-normal"
                onClick={() => setShowBlank(true)}
              >
                <ChevronDown className="size-4" aria-hidden />
                {t("showEmpty", { count: hidden.length })}
              </Button>
            )}
          </>
        ) : (
          <>
            {short.map(field)}
            <DocumentProperties metadata={record} />
          </>
        )}
        {documents.map(field)}
      </RecordDraftTarget.Provider>
    </TableDirectiveFences>
  );
}
