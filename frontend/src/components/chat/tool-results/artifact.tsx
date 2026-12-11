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
 * The page a run published, live in the answer, at the version *this* run wrote.
 *
 * The page itself rather than a picture of it: an App is the answer to "make me
 * a bill splitter", and a still image waited on a render browser most deployments
 * do not run, which left a grey sketch where the page should be. The frame is the
 * App viewer's own, sandbox and data consent included, and it loads only once the
 * card comes near the screen, so a long conversation does not run every page it
 * ever made.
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
  const pathname = usePathname();
  const search = useSearchParams();
  const origin = returnTo ?? `${pathname}?${search.toString()}`;
  const box = useRef<HTMLDivElement>(null);
  const seen = useSeen(box);
  return (
    <section
      aria-label={data.title}
      className="border-foreground/10 my-1 w-full overflow-hidden rounded-xl border"
    >
      <div className="flex min-h-11 items-center gap-2 border-b py-1.5 pr-1.5 pl-3">
        <AppIcon className="text-muted-foreground size-4 shrink-0" aria-hidden />
        <span className="text-foreground min-w-0 truncate text-sm font-medium">{data.title}</span>
        <span className="text-muted-foreground shrink-0 text-xs">
          {data.unchanged
            ? t("artifactUnchanged", { version: data.version })
            : t("artifactVersion", { version: data.version })}
        </span>
        <Link
          href={appLinkFromChat(
            `${ROUTES.ARTIFACT_DETAIL(data.artifactId)}?version=${encodeURIComponent(data.versionId)}`,
            origin,
          )}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={chat("browserOpenNewTab")}
          title={chat("browserOpenNewTab")}
          className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring ml-auto grid size-8 shrink-0 place-items-center rounded-lg transition-colors outline-none focus-visible:ring-2"
        >
          <ExternalLink className="size-4" aria-hidden />
        </Link>
      </div>
      <div ref={box} className="h-[26rem] bg-white">
        {seen && (
          <ArtifactFrame
            artifactId={data.artifactId}
            versionId={data.versionId}
            title={data.title}
            className="h-full min-h-0 rounded-none border-0"
          />
        )}
      </div>
    </section>
  );
}
