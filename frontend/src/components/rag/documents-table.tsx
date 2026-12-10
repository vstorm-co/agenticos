"use client";

import { useMemo, useState } from "react";
import {
  Download,
  Eye,
  Loader2,
  MoreHorizontal,
  Play,
  RotateCw,
  Trash2,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { useTranslations } from "next-intl";

import {
  Button,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  ListCard,
  ListCardEmpty,
  ListCardFootRow,
  type Column,
} from "@/components/ui";
import { FileIcon } from "@/components/files/file-icon";
import { PageNavigation, PaginationFooter } from "@/components/ui/pagination-bar";
import { DocumentProvenance } from "@/components/rag/document-cells";
import { PictureWarning, RagStatusBadge } from "@/components/rag/rag-status-badge";
import { kbDocumentAccess } from "@/lib/rag-api";
import { formatBytes } from "@/lib/utils";
import type { KBDocument } from "@/types";

/**
 * What a collection holds, one page at a time.
 *
 * `documentsTotal` is the collection's count and `documents` is the page in
 * hand, numbered under the table like every other list the server pages.
 *
 * Preview and removal are asked for rather than done here - the viewer and the
 * confirmation both live on the page, because a dialog rendered inside a table
 * that re-renders on every ingestion poll is a dialog that closes itself.
 */
export function DocumentsTable({
  kbId,
  documents,
  documentsTotal,
  page,
  pageSize,
  isLoading,
  mayEdit,
  onPage,
  onPreview,
  onRemove,
  onRetry,
  onChooseFiles,
}: {
  kbId: string;
  documents: KBDocument[];
  /** The collection's count, not the table's. */
  documentsTotal: number;
  /** The page on screen, from 0. */
  page: number;
  pageSize: number;
  isLoading: boolean;
  mayEdit: boolean;
  onPage: (page: number) => void;
  onPreview: (doc: KBDocument) => void;
  onRemove: (doc: KBDocument) => void;
  /** Index an imported original or retry a failed file with the pending upload settings. */
  onRetry: (doc: KBDocument) => Promise<void>;
  onChooseFiles: () => void;
}) {
  const t = useTranslations("pages.kb");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const handleDownload = async (doc: KBDocument) => {
    if (downloadingId) return;
    setDownloadingId(doc.id);
    try {
      await kbDocumentAccess(kbId, doc).download();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setDownloadingId(null);
    }
  };

  const handleRetry = async (doc: KBDocument) => {
    if (retryingId) return;
    setRetryingId(doc.id);
    try {
      await onRetry(doc);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setRetryingId(null);
    }
  };

  const columns = useMemo<Column<KBDocument>[]>(
    () => [
      {
        key: "filename",
        className:
          "ps-5 @max-md/table:w-full @max-md/table:pb-1 [&>[data-slot=stacked-column-label]]:sr-only",
        header: t("name"),
        cell: (doc) => (
          <div className="flex min-w-0 items-center gap-3">
            <span className="bg-muted text-muted-foreground inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg">
              <FileIcon name={doc.filename} mimeType={doc.filetype} className="size-4" />
            </span>
            <div className="min-w-0">
              <span
                className="text-foreground block truncate font-medium @max-md/table:line-clamp-2 @max-md/table:wrap-anywhere @max-md/table:whitespace-normal"
                title={doc.filename}
              >
                {doc.filename}
              </span>
              {doc.filesize !== null && (
                <span className="text-muted-foreground hidden text-xs @max-md/table:block">
                  {formatBytes(doc.filesize)}
                </span>
              )}
            </div>
          </div>
        ),
      },
      {
        key: "filetype",
        header: t("typeSize"),
        className: "@max-md/table:hidden",
        cell: (doc) => (
          <span className="text-muted-foreground text-xs">
            {doc.filetype || "-"}
            {doc.filesize !== null && ` · ${formatBytes(doc.filesize)}`}
            {doc.chunk_count > 0 && ` · ${t("chunkCount", { count: doc.chunk_count })}`}
          </span>
        ),
      },
      {
        // What read *this* document, which is not always what the collection is
        // set to now. Without it, "why did this one come out differently" has no
        // answer on any screen.
        key: "parser",
        header: t("parsedWith"),
        className: "@max-md/table:hidden",
        cell: (doc) => <DocumentProvenance doc={doc} />,
      },
      {
        key: "status",
        header: t("status2"),
        className:
          "@max-md/table:min-w-0 @max-md/table:flex-1 @max-md/table:ps-5 @max-md/table:pt-1 [&>[data-slot=stacked-column-label]]:sr-only",
        cell: (doc) => (
          <div className="flex flex-col items-start gap-1">
            <RagStatusBadge
              status={doc.status}
              message={doc.error_message}
              className="@max-md/table:whitespace-normal [&>svg]:shrink-0"
            />
            <PictureWarning document={doc} />
          </div>
        ),
      },
      {
        key: "actions",
        header: "",
        align: "right",
        className:
          "w-0 pe-5 @max-md/table:ms-auto @max-md/table:w-auto @max-md/table:max-w-full @max-md/table:pt-1",
        cell: (doc) => {
          const dlBusy = downloadingId === doc.id;
          return (
            <div className="flex items-center gap-1 @max-md/table:flex-wrap @max-md/table:justify-end">
              {(doc.has_file || doc.has_parsed_content) && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-muted-foreground hover:text-foreground touch:size-11 size-8 p-0"
                  onClick={() => onPreview(doc)}
                  title={t("previewFile")}
                  aria-label={t("previewFile2")}
                >
                  <Eye className="h-3.5 w-3.5" />
                </Button>
              )}
              {doc.has_file && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-muted-foreground hover:text-foreground touch:size-11 size-8 p-0 @max-md/table:hidden"
                  onClick={() => handleDownload(doc)}
                  disabled={!!downloadingId}
                  title={t("downloadFile")}
                  aria-label={t("downloadFile2")}
                >
                  {dlBusy ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Download className="h-3.5 w-3.5" />
                  )}
                </Button>
              )}
              {mayEdit && doc.has_file && (doc.status === "stored" || doc.status === "error") && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-muted-foreground hover:text-foreground touch:min-h-11 h-8 gap-1.5 px-2"
                  onClick={() => void handleRetry(doc)}
                  disabled={retryingId !== null}
                  aria-label={t(
                    doc.status === "stored" ? "indexDocumentNamed" : "retryDocumentNamed",
                    { name: doc.filename },
                  )}
                  title={t(doc.status === "stored" ? "indexDocumentHint" : "retryDocumentHint")}
                >
                  {retryingId === doc.id ? (
                    <Loader2 className="size-3.5 animate-spin" aria-hidden />
                  ) : doc.status === "stored" ? (
                    <Play className="size-3.5" aria-hidden />
                  ) : (
                    <RotateCw className="size-3.5" aria-hidden />
                  )}
                  {t(doc.status === "stored" ? "indexDocument" : "retryDocument")}
                </Button>
              )}
              {mayEdit && (
                <Button
                  variant="destructive-ghost"
                  size="sm"
                  className="touch:size-11 size-8 p-0 @max-md/table:hidden"
                  onClick={() => onRemove(doc)}
                  title={t("removeDocument")}
                  aria-label={t("removeDocument2")}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              )}
              {(doc.has_file || mayEdit) && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-muted-foreground touch:size-11 hidden size-8 @max-md/table:inline-flex"
                      aria-label={tc("resourceActions", { name: doc.filename })}
                    >
                      <MoreHorizontal aria-hidden />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {doc.has_file && (
                      <DropdownMenuItem
                        disabled={!!downloadingId}
                        className="touch:min-h-11"
                        onSelect={() => void handleDownload(doc)}
                      >
                        <Download aria-hidden />
                        {t("downloadFile2")}
                      </DropdownMenuItem>
                    )}
                    {mayEdit && (
                      <DropdownMenuItem
                        className="text-destructive touch:min-h-11"
                        onSelect={() => onRemove(doc)}
                      >
                        <Trash2 aria-hidden />
                        {t("removeDocument2")}
                      </DropdownMenuItem>
                    )}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </div>
          );
        },
      },
    ],
    [downloadingId, handleDownload, handleRetry, onPreview, onRemove, retryingId, mayEdit, t, tc],
  );

  return (
    <ListCard
      fill
      data-tour="kb-documents"
      title={t("documents")}
      counted={
        // Nothing to count yet, or nothing at all: the empty state says so.
        (isLoading && documents.length === 0) || documentsTotal === 0
          ? null
          : t("documentCount", { count: documentsTotal })
      }
      contentClassName="p-0"
    >
      <DataTable<KBDocument>
        fillHeight
        stackOnNarrow
        columns={columns}
        rows={documents}
        getRowKey={(doc) => doc.id}
        loading={isLoading && documents.length === 0}
        empty={
          <ListCardEmpty
            icon={Upload}
            title={t("noDocumentsYet")}
            description={mayEdit ? t("dragFilesAnywherePage") : t("nothingHasBeenUploaded")}
            cta={mayEdit ? { label: t("chooseFiles"), onClick: onChooseFiles } : undefined}
          />
        }
        className="rounded-none border-0 bg-transparent"
      />
      {documents.length > 0 && (documentsTotal > pageSize || mayEdit) && (
        <ListCardFootRow className={documentsTotal > pageSize ? undefined : "touch:hidden"}>
          {documentsTotal > pageSize ? (
            <PaginationFooter
              count={tc("rangeOfTotal", {
                start: page * pageSize + 1,
                end: Math.min(documentsTotal, (page + 1) * pageSize),
                total: documentsTotal,
              })}
            >
              <PageNavigation
                page={page}
                pageCount={Math.ceil(documentsTotal / pageSize)}
                hasNext={(page + 1) * pageSize < documentsTotal}
                isLoading={isLoading}
                onPage={onPage}
              />
              {/* An instruction to do something a Viewer cannot, so it is gated
                  like every other write affordance on this page. */}
              {mayEdit && (
                <p className="text-muted-foreground touch:hidden hidden text-end text-xs sm:block sm:justify-self-end">
                  {t("dragFilesToAdd")}
                </p>
              )}
            </PaginationFooter>
          ) : (
            <p className="text-muted-foreground text-center text-xs">{t("dragFilesToAdd")}</p>
          )}
        </ListCardFootRow>
      )}
    </ListCard>
  );
}
