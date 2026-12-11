"use client";

import { SnapshotViewer } from "@/components/kb/file-viewer";
import { DocumentPreviewDialog } from "@/components/kb/parse-preview-dialog";
import type { KBDocument } from "@/types";

/**
 * One knowledge base document, opened from its list or from a citation.
 *
 * In the window files are added through, the original beside what it became, so a
 * document reads the same way wherever it is opened; parsed text imported without
 * its file has only the text to show.
 */
export function KBDocumentViewer({
  kbId,
  kbName,
  doc,
  onClose,
  onIndexed = onClose,
  onOpenSettings,
  mayEdit,
}: {
  kbId: string;
  /** The knowledge base's name, where the caller has it. */
  kbName?: string;
  doc: KBDocument;
  onClose: () => void;
  /** Indexing was queued from the window; by default it just closes. */
  onIndexed?: () => void;
  onOpenSettings?: () => void;
  /** Whether the reader may edit the knowledge base: parse and index need it. */
  mayEdit: boolean;
}) {
  if (doc.has_file === false) return <SnapshotViewer kbId={kbId} doc={doc} onClose={onClose} />;
  return (
    <DocumentPreviewDialog
      key={doc.id}
      kbId={kbId}
      kbName={kbName}
      document={doc}
      onClose={onClose}
      onIndexed={onIndexed}
      onOpenSettings={onOpenSettings}
      mayEdit={mayEdit}
    />
  );
}
