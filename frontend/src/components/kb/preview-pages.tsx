"use client";

import { Spinner } from "@/components/ui/spinner";
import { useQuery } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { Clock, ImageIcon, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { useBlobUrl } from "@/hooks/use-file-content";
import { qk } from "@/lib/query-keys";
import { readKBDocumentPage, readKBDocumentPicture } from "@/lib/rag-api";
import { scrollWithin } from "@/lib/scroll-within";
import { cn } from "@/lib/utils";
import type { KBDocumentPage, KBParsedPicture } from "@/types";

/** Every page is drawn at one width, so a picture's crop reuses its page's image. */
const PAGE_WIDTH = 1000;

/** Pages drawn ahead of the one in view, so a scroll does not land on a blank. */
const DRAW_AHEAD = "1200px 0px";

/** One page of the original as an image URL, fetched once `enabled`. */
export function usePageImage(kbId: string, docId: string, pageNum: number, enabled: boolean) {
  const { data } = useQuery({
    queryKey: qk.kb.documentPage(kbId, docId, pageNum),
    queryFn: () => readKBDocumentPage(kbId, docId, pageNum, PAGE_WIDTH),
    enabled,
    staleTime: Infinity,
    retry: false,
  });
  return useBlobUrl(data ?? null);
}

/** The page a citation opens the original on; null opens it at the top. */
export const StartPageContext = createContext<number | null>(null);

/** Whether the element has come within `DRAW_AHEAD` of its scroll container; stays true. */
export function useNear(ref: RefObject<HTMLElement | null>): boolean {
  const [near, setNear] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (element === null || near) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) setNear(true);
      },
      { rootMargin: DRAW_AHEAD },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref, near]);
  return near;
}

/** Where a picture sits on its page, as percentages of the page. */
function placement(picture: KBParsedPicture): CSSProperties | null {
  if (picture.bbox === null || picture.page_size === null) return null;
  const [x0, y0, x1, y1] = picture.bbox;
  const [width, height] = picture.page_size;
  if (width <= 0 || height <= 0) return null;
  return {
    left: `${(x0 / width) * 100}%`,
    top: `${(y0 / height) * 100}%`,
    width: `${((x1 - x0) / width) * 100}%`,
    height: `${((y1 - y0) / height) * 100}%`,
  };
}

/**
 * The original as a column of drawn pages, each picture the parser found framed.
 *
 * Drawn rather than embedded: a browser's PDF viewer cannot be followed as it
 * scrolls, and this column scrolls with the chunks beside it. A framed picture
 * marked with the sparkles is one a model read; one marked with the clock, or a
 * scanned page framed whole, is left for the model to read when indexed.
 */
export function OriginalPages({
  kbId,
  docId,
  pages,
  pictures,
}: {
  kbId: string;
  docId: string;
  pages: KBDocumentPage[];
  pictures: KBParsedPicture[];
}) {
  return (
    <div className="space-y-4 py-3">
      {pages.map((page) => (
        <OriginalPage
          key={page.page_num}
          kbId={kbId}
          docId={docId}
          page={page}
          pictures={pictures.filter((picture) => picture.page_num === page.page_num)}
        />
      ))}
    </div>
  );
}

