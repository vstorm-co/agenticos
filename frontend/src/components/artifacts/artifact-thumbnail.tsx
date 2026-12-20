"use client";

import Image from "next/image";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useArtifactThumbnail, useThumbnailFrame } from "@/hooks/use-artifacts";
import { slideCover } from "@/types/artifact-slides";
import { cn } from "@/lib/utils";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";

const SlideThumbnail = lazy(async () => ({ default: (await import("./slide-canvas")).Thumbnail }));

/** Whether the element has come near the viewport once: a preview starts no work before. */
export function useSeen(ref: React.RefObject<HTMLElement | null>): boolean {
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (seen || element === null || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) setSeen(true);
      },
      { rootMargin: "240px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref, seen]);
  return seen;
}

/** The document has a separate authorization check. Keep its scripts, forms,
 * storage and navigation disabled even when the App itself is interactive. */
function ThumbnailFrame({
  artifactId,
  versionId,
  title,
  onPreviewSettled,
}: {
  artifactId: string;
  versionId: string;
  title: string;
  onPreviewSettled?: () => void;
}) {
  const view = useThumbnailFrame(artifactId, versionId);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    if (view.isError || loaded) onPreviewSettled?.();
  }, [loaded, view.isError, onPreviewSettled]);
  if (view.isError) return <div data-unavailable className="bg-muted h-full" />;
  return (
    <div inert aria-hidden className="pointer-events-none relative h-full overflow-hidden">
      {view.data && (
        // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- load only removes the placeholder. The thumbnail has no input handlers.
        <iframe
          sandbox=""
          referrerPolicy="no-referrer"
          tabIndex={-1}
          scrolling="no"
          title={title}
          src={view.data.url}
          onLoad={() => setLoaded(true)}
          style={{ colorScheme: "light" }}
          className="absolute top-0 left-0 h-[300%] w-[300%] origin-top-left scale-[0.333333] border-0 bg-white"
        />
      )}
      {!loaded && !onPreviewSettled && <PreviewSkeleton live className="rounded-none" />}
    </div>
  );
}

/** A cached image: opening a listing never runs every App's scripts again. */
export function ArtifactThumbnail({
  artifactId,
  title,
  versionId = null,
  onPreviewSettled,
}: {
  artifactId: string;
  title: string;
  versionId?: string | null;
  onPreviewSettled?: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const seen = useSeen(box);
  const query = useArtifactThumbnail(artifactId, versionId, seen);
  const image = query.data?.state === "ready" ? query.data.image : null;
  const [decoded, setDecoded] = useState<string | null>(null);
  const [failedImage, setFailedImage] = useState<string | null>(null);
  const loading =
    (seen && query.isPending) || (image !== null && decoded !== image && failedImage !== image);
  const fallback =
    seen &&
    !query.isError &&
    query.data?.state === "unavailable" &&
    query.data.retryable === false &&
    (!versionId || query.data.version_id === versionId)
      ? query.data.version_id
      : null;
  const cover =
    fallback && query.data?.first_slide && slideCover.safeParse(query.data.first_slide).data;
  const settled = seen && !loading && !fallback;
  useEffect(() => {
    if (settled) onPreviewSettled?.();
  }, [settled, onPreviewSettled]);
  const line = "bg-muted rounded";
  return (
    <div ref={box} className="relative h-full w-full overflow-hidden">
      {cover ? (
        <Suspense
          fallback={onPreviewSettled ? null : <PreviewSkeleton live className="rounded-none" />}
        >
          <SlideThumbnail page={cover} />
          {onPreviewSettled && <SlideReady onReady={onPreviewSettled} />}
        </Suspense>
      ) : fallback ? (
        <ThumbnailFrame
          key={fallback}
          artifactId={artifactId}
          versionId={fallback}
          title={title}
          onPreviewSettled={onPreviewSettled}
        />
      ) : image && failedImage !== image ? (
        <Image
          src={image}
          alt=""
          title={title}
          width={1280}
          height={960}
          unoptimized
          onLoad={() => setDecoded(image)}
          onError={() => setFailedImage(image)}
          className={cn(
            "absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300 ease-out motion-reduce:transition-none",
            decoded === image || onPreviewSettled ? "opacity-100" : "opacity-0",
          )}
        />
      ) : (
        <div
          aria-hidden
          data-unavailable={
            query.isError ||
            query.data?.state === "unavailable" ||
            (failedImage === image && image !== null)
          }
          className="space-y-2 p-3.5"
        >
          <div className={cn(line, "h-2.5 w-2/5")} />
          <div className={cn(line, "h-2 w-4/5")} />
          <div className={cn(line, "h-2 w-3/5")} />
          <div className="grid grid-cols-3 gap-2 pt-1">
            <div className={cn(line, "h-8")} />
            <div className={cn(line, "h-8")} />
            <div className={cn(line, "h-8")} />
          </div>
        </div>
      )}
      {loading && !onPreviewSettled && <PreviewSkeleton live className="rounded-none" />}
    </div>
  );
}

// Commit only after the lazy slide canvas has resolved inside Suspense.
function SlideReady({ onReady }: { onReady: () => void }) {
  useEffect(onReady, [onReady]);
  return null;
}
