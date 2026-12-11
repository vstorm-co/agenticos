"use client";

import { useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Alert, AlertDescription, Button } from "@/components/ui";
import { isRevisionConflict, useRecordMutation } from "@/hooks/use-record-mutation";
import { getErrorMessage } from "@/lib/api-error";
import type { CellValue, ColumnDef, RecordRead } from "@/types/tables";

import { RecordConflictNow } from "./record-conflict-now";

/** A record moved on a calendar or a timeline: enough to write it and name it. */
export interface DatedRecord {
  id: string;
  revision: number;
  title: string;
}

export interface DatedConflict<T extends DatedRecord> {
  record: T;
  values: Record<string, CellValue>;
  /** The record as it is now, once read; null while reading or when the read failed. */
  now: RecordRead | null;
}

/**
 * Writing a dragged record's dates through the ordinary record update. A move
 * someone else's change beat is kept as a conflict with the record as it is now,
 * so the viewer can move it again on the fresh revision or keep their change.
 */
export function useDatedWrite<T extends DatedRecord>(tableId: string) {
  const tErrors = useTranslations("errors");
  const [conflict, setConflict] = useState<DatedConflict<T> | null>(null);
  const { commit, fetchRecord } = useRecordMutation(tableId);
  // Settles once the write and the refetch it caused have, refused or not.
  const write = (record: T, values: Record<string, CellValue>): Promise<void> =>
    commit(record, values).then(
      () => setConflict((current) => (current?.record.id === record.id ? null : current)),
      async (error: unknown) => {
        if (!isRevisionConflict(error)) return;
        setConflict({ record, values, now: null });
        // Without the record as it is now there is nothing to move again from;
        // the notice stays, offering only to keep the other change.
        const now = await fetchRecord(record.id).catch((reason: unknown) => {
          toast.error(getErrorMessage(reason, tErrors));
          return null;
        });
        setConflict((current) =>
          current?.record.id === record.id ? { ...current, now } : current,
        );
      },
    );
  return { conflict, write, dismiss: () => setConflict(null), fetchRecord };
}

/** The notice a refused move leaves: the value stored now, and the two ways on. */
export function DatedConflictAlert<T extends DatedRecord>({
  conflict,
  column,
  untitled,
  onWrite,
  onDismiss,
}: {
  conflict: DatedConflict<T>;
  /** The column whose stored value is shown beside the notice. */
  column: ColumnDef | undefined;
  untitled: string;
  onWrite: (record: T, values: Record<string, CellValue>) => void;
  onDismiss: () => void;
}) {
  const t = useTranslations("tables.dated");
  const now = conflict.now;
  return (
    <Alert className="m-3 flex flex-col gap-2" data-dated-conflict>
      <AlertDescription className="flex items-center gap-1.5">
        <AlertTriangle className="size-4 shrink-0" aria-hidden />
        {t("conflict", { title: conflict.record.title || untitled })}
      </AlertDescription>
      {now && column && <RecordConflictNow column={column} record={now} />}
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="outline"
          disabled={!now}
          onClick={() =>
            now && onWrite({ ...conflict.record, revision: now.revision }, conflict.values)
          }
        >
          {t("reapply")}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDismiss}>
          {t("discard")}
        </Button>
      </div>
    </Alert>
  );
}
