"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import { useCallback, useRef, useState, type ReactNode } from "react";
import { CheckCircle2, CircleDashed, FileText, Loader2, TriangleAlert, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { FileIcon } from "@/components/files/file-icon";
import { BesideOriginal, ParsedCounts, ParsedPreview } from "@/components/kb/beside-original";
import { StoredJson } from "@/components/kb/file-viewer";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { useParseDocuments, type UploadProgress } from "@/hooks/use-knowledge-bases";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_WINDOW } from "@/lib/dialog-sizes";
import { resolveFileKind } from "@/lib/file-kinds";
import { qk } from "@/lib/query-keys";
import { ragStatus } from "@/lib/rag-status";
import { getKBDocument, getParsedKBDocument, indexKBDocument } from "@/lib/rag-api";
import { cn } from "@/lib/utils";
import type { KBDocument } from "@/types";

/** One file added to the preview: in flight, stored, or refused by the upload. */
export interface StagedFile {
  key: string;
  filename: string;
  upload: "uploading" | "stored" | "failed";
  /** The tracked document, once the upload answered with one. */
  documentId?: string;
  error?: string;
}

/**
 * The files the upload preview holds, uploaded one after another as stored originals.
 *
 * Kept by the page rather than the dialog because the page is where files arrive -
 * its button, its file input and a drag onto it - and a second batch dropped while
 * the dialog is open joins the first instead of replacing it.
 */
export function useStagedUploads(upload: (file: File) => Promise<string | undefined>) {
  const tErrors = useTranslations("errors");
  const [items, setItems] = useState<StagedFile[]>([]);
  const nextKey = useRef(0);

  const settle = (key: string, change: Partial<StagedFile>) =>
    setItems((prev) => prev.map((item) => (item.key === key ? { ...item, ...change } : item)));

  const add = useCallback(
    async (files: File[]) => {
      const staged = files.map((file) => ({
        file,
        item: { key: `${nextKey.current++}`, filename: file.name, upload: "uploading" as const },
      }));
      setItems((prev) => [...prev, ...staged.map(({ item }) => item)]);
      for (const {
        file,
        item: { key },
      } of staged) {
        try {
          const documentId = await upload(file);
          settle(key, documentId ? { upload: "stored", documentId } : { upload: "failed" });
        } catch (error) {
          settle(key, { upload: "failed", error: getErrorMessage(error, tErrors) });
        }
      }
    },
    [upload, tErrors],
  );

  const remove = useCallback(
    (key: string) => setItems((prev) => prev.filter((item) => item.key !== key)),
    [],
  );
  const clear = useCallback(() => setItems([]), []);

  return { items, add, remove, clear };
}

/** A staged file the server has stored, so it has a document to parse and index. */
type StoredFile = StagedFile & { documentId: string };

function isStored(item: StagedFile): item is StoredFile {
  return item.documentId !== undefined;
}

type FileState =
  | "uploading"
  | "uploadFailed"
  | "stored"
  | "parsing"
  | "parsed"
  | "parseFailed"
  | "indexing"
  | "indexed"
  | "indexFailed";

function fileState(item: StagedFile, row: KBDocument | undefined): FileState {
  if (item.upload === "uploading") return "uploading";
  if (item.upload === "failed") return "uploadFailed";
  // Past `stored`, the index is what the document is: a preview parse no longer applies.
  if (row !== undefined && row.status !== "stored") {
    const { tone } = ragStatus(row.status);
    if (tone === "progress") return "indexing";
    return tone === "success" ? "indexed" : "indexFailed";
  }
  if (row?.parse_state === "parsing") return "parsing";
  if (row?.parse_state === "parsed") return "parsed";
  if (row?.parse_state === "failed") return "parseFailed";
  return "stored";
}

const POLL_MS = 1500;

