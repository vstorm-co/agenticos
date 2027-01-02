"use client";

import { useState, type CSSProperties, type ReactNode, type SyntheticEvent } from "react";
import { ImageOff } from "lucide-react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import { PreviewSkeleton } from "./preview-skeleton";

/** The tallest a picture or a clip stands in a conversation. */
const TALLEST = "28rem";

interface Size {
  width: number;
  height: number;
}

/**
 * The place a picture or a clip takes, from the moment it is being made.
 *
 * The box is drawn first, at `ratio`, with a skeleton over it; once the medium says
 * how big it is the box moves to its real shape and the skeleton fades off it. So
 * nothing is ever an empty gap, and nothing lands on the page out of nowhere.
 */
function MediaFrame({
  size,
  ratio,
  settled,
  tile = false,
  failed = false,
  className,
  children,
}: {
  /** What the medium measured itself as; null until it has. */
  size: Size | null;
  /** The shape to hold until then, as width over height. */
  ratio: number;
  settled: boolean;
  /** One of several in a grid: it keeps `ratio` and fills its cell, whatever it measures. */
  tile?: boolean;
  failed?: boolean;
  className?: string;
  children?: ReactNode;
}) {
  const t = useTranslations("files");
  const shape = size === null || tile ? ratio : size.width / size.height;
  return (
    <span
      data-media-frame
      aria-busy={!settled && !failed}
      style={
        {
          aspectRatio: shape,
          // As wide as its tallest height allows, and never blown up past its own size.
          width: tile
            ? "100%"
            : `min(100%, calc(${TALLEST} * ${shape})${size === null ? "" : `, ${size.width}px`})`,
        } as CSSProperties
      }
      className={cn(
        "bg-muted relative block overflow-hidden rounded-xl transition-[width,aspect-ratio] duration-300 ease-out motion-reduce:transition-none",
        className,
      )}
    >
      {children}
      {failed ? (
        <span className="text-muted-foreground absolute inset-0 flex flex-col items-center justify-center gap-2 p-3 text-center text-sm">
          <ImageOff className="size-5" aria-hidden />
          {t("mediaFailed")}
        </span>
      ) : (
        <PreviewSkeleton className="rounded-none" leaving={settled} />
      )}
    </span>
  );
}

/** A picture in its frame. With no `src` yet it is still being made, and holds its place. */
export function FramedImage({
  src,
  alt,
  ratio = 1,
  tile,
  className,
}: {
  src: string | undefined;
  alt: string;
  ratio?: number;
  tile?: boolean;
  className?: string;
}) {
  const [loaded, setLoaded] = useState<{ src: string; size: Size | null } | null>(null);
  const now = loaded !== null && loaded.src === src ? loaded : null;
  const measure = (image: HTMLImageElement) => {
    if (src === undefined) return;
    const { naturalWidth: width, naturalHeight: height } = image;
    setLoaded({ src, size: width > 0 && height > 0 ? { width, height } : null });
  };
  const failed = now !== null && now.size === null;
  return (
    <MediaFrame
      size={now?.size ?? null}
      ratio={ratio}
      settled={now !== null}
      tile={tile}
      failed={failed}
      className={className}
    >
      {src !== undefined && (
        // A plain <img>: the address is this console's own authenticated route.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          key={src}
          src={src}
          alt={alt}
          onLoad={(event) => measure(event.currentTarget)}
          onError={() => setLoaded({ src, size: null })}
          data-image-settles={(now !== null && !failed) || undefined}
          className={cn("size-full object-cover", (now === null || failed) && "opacity-0")}
        />
      )}
    </MediaFrame>
  );
}

/** How far in a clip's cover is taken, in seconds: many open on black. */
const COVER_AT = 1;

/** A clip in its frame: a picture from it and one button, and the browser's controls once it plays. */
export function FramedVideo({
  src,
  ratio = 16 / 9,
  playLabel,
  playIcon,
}: {
  src: string | undefined;
  ratio?: number;
  playLabel: string;
  playIcon: ReactNode;
}) {
  const [size, setSize] = useState<Size | null>(null);
  const [failed, setFailed] = useState(false);
  const [started, setStarted] = useState(false);
  const measure = ({ currentTarget }: SyntheticEvent<HTMLVideoElement>) => {
    const { videoWidth, videoHeight, duration } = currentTarget;
    // Moving there is also what makes Safari draw a picture before the clip plays.
    if (Number.isFinite(duration)) currentTarget.currentTime = Math.min(COVER_AT, duration / 4);
    // A file with sound and no picture still has to be playable.
    setSize({ width: videoWidth || ratio * 360, height: videoHeight || 360 });
  };
  return (
    <MediaFrame size={size} ratio={ratio} settled={size !== null} failed={failed}>
      {src !== undefined && !failed && (
        <>
          <video
            src={src}
            controls={started}
            playsInline
            preload="metadata"
            onLoadedMetadata={measure}
            onError={() => setFailed(true)}
            onPlay={() => setStarted(true)}
            className="size-full object-contain"
          />
          {size !== null && !started && (
            <button
              type="button"
              aria-label={playLabel}
              onClick={(event) => {
                const clip = event.currentTarget.previousElementSibling as HTMLVideoElement;
                clip.currentTime = 0;
                setStarted(true);
                // A refusal leaves the browser's own controls, which are on screen by now.
                void clip.play().catch(() => undefined);
              }}
              className="group/play focus-visible:ring-ring absolute inset-0 grid place-items-center rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-inset"
            >
              <span className="grid size-14 place-items-center rounded-full bg-black/55 text-white transition-transform group-hover/play:scale-105 motion-reduce:transition-none">
                {playIcon}
              </span>
            </button>
          )}
        </>
      )}
    </MediaFrame>
  );
}
