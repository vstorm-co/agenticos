"use client";

import { toolLookupName } from "@/lib/tool-identity";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useRef } from "react";
import { ExternalLink } from "lucide-react";
import { useTranslations } from "next-intl";

import { ArtifactFrame } from "@/components/artifacts/artifact-frame";
import { AppIcon } from "@/components/icons/product-icons";
import { useSeen } from "@/components/artifacts/artifact-thumbnail";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell } from "@/lib/desktop/shell";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import type { ToolCall } from "@/types";

export interface PublishedArtifactPayload {
  artifactId: string;
  versionId: string;
  version: number;
  title: string;
  /** True when the page matched the current version and nothing new was stored. */
  unchanged: boolean;
}

/**
 * Parse a `publish_artifact` result, or null for anything else - a refusal, a
 * steer returned on the last attempt - so the caller falls back to the text.
 */
export function parsePublishedArtifact(result: string): PublishedArtifactPayload | null {
  try {
    const p = JSON.parse(result);
    if (
      p &&
      typeof p === "object" &&
      p.kind === "artifact" &&
      typeof p.artifact_id === "string" &&
      typeof p.version_id === "string"
    ) {
      return {
        artifactId: p.artifact_id,
        versionId: p.version_id,
        version: Number(p.version),
        title: String(p.title ?? ""),
        unchanged: p.unchanged === true,
      };
    }
  } catch {
    /* not JSON - fall back to the raw renderer */
  }
  return null;
}

/**
 * The apps a turn published, once each, at the last version it wrote.
 *
 * An agent that fixes its page publishes it again, and the version to open is
 * the one the turn ended on - one card per app, not one per attempt.
 */
export function publishedApps(toolCalls: ToolCall[]): PublishedArtifactPayload[] {
  const apps = new Map<string, PublishedArtifactPayload>();
  for (const call of toolCalls) {
    if (toolLookupName(call) !== "publish_artifact" || typeof call.result !== "string") continue;
    const app = parsePublishedArtifact(call.result);
    if (app) {
      apps.delete(app.artifactId);
      apps.set(app.artifactId, app);
    }
  }
  return [...apps.values()];
}

/**
 * The page a run published, in the answer as a link preview: a small picture of
 * the page beside its name, its version and Open the app.
 *
 * A picture and not the page to use: an app inside the chat took a screen of
 * the transcript and read as a window within a window. The picture is the App
 * viewer's own frame drawn at a third of its size, inert, and it loads only once
 * the card comes near the screen, so a long conversation does not run every page
 * it ever made.
 *
 * The version and not the artifact, so a conversation read back after the agent
 * republished still shows what was published in it - which is the evidence the
 * run left, not whatever the link shows today. Open takes it to a new tab, so the
 * conversation stays where it was.
 */
export function PublishedArtifactResult({
  data,
  returnTo,
}: {
  data: PublishedArtifactPayload;
  returnTo?: string;
}) {
  const t = useTranslations("chat.tools");
  const chat = useTranslations("chat");
  const phone = isMobileShell(useShell());
  const pathname = usePathname();
  const search = useSearchParams();
  const origin = returnTo ?? `${pathname}?${search.toString()}`;
  const box = useRef<HTMLDivElement>(null);
  const seen = useSeen(box);
  const href = appLinkFromChat(
    `${ROUTES.ARTIFACT_DETAIL(data.artifactId)}?version=${encodeURIComponent(data.versionId)}`,
    origin,
  );
  const version = data.unchanged
    ? t("artifactUnchanged", { version: data.version })
    : t("artifactVersion", { version: data.version });
  return (
    <section
      aria-label={data.title}
      className="bg-card border-foreground/10 relative my-1 flex w-full max-w-xl items-stretch overflow-hidden rounded-xl border max-md:rounded-2xl"
    >
      <div
        ref={box}
        className="relative h-28 w-44 shrink-0 overflow-hidden border-r bg-white max-md:w-1/3"
      >
        {seen && (
          <div
            aria-hidden
            inert
            className="pointer-events-none absolute top-0 left-0 h-[300%] w-[300%] origin-top-left scale-[0.3333]"
          >
            <ArtifactFrame
              artifactId={data.artifactId}
              versionId={data.versionId}
              title={data.title}
              className="h-full min-h-0 rounded-none border-0"
            />
          </div>
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col justify-between gap-2 p-3 max-md:gap-1 max-md:p-2">
        <span className="min-w-0">
          <span className="flex items-center gap-1.5">
            <AppIcon className="text-muted-foreground size-4 shrink-0" aria-hidden />
            <span className="truncate text-sm font-medium">{data.title}</span>
          </span>
          <span className="text-muted-foreground mt-0.5 block text-xs">{version}</span>
        </span>
        <span>
          <Link
            href={href}
            target={phone ? undefined : "_blank"}
            rel="noopener noreferrer"
            className="bg-foreground text-background hover:bg-foreground/90 focus-visible:ring-ring inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium outline-none focus-visible:ring-2 max-md:min-h-11 max-md:rounded-full max-md:after:absolute max-md:after:inset-0 max-md:after:content-['']"
          >
            {chat("openApp")}
            {!phone && <ExternalLink className="size-3.5" aria-hidden />}
          </Link>
        </span>
      </div>
    </section>
  );
}