interface ParsePreviewDialogProps {
  kbId: string;
  /** Named in the title of a batch; an opened document names it where it is known. */
  kbName?: string;
  items: StagedFile[];
  progress?: UploadProgress[];
  /** Take one file out of the batch, deleting its stored original if there is one. */
  onRemove: (item: StagedFile) => void;
  onClose: () => void;
  /** One document of the list opened, rather than a batch just added: see `DocumentPreviewDialog`. */
  document?: KBDocument;
  /**
   * The files queued for indexing, for the page to take out of the preview and show
   * indexing. Named rather than "the batch": files added while these were sent stay.
   */
  onIndexed: (indexed: StagedFile[]) => void;
  /** Open the knowledge base's settings; absent for somebody who may not edit them. */
  onOpenSettings?: () => void;
  /**
   * Shown to somebody who may read the knowledge base but not edit it: the parse
   * and index actions are left out, as the API would refuse both.
   */
  readOnly?: boolean;
}

/**
 * Upload, parse, look, then index.
 *
 * Files land here as stored originals: kept, but not in the index. "Parse" runs the
 * collection's parser and splitter without embedding anything, and each file can
 * then be read beside what it became - the chunks numbered, because where the
 * splitter cut is half of what decides a retrieval. "Index" sends the batch on;
 * closing keeps the files stored, to index later from the list.
 */
