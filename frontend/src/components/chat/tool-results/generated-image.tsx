"use client";
import { useState } from "react";
import { ImageIcon } from "lucide-react";
import { ZoomableImage } from "@/components/files/image-lightbox";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";
import { generatedMediaUrl, SESSION_SURFACE, type MediaSurface } from "@/lib/generated-media";

export interface GeneratedImagePayload {
  /** The prompt the image was drawn from, shown as a caption and alt text. */
  prompt: string;
  /**
   * Where the browser fetches the image, on the surface it is shown on - see
   * `generatedMediaUrl`. Null when the image was generated but not stored (a run with no
   * organization to scope it to), in which case there is nothing to show.
   */
  url: string | null;
}

/** Parse a structured `generate_image` result, or null if it isn't one
 *  (an error string / other tool → caller falls back to the default renderer). */
export function parseGeneratedImage(
  result: string,
  surface: MediaSurface = SESSION_SURFACE,
  organizationId?: string | null,
): GeneratedImagePayload | null {
  try {
    const p = JSON.parse(result);
    if (p && typeof p === "object" && p.kind === "generated_image") {
      return {
        prompt: String(p.prompt ?? ""),
        url: generatedMediaUrl(p, surface, organizationId),
      };
    }
  } catch {
    /* not JSON - fall back to the raw renderer */
  }
  return null;
}

export function GeneratedImageResult({ data }: { data: GeneratedImagePayload }) {
  const t = useTranslations("chat.tools");
  const [settled, setSettled] = useState<string | null>(null);
  if (data.url === null) {
    return (
      <div className="text-muted-foreground flex items-center gap-2 py-2 text-sm">
        <ImageIcon className="h-4 w-4" />
        {t("imageNotStored")}
      </div>
    );
  }

  return (
    <figure className="py-1">
      <div
        className="relative w-fit max-w-full aria-busy:aspect-square aria-busy:w-full aria-busy:max-w-md"
        aria-busy={settled !== data.url}
      >
        {/* The browser fetches this authenticated URL directly through the same-origin proxy. */}
        <ZoomableImage src={data.url} name={data.prompt}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            key={data.url}
            data-image-settles={settled === data.url || undefined}
            src={data.url}
            alt={data.prompt}
            className="border-foreground/10 max-h-[28rem] w-auto rounded-xl border"
            onLoad={() => setSettled(data.url)}
            onError={() => setSettled(data.url)}
          />
        </ZoomableImage>
        {settled !== data.url && <PreviewSkeleton className="rounded-xl" />}
      </div>
      {data.prompt && (
        <figcaption className="text-muted-foreground mt-1 text-xs leading-relaxed">
          {data.prompt}
        </figcaption>
      )}
    </figure>
  );
}

/** Several pictures from one turn: a grid, and the chosen one large with the rest beneath. */
export function GeneratedImages({
  images,
}: {
  images: (GeneratedImagePayload & { id: string })[];
}) {
  const t = useTranslations("chat.tools");
  const [chosenId, setChosen] = useState<string | null>(null);
  const chosen = images.find((image) => image.id === chosenId);
  return (
    <div className="w-full max-w-xl space-y-2 py-1">
      {chosen && (
        <div key={chosen.id} data-image-chosen>
          <GeneratedImageResult data={chosen} />
        </div>
      )}
      <ul className={cn("grid gap-2", chosen ? "grid-cols-4" : "grid-cols-2")}>
        {images.map((image, index) => (
          <li key={image.id}>
            {image.url === null ? (
              <p className="bg-muted text-muted-foreground grid aspect-square place-items-center rounded-xl p-3 text-center text-xs">
                {t("imageNotStored")}
              </p>
            ) : (
              <button
                type="button"
                aria-pressed={image.id === chosenId}
                aria-label={t("imageVersion", { version: index + 1, count: images.length })}
                onClick={() => setChosen(image.id === chosenId ? null : image.id)}
                className="aria-pressed:ring-foreground focus-visible:ring-ring block aspect-square w-full overflow-hidden rounded-xl border outline-none focus-visible:ring-2 aria-pressed:ring-2"
              >
                {/* eslint-disable-next-line @next/next/no-img-element -- an authenticated address, fetched by the browser */}
                <img
                  src={image.url}
                  alt=""
                  data-image-settles
                  className="size-full object-cover transition-transform duration-300 ease-out hover:scale-[1.03] motion-reduce:transition-none"
                />
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
