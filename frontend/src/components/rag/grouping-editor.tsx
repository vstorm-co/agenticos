"use client";

import { useState } from "react";
import { ArrowDown, ArrowUp, Undo2, X } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { Badge, Button, Checkbox, Input } from "@/components/ui";
import { FileIcon } from "@/components/files/file-icon";
import { PageNavigation } from "@/components/ui/pagination-bar";
import {
  canMove,
  currentFiles,
  givenLabel,
  isCopy,
  moveFile,
  putBack,
  relabelFile,
  relateFiles,
  renameGroup,
  takeOut,
  versionsOf,
  type DraftFile,
  type DraftGroup,
  type GroupingDraft,
} from "@/lib/editions";
import { cn } from "@/lib/utils";
import type { GroupingPreview } from "@/types/editions";

const GROUPS_PER_PAGE = 10;
/** Fewer than this are found by looking. */
const SEARCH_FROM = 5;

/** What the row does not say already: not that a file shares a version or is not indexed. */
const NOTES = {
  title_differs: "noteTitleDiffers",
  size_differs: "noteSizeDiffers",
  leaves_group: "noteLeavesGroup",
} as const;

type Edit = (change: (draft: GroupingDraft) => GroupingDraft) => void;

/** What the preview comes to, over the whole knowledge base. */
function Totals({ preview }: { preview: GroupingPreview }) {
  const t = useTranslations("editions");
  const { documents, leaving_search, returning_to_search, unmatched } = preview.totals;
  return (
    <p className="text-muted-foreground text-sm" role="status">
      {[
        t("totalDocuments", { count: documents }),
        leaving_search > 0 && t("totalLeaving", { count: leaving_search }),
        returning_to_search > 0 && t("totalReturning", { count: returning_to_search }),
        unmatched > 0 && t("totalUnmatched", { count: unmatched }),
      ]
        .filter(Boolean)
        .join(" · ")}
    </p>
  );
}

/** What a file is to a normal search, with a hint that says what follows from it. */
export function SearchBadge({ state }: { state: "current" | "older" | "duplicate" | "waiting" }) {
  const t = useTranslations("editions");
  const { label, hint, variant } = {
    current: { label: "current", hint: "currentHint", variant: "success" },
    older: { label: "older", hint: "olderHint", variant: "outline" },
    duplicate: { label: "duplicate", hint: "duplicateHint", variant: "warning" },
    waiting: { label: "noteNotIndexed", hint: "notIndexedHint", variant: "outline" },
  }[state] as { label: string; hint: string; variant: "success" | "outline" | "warning" };
  return (
    <Badge variant={variant} title={t(hint)}>
      {t(label)}
    </Badge>
  );
}

/** What this file repeats, with a way back to being a version of its own. */
function FileRelationNote({
  file,
  version,
  disabled,
  onOwn,
}: {
  file: DraftFile;
  version: DraftFile[];
  disabled: boolean;
  onOwn: () => void;
}) {
  const t = useTranslations("editions");
  const [first] = version;
  if (!file.joined || !first) return null;
  return (
    <span className="flex max-w-full min-w-0 items-center gap-1.5">
      <span className="truncate" title={first.filename}>
        {t(isCopy(file, version) ? "duplicateOf" : "sameVersionAs", { name: first.filename })}
      </span>
      <Button
        type="button"
        variant="link"
        size="sm"
        className="touch:min-h-10 h-auto shrink-0 p-0 text-xs"
        aria-label={t("ownVersionOf", { name: file.filename })}
        disabled={disabled}
        onClick={onOwn}
      >
        {t("ownVersion")}
      </Button>
    </span>
  );
}