export function ParsePreviewDialog({
  kbId,
  kbName,
  items,
  progress,
  onRemove,
  onClose,
  onIndexed,
  onOpenSettings,
  document,
  readOnly = false,
}: ParsePreviewDialogProps) {
  const t = useTranslations("kb");
  const tErrors = useTranslations("errors");
  const parseDocuments = useParseDocuments(kbId);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const tf = useTranslations("files");
  // Include new arrivals by default, but never undo the user's choice as each upload settles.
  const [excluded, setExcluded] = useState(new Set<string>());

  const rows = useQueries({
    queries: items.filter(isStored).map(({ documentId }) => ({
      queryKey: qk.kb.documentRow(kbId, documentId),
      queryFn: () => getKBDocument(kbId, documentId),
      // The list's row, so an opened document shows its state at once.
      initialData: document?.id === documentId ? document : undefined,
      refetchInterval: (query: { state: { data?: KBDocument } }) =>
        query.state.data?.parse_state === "parsing" ||
        ragStatus(query.state.data?.status ?? "").tone === "progress"
          ? POLL_MS
          : false,
    })),
  });
  const rowById = new Map<string, KBDocument>();
  for (const { data } of rows) if (data) rowById.set(data.id, data);
  const rowOf = (item: StagedFile) =>
    item.documentId === undefined ? undefined : rowById.get(item.documentId);

  const states = items.map((item) => ({ item, state: fileState(item, rowOf(item)) }));
  const selected = items.find((item) => item.key === selectedKey) ?? items[0];
  const included = states.filter(({ item }) => !excluded.has(item.key));
  const allSelected = included.length === items.length;
  const storedIn = (...wanted: FileState[]) =>
    included.flatMap(({ item, state }) => (isStored(item) && wanted.includes(state) ? [item] : []));
  const parsable = storedIn("stored", "parseFailed");
  // A file still parsing counts: the button waits for it rather than leaving it out.
  const indexable = storedIn("stored", "parsed", "parseFailed", "parsing");
  const settling = included.some(({ state }) => state === "uploading" || state === "parsing");
  const uploading = included.some(({ state }) => state === "uploading");

  const parse = async (targets: StoredFile[]) => {
    setBusy(true);
    try {
      await parseDocuments(targets.map((target) => target.documentId));
    } finally {
      setBusy(false);
    }
  };

  const index = async () => {
    setBusy(true);
    const queued: StagedFile[] = [];
    try {
      for (const item of indexable) {
        try {
          await indexKBDocument(item.documentId);
          queued.push(item);
        } catch (error) {
          toast.error(getErrorMessage(error, tErrors));
        }
      }
    } finally {
      setBusy(false);
    }
    if (queued.length > 0) {
      toast.success(t("previewIndexQueued", { count: queued.length }));
      onIndexed(queued);
    }
  };

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className={DIALOG_WINDOW}>
        <DialogHeader className="shrink-0 pr-10">
          <DialogTitle className="truncate">
            {document ? document.filename : t("previewTitle", { name: kbName ?? "" })}
          </DialogTitle>
          <DialogDescription>
            {!document
              ? t("previewDescription")
              : kbName
                ? t("previewDocumentDescription", { name: kbName })
                : t("previewDocumentPlain")}
          </DialogDescription>
          {document && selected !== undefined && (
            <div className="flex items-center gap-2">
              <StateIcon state={fileState(selected, rowOf(selected))} />
              <StateLabel state={fileState(selected, rowOf(selected))} row={rowOf(selected)} />
            </div>
          )}
        </DialogHeader>

        <div
          className={cn(
            "grid min-h-0 flex-1 gap-3",
            document
              ? "grid-rows-[minmax(0,1fr)]"
              : "grid-rows-[auto_minmax(0,1fr)] md:grid-cols-[14rem_minmax(0,1fr)] md:grid-rows-1",
          )}
        >
          {/* One opened document needs no list beside it: its name is the title. */}
          {!document && (
            <div className="flex min-h-0 min-w-0 flex-col gap-1">
              {!readOnly && (items.length > 1 || !allSelected) && (
                <label className="text-muted-foreground flex min-h-9 items-center gap-2 px-2 text-xs font-medium">
                  <Checkbox
                    aria-label={tf("selectAll")}
                    checked={allSelected || (included.length > 0 && "indeterminate")}
                    disabled={busy}
                    onCheckedChange={(checked) =>
                      setExcluded(new Set(checked ? [] : items.map(({ key }) => key)))
                    }
                  />
                  {tf("selectedCount", { count: included.length })}
                </label>
              )}
              <ul
                className="max-h-40 min-h-0 scrollbar-thin space-y-1 overflow-y-auto md:max-h-none"
                aria-label={t("previewFiles")}
              >
                {states.map(({ item, state }) => (
                  <li key={item.key} className="group flex items-center gap-1 ps-2">
                    {!readOnly && (items.length > 1 || !allSelected) && (
                      <Checkbox
                        aria-label={tf("selectNamed", { name: item.filename })}
                        disabled={busy}
                        checked={!excluded.has(item.key)}
                        onCheckedChange={(checked) =>
                          setExcluded((previous) => {
                            const next = new Set(previous);
                            if (checked) next.delete(item.key);
                            else next.add(item.key);
                            return next;
                          })
                        }
                      />
                    )}
                    <button
                      type="button"
                      aria-current={item.key === selected?.key ? "true" : undefined}
                      onClick={() => setSelectedKey(item.key)}
                      className={cn(
                        "hover:bg-muted flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-2 text-left",
                        item.key === selected?.key && "bg-muted",
                      )}
                    >
                      <span className="bg-muted relative flex h-8 w-8 shrink-0 items-center justify-center rounded-md">
                        <FileIcon name={item.filename} className="text-muted-foreground h-4 w-4" />
                        <span className="bg-card absolute -right-1 -bottom-1 rounded-full">
                          <StateIcon state={state} />
                        </span>
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="text-foreground block truncate text-sm">
                          {item.filename}
                        </span>
                        <StateLabel
                          state={state}
                          row={rowOf(item)}
                          percent={
                            state === "uploading"
                              ? progress?.find((entry) => entry.filename === item.filename)?.percent
                              : undefined
                          }
                        />
                      </span>
                    </button>
                    {!readOnly && state !== "uploading" && state !== "parsing" ? (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 shrink-0"
                        aria-label={t("previewRemove", { name: item.filename })}
                        disabled={busy}
                        onClick={() => onRemove(item)}
                      >
                        <X className="h-3.5 w-3.5" />
                      </Button>
                    ) : (
                      <span aria-hidden className="size-7 shrink-0" />
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {selected !== undefined && (
            <SelectedFile
              key={selected.key}
              kbId={kbId}
              item={selected}
              row={rowOf(selected)}
              state={fileState(selected, rowOf(selected))}
              busy={busy}
              onParse={
                readOnly
                  ? undefined
                  : () => {
                      if (isStored(selected)) void parse([selected]);
                    }
              }
              onOpenSettings={onOpenSettings}
            />
          )}
        </div>

        <DialogFooter className="shrink-0 items-center gap-2 sm:justify-between">
          <p className="text-muted-foreground text-xs">
            {!document || (!readOnly && indexable.length > 0) ? t("previewCloseHint") : null}
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              {t("previewClose")}
            </Button>
            {/* One document parses from its own pane; a batch has a button for all. */}
            {!document && !readOnly && (
              <Button
                variant="outline"
                disabled={busy || uploading || parsable.length === 0}
                onClick={() => void parse(parsable)}
              >
                {allSelected
                  ? t("previewParseAll")
                  : t("previewParseSelected", { count: parsable.length })}
              </Button>
            )}
            {!readOnly && (!document || indexable.length > 0) && (
              <Button
                disabled={busy || settling || indexable.length === 0}
                onClick={() => void index()}
              >
                {busy && <Loader2 className="h-4 w-4 animate-spin" />}
                {t("previewIndex", { count: indexable.length })}
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function StateLabel({
  state,
  row,
  percent,
}: {
  state: FileState;
  row: KBDocument | undefined;
  percent?: number | null;
}) {
  const t = useTranslations("kb");
  const tStatus = useTranslations("ragStatus");
  const withParser = (label: string) => (row?.parser ? `${label} · ${row.parser}` : label);
  const label = {
    uploading: t("previewUploading"),
    uploadFailed: t("previewUploadFailed"),
    stored: t("previewNotParsed"),
    parsing: t("previewParsing"),
    parseFailed: t("previewParseFailed"),
    parsed: withParser(t("parsed")),
    indexing: tStatus("processing"),
    indexed: withParser(tStatus("done")),
    indexFailed: tStatus("error"),
  }[state];
  return (
    <span className="text-muted-foreground block truncate text-xs tabular-nums" title={label}>
      {label}
      {percent != null && ` ${percent}%`}
    </span>
  );
}

function StateIcon({ state }: { state: FileState }) {
  if (state === "uploading" || state === "parsing" || state === "indexing")
    return <Loader2 className="text-muted-foreground h-3.5 w-3.5 shrink-0 animate-spin" />;
  if (state === "uploadFailed" || state === "parseFailed" || state === "indexFailed")
    return <TriangleAlert className="text-destructive h-3.5 w-3.5 shrink-0" />;
  if (state === "parsed" || state === "indexed")
    return <CheckCircle2 className="text-success h-3.5 w-3.5 shrink-0" />;
  return <CircleDashed className="text-muted-foreground h-3.5 w-3.5 shrink-0" />;
}

/**
 * The selected file: the original on one side, what the parser made of it on the other.
 *
 * A PDF's original is drawn page by page and the two sides scroll together; any
 * other file shows as the file viewer shows it.
 */
function SelectedFile({
  kbId,
  item,
  row,
  state,
  busy,
  onParse,
  onOpenSettings,
}: {
  kbId: string;
  item: StagedFile;
  row: KBDocument | undefined;
  state: FileState;
  busy: boolean;
  /** Absent for somebody who may not parse the document. */
  onParse?: () => void;
  onOpenSettings?: () => void;
}) {
  const t = useTranslations("kb");
  const tStatus = useTranslations("ragStatus");
  const tErrors = useTranslations("errors");
  const [asJson, setAsJson] = useState(false);
  const documentId = item.documentId;
  const kind = resolveFileKind(item.filename, row?.filetype);
  const stored = documentId !== undefined && state !== "uploading" && state !== "uploadFailed";
  const readable = state === "parsed" || state === "indexed";
  const { data: parsed, error } = useQuery({
    queryKey: qk.kb.documentParsed(kbId, documentId ?? ""),
    queryFn: () => getParsedKBDocument(kbId, documentId!),
    enabled: stored && readable,
    staleTime: Infinity,
    retry: false,
  });

  if (state === "uploading")
    return (
      <Placeholder
        icon={<Loader2 className="h-5 w-5 animate-spin" />}
        title={t("previewUploading")}
      />
    );
  if (state === "uploadFailed" || documentId === undefined)
    return (
      <Placeholder
        icon={<TriangleAlert className="text-destructive h-5 w-5" />}
        title={t("previewUploadFailed")}
        detail={item.error}
      />
    );

  return (
    <BesideOriginal
      kbId={kbId}
      documentId={documentId}
      filename={item.filename}
      kind={kind}
      pictures={parsed?.pictures ?? []}
      parsedMeta={readable && parsed !== undefined ? <ParsedCounts parsed={parsed} /> : undefined}
      parsedAction={
        <>
          {readable && parsed !== undefined && (
            // The records the store holds, for somebody debugging a retrieval.
            <Button
              size="sm"
              variant={asJson ? "secondary" : "ghost"}
              aria-pressed={asJson}
              data-view-switch="toggle"
              onClick={() => setAsJson((was) => !was)}
            >
              {t("json")}
            </Button>
          )}
          {onParse && (state === "stored" || state === "parsed" || state === "parseFailed") && (
            <Button
              size="sm"
              variant={state === "stored" ? "default" : "outline"}
              disabled={busy}
              onClick={onParse}
            >
              {state === "stored" ? t("previewParse") : t("previewParseAgain")}
            </Button>
          )}
        </>
      }
    >
      {state === "stored" && (
        <Placeholder
          icon={<FileText className="h-5 w-5" />}
          title={t("previewNotParsed")}
          detail={t("previewNotParsedHint")}
        />
      )}
      {state === "parsing" && (
        <Placeholder
          icon={<Loader2 className="h-5 w-5 animate-spin" />}
          title={t("previewParsing")}
          detail={t("previewParsingHint")}
        />
      )}
      {state === "parseFailed" && (
        <Placeholder
          icon={<TriangleAlert className="text-destructive h-5 w-5" />}
          title={t("previewParseFailed")}
          detail={row?.error_message ?? undefined}
        />
      )}
      {state === "indexing" && (
        <Placeholder
          icon={<Loader2 className="h-5 w-5 animate-spin" />}
          title={tStatus("processing")}
          detail={t("previewIndexingHint")}
        />
      )}
      {state === "indexFailed" && (
        <Placeholder
          icon={<TriangleAlert className="text-destructive h-5 w-5" />}
          title={tStatus("error")}
          detail={row?.error_message ?? undefined}
        />
      )}
      {readable &&
        (error !== null ? (
          <Placeholder
            icon={<TriangleAlert className="text-destructive h-5 w-5" />}
            title={t("failedLoadParsedContent")}
            detail={getErrorMessage(error, tErrors)}
          />
        ) : parsed === undefined ? (
          <Placeholder
            icon={<Loader2 className="h-5 w-5 animate-spin" />}
            title={t("previewParsing")}
          />
        ) : asJson ? (
          <StoredJson parsed={parsed} />
        ) : (
          <ParsedPreview
            kbId={kbId}
            documentId={documentId}
            parsed={parsed}
            // An indexed document's pictures were read when it was indexed.
            readsPictures={kind === "pdf" && state === "parsed"}
            onOpenSettings={onOpenSettings}
          />
        ))}
    </BesideOriginal>
  );
}

function Placeholder({ icon, title, detail }: { icon: ReactNode; title: string; detail?: string }) {
  return (
    <div className="text-muted-foreground flex h-full flex-col items-center justify-center gap-2 px-6 py-10 text-center">
      {icon}
      <p className="text-foreground text-sm font-medium">{title}</p>
      {detail && <p className="max-w-md text-xs">{detail}</p>}
    </div>
  );
}

/**
 * One document of the list opened: the same window a batch is added through, so a
 * file reads the same way before it is indexed and after.
 *
 * A stored original can still be parsed and indexed from here; an indexed one shows
 * the chunks its index holds beside the original.
 */
export function DocumentPreviewDialog({
  kbId,
  kbName,
  document,
  onClose,
  onIndexed,
  onOpenSettings,
  mayEdit,
}: {
  kbId: string;
  kbName?: string;
  document: KBDocument;
  onClose: () => void;
  onIndexed: () => void;
  onOpenSettings?: () => void;
  /** Whether the reader may edit the knowledge base: parse and index need it. */
  mayEdit: boolean;
}) {
  const items: StagedFile[] = [
    { key: document.id, filename: document.filename, upload: "stored", documentId: document.id },
  ];
  return (
    <ParsePreviewDialog
      kbId={kbId}
      kbName={kbName}
      items={items}
      document={document}
      onRemove={onClose}
      onClose={onClose}
      onIndexed={onIndexed}
      onOpenSettings={onOpenSettings}
      readOnly={!mayEdit}
    />
  );
}
