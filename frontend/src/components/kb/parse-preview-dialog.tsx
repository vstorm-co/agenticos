"use client";

import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useCallback,
  useRef,
  useState,
  type HTMLAttributes,
  type ReactNode,
  type Ref,
} from "react";
import {
  CheckCircle2,
  CircleDashed,
  Clock,
  FileText,
  ImageOff,
  Info,
  Loader2,
  Sparkles,
  TriangleAlert,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { FileContent } from "@/components/files/file-content";
import { FileIcon } from "@/components/files/file-icon";
import { NothingReadable, ParsedPages } from "@/components/kb/file-viewer";
import {
  OriginalPages,
  PreviewChunk,
  UnreadPictures,
  shortModel,
  useSyncedScroll,
} from "@/components/kb/preview-pages";
import { IconTooltip } from "@/components/ui/tooltip";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_WINDOW } from "@/lib/dialog-sizes";
import { resolveFileKind } from "@/lib/file-kinds";
import { qk } from "@/lib/query-keys";
import {
  getKBDocument,
  getKBDocumentPages,
  getParsedKBDocument,
  indexKBDocument,
  kbDocumentAccess,
  parseKBDocument,
} from "@/lib/rag-api";
import { cn } from "@/lib/utils";
import type { KBDocument, KBParsedContent } from "@/types";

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
          settle(key, {
            upload: "failed",
            error: error instanceof Error ? error.message : undefined,
          });
        }
      }
    },
    [upload],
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

type FileState = "uploading" | "uploadFailed" | "stored" | "parsing" | "parsed" | "parseFailed";

function fileState(item: StagedFile, row: KBDocument | undefined): FileState {
  if (item.upload === "uploading") return "uploading";
  if (item.upload === "failed") return "uploadFailed";
  if (row?.parse_state === "parsing") return "parsing";
  if (row?.parse_state === "parsed") return "parsed";
  if (row?.parse_state === "failed") return "parseFailed";
  return "stored";
}

const POLL_MS = 1500;

