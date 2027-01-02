"use client";
import { Clapperboard, Play } from "lucide-react";
import { useTranslations } from "next-intl";

import { FramedVideo } from "@/components/ui/media-frame";
import { generatedMediaUrl, SESSION_SURFACE, type MediaSurface } from "@/lib/generated-media";

export interface GeneratedVideoPayload {
  /** What the clip shows, as the agent described it - the caption. */
  prompt: string;
  /**
   * Where the browser fetches the clip, on the surface it is shown on - see
   * `generatedMediaUrl`. Null when the clip was made but not stored (a run with no
   * organization to scope it to), in which case there is nothing to play; undefined
   * while it is being made, which holds its place.
   */
  url: string | null | undefined;
  /** The shape that was asked for, as width over height; the clip's own once it loads. */
  ratio?: number;
}

/** "9:16" as a number, where the agent asked for a shape. */
export function askedRatio(value: unknown): number | undefined {
  const [, width, height] = (typeof value === "string" && /^(\d+):(\d+)$/.exec(value.trim())) || [];
  return Number(width) > 0 && Number(height) > 0 ? Number(width) / Number(height) : undefined;
}

/** Parse a structured `generate_video` result, or null if it isn't one
 *  (an error string / other tool → caller falls back to the default renderer). */
export function parseGeneratedVideo(
  result: string,
  surface: MediaSurface = SESSION_SURFACE,
  organizationId?: string | null,
): GeneratedVideoPayload | null {
  try {
    const p = JSON.parse(result);
    if (p && typeof p === "object" && p.kind === "generated_video") {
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

/** A generated clip, played where a generated image would be shown. */
export function GeneratedVideoResult({ data }: { data: GeneratedVideoPayload }) {
  const t = useTranslations("chat.tools");
  const tMedia = useTranslations("chat.answerMedia");
  if (data.url === null) {
    return (
      <div className="text-muted-foreground flex items-center gap-2 py-2 text-sm">
        <Clapperboard className="h-4 w-4" />
        {t("videoNotStored")}
      </div>
    );
  }

  return (
    <figure className="py-1">
      <FramedVideo
        key={data.url}
        src={data.url}
        ratio={data.ratio}
        playLabel={tMedia("play")}
        playIcon={<Play className="ml-0.5 size-6 fill-current" aria-hidden />}
      />
      {data.prompt && (
        <figcaption className="text-muted-foreground mt-1 text-xs leading-relaxed">
          {data.prompt}
        </figcaption>
      )}
    </figure>
  );
}
