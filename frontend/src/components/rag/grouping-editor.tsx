"use client";

import { useState } from "react";
import { ArrowDown, ArrowUp, Undo2, X } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { Badge, Button, Checkbox, Input } from "@/components/ui";
import { FileIcon } from "@/components/files/file-icon";
import { PageNavigation } from "@/components/ui/pagination-bar";
import {
  changeFile,
  moveFile,
  putBack,
  renameGroup,
  takeOut,
  type DraftFile,
  type DraftGroup,
  type GroupingDraft,
} from "@/lib/editions";
import { cn } from "@/lib/utils";
import type { EditionNote, GroupingPreview } from "@/types/editions";

const GROUPS_PER_PAGE = 10;

const NOTES: Record<EditionNote, string> = {
  title_differs: "noteTitleDiffers",
  shares_place: "noteSharesPlace",
  not_indexed: "noteNotIndexed",
  size_differs: "noteSizeDiffers",
  leaves_group: "noteLeavesGroup",
};

type Edit = (change: (draft: GroupingDraft) => GroupingDraft) => void;

/** What the preview comes to, over the whole knowledge base. */
function Totals({ preview }: { preview: GroupingPreview }) {
  const t = useTranslations("editions");
  const { documents, leaving_search, returning_to_search, unmatched } = preview.totals;
  return (
    <p className="text-muted-foreground text-sm" role="status">
      {[
        t("totalDocuments", { count: documents }),
        t("totalLeaving", { count: leaving_search }),
        returning_to_search > 0 && t("totalReturning", { count: returning_to_search }),
        unmatched > 0 && t("totalUnmatched", { count: unmatched }),
      ]
        .filter(Boolean)
        .join(" · ")}
    </p>
  );
}

/** Whether a search reads this file once the change is saved. */
function SearchState({ file }: { file: DraftFile }) {
  const t = useTranslations("editions");
  if (file.searched_after) return <Badge variant="success">{t("current")}</Badge>;
  return <Badge>{t(file.searched_now ? "noLongerSearched" : "notSearched")}</Badge>;
}

function FileRow({
  file,
  group,
  index,
  previewed,
  disabled,
  edit,
  onOpen,
}: {
  file: DraftFile;
  group: DraftGroup;
  index: number;
  previewed: boolean;
  disabled: boolean;
  edit: Edit;
  onOpen: (documentId: string) => void;
}) {
  const t = useTranslations("editions");
  const format = useFormatter();
  const name = file.filename;
  const id = file.document_id;
  return (
    <li
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5 sm:flex-nowrap",
        previewed && !file.searched_after && "bg-muted/40",
      )}
    >
      <div className="flex shrink-0 flex-col max-sm:flex-row">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="touch:size-10 size-6"
          aria-label={t("moveUp", { name })}
          disabled={disabled || index === 0}
          onClick={() => edit((draft) => moveFile(draft, group.key, id, -1))}
        >
          <ArrowUp className="size-3.5" aria-hidden />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="touch:size-10 size-6"
          aria-label={t("moveDown", { name })}
          disabled={disabled || index === group.files.length - 1}
          onClick={() => edit((draft) => moveFile(draft, group.key, id, 1))}
        >
          <ArrowDown className="size-3.5" aria-hidden />
        </Button>
      </div>
      <Input
        aria-label={t("labelOf", { name })}
        title={file.label ?? undefined}
        placeholder={t("labelPlaceholder")}
        maxLength={64}
        className="h-9 w-32 shrink-0 md:w-44"
        value={file.label ?? ""}
        disabled={disabled}
        onChange={(event) => {
          const label = event.target.value;
          edit((draft) => changeFile(draft, group.key, id, { label }));
        }}
      />
      <div
        className={cn(
          "min-w-0 flex-1 basis-40 space-y-1",
          previewed && !file.searched_after && "text-muted-foreground",
        )}
      >
        <button
          type="button"
          className="touch:min-h-10 flex max-w-full items-center gap-2 rounded-sm text-start text-sm font-medium hover:underline"
          aria-label={t("open", { name })}
          title={name}
          onClick={() => onOpen(id)}
        >
          <FileIcon name={name} className="size-4 shrink-0" />
          <span className="truncate">{name}</span>
        </button>
        <div className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          <span>
            {t("addedOn", {
              date: format.dateTime(new Date(file.added_at), { dateStyle: "medium" }),
            })}
          </span>
          {index > 0 && (
            <label className="flex items-center gap-1.5">
              <Checkbox
                className="size-3.5"
                checked={file.joined}
                disabled={disabled}
                aria-label={t("sameAsAboveNamed", { name })}
                onCheckedChange={(value) =>
                  edit((draft) => changeFile(draft, group.key, id, { joined: value === true }))
                }
              />
              {t("sameAsAbove")}
            </label>
          )}
          {previewed &&
            file.notes.map((note) => (
              <Badge key={note} variant="warning">
                {t(NOTES[note])}
              </Badge>
            ))}
        </div>
      </div>
      {previewed && <SearchState file={file} />}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="touch:size-10 size-8 shrink-0"
        aria-label={t("takeOut", { name })}
        title={t("takeOut", { name })}
        disabled={disabled}
        onClick={() => edit((draft) => takeOut(draft, group.key, id))}
      >
        <X className="size-4" aria-hidden />
      </Button>
    </li>
  );
}

