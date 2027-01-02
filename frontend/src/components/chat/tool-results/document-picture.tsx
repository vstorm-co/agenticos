"use client";
import { ImageIcon } from "lucide-react";
import { FramedImage } from "@/components/ui/media-frame";
import { ZoomableImage } from "@/components/files/image-lightbox";
import { useTranslations } from "next-intl";

import { generatedMediaUrl, SESSION_SURFACE, type MediaSurface } from "@/lib/generated-media";

export interface DocumentPicturePayload {
  /** The document the picture was found in. */
  document: string;
  /** The page it is on. */
  page: number;
  /**
   * Where the browser fetches the copy the run kept, on the surface it is shown on -
   * see `generatedMediaUrl`. Null when the run had no organization to keep it for.
   */
  url: string | null;
}

/** Parse a `view_picture` result, or null if it isn't one
 *  (a refusal sentence or another tool's result → the default renderer). */
export function parseDocumentPicture(
  result: string,
  surface: MediaSurface = SESSION_SURFACE,
  organizationId?: string | null,
): DocumentPicturePayload | null {
  try {
    const p = JSON.parse(result);
    if (p && typeof p === "object" && p.kind === "document_picture") {
      return {
        document: typeof p.document === "string" ? p.document : "",
        page: typeof p.page === "number" ? p.page : 0,
        url: generatedMediaUrl(p, surface, organizationId),
      };
    }
  } catch {
    /* not JSON - fall back to the raw renderer */
  }
  return null;
}

/** A picture an agent opened from a document, captioned with where it came from. */
export function DocumentPictureResult({ data }: { data: DocumentPicturePayload }) {
  const t = useTranslations("chat.tools");
  const caption = t("documentPictureFrom", { document: data.document, page: data.page });
  if (data.url === null) {
    return (
      <div className="text-muted-foreground flex items-center gap-2 py-2 text-sm">
        <ImageIcon className="h-4 w-4" aria-hidden />
        {caption}
      </div>
    );
  }
  return (
    <figure className="py-1">
      <ZoomableImage src={data.url} name={caption} className="w-full">
        <FramedImage src={data.url} alt={caption} />
      </ZoomableImage>
      <figcaption className="text-muted-foreground mt-1 text-xs leading-relaxed">
        {caption}
      </figcaption>
    </figure>
  );
}
