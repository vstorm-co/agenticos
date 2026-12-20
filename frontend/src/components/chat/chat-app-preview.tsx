"use client";

import { lazy, Suspense, useCallback, useMemo, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { ArtifactThumbnail } from "@/components/artifacts/artifact-thumbnail";
import { ArtifactFrame } from "@/components/artifacts/artifact-frame";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";
import { partialArgs } from "@/lib/partial-args";
import { useVisualStreamStore } from "@/stores/visual-stream-store";
import { MAX_PREVIEW_CHARS, type ChatApp } from "./chat-apps";

const LiveAppPreview = lazy(() => import("./live-app-preview"));

/** Both surfaces follow the same call. Keep the streamed bytes out of the transcript. */
export function useAppPreview({ call, published }: ChatApp) {
  const incoming = useVisualStreamStore((state) => state.args[call.id]);
  return useMemo(() => {
    if (published) return { title: published.title, content: "", format: "" };
    const source = call.status === "pending" ? incoming : call.args;
    const fields =
      typeof source === "string" ? partialArgs(source.slice(0, MAX_PREVIEW_CHARS)) : null;
    const field = (key: string) => {
      const value = typeof source === "string" ? fields?.[key]?.value : source?.[key];
      return typeof value === "string" ? value : "";
    };
    return {
      content: field("content").slice(0, MAX_PREVIEW_CHARS),
      format: field("format"),
      title: field("title") || field("name"),
    };
  }, [incoming, call.args, call.status, published]);
}

export function ChatAppPreview({
  published,
  content,
  format,
  cursor,
  thumbnail = false,
}: Pick<ChatApp, "published"> & {
  content: string;
  format: string;
  cursor?: ReactNode;
  thumbnail?: boolean;
}) {
  const t = useTranslations("chat.workspace");
  // Keep the already painted draft in front until the published document
  // or thumbnail has loaded. A historical card never starts a live frame.
  const [painted, setPainted] = useState(false);
  const release = useCallback(() => setPainted(false), []);
  const loading = <PreviewSkeleton live className="rounded-none" />;
  const ready = published && {
    artifactId: published.artifactId,
    versionId: published.versionId,
    title: published.title,
    onPreviewSettled: painted ? release : undefined,
  };
  return (
    <div
      className="relative flex h-full min-h-0 flex-1 flex-col overflow-hidden"
      aria-busy={!published && !painted}
    >
      {(!published || painted) && (
        <div
          aria-hidden={published ? true : undefined}
          inert={!!published}
          className={
            thumbnail
              ? "absolute top-0 left-0 z-10 flex h-[300%] w-[300%] origin-top-left scale-[0.333333] flex-col"
              : "absolute inset-0 z-10 flex flex-col"
          }
        >
          {content || painted ? (
            <Suspense fallback={loading}>
              <LiveAppPreview
                content={content}
                format={format}
                title={t("livePreview")}
                cursor={published ? undefined : cursor}
                painted={painted}
                onPaint={setPainted}
              />
            </Suspense>
          ) : (
            loading
          )}
        </div>
      )}
      {ready &&
        (thumbnail ? (
          <ArtifactThumbnail {...ready} />
        ) : (
          <ArtifactFrame
            {...ready}
            previewSkeleton
            className="min-h-0 flex-1 rounded-none border-0"
          />
        ))}
    </div>
  );
}