function GroupCard({
  group,
  previewed,
  disabled,
  edit,
  onOpen,
}: {
  group: DraftGroup;
  previewed: boolean;
  disabled: boolean;
  edit: Edit;
  onOpen: (documentId: string) => void;
}) {
  const t = useTranslations("editions");
  return (
    <section className="overflow-hidden rounded-xl border" aria-label={group.name || undefined}>
      <div className="bg-muted/40 border-b px-3 py-2">
        <Input
          aria-label={t("documentName")}
          placeholder={t("documentName")}
          maxLength={255}
          className="bg-background h-9 font-medium"
          value={group.name}
          disabled={disabled}
          onChange={(event) => {
            const name = event.target.value;
            edit((draft) => renameGroup(draft, group.key, name));
          }}
        />
      </div>
      <ol className="divide-y">
        {group.files.map((file, index) => (
          <FileRow
            key={file.document_id}
            file={file}
            group={group}
            index={index}
            previewed={previewed}
            disabled={disabled}
            edit={edit}
            onOpen={onOpen}
          />
        ))}
      </ol>
    </section>
  );
}

/**
 * Documents and their versions, edited in place - the last thing seen before saving.
 *
 * What the server answered about each file is shown only while `previewed`: an edit
 * makes it a statement about something else, so it goes until the next preview.
 */
export function GroupingEditor({
  draft,
  preview,
  previewed,
  disabled,
  edit,
  onOpen,
}: {
  draft: GroupingDraft;
  preview: GroupingPreview | null;
  /** Whether `preview` is of what is on the screen. */
  previewed: boolean;
  disabled: boolean;
  edit: Edit;
  onOpen: (documentId: string) => void;
}) {
  const t = useTranslations("editions");
  const [wanted, setWanted] = useState("");
  const [page, setPage] = useState(0);
  const groups = draft.groups.filter((group) => group.files.length > 0);
  const text = wanted.trim().toLowerCase();
  const found = text
    ? groups.filter(
        (group) =>
          group.name.toLowerCase().includes(text) ||
          group.files.some((file) => file.filename.toLowerCase().includes(text)),
      )
    : groups;
  const pageCount = Math.max(1, Math.ceil(found.length / GROUPS_PER_PAGE));
  const shownPage = Math.min(page, pageCount - 1);

  return (
    <div className="space-y-4">
      {previewed && preview && <Totals preview={preview} />}
      {groups.length > 1 && (
        <Input
          type="search"
          aria-label={t("find")}
          placeholder={t("find")}
          value={wanted}
          onChange={(event) => {
            setWanted(event.target.value);
            setPage(0);
          }}
        />
      )}
      {found.slice(shownPage * GROUPS_PER_PAGE, (shownPage + 1) * GROUPS_PER_PAGE).map((group) => (
        <GroupCard
          key={group.key}
          group={group}
          previewed={previewed}
          disabled={disabled}
          edit={edit}
          onOpen={onOpen}
        />
      ))}
      {found.length === 0 && groups.length > 0 && (
        <p className="text-muted-foreground py-6 text-center text-sm">{t("noMatch")}</p>
      )}
      {pageCount > 1 && (
        <div className="flex justify-center">
          <PageNavigation
            page={shownPage}
            pageCount={pageCount}
            hasNext={shownPage + 1 < pageCount}
            onPage={setPage}
          />
        </div>
      )}
      {draft.takenOut.length > 0 && (
        <section className="space-y-2" aria-label={t("takenOut")}>
          <h3 className="text-sm font-medium">{t("takenOut")}</h3>
          <p className="text-muted-foreground text-xs">{t("takenOutHint")}</p>
          <ul className="flex flex-wrap gap-2">
            {draft.takenOut.map(({ file }) => (
              <li key={file.document_id} className="max-w-full">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="max-w-full"
                  aria-label={t("putBack", { name: file.filename })}
                  title={t("putBack", { name: file.filename })}
                  disabled={disabled}
                  onClick={() => edit((from) => putBack(from, file.document_id))}
                >
                  <Undo2 className="size-3.5" aria-hidden />
                  <span className="truncate">{file.filename}</span>
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {previewed && preview && preview.unmatched.length > 0 && (
        <details className="rounded-xl border px-3 py-2 text-sm">
          <summary className="touch:min-h-10 cursor-pointer font-medium">
            {t("totalUnmatched", { count: preview.totals.unmatched })}
          </summary>
          <p className="text-muted-foreground mt-1 text-xs">{t("unmatchedHint")}</p>
          <ul className="mt-2 space-y-1">
            {preview.unmatched.map((file) => (
              <li key={file.document_id}>
                <button
                  type="button"
                  className="touch:min-h-10 max-w-full truncate text-start hover:underline"
                  title={file.filename}
                  onClick={() => onOpen(file.document_id)}
                >
                  {file.filename}
                </button>
              </li>
            ))}
          </ul>
          {preview.totals.unmatched > preview.unmatched.length && (
            <p className="text-muted-foreground mt-2 text-xs">
              {t("unmatchedMore", { count: preview.unmatched.length })}
            </p>
          )}
        </details>
      )}
    </div>
  );
}