function FileRow({
  file,
  group,
  versions,
  current,
  previewed,
  ticked,
  onTick,
  disabled,
  edit,
  onOpen,
}: {
  file: DraftFile;
  group: DraftGroup;
  versions: DraftFile[][];
  /** Whether a normal search will read it. */
  current: boolean;
  previewed: boolean;
  /** Undefined when there is no other file to compare it with. */
  ticked: boolean | undefined;
  onTick: (ticked: boolean) => void;
  disabled: boolean;
  edit: Edit;
  onOpen: (documentId: string) => void;
}) {
  const t = useTranslations("editions");
  const format = useFormatter();
  const name = file.filename;
  const id = file.document_id;
  const at = versions.findIndex((version) => version.includes(file));
  const state = current
    ? "current"
    : !file.indexed
      ? "waiting"
      : isCopy(file, versions[at] ?? [])
        ? "duplicate"
        : "older";
  return (
    <li
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5 sm:flex-nowrap",
        !current && "bg-muted/40",
        file.joined && "ps-8",
      )}
    >
      {ticked !== undefined && (
        <Checkbox
          className="shrink-0"
          checked={ticked}
          disabled={disabled}
          aria-label={t("select", { name })}
          onCheckedChange={(value) => onTick(value === true)}
        />
      )}
      <div className="flex shrink-0 flex-col max-sm:flex-row">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="touch:size-10 size-6"
          aria-label={t("moveUp", { name })}
          disabled={disabled || !canMove(group.files, id, -1)}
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
          disabled={disabled || !canMove(group.files, id, 1)}
          onClick={() => edit((draft) => moveFile(draft, group.key, id, 1))}
        >
          <ArrowDown className="size-3.5" aria-hidden />
        </Button>
      </div>
      <div className="w-32 shrink-0 space-y-1 md:w-40">
        {givenLabel(file.label ?? "", name) === null && (
          <p className="text-muted-foreground text-xs font-medium">
            {t("versionBadge", { number: versions.length - at })}
          </p>
        )}
        <Input
          aria-label={t("labelOf", { name })}
          title={file.label ?? undefined}
          placeholder={t("labelPlaceholder")}
          maxLength={64}
          className="h-8"
          value={file.label ?? ""}
          disabled={disabled}
          onChange={(event) => {
            const label = event.target.value;
            edit((draft) => relabelFile(draft, group.key, id, label));
          }}
        />
      </div>
      <div className={cn("min-w-0 flex-1 basis-40 space-y-1", !current && "text-muted-foreground")}>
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
              date: format.dateTime(new Date(file.added_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })}
          </span>
          <FileRelationNote
            file={file}
            version={versions[at] ?? []}
            disabled={disabled}
            onOwn={() => edit((draft) => relateFiles(draft, group.key, [id], "own"))}
          />
          {previewed &&
            file.notes
              .filter((note) => note in NOTES)
              .map((note) => (
                <Badge key={note} variant="warning">
                  {t(NOTES[note as keyof typeof NOTES])}
                </Badge>
              ))}
        </div>
      </div>
      <SearchBadge state={state} />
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
  const versions = versionsOf(group.files);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  // As they are listed, so that the first is the one the others are duplicates of.
  const chosen = group.files.map((file) => file.document_id).filter((id) => ticked.has(id));
  const relate = (relation: "duplicate" | "same") => {
    edit((draft) => relateFiles(draft, group.key, chosen, relation));
    setTicked(new Set());
  };
  // The server's word once it has answered; until then the same rule worked out here.
  const read = previewed
    ? new Set(group.files.filter((file) => file.searched_after).map((file) => file.document_id))
    : currentFiles(group.files);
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
        {group.files.map((file) => (
          <FileRow
            key={file.document_id}
            file={file}
            group={group}
            versions={versions}
            current={read.has(file.document_id)}
            previewed={previewed}
            ticked={group.files.length > 1 ? ticked.has(file.document_id) : undefined}
            onTick={(on) =>
              setTicked((from) => {
                const next = new Set(from);
                if (on) next.add(file.document_id);
                else next.delete(file.document_id);
                return next;
              })
            }
            disabled={disabled}
            edit={edit}
            onOpen={onOpen}
          />
        ))}
      </ol>
      {group.files.length > 1 && (
        <div className="bg-muted/40 flex min-h-12 flex-wrap items-center gap-2 border-t px-3 py-2">
          {chosen.length < 2 ? (
            <p className="text-muted-foreground text-xs">{t("tickHint")}</p>
          ) : (
            <>
              <Button
                type="button"
                size="sm"
                variant="outline"
                title={t("markDuplicatesHint")}
                disabled={disabled}
                onClick={() => relate("duplicate")}
              >
                {t("markDuplicates")}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                title={t("markSameHint")}
                disabled={disabled}
                onClick={() => relate("same")}
              >
                {t("markSame")}
              </Button>
              <p className="text-muted-foreground text-xs">{t("markDuplicatesHint")}</p>
            </>
          )}
        </div>
      )}
    </section>
  );
}

/**
 * Documents and their versions, the newest first, edited in place - the last thing seen
 * before saving.
 *
 * Which file is current follows every edit at once. The server's notes and totals are
 * shown only while `previewed`: an edit makes them a statement about something else.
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
      {groups.length >= SEARCH_FROM && (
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
            {t("unmatchedTitle", { count: preview.totals.unmatched })}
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
