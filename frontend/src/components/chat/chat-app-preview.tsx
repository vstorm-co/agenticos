"use client";

import { lazy, Suspense, useMemo, type ReactNode } from "react";
import { useTranslations } from "next-intl";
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
}: Pick<ChatApp, "published"> & {
  content: string;
  format: string;
  cursor?: (text: string) => ReactNode;
}) {
  const t = useTranslations("chat.workspace");
  const loading = (
    <>
      <PreviewSkeleton live className="rounded-none" />
      {cursor?.("")}
    </>
  );
  return (
    <div
      className="relative flex h-full min-h-0 flex-1 flex-col overflow-hidden"
      aria-busy={!published && !content}
    >
      {published ? (
        <ArtifactFrame
          artifactId={published.artifactId}
          versionId={published.versionId}
          title={published.title}
          previewSkeleton
          className="min-h-0 flex-1 rounded-none border-0"
        />
      ) : content ? (
        <Suspense fallback={loading}>
          <LiveAppPreview
            content={content}
            format={format}
            title={t("livePreview")}
            cursor={cursor}
          />
        </Suspense>
      ) : (
        loading
      )}
    </div>
  );
}
