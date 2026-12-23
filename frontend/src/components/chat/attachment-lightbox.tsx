"use client";

import { useEffect } from "react";

import { ImageLightbox } from "@/components/files/image-lightbox";
import { getFileUrl } from "@/lib/file-api";
import { isRenderSafeImage } from "@/lib/file-kinds";
import { useConversationStore, useFilePreviewStore } from "@/stores";

/** The picture clicked in the transcript, over the window, with the chat's others beside it. */
export function AttachmentLightbox() {
  const available = useFilePreviewStore((state) => state.available);
  const picture = useFilePreviewStore((state) => state.picture);
  const show = useFilePreviewStore((state) => state.showPicture);
  const conversationId = useConversationStore((state) => state.currentConversationId);
  // A picture belongs to the conversation it was opened in.
  useEffect(() => () => show(null), [conversationId, show]);
  if (!picture) return null;
  const listed = available.filter((file) => isRenderSafeImage(file.mime_type));
  const at = listed.findIndex((file) => file.id === picture.id);
  const pictures = at < 0 ? [picture] : listed;
  return (
    <ImageLightbox
      images={pictures.map((file) => ({ src: getFileUrl(file.id), name: file.filename }))}
      index={Math.max(at, 0)}
      onIndex={(index) => show(pictures[index] ?? null)}
      onClose={() => show(null)}
    />
  );
}
