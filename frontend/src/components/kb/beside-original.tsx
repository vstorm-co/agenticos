"use client";

import { useQuery } from "@tanstack/react-query";
import type { HTMLAttributes, ReactNode, Ref } from "react";
import { Clock, ImageOff, Info, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";

import { FileContent } from "@/components/files/file-content";
import { NothingReadable, ParsedPages } from "@/components/kb/parsed-pages";
import {
  OriginalPages,
  PreviewChunk,
  UnreadPictures,
  shortModel,
  useSyncedScroll,
} from "@/components/kb/preview-pages";
import { Button, Skeleton } from "@/components/ui";
import { IconTooltip } from "@/components/ui/tooltip";
import type { FileKind } from "@/lib/file-kinds";
import { qk } from "@/lib/query-keys";
import { getKBDocumentPages, kbDocumentAccess } from "@/lib/rag-api";
import { cn } from "@/lib/utils";
import type { KBParsedContent, KBParsedPicture } from "@/types";

/**
 * A document's original beside what the parser made of it.
 *
 * A PDF's original is drawn page by page and the two sides scroll together; any
 * other file shows as the file viewer shows it. The upload preview and an indexed
 * document's viewer both open this, so a parse reads the same before and after
 * indexing.
 */
export function BesideOriginal({
  kbId,
  documentId,
  filename,
  kind,
  pictures,
  parsedMeta,
  parsedAction,
  className,
  children,
}: {
  kbId: string;
  documentId: string;
  filename: string;
  kind: FileKind;
  /** The pictures the parse found, framed on the drawn pages. */
  pictures: KBParsedPicture[];
  parsedMeta?: ReactNode;
  parsedAction?: ReactNode;
  className?: string;
  /** The parsed side's body. */
  children: ReactNode;
}) {
  const t = useTranslations("kb");
  const { data: pages, isLoading } = useQuery({
    queryKey: qk.kb.documentPages(kbId, documentId),
    queryFn: () => getKBDocumentPages(kbId, documentId),
    enabled: kind === "pdf",
    staleTime: Infinity,
    retry: false,
  });
  const sync = useSyncedScroll();
  const drawn = pages !== undefined && pages.length > 0;

  return (
    <div className={cn("grid min-h-0 gap-3 lg:grid-cols-2", className)}>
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
        {isLoading ? (
          <Skeleton className="h-full w-full" />
        ) : drawn ? (
          <OriginalPages kbId={kbId} docId={documentId} pages={pages} pictures={pictures} />
        ) : (
          <FileContent
            access={kbDocumentAccess(kbId, { id: documentId, filename })}
            kind={kind}
            name={filename}
            bare
          />
        )}
      </Pane>
      <Pane
        title={t("previewParsedTitle")}
        meta={parsedMeta}
        scrollRef={drawn ? sync.parsed : undefined}
        scrollProps={sync.lead("parsed")}
        action={parsedAction}
      >
        {children}
      </Pane>
    </div>
  );
}

/** What the parse became, each picture description shown as the model's. */
export function ParsedPreview({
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
  // A skipped picture is described with another or not at all: not one of the total.
  const pictures = all.filter((picture) => !picture.scan && picture.fate !== "skipped");
  const skipped = all.filter((picture) => picture.fate === "skipped").length;
  const pending = pictures.filter((picture) => picture.fate === "pending").length;
  const described = pictures.filter((picture) => picture.fate === "described").length;
  const tooSmall = pictures.filter((picture) => picture.fate === "too_small").length;
  const tooLarge = pictures.filter((picture) => picture.fate === "too_large").length;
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
          : tooLarge > 0
            ? t("previewPicturesSkipped_too_large", { count: tooLarge })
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
      tooLarge={tooLarge}
      skipped={skipped}
    />
  );
}

/** What a model reads only when the document is indexed, in one callout. */
function WaitingNote({
  title,
  lines = [],
  tooSmall = 0,
  tooLarge = 0,
  skipped = 0,
}: {
  title: string;
  lines?: string[];
  tooSmall?: number;
  tooLarge?: number;
  skipped?: number;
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
      {tooSmall > 0 && <SkippedChip label={t("previewTooSmall", { count: tooSmall })} />}
      {tooLarge > 0 && <SkippedChip label={t("previewTooLarge", { count: tooLarge })} />}
      {skipped > 0 && <SkippedChip label={t("previewSkipped", { count: skipped })} />}
    </div>
  );
}

/** How many pictures a size bound left out, or were not described on their own, beside the waiting note. */
function SkippedChip({ label }: { label: string }) {
  return (
    <span className="border-border text-muted-foreground inline-flex h-6 shrink-0 items-center rounded-full border px-2 text-xs">
      {label}
    </span>
  );
}

/** A parse's size, below the pane's title; the overlap caveat on its mark. */
export function ParsedCounts({ parsed }: { parsed: KBParsedContent }) {
  const t = useTranslations("kb");
  const characters = parsed.pages.reduce(
    (total, page) => total + page.chunks.reduce((sum, chunk) => sum + chunk.length, 0),
    0,
  );
  return (
    <span className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-1.5 text-xs leading-4 tabular-nums">
      <span className="whitespace-nowrap">{t("chunkCount", { count: parsed.chunk_count })}</span>
      <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
        <span aria-hidden>·</span>
        {t("characterCount", { count: characters })}
      </span>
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
  /** Below the title: what the pane holds, counted. */
  meta?: ReactNode;
  action?: ReactNode;
  /** The scrolling body, for a pane that follows another. */
  scrollRef?: Ref<HTMLDivElement>;
  scrollProps?: HTMLAttributes<HTMLDivElement>;
  children: ReactNode;
}) {
  return (
    <section className="border-border bg-background flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border">
      <header className="border-border flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b py-2 ps-3.5 pe-2">
        <div className="min-w-0 space-y-0.5">
          <h3 className="text-foreground text-sm font-medium">{title}</h3>
          {meta}
        </div>
        {action && <div className="ms-auto flex flex-wrap items-center gap-1">{action}</div>}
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