function OriginalPage({
  kbId,
  docId,
  page,
  pictures,
}: {
  kbId: string;
  docId: string;
  page: KBDocumentPage;
  pictures: KBParsedPicture[];
}) {
  const t = useTranslations("kb");
  const skippedReason = useSkippedReason();
  const ref = useRef<HTMLElement>(null);
  const url = usePageImage(kbId, docId, page.page_num, useNear(ref));
  const starts = useContext(StartPageContext) === page.page_num;
  // Each page holds its drawn size before its image arrives, so this lands where it stays.
  useEffect(() => {
    if (starts && ref.current) scrollWithin(ref.current, "start", "instant");
  }, [starts]);

  return (
    <figure ref={ref} data-page={page.page_num} className="space-y-2">
      <div
        className="border-border relative w-full overflow-hidden rounded-md border bg-white"
        style={{ aspectRatio: `${page.width} / ${page.height}` }}
      >
        {url === null ? (
          <Spinner className="text-muted-foreground absolute top-1/2 left-1/2 h-5 w-5 -translate-1/2" />
        ) : (
          // A blob URL of a page drawn by the API: next/image has nothing to optimise.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={url}
            alt={t("previewPageImage", { number: page.page_num })}
            className="absolute inset-0 h-full w-full"
          />
        )}
        {pictures.map((picture, index) => {
          const style = placement(picture);
          if (style === null) return null;
          const read = picture.fate === "described";
          const pending = picture.fate === "pending";
          return (
            <span
              key={index}
              title={
                picture.scan
                  ? t("previewScanPending")
                  : picture.fate === "skipped"
                    ? skippedReason(picture)
                    : t(`previewPicture_${picture.fate}`)
              }
              style={style}
              className={cn(
                "absolute border-2",
                picture.scan ? "rounded-md" : "rounded-sm",
                read && "border-brand bg-brand/10",
                pending && "border-brand/70 border-dashed",
                !read && !pending && "border-muted-foreground/50 border",
              )}
            >
              {read && (
                <Sparkles className="bg-brand text-brand-foreground absolute -top-2.5 -right-2.5 h-5 w-5 rounded-full p-1" />
              )}
              {pending && (
                <Clock
                  className={cn(
                    "bg-brand text-brand-foreground absolute h-5 w-5 rounded-full p-1",
                    picture.scan ? "top-2 right-2" : "-top-2.5 -right-2.5",
                  )}
                />
              )}
            </span>
          );
        })}
      </div>
      <figcaption className="text-muted-foreground text-center text-xs">
        {t("pageNumber", { number: page.page_num })}
      </figcaption>
    </figure>
  );
}

/** Why a `skipped` picture is not described on its own, naming the picture that is. */
function useSkippedReason(): (picture: KBParsedPicture) => string {
  const t = useTranslations("kb");
  return (picture) =>
    t(`previewPictureSkipped_${picture.reason!}`, { number: picture.refers_to ?? 0 });
}

/** A picture cut out of its drawn page; an icon where the parser said not where it sits. */
function PictureCrop({
  kbId,
  docId,
  picture,
  className,
}: {
  kbId: string;
  docId: string;
  picture: KBParsedPicture;
  className?: string;
}) {
  const style = placement(picture);
  // A parse mounts every chunk at once; only a crop near the screen draws its page.
  const ref = useRef<HTMLSpanElement>(null);
  const near = useNear(ref);
  const url = usePageImage(kbId, docId, picture.page_num, style !== null && near);
  const [x0, y0, x1, y1] = picture.bbox ?? [0, 0, 1, 1];
  const [width, height] = picture.page_size ?? [1, 1];
  const boxWidth = x1 - x0;
  const boxHeight = y1 - y0;

  if (style === null || boxWidth <= 0 || boxHeight <= 0)
    return (
      <span
        ref={ref}
        className={cn(
          "bg-muted text-muted-foreground flex aspect-square items-center justify-center rounded-md",
          className,
        )}
      >
        <ImageIcon className="h-5 w-5" />
      </span>
    );

  return (
    <span
      ref={ref}
      className={cn(
        "border-border relative block overflow-hidden rounded-md border bg-white",
        className,
      )}
      style={{ aspectRatio: `${boxWidth} / ${boxHeight}` }}
    >
      {url !== null && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={url}
          alt=""
          className="absolute max-w-none"
          style={{
            width: `${(width / boxWidth) * 100}%`,
            height: `${(height / boxHeight) * 100}%`,
            left: `${-(x0 / boxWidth) * 100}%`,
            top: `${-(y0 / boxHeight) * 100}%`,
          }}
        />
      )}
    </span>
  );
}

/**
 * A description as indexed: `<image_description id="..." link="...">...</image_description>`,
 * the id and the link each written only when there is one. The link is the
 * address the document gave the picture; the preview draws the picture itself.
 */
