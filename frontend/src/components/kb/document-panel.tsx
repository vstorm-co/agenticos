"use client";

import { Download, Maximize2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { FileContent } from "@/components/files/file-content";
import { RagStatusBadge } from "@/components/rag/rag-status-badge";
import { Button } from "@/components/ui";
import { SidePanel } from "@/components/ui/side-panel";
import { useFileActions } from "@/hooks";
import { resolveFileKind } from "@/lib/file-kinds";
import { kbDocumentAccess } from "@/lib/rag-api";
import { formatBytes } from "@/lib/utils";
import type { KBDocument } from "@/types";

/**
 * One file of a knowledge base, read beside the list it is in.
 *
 * The original as it was given. What the reader made of it - its pages, its
 * chunks and how it was parsed - opens in the full window, which has the room to
 * put the two next to each other.
 */
export function KBDocumentPanel({
  kbId,
  doc,
  onOpenFull,
  onClose,
}: {
  kbId: string;
  doc: KBDocument;
  onOpenFull: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("pages.kb");
  const access = kbDocumentAccess(kbId, doc);
  const { download, error } = useFileActions(access);
  return (
    <SidePanel
      title={doc.filename}
      subtitle={
        <span className="flex flex-wrap items-center gap-2">
          <RagStatusBadge status={doc.status} message={doc.error_message} />
          {doc.filesize !== null && formatBytes(doc.filesize)}
        </span>
      }
      onClose={onClose}
      className="h-[calc(100dvh-13.5rem)] w-[45%] min-w-[26rem] xl:w-[45%] 2xl:w-1/2"
      footer={
        <>
          <Button size="sm" variant="outline" onClick={onOpenFull}>
            <Maximize2 className="size-3.5" />
            {t("fullView")}
          </Button>
          <Button size="sm" variant="ghost" onClick={download}>
            <Download className="size-3.5" />
            {t("downloadFile")}
          </Button>
        </>
      }
    >
      {error !== null && (
        <p role="alert" className="text-destructive-ink mb-3 text-sm">
          {error}
        </p>
      )}
      <div className="flex h-full min-h-80 flex-col">
        <FileContent
          access={access}
          kind={resolveFileKind(doc.filename, doc.filetype)}
          name={doc.filename}
          bare
        />
      </div>
    </SidePanel>
  );
}
