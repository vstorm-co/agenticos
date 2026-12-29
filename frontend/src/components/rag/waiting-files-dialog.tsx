"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Checkbox,
  ConfirmDialog,
  DialogFooter,
  Input,
  PAGE_SIZE,
  Skeleton,
} from "@/components/ui";
import { PaginationBar } from "@/components/ui/pagination-bar";
import { FileIcon } from "@/components/files/file-icon";
import { GroupingDialogFrame } from "@/components/rag/grouping-dialog-parts";
import { useEditions, useSaveChange } from "@/hooks/use-editions";
import { getErrorMessage } from "@/lib/api-error";
import { addedFile, type DraftFile } from "@/lib/editions";
import type { EditionFile } from "@/types/editions";

/** The files in no document that nobody has decided about, and the two things to say of them. */
export function WaitingFilesDialog({
  kbId,
  mayEdit,
  onClose,
  onOpenFile,
  onAdd,
}: {
  kbId: string;
  mayEdit: boolean;
  onClose: () => void;
  onOpenFile: (documentId: string) => void;
  /** Make these versions of a document, in the dialog that does. */
  onAdd: (files: DraftFile[]) => void;
}) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [text, setText] = useState("");
  const [page, setPage] = useState(0);
  const [checked, setChecked] = useState(new Map<string, EditionFile>());
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const saveChange = useSaveChange(kbId);
  const { data, error, isFetching, refetch } = useEditions(kbId, {
    limit: 1,
    name_contains: text.trim(),
    waiting_skip: page * PAGE_SIZE,
    waiting_limit: PAGE_SIZE,
  });
  const files = data?.waiting ?? [];
  const total = data?.waiting_total ?? 0;
  const chosen = [...checked.values()];

  if (confirming) {
    return (
      <ConfirmDialog
        open
        onOpenChange={() => setConfirming(false)}
        title={t("notAVersionTitle", { count: chosen.length })}
        description={t("notAVersionBody")}
        confirmLabel={t("notAVersionOfAnything")}
        loading={busy}
        onConfirm={async () => {
          setBusy(true);
          try {
            await saveChange({ groups: [], not_editions: chosen.map((f) => f.document_id) });
            setChecked(new Map());
            setPage(0);
            setConfirming(false);
          } catch (reason) {
            toast.error(getErrorMessage(reason, tErrors));
          } finally {
            setBusy(false);
          }
        }}
      >
        <ul className="max-h-60 list-disc space-y-1 overflow-y-auto ps-5 text-sm">
          {chosen.map((file) => (
            <li key={file.document_id} className="break-words">
              {file.filename}
            </li>
          ))}
        </ul>
      </ConfirmDialog>
    );
  }

  return (
    <GroupingDialogFrame
      title={t("waitingTitle")}
      description={t("waitingDescription")}
      busy={false}
      onClose={onClose}
      footer={
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {tc("close")}
          </Button>
          {mayEdit && total > 0 && (
            <>
              <Button
                variant="outline"
                disabled={chosen.length === 0}
                onClick={() => setConfirming(true)}
              >
                {t("notAVersionOfAnything")}
              </Button>
              <Button
                disabled={chosen.length === 0}
                onClick={() => onAdd(chosen.map((file) => addedFile(file)))}
              >
                {t("addToDocument")}
              </Button>
            </>
          )}
        </DialogFooter>
      }
    >
      <Input
        type="search"
        aria-label={tc("search")}
        placeholder={tc("search")}
        maxLength={255}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setPage(0);
        }}
      />
      {error ? (
        <div className="flex flex-wrap items-center justify-between gap-3 py-6" role="alert">
          <p className="text-sm">{getErrorMessage(error, tErrors)}</p>
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            {tc("retry")}
          </Button>
        </div>
      ) : !data ? (
        <div className="space-y-2" aria-busy>
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-12 w-full" />
        </div>
      ) : files.length === 0 ? (
        <p className="text-muted-foreground py-6 text-center text-sm">
          {t(text.trim() ? "noMatch" : "waitingEmpty")}
        </p>
      ) : (
        <ul className="divide-y rounded-xl border">
          {files.map((file) => (
            <li key={file.document_id} className="flex items-center gap-3 px-3 py-2">
              {mayEdit && (
                <Checkbox
                  checked={checked.has(file.document_id)}
                  aria-label={t("select", { name: file.filename })}
                  onCheckedChange={(value) =>
                    setChecked((from) => {
                      const next = new Map(from);
                      if (value) next.set(file.document_id, file);
                      else next.delete(file.document_id);
                      return next;
                    })
                  }
                />
              )}
              <FileIcon name={file.filename} className="size-4 shrink-0" />
              <button
                type="button"
                className="touch:min-h-10 min-w-0 truncate text-start text-sm hover:underline"
                aria-label={t("open", { name: file.filename })}
                title={file.filename}
                onClick={() => onOpenFile(file.document_id)}
              >
                {file.filename}
              </button>
            </li>
          ))}
        </ul>
      )}
      {total > PAGE_SIZE && (
        <PaginationBar
          page={page}
          pageSize={PAGE_SIZE}
          total={total}
          isLoading={isFetching}
          onPage={setPage}
        />
      )}
    </GroupingDialogFrame>
  );
}