const TAGGED_LINE =
  /^<image_description(?: id="([0-9a-f-]+)")?(?: link="[^"]*")?>([\s\S]*)<\/image_description>$/;

/** A description indexed before pictures were kept: `[Image: ...]`, with no picture to show. */
const LEGACY_LINE = /^\[Image: ([\s\S]*)\]$/;

/** Where a preview left a picture for the index: `[Image #3]`, numbered in `pictures`. */
const PENDING_LINE = /^\[Image #(\d+)\]$/;

/** A legacy description as the model said it: markdown escapes undone, without the cut's ellipsis. */
function legacyText(body: string): string {
  return body.replace(/\\([\\[\]|])/g, "$1").replace(/…$/, "");
}

/** A description as the model said it: unescaped, without the cut's ellipsis. */
function taggedText(body: string): string {
  return body.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/…$/, "");
}

/** The picture an indexed description names, drawn from the copy kept when it was indexed. */
function StoredPicture({
  kbId,
  docId,
  pictureId,
  className,
}: {
  kbId: string;
  docId: string;
  pictureId: string;
  className?: string;
}) {
  const t = useTranslations("kb");
  // Every chunk mounts at once; only a picture near the screen is downloaded.
  const ref = useRef<HTMLSpanElement>(null);
  const near = useNear(ref);
  const { data, isError } = useQuery({
    queryKey: qk.kb.documentPicture(kbId, docId, pictureId),
    queryFn: () => readKBDocumentPicture(kbId, docId, pictureId),
    staleTime: Infinity,
    retry: false,
    enabled: near,
  });
  const url = useBlobUrl(data ?? null);
  if (url === null) {
    return (
      <span
        ref={ref}
        className={cn(
          "bg-muted text-muted-foreground flex aspect-video items-center justify-center rounded-md",
          className,
        )}
      >
        {isError ? <ImageIcon className="h-4 w-4" /> : <Spinner className="h-4 w-4" />}
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- a blob URL, which next/image cannot load
    <img
      src={url}
      alt={t("previewStoredPicture")}
      className={cn("h-auto rounded-md border object-contain", className)}
    />
  );
}

function collapsed(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** The described picture a description on this page was written for, if one is. */
function pictureOfLine(said: string, pictures: KBParsedPicture[]): KBParsedPicture | undefined {
  return pictures.find(
    (picture) =>
      picture.fate === "described" && collapsed(picture.description).startsWith(collapsed(said)),
  );
}

/**
 * A chunk as it was indexed, its picture descriptions shown as what they are.
 *
 * A line the model wrote about a picture reads like any other text once indexed,
 * so it is drawn apart: the picture it describes, the model that described it,
 * and its words. A picture a preview left for the index is drawn where its
 * description will go. The rest of the chunk renders as markdown, as before.
 */
export function PreviewChunk({
  kbId,
  docId,
  chunk,
  pageNum,
  pictures,
  model,
}: {
  kbId: string;
  docId: string;
  chunk: string;
  pageNum: number;
  /** The document's pictures, for the crop a description line belongs to. */
  pictures: KBParsedPicture[];
  model: string | null;
}) {
  const t = useTranslations("kb");
  const segments: ReactNode[] = [];
  let prose: string[] = [];
  const flush = () => {
    if (prose.length === 0) return;
    segments.push(
      <div key={segments.length} className="prose prose-sm dark:prose-invert max-w-none">
        <MarkdownContent content={prose.join("\n\n")} />
      </div>,
    );
    prose = [];
  };
  const onPage = pictures.filter((picture) => picture.page_num === pageNum);
  for (const paragraph of chunk.split(/\n{2,}/)) {
    const waiting = PENDING_LINE.exec(paragraph.trim());
    const pending = waiting === null ? undefined : pictures[Number(waiting[1]) - 1];
    if (pending?.fate === "pending") {
      flush();
      segments.push(
        <figure
          key={segments.length}
          className="bg-muted my-2 flex items-center gap-3 rounded-md p-1.5"
        >
          <PictureCrop
            kbId={kbId}
            docId={docId}
            picture={pending}
            className="h-9 w-auto max-w-32 shrink-0"
          />
          <figcaption className="text-muted-foreground min-w-0 flex-1 text-xs">
            {t("previewPicturePending", { number: Number(waiting![1]) })}
          </figcaption>
          {model !== null && <ModelChip model={model} />}
        </figure>,
      );
      continue;
    }
    const tagged = TAGGED_LINE.exec(paragraph.trim());
    const legacy = tagged === null ? LEGACY_LINE.exec(paragraph.trim()) : null;
    if (tagged === null && legacy === null) {
      prose.push(paragraph);
      continue;
    }
    flush();
    const said = tagged === null ? legacyText(legacy![1]!) : taggedText(tagged[2]!);
    const storedId = tagged?.[1];
    const picture = storedId === undefined ? pictureOfLine(said, onPage) : undefined;
    segments.push(
      <figure
        key={segments.length}
        className="border-brand/30 bg-brand-subtle my-2 flex gap-3 rounded-lg border p-2"
      >
        {storedId !== undefined ? (
          <StoredPicture kbId={kbId} docId={docId} pictureId={storedId} className="w-28 shrink-0" />
        ) : (
          picture !== undefined && (
            <PictureCrop kbId={kbId} docId={docId} picture={picture} className="w-28 shrink-0" />
          )
        )}
        <figcaption className="min-w-0 space-y-1 text-sm">
          <span className="text-brand flex items-center gap-1 text-xs font-medium">
            <Sparkles className="h-3.5 w-3.5" />
            {model === null ? t("previewDescribedByModel") : t("previewDescribedBy", { model })}
          </span>
          <span className="text-foreground block">{said}</span>
        </figcaption>
      </figure>,
    );
  }
  flush();
  return <div className="px-3 py-2">{segments}</div>;
}

/**
 * Pictures on a page that no chunk holds a word about, one line per reason.
 *
 * Pending ones are not here: they have a place in the chunk that holds them. A
 * skipped picture gets a line of its own, naming the picture that describes it.
 */
export function UnreadPictures({
  kbId,
  docId,
  pictures,
}: {
  kbId: string;
  docId: string;
  pictures: KBParsedPicture[];
}) {
  const t = useTranslations("kb");
  const skippedReason = useSkippedReason();
  const byFate = new Map<"failed" | "too_small" | "too_large", KBParsedPicture[]>();
  for (const picture of pictures)
    if (picture.fate === "failed" || picture.fate === "too_small" || picture.fate === "too_large")
      byFate.set(picture.fate, [...(byFate.get(picture.fate) ?? []), picture]);
  const skipped = pictures.filter((picture) => picture.fate === "skipped");
  if (byFate.size === 0 && skipped.length === 0) return null;
  return (
    <ul className="mb-3 space-y-1" aria-label={t("previewUnreadPictures")}>
      {[...byFate].map(([fate, unread]) => (
        <li key={fate} className="text-muted-foreground flex items-center gap-2 text-xs">
          <span className="flex shrink-0 gap-1">
            {unread.slice(0, 3).map((picture, index) => (
              <PictureCrop
                key={index}
                kbId={kbId}
                docId={docId}
                picture={picture}
                className="h-5 w-auto max-w-10 rounded-sm"
              />
            ))}
          </span>
          {t(`previewPicturesSkipped_${fate}`, { count: unread.length })}
        </li>
      ))}
      {skipped.map((picture, index) => (
        <li
          key={`skipped-${index}`}
          className="text-muted-foreground flex items-center gap-2 text-xs"
        >
          <span className="flex shrink-0 gap-1">
            <PictureCrop
              kbId={kbId}
              docId={docId}
              picture={picture}
              className="h-5 w-auto max-w-10 rounded-sm"
            />
          </span>
          {skippedReason(picture)}
        </li>
      ))}
    </ul>
  );
}

/** `provider:vendor/model` as its last part, the name a person picked it by. */
export function shortModel(model: string): string {
  return model.split(":").at(-1)!.split("/").at(-1)!;
}

/** The model that reads a picture, by its short name; the full one on hover. */
export function ModelChip({ model }: { model: string }) {
  return (
    <span
      title={model}
      className="bg-brand-subtle text-brand inline-flex h-6 shrink-0 items-center rounded-full px-2 font-mono text-xs"
    >
      {shortModel(model)}
    </span>
  );
}

interface Anchor {
  page: number;
  fraction: number;
}

function pageElements(container: HTMLElement): HTMLElement[] {
  return [...container.querySelectorAll<HTMLElement>("[data-page]")];
}

/** The page at the top of a scroll container, and how far into it the top is. */
function anchorOf(container: HTMLElement): Anchor | null {
  const top = container.getBoundingClientRect().top;
  let anchor: Anchor | null = null;
  for (const element of pageElements(container)) {
    const box = element.getBoundingClientRect();
    if (anchor !== null && box.top - top > 1) break;
    anchor = {
      page: Number(element.dataset.page),
      fraction: box.height > 0 ? Math.min(Math.max((top - box.top) / box.height, 0), 1) : 0,
    };
  }
  return anchor;
}

/**
 * Bring the same place of the same page to the top of `container`.
 *
 * A page the container does not have - one that parsed to no chunk - lands on
 * the end of the page before it.
 */
function scrollToAnchor(container: HTMLElement, anchor: Anchor): void {
  const elements = pageElements(container);
  const before = elements.filter((element) => Number(element.dataset.page) <= anchor.page);
  const target = before.at(-1) ?? elements[0];
  if (target === undefined) return;
  const box = target.getBoundingClientRect();
  const offset = box.top - container.getBoundingClientRect().top + container.scrollTop;
  const exact = Number(target.dataset.page) === anchor.page;
  container.scrollTop = offset + (exact ? anchor.fraction : 1) * box.height;
}

type Side = "original" | "parsed";

/**
 * Two scroll containers that follow each other page by page.
 *
 * Each marks its pages with `data-page`. Whichever one the person last pointed
 * at, touched or focused leads; the other's scroll events are its own echo and
 * are ignored, so the two never chase each other. `page` is the original's page
 * at the top of its pane, which both show while they follow each other.
 */
export function useSyncedScroll() {
  const original = useRef<HTMLDivElement>(null);
  const parsed = useRef<HTMLDivElement>(null);
  const leader = useRef<Side | null>(null);
  const [page, setPage] = useState(1);

  useEffect(() => {
    const panes = { original: original.current, parsed: parsed.current };
    if (panes.original === null || panes.parsed === null) return;
    let frame = 0;
    const follow = (side: Side) => () => {
      if (leader.current !== side) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const from = panes[side];
        const to = panes[side === "original" ? "parsed" : "original"];
        const anchor = from === null ? null : anchorOf(from);
        if (anchor !== null && to !== null) scrollToAnchor(to, anchor);
      });
    };
    const fromOriginal = follow("original");
    const fromParsed = follow("parsed");
    let counted = 0;
    const count = () => {
      cancelAnimationFrame(counted);
      counted = requestAnimationFrame(() => {
        const anchor = panes.original === null ? null : anchorOf(panes.original);
        if (anchor !== null) setPage(anchor.page);
      });
    };
    panes.original.addEventListener("scroll", fromOriginal, { passive: true });
    panes.original.addEventListener("scroll", count, { passive: true });
    panes.parsed.addEventListener("scroll", fromParsed, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      cancelAnimationFrame(counted);
      panes.original?.removeEventListener("scroll", fromOriginal);
      panes.original?.removeEventListener("scroll", count);
      panes.parsed?.removeEventListener("scroll", fromParsed);
    };
  });

  const lead = useCallback((side: Side) => {
    const take = () => {
      leader.current = side;
    };
    return { onPointerEnter: take, onWheel: take, onTouchStart: take, onFocus: take };
  }, []);

  return { original, parsed, lead, page };
}
