"use client";
import { generatedMediaUrl, SESSION_SURFACE, type MediaSurface } from "@/lib/generated-media";
import { Monitor } from "lucide-react";
import { useTranslations } from "next-intl";
import { useChatWorkspace } from "../chat-workspace-context";

export interface DesktopScreenshotPayload {
  /** What the agent said the screenshot shows, shown under it and as its alt text. */
  caption: string;
  /**
   * Where the browser fetches it, through the same-origin proxy that forwards the
   * session - `/api/generated/{filename}`. Null when the run had no organization
   * to store it for, in which case there is nothing to show.
   */
  url: string | null;
}

/** Parse a `computer_save_screenshot` result, or null if it isn't one
 *  (an error sentence or another tool's result → the default renderer). */
export function parseDesktopScreenshot(
  result: string,
  surface: MediaSurface = SESSION_SURFACE,
  organizationId?: string | null,
): DesktopScreenshotPayload | null {
  try {
    const p = JSON.parse(result);
    if (p && typeof p === "object" && p.kind === "desktop_screenshot") {
      return {
        caption: typeof p.caption === "string" ? p.caption : "",
        url: generatedMediaUrl(p, surface, organizationId),
      };
    }
  } catch {
    /* not JSON - fall back to the raw renderer */
  }
  return null;
}

/** A saved Computer use screenshot opens its available desktop workspace. */
export function DesktopScreenshotResult({ data }: { data: DesktopScreenshotPayload }) {
  const t = useTranslations("chat.tools");
  const workspaceText = useTranslations("chat.workspace");
  const workspace = useChatWorkspace();
  if (data.url === null) {
    return (
      <div className="text-muted-foreground flex items-center gap-2 py-2 text-sm">
        <Monitor className="h-4 w-4" aria-hidden />
        {t("screenshotNotStored")}
      </div>
    );
  }

  const image = (
    // Authenticated generated media uses the same-origin proxy, not next/image.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={data.url}
      alt={data.caption}
      className="border-foreground/10 max-h-[28rem] w-auto rounded-xl border"
    />
  );
  return (
    <figure className="py-1">
      {workspace?.environmentPanels.includes("desktop") ? (
        <button
          type="button"
          aria-label={data.caption || workspaceText("desktop")}
          onClick={(event) => workspace.openEnvironment("desktop", event.currentTarget)}
          className="focus-visible:ring-ring block cursor-pointer rounded-xl text-left focus-visible:ring-2 focus-visible:outline-none"
        >
          {image}
        </button>
      ) : (
        <a href={data.url} target="_blank" rel="noopener noreferrer">
          {image}
        </a>
      )}
      {data.caption && (
        <figcaption className="text-muted-foreground mt-1 text-xs leading-relaxed">
          {data.caption}
        </figcaption>
      )}
    </figure>
  );
}
