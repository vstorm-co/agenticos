"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { useTranslations } from "next-intl";

import { FileCard, FileViewer, PendingFileCard } from "@/components/files";
import {
  attachmentAccess,
  getFileInfo,
  getFileUrl,
  READ_POLL_MS,
  type FileUploadResponse,
} from "@/lib/file-api";
import { isRenderSafeImage, suffixOf } from "@/lib/file-kinds";

/**
 * One thing attached to the message being written.
 *
 * The card itself is `FileCard`, which every surface showing a file without opening
 * it now uses - the transcript and the Files panel had their own, so one file looked
 * like three things on one screen. What is left here is what only the composer
 * knows: that a long paste is labelled as the paste it was rather than by the
 * filename invented for it, and that an image can be addressed for a thumbnail.
 */

interface AttachmentCardProps {
  file: FileUploadResponse;
  /** A long paste, turned into a file. */
  pasted?: boolean;
  onRead?: (id: string, info: FileUploadResponse) => void;
  onRemove: () => void;
}

// Each keyed chip owns one request at a time. Adding or removing another
// attachment must never discard an answer already in flight.
function useAttachmentRead(file: FileUploadResponse, onRead: AttachmentCardProps["onRead"]) {
  const finish = useEffectEvent((info: FileUploadResponse) => onRead?.(file.id, info));
  const pendingId = file.read_status === "pending" && onRead ? file.id : null;
  useEffect(() => {
    if (!pendingId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let active = false;
    const check = async () => {
      if (active || controller.signal.aborted) return;
      clearTimeout(timer);
      active = true;
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]);
      // A transient failure leaves the read pending, just like a slow parser.
      const info = await getFileInfo(pendingId, signal).catch(() => null);
      if (controller.signal.aborted) return;
      if (info && info.read_status !== "pending") {
        finish(info);
        return;
      }
      active = false;
      timer = setTimeout(check, READ_POLL_MS);
    };
    const resume = () => {
      if (!document.hidden) void check();
    };
    void check();
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [pendingId]);
}

export function AttachmentCard({ file, pasted, onRemove, onRead }: AttachmentCardProps) {
  useAttachmentRead(file, onRead);
  const t = useTranslations("chat.input");
  const [previewOpen, setPreviewOpen] = useState(false);
  // A thumbnail only for a type the browser can actually draw inline: a TIFF is an
  // `image` kind but not render-safe, so it gets a download card, not a broken
  // thumbnail (#1591).
  const isImage = isRenderSafeImage(file.mime_type);

  return (
    <>
      <FileCard
        name={file.filename}
        mimeType={file.mime_type}
        size={file.size}
        preview={file.preview}
        imageUrl={isImage ? getFileUrl(file.id) : null}
        typeLabel={
          pasted
            ? t("pastedLabel")
            : suffixOf(file.filename).toUpperCase() || file.file_type.toUpperCase()
        }
        // A chip, because a file here is pending rather than being read: the
        // preview band belongs in the transcript, where a file is content (#927).
        compact
        status={readingStatus(file, t)}
        onOpen={isImage ? () => setPreviewOpen(true) : undefined}
        onRemove={onRemove}
        removeLabel={t("removeAttachment", { name: file.filename })}
      />
      {previewOpen && (
        <FileViewer
          file={{ name: file.filename, mimeType: file.mime_type, size: file.size }}
          access={attachmentAccess(file)}
          onClose={() => setPreviewOpen(false)}
        />
      )}
    </>
  );
}

/** What the chip says about reading its text, when there is something to say. */
function readingStatus(
  file: FileUploadResponse,
  t: (key: string) => string,
): { label: string; tone: "busy" | "failed"; detail?: string } | undefined {
  switch (file.read_status) {
    case "pending":
      return { label: t("attachmentReading"), tone: "busy" };
    case "failed":
      return {
        label: t("attachmentReadFailed"),
        tone: "failed",
        detail: file.read_error ?? undefined,
      };
    default:
      return undefined;
  }
}

export function PendingAttachmentCard({
  percent,
  name,
  size,
  imageUrl,
}: {
  name: string;
  size: number;
  imageUrl?: string;
  percent?: number;
}) {
  return <PendingFileCard percent={percent} name={name} size={size} imageUrl={imageUrl} compact />;
}