interface ParsePreviewDialogProps {
  kbId: string;
  kbName: string;
  items: StagedFile[];
  /** Take one file out of the batch, deleting its stored original if there is one. */
  onRemove: (item: StagedFile) => void;
  onClose: () => void;
  /** After the batch was queued for indexing, so the page can show it indexing. */
  onIndexed: () => void;
  /** Open the knowledge base's settings; absent for somebody who may not edit them. */
  onOpenSettings?: () => void;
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
  onRemove,
  onClose,
  onIndexed,
  onOpenSettings,
}: ParsePreviewDialogProps) {
  const t = useTranslations("kb");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const rows = useQueries({
    queries: items.filter(isStored).map(({ documentId }) => ({
      queryKey: qk.kb.documentRow(kbId, documentId),
      queryFn: () => getKBDocument(kbId, documentId),
      refetchInterval: (query: { state: { data?: KBDocument } }) =>
        query.state.data?.parse_state === "parsing" ? POLL_MS : false,
    })),
  });
  const rowById = new Map<string, KBDocument>();
  for (const { data } of rows) if (data) rowById.set(data.id, data);
  const rowOf = (item: StagedFile) =>
    item.documentId === undefined ? undefined : rowById.get(item.documentId);

  const states = items.map((item) => ({ item, state: fileState(item, rowOf(item)) }));
  const selected = items.find((item) => item.key === selectedKey) ?? items[0];
  const storedIn = (...wanted: FileState[]) =>
    states.flatMap(({ item, state }) => (isStored(item) && wanted.includes(state) ? [item] : []));
  const parsable = storedIn("stored", "parseFailed");
  // A file still parsing counts: the button waits for it rather than leaving it out.
  const indexable = storedIn("stored", "parsed", "parseFailed", "parsing");
  const settling = states.some(({ state }) => state === "uploading" || state === "parsing");

  const parse = async (targets: StoredFile[]) => {
    setBusy(true);
    try {
      for (const { documentId } of targets) {
        try {
          await parseKBDocument(documentId);
          // A stored parse is cached forever; this one replaces it.
          queryClient.removeQueries({ queryKey: qk.kb.documentParsed(kbId, documentId) });
          await queryClient.invalidateQueries({
            queryKey: qk.kb.documentRow(kbId, documentId),
          });
        } catch (error) {
          toast.error(getErrorMessage(error, tErrors));
        }
      }
    } finally {
      setBusy(false);
    }
  };

  const index = async () => {
    setBusy(true);
    let queued = 0;
    try {
      for (const { documentId } of indexable) {
        try {
          await indexKBDocument(documentId);
          queued += 1;
        } catch (error) {
          toast.error(getErrorMessage(error, tErrors));
        }
      }
    } finally {
      setBusy(false);
    }
    if (queued > 0) {
      toast.success(t("previewIndexQueued", { count: queued }));
      onIndexed();
      onClose();
    }
  };

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className={DIALOG_WINDOW}>
        <DialogHeader className="shrink-0 pr-10">
          <DialogTitle className="truncate">{t("previewTitle", { name: kbName })}</DialogTitle>
          <DialogDescription>{t("previewDescription")}</DialogDescription>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 grid-rows-[auto_minmax(0,1fr)] gap-3 md:grid-cols-[14rem_minmax(0,1fr)] md:grid-rows-1">
          <ul
            className="max-h-40 scrollbar-thin space-y-1 overflow-y-auto md:max-h-none"
            aria-label={t("previewFiles")}
          >
            {states.map(({ item, state }) => (
              <li key={item.key} className="group flex items-center gap-1">
                <button
                  type="button"
                  aria-current={item.key === selected?.key ? "true" : undefined}
                  onClick={() => setSelectedKey(item.key)}
                  className={cn(
                    "hover:bg-muted flex min-w-0 flex-1 items-center gap-2.5 rounded-lg px-2 py-2 text-left",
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
                    <span className="text-foreground block truncate text-sm">{item.filename}</span>
                    <StateLabel state={state} row={rowOf(item)} />
                  </span>
                </button>
                {state !== "uploading" && state !== "parsing" && (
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
                )}
              </li>
            ))}
          </ul>

          {selected !== undefined && (
            <SelectedFile
              key={selected.key}
              kbId={kbId}
              item={selected}
              row={rowOf(selected)}
              state={fileState(selected, rowOf(selected))}
              busy={busy}
              onParse={() => {
                if (isStored(selected)) void parse([selected]);
              }}
              onOpenSettings={onOpenSettings}
            />
          )}
        </div>

        <DialogFooter className="shrink-0 items-center gap-2 sm:justify-between">
          <p className="text-muted-foreground text-xs">{t("previewCloseHint")}</p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              {t("previewClose")}
            </Button>
            <Button
              variant="outline"
              disabled={busy || parsable.length === 0}
              onClick={() => void parse(parsable)}
            >
              {t("previewParseAll")}
            </Button>
            <Button
              disabled={busy || settling || indexable.length === 0}
              onClick={() => void index()}
            >
              {busy && <Loader2 className="h-4 w-4 animate-spin" />}
              {t("previewIndex", { count: indexable.length })}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function StateLabel({ state, row }: { state: FileState; row: KBDocument | undefined }) {
  const t = useTranslations("kb");
  const label = {
    uploading: t("previewUploading"),
    uploadFailed: t("previewUploadFailed"),
    stored: t("previewNotParsed"),
    parsing: t("previewParsing"),
    parseFailed: t("previewParseFailed"),
    parsed: row?.parser ? `${t("parsed")} · ${row.parser}` : t("parsed"),
  }[state];
  return <span className="text-muted-foreground block text-xs">{label}</span>;
}

function StateIcon({ state }: { state: FileState }) {
  if (state === "uploading" || state === "parsing")
    return <Loader2 className="text-muted-foreground h-3.5 w-3.5 shrink-0 animate-spin" />;
  if (state === "uploadFailed" || state === "parseFailed")
    return <TriangleAlert className="text-destructive h-3.5 w-3.5 shrink-0" />;
  if (state === "parsed") return <CheckCircle2 className="text-success h-3.5 w-3.5 shrink-0" />;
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
  onParse: () => void;
  onOpenSettings?: () => void;
}) {
  const t = useTranslations("kb");
  const tErrors = useTranslations("errors");
  const documentId = item.documentId;
  const kind = resolveFileKind(item.filename, row?.filetype);
  const stored = documentId !== undefined && state !== "uploading" && state !== "uploadFailed";
  const { data: pages } = useQuery({
    queryKey: qk.kb.documentPages(kbId, documentId ?? ""),
    queryFn: () => getKBDocumentPages(kbId, documentId!),
    enabled: stored && kind === "pdf",
    staleTime: Infinity,
    retry: false,
  });
  const { data: parsed, error } = useQuery({
    queryKey: qk.kb.documentParsed(kbId, documentId ?? ""),
    queryFn: () => getParsedKBDocument(kbId, documentId!),
    enabled: stored && state === "parsed",
    staleTime: Infinity,
    retry: false,
  });
  const sync = useSyncedScroll();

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

  const drawn = pages !== undefined && pages.length > 0;

  return (
    <div className="grid min-h-0 gap-3 lg:grid-cols-2">
      <Pane
        title={t("previewOriginal")}
        meta={
          drawn ? (
            <span className="text-muted-foreground font-mono text-xs">
              {t("previewPageOf", { page: sync.page, total: pages.length })}
            </span>
          ) : undefined
        }
        scrollRef={drawn ? sync.original : undefined}
        scrollProps={sync.lead("original")}
      >
        {drawn ? (
          <OriginalPages
            kbId={kbId}
            docId={documentId}
            pages={pages}
            pictures={parsed?.pictures ?? []}
          />
        ) : (
          <FileContent
            access={kbDocumentAccess(kbId, { id: documentId, filename: item.filename })}
            kind={kind}
            name={item.filename}
            bare
          />
        )}
      </Pane>
      <Pane
        title={t("previewParsedTitle")}
        meta={
          state === "parsed" && parsed !== undefined ? <ParsedCounts parsed={parsed} /> : undefined
        }
        scrollRef={drawn ? sync.parsed : undefined}
        scrollProps={sync.lead("parsed")}
        action={
          state === "stored" || state === "parsed" || state === "parseFailed" ? (
            <Button
              size="sm"
              variant={state === "stored" ? "default" : "outline"}
              disabled={busy}
              onClick={onParse}
            >
              {state === "stored" ? t("previewParse") : t("previewParseAgain")}
            </Button>
          ) : undefined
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
        {state === "parsed" &&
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
          ) : (
            <ParsedPreview
              kbId={kbId}
              documentId={documentId}
              parsed={parsed}
              readsPictures={kind === "pdf"}
              onOpenSettings={onOpenSettings}
            />
          ))}
      </Pane>
    </div>
  );
}

/** What the parse became, each picture description shown as the model's. */
function ParsedPreview({
  kbId,
  documentId,
  parsed,
  readsPictures,
  onOpenSettings,
}: {
  kbId: string;
  documentId: string;
  parsed: KBParsedContent;
  /** Whether the file is one whose pictures a parser could read. */
  readsPictures: boolean;
  onOpenSettings?: () => void;
}) {
  const pictures = parsed.pictures ?? [];
  const model = parsed.image_model ?? null;
  const onPage = (pageNum: number) => pictures.filter((picture) => picture.page_num === pageNum);
  const lead = readsPictures ? (
    <PicturesNote parsed={parsed} onOpenSettings={onOpenSettings} />
  ) : undefined;

  if (!parsed.has_text)
    return (
      <>
        {lead}
        <NothingReadable parsed={parsed} />
      </>
    );
  return (
    <ParsedPages
      parsed={parsed}
      numbered
      lead={lead}
      pageLead={(pageNum) => (
        <UnreadPictures kbId={kbId} docId={documentId} pictures={onPage(pageNum)} />
      )}
      renderChunk={(chunk, pageNum) => (
        <PreviewChunk
          kbId={kbId}
          docId={documentId}
          chunk={chunk}
          pageNum={pageNum}
          pictures={pictures}
          model={model}
        />
      )}
    />
  );
}

/**
 * Whether a model reads this file's pictures and scanned pages, and which.
 *
 * Off is said rather than left out: a diagram that reaches no chunk looks the
 * same as one that was never in the file. A preview sends nothing to a model,
 * so what it found waits for the index, and the note says so in one place.
 */
function PicturesNote({
  parsed,
  onOpenSettings,
}: {
  parsed: KBParsedContent;
  onOpenSettings?: () => void;
}) {
  const t = useTranslations("kb");
  const model = parsed.image_model ?? null;
  const all = parsed.pictures ?? [];
  const scans = all.filter((picture) => picture.scan).length;
  const pictures = all.filter((picture) => !picture.scan);
  const pending = pictures.filter((picture) => picture.fate === "pending").length;
  const described = pictures.filter((picture) => picture.fate === "described").length;
  const tooSmall = pictures.filter((picture) => picture.fate === "too_small").length;
  const scanLine =
    scans > 0
      ? model === null
        ? t("previewScansPending", { count: scans })
        : t("previewScansPendingBy", { count: scans, model: shortModel(model) })
      : null;

  if (!parsed.describes_pictures)
    return (
      <>
        <div className="border-border bg-muted/40 mt-3 flex items-center gap-3 rounded-lg border px-3 py-2">
          <ImageOff className="text-muted-foreground h-4 w-4 shrink-0" />
          <p className="text-muted-foreground min-w-0 flex-1 text-xs">{t("previewPicturesOff")}</p>
          {onOpenSettings !== undefined && (
            <Button size="sm" variant="outline" onClick={onOpenSettings}>
              {t("previewOpenSettings")}
            </Button>
          )}
        </div>
        {scanLine !== null && <WaitingNote title={scanLine} />}
      </>
    );
  if (described > 0)
    return (
      <p className="text-brand mt-3 flex items-center gap-1.5 text-xs">
        <Sparkles className="h-3.5 w-3.5 shrink-0" />
        {model === null
          ? t("previewPicturesDescribed", { described, total: pictures.length })
          : t("previewPicturesDescribedBy", { described, total: pictures.length, model })}
      </p>
    );
  if (pending === 0 && scanLine === null)
    return (
      <p className="text-muted-foreground mt-3 text-xs">
        {tooSmall > 0
          ? t("previewPicturesSkipped_too_small", { count: tooSmall })
          : t("previewNoPictures")}
      </p>
    );
  return (
    <WaitingNote
      title={pending > 0 ? t("previewPicturesWaiting", { count: pending }) : scanLine!}
      lines={[
        ...(pending > 0
          ? [
              model === null
                ? t("previewPicturesWaitingHint")
                : t("previewPicturesWaitingHintBy", { model: shortModel(model) }),
            ]
          : []),
        ...(pending > 0 && scanLine !== null ? [scanLine] : []),
      ]}
      tooSmall={tooSmall}
    />
  );
}

/** What a model reads only when the document is indexed, in one callout. */
function WaitingNote({
  title,
  lines = [],
  tooSmall = 0,
}: {
  title: string;
  lines?: string[];
  tooSmall?: number;
}) {
  const t = useTranslations("kb");
  return (
    <div className="border-brand-line bg-brand-subtle mt-3 flex items-start gap-3 rounded-lg border px-3.5 py-3">
      <Clock className="text-brand mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className="text-foreground text-sm font-medium">{title}</p>
        {lines.map((line) => (
          <p key={line} className="text-muted-foreground text-xs">
            {line}
          </p>
        ))}
      </div>
      {tooSmall > 0 && (
        <span className="border-border text-muted-foreground inline-flex h-6 shrink-0 items-center rounded-full border px-2 text-xs">
          {t("previewTooSmall", { count: tooSmall })}
        </span>
      )}
    </div>
  );
}

/** A parse's size, as chips beside the pane's title; the overlap caveat on its mark. */
function ParsedCounts({ parsed }: { parsed: KBParsedContent }) {
  const t = useTranslations("kb");
  const characters = parsed.pages.reduce(
    (total, page) => total + page.chunks.reduce((sum, chunk) => sum + chunk.length, 0),
    0,
  );
  const chip =
    "bg-muted text-muted-foreground inline-flex h-5 items-center rounded-full px-2 font-mono text-xs";
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <span className={chip}>{t("chunkCount", { count: parsed.chunk_count })}</span>
      <span className={chip}>{t("characterCount", { count: characters })}</span>
      {/* The one caveat among the counts: the same words repeated across a chunk
          boundary, which a reader sees a few lines down. */}
      {parsed.chunk_count > 1 && (
        <IconTooltip label={t("overlapRepeats")}>
          <button
            type="button"
            aria-label={t("overlapRepeats")}
            className="text-muted-foreground hover:text-foreground rounded-full"
          >
            <Info className="h-3.5 w-3.5" />
          </button>
        </IconTooltip>
      )}
    </span>
  );
}

function Pane({
  title,
  meta,
  action,
  scrollRef,
  scrollProps,
  children,
}: {
  title: string;
  /** Beside the title: what the pane holds, counted. */
  meta?: ReactNode;
  action?: ReactNode;
  /** The scrolling body, for a pane that follows another. */
  scrollRef?: Ref<HTMLDivElement>;
  scrollProps?: HTMLAttributes<HTMLDivElement>;
  children: ReactNode;
}) {
  return (
    <section className="border-border bg-background flex min-h-0 flex-col overflow-hidden rounded-xl border">
      <header className="border-border flex min-h-11 shrink-0 items-center justify-between gap-2 border-b py-1.5 pr-2 pl-3.5">
        <span className="flex min-w-0 items-center gap-2">
          <h3 className="text-foreground shrink-0 text-sm font-medium">{title}</h3>
          {meta}
        </span>
        {action}
      </header>
      <div
        ref={scrollRef}
        {...scrollProps}
        className="min-h-0 flex-1 scrollbar-thin overflow-y-auto px-3.5"
      >
        {children}
      </div>
    </section>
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
