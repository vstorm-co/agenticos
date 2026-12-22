"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, Skeleton } from "@/components/ui";
import {
  GroupingActions,
  GroupingDialogFrame,
  GroupingProblem,
  NamePicker,
} from "@/components/rag/grouping-dialog-parts";
import { GroupingEditor } from "@/components/rag/grouping-editor";
import { useDocumentSearch, useEditions, useGroupingDraft } from "@/hooks/use-editions";
import { getErrorMessage } from "@/lib/api-error";
import {
  addedFile,
  addFiles,
  draftGroups,
  takeOut,
  type DraftFile,
  type GroupingDraft,
} from "@/lib/editions";
import type { KBDocument } from "@/types";

/** What the dialog opens on: a document, files to make one of, or both. */
export interface GroupingTarget {
  groupId: string | null;
  files: DraftFile[];
  /** A file of the document that is not a version of it. */
  takeOutId?: string;
}

/** A listed file as one that is added to a document. */
export function listedFile(doc: KBDocument): DraftFile {
  return addedFile({
    document_id: doc.id,
    filename: doc.filename,
    added_at: doc.created_at,
    chunk_count: doc.chunk_count,
    searched_now: doc.edition ? doc.edition.searched : doc.vector_document_id !== null,
  });
}

interface DialogProps {
  kbId: string;
  onClose: () => void;
  onOpenFile: (documentId: string) => void;
}

/**
 * Say by hand which files are versions of one document, and in which order.
 *
 * Opened on a document, it is read first, so that nothing it holds is missing from
 * what is saved.
 */
export function DocumentGroupDialog({
  target,
  ...props
}: DialogProps & { target: GroupingTarget }) {
  const t = useTranslations("editions");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [groupId, setGroupId] = useState(target.groupId);
  const { data, error, isPlaceholderData, refetch } = useEditions(
    props.kbId,
    { group_id: groupId ?? undefined, limit: 1, waiting_limit: 0 },
    groupId !== null,
  );
  const group = groupId === null || isPlaceholderData ? undefined : data?.groups[0];
  const gone = groupId !== null && data && !isPlaceholderData && !group;

  if (groupId !== null && !group) {
    return (
      <GroupingDialogFrame
        title={t("handTitle")}
        description={t("handDescription")}
        busy={false}
        onClose={props.onClose}
        footer={null}
      >
        {error || gone ? (
          <div className="flex flex-wrap items-center justify-between gap-3 py-6" role="alert">
            <p className="text-sm">{error ? getErrorMessage(error, tErrors) : t("groupGone")}</p>
            {error && (
              <Button variant="outline" size="sm" onClick={() => void refetch()}>
                {tc("retry")}
              </Button>
            )}
          </div>
        ) : (
          <div className="space-y-3" aria-busy>
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        )}
      </GroupingDialogFrame>
    );
  }

  const [stored] = group ? draftGroups([group]) : [];
  const start = stored ?? {
    key: "new",
    id: null,
    name: "",
    files: [],
  };
  // The lists they are chosen from show the newest first; here the oldest comes first.
  const arrived = target.files.toSorted((a, b) => a.added_at.localeCompare(b.added_at));
  let initial: GroupingDraft = addFiles({ groups: [start], takenOut: [] }, start.key, arrived);
  if (target.takeOutId) initial = takeOut(initial, start.key, target.takeOutId);
  return (
    <GroupByHand
      key={groupId ?? "new"}
      {...props}
      initial={initial}
      previewFirst={target.takeOutId !== undefined}
      onPickDocument={stored ? undefined : setGroupId}
    />
  );
}

function GroupByHand({
  kbId,
  initial,
  previewFirst,
  onClose,
  onOpenFile,
  onPickDocument,
}: DialogProps & {
  initial: GroupingDraft;
  /** There is nothing left to arrange: show at once what it comes to. */
  previewFirst: boolean;
  onPickDocument?: (groupId: string) => void;
}) {
  const t = useTranslations("editions");
  const grouping = useGroupingDraft(kbId, initial);
  const { draft, preview, current, busy, error, outdated, edit, show, save } = grouping;
  const asked = useRef(false);
  useEffect(() => {
    if (previewFirst && !asked.current) {
      asked.current = true;
      void show();
    }
  }, [previewFirst, show]);

  const [group] = draft.groups;
  const nameless = draft.groups.some((each) => each.files.length > 0 && each.name.trim() === "");
  const [fileText, setFileText] = useState("");
  const files = useDocumentSearch(kbId, fileText);
  const addable = (files.data?.items ?? []).filter(
    (doc) => !group?.files.some((file) => file.document_id === doc.id),
  );
  const [documentText, setDocumentText] = useState("");
  const documents = useEditions(
    kbId,
    { name_contains: documentText, limit: 8, waiting_limit: 0 },
    documentText !== "",
  );

  return (
    <GroupingDialogFrame
      title={t("handTitle")}
      description={t("handDescription")}
      busy={busy === "save"}
      onClose={onClose}
      footer={
        <GroupingActions
          current={current}
          hasPreview={preview !== null}
          busy={busy}
          disabled={nameless}
          onClose={onClose}
          onPreview={() => void show()}
          onSave={() =>
            void save().then((saved) => {
              if (!saved) return;
              toast.success(t("saved"));
              onClose();
            })
          }
        />
      }
    >
      <GroupingProblem error={error} outdated={outdated} />
      {onPickDocument && !preview && (
        <NamePicker
          label={t("existingDocument")}
          disabled={busy !== null}
          asked={documentText}
          onAsk={setDocumentText}
          items={(documents.data?.groups ?? []).flatMap((each) =>
            each.id === null
              ? []
              : [
                  {
                    id: each.id,
                    name: each.name,
                    hint: t("fileCount", { count: each.files.length }),
                  },
                ],
          )}
          isLoading={documents.isFetching}
          isError={documents.isError}
          onPick={onPickDocument}
        />
      )}
      <GroupingEditor
        draft={draft}
        preview={preview}
        previewed={current}
        disabled={busy !== null}
        edit={edit}
        onOpen={onOpenFile}
      />
      {group && (
        <NamePicker
          label={t("addFile")}
          disabled={busy !== null}
          asked={fileText}
          onAsk={setFileText}
          items={addable.map((doc) => ({
            id: doc.id,
            name: doc.filename,
            hint: doc.edition?.document,
          }))}
          isLoading={files.isFetching}
          isError={files.isError}
          onPick={(id) => {
            const doc = addable.find((each) => each.id === id);
            if (doc) edit((from) => addFiles(from, group.key, [listedFile(doc)]));
          }}
        />
      )}
    </GroupingDialogFrame>
  );
}
