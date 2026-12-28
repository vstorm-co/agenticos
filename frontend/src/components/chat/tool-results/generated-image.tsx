"use client";
import { useState } from "react";
import { ImageIcon } from "lucide-react";
import { ZoomableImage } from "@/components/files/image-lightbox";
import { useTranslations } from "next-intl";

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
