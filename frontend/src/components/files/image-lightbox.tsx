"use client";

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ChevronLeft, ChevronRight, Download, Expand, X, ZoomIn, ZoomOut } from "lucide-react";
import { useTranslations } from "next-intl";

import { usePortalContainer } from "@/components/ui/portal-container";
import { FULLSCREEN_SAFE } from "@/lib/safe-area";
import { cn } from "@/lib/utils";

export interface LightboxImage {
  src: string;
  name: string;
}

const CONTROL =
  "grid size-10 shrink-0 place-items-center rounded-full bg-black/50 text-white transition-colors hover:bg-black/80 focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none disabled:opacity-30 touch:size-11";

/**
 * A picture over the whole window: click it to look closer and to go back, the
 * arrows for the other pictures beside it, Escape or the dark around it to close.
 */
export function ImageLightbox({
  images,
  index,
  onIndex,
  onClose,
}: {
  images: readonly LightboxImage[];
  index: number;
  onIndex?: (index: number) => void;
  onClose: () => void;
}) {
  const t = useTranslations("files");
  const common = useTranslations("common");
  const container = usePortalContainer();
  const image = images[index];
  if (!image) return null;
  const go = (to: number) => images[to] && onIndex?.(to);
  return (
    <DialogPrimitive.Root open onOpenChange={onClose}>
      <DialogPrimitive.Portal container={container}>
        <DialogPrimitive.Overlay className="data-[state=open]:animate-in data-[state=open]:fade-in-0 fixed inset-0 z-50 bg-black/85 duration-150" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          onKeyDown={(event) => {
            // The page behind has its own Escape and arrows.
            event.stopPropagation();
            if (event.key === "ArrowLeft") go(index - 1);
            if (event.key === "ArrowRight") go(index + 1);
          }}
          className={cn(
            "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 fixed inset-0 z-50 outline-none motion-reduce:animate-none",
            FULLSCREEN_SAFE,
          )}
        >
          <DialogPrimitive.Title className="sr-only">{image.name}</DialogPrimitive.Title>
          <Picture key={image.src} image={image} onClose={onClose}>
            <a href={image.src} download={image.name} className={CONTROL} title={t("download")}>
              <Download className="size-5" aria-hidden />
              <span className="sr-only">{t("download")}</span>
            </a>
            <DialogPrimitive.Close className={CONTROL} title={common("close")}>
              <X className="size-5" aria-hidden />
              <span className="sr-only">{common("close")}</span>
            </DialogPrimitive.Close>
          </Picture>
          {images.length > 1 && (
            <>
              <button
                type="button"
                className={cn(CONTROL, "absolute top-1/2 left-3 -translate-y-1/2")}
                aria-label={t("previousFile")}
                disabled={index === 0}
                onClick={() => go(index - 1)}
              >
                <ChevronLeft className="size-5" aria-hidden />
              </button>
              <button
                type="button"
                className={cn(CONTROL, "absolute top-1/2 right-3 -translate-y-1/2")}
                aria-label={t("nextFile")}
                disabled={index === images.length - 1}
                onClick={() => go(index + 1)}
              >
                <ChevronRight className="size-5" aria-hidden />
              </button>
            </>
          )}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/** The width it is drawn at up close, and the point of it that was clicked. */
interface Closer {
  width: number;
  x: number;
  y: number;
}

function Picture({
  image,
  onClose,
  children,
}: {
  image: LightboxImage;
  onClose: () => void;
  children: ReactNode;
}) {
  const t = useTranslations("files");
  const scroller = useRef<HTMLDivElement>(null);
  const picture = useRef<HTMLImageElement>(null);
  const [closer, setCloser] = useState<Closer | null>(null);
  // What was clicked stays in the middle.
  useLayoutEffect(() => {
    const box = scroller.current;
    if (!box || !closer) return;
    box.scrollLeft = closer.x * box.scrollWidth - box.clientWidth / 2;
    box.scrollTop = closer.y * box.scrollHeight - box.clientHeight / 2;
  }, [closer]);
  function toggle(point = { x: 0.5, y: 0.5 }) {
    const shown = picture.current;
    if (closer || !shown) return setCloser(null);
    setCloser({ width: Math.max(shown.naturalWidth, shown.clientWidth * 2), ...point });
  }
  return (
    <>
      {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- the dark around the picture; Escape and Close do the same */}
      <div
        ref={scroller}
        onClick={(event) => {
          if (event.target !== picture.current) onClose();
        }}
        className={cn("flex h-full w-full", closer ? "overflow-auto" : "p-4 pt-16 sm:px-16")}
      >
        {/* A plain `img`: its source is authenticated, or bytes already in this browser. */}
        {/* eslint-disable-next-line @next/next/no-img-element, jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- the zoom button above does the same */}
        <img
          ref={picture}
          src={image.src}
          alt={image.name}
          onClick={(event) => {
            const box = event.currentTarget.getBoundingClientRect();
            toggle({
              x: (event.clientX - box.left) / box.width,
              y: (event.clientY - box.top) / box.height,
            });
          }}
          style={closer ? { width: closer.width } : undefined}
          className={cn(
            "m-auto rounded-lg",
            closer
              ? "max-w-none shrink-0 cursor-zoom-out"
              : "max-h-full max-w-full min-w-0 cursor-zoom-in object-contain",
          )}
        />
      </div>
      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-center gap-2 p-3 pt-[max(0.75rem,var(--safe-top,0px))] *:pointer-events-auto">
        <p className="min-w-0 flex-1 truncate px-1 text-sm text-white/90">{image.name}</p>
        <button
          type="button"
          className={CONTROL}
          aria-label={t(closer ? "zoomOut" : "zoomIn")}
          title={t(closer ? "zoomOut" : "zoomIn")}
          onClick={() => toggle()}
        >
          {closer ? (
            <ZoomOut className="size-5" aria-hidden />
          ) : (
            <ZoomIn className="size-5" aria-hidden />
          )}
        </button>
        {children}
      </div>
    </>
  );
}

/** A picture in a page or a panel, opened over the whole window with a click. */
export function ZoomableImage({
  src,
  name,
  className,
  children,
}: {
  /** Undefined while the picture is still being made: there is nothing to open yet. */
  src: string | undefined;
  name: string;
  className?: string;
  /** The picture as this place draws it. */ children: ReactNode;
}) {
  const t = useTranslations("files");
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        disabled={src === undefined}
        onClick={() => setOpen(true)}
        aria-label={t("openFullScreen", { name })}
        className={cn(
          "group/zoom focus-visible:ring-ring relative block w-fit max-w-full cursor-zoom-in rounded-xl focus-visible:ring-2 focus-visible:outline-none disabled:cursor-default",
          className,
        )}
      >
        {children}
        {src !== undefined && (
          <span className="touch:opacity-100 absolute top-2 right-2 grid size-8 place-items-center rounded-lg bg-black/55 text-white opacity-0 transition-opacity group-hover/zoom:opacity-100 group-focus-visible/zoom:opacity-100">
            <Expand className="size-4" aria-hidden />
          </span>
        )}
      </button>
      {open && src !== undefined && (
        <ImageLightbox images={[{ src, name }]} index={0} onClose={() => setOpen(false)} />
      )}
    </>
  );
}
