"use client";

import { Spinner } from "@/components/ui/spinner";
import { useId, useState } from "react";
import {
  Download,
  Eye,
  Layers,
  MoreHorizontal,
  Play,
  RotateCw,
  Trash2,
  Unlink,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { useLocale, useTranslations } from "next-intl";
import { SearchBadge } from "@/components/rag/grouping-editor";
import { givenLabel } from "@/lib/editions";

import {
  Badge,
  Button,
  Checkbox,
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
import { DocumentColumnMenu } from "./document-column-menu";
import type { KBDocumentQuery } from "@/types/knowledge-base";
import { DocumentProvenance } from "@/components/rag/document-cells";
import { pagesOf, ReadingPages } from "@/components/rag/reading-pages";
import { DocumentFill, UploadingRows } from "@/components/rag/uploading-rows";
import type { UploadProgress } from "@/hooks/use-knowledge-bases";
import { PictureWarning, RagStatusBadge } from "@/components/rag/rag-status-badge";
import { kbDocumentAccess } from "@/lib/rag-api";
import { cn, formatBytes, formatDateTimeSeconds } from "@/lib/utils";
import type { KBDocument } from "@/types";

function DocumentProgress({
  progress,
}: {
  progress: NonNullable<KBDocument["ingestion_progress"]>;
}) {
  const t = useTranslations("pages.kb");
  const locale = useLocale();
  const { stage, completed, total, milestone_at, may_be_stuck } = progress;
  const step = t("ingestionStage", { stage });
  const pages = pagesOf(progress);
  return (
    <>
      <span>
        {pages
          ? t("readingPage", { page: Math.min(pages.read + 1, pages.of), total: pages.of })
          : completed !== null && total !== null && total > 0
            ? t("ingestionCount", { step, completed, total, fraction: completed / total })
            : step}
      </span>
      {may_be_stuck && (
        <time dateTime={milestone_at} className="text-muted-foreground">
          {t("ingestionLastProgress", { date: formatDateTimeSeconds(milestone_at, locale) })}
        </time>
      )}
      {may_be_stuck && <span className="font-medium">{t("ingestionMayBeStuck")}</span>}
    </>
  );
}

function DocumentName({
  doc,
  onPreview,
}: {
  doc: KBDocument;
  onPreview: (doc: KBDocument) => void;
}) {
  const t = useTranslations("pages.kb");
  const metadataId = useId();
  const content = (
    <>
      <span className="block truncate font-medium group-hover/preview:underline">
        {doc.filename}
      </span>
      <span id={metadataId} className="text-muted-foreground block truncate text-xs">
        {[
          doc.filetype,
          doc.filesize !== null && formatBytes(doc.filesize),
          doc.chunk_count > 0 && t("chunkCount", { count: doc.chunk_count }),
        ]
          .filter(Boolean)
          .join(" · ")}
      </span>
    </>
  );
  if (!doc.has_file && !doc.has_parsed_content)
    return (
      <div className="min-w-0" title={doc.filename}>
        {content}
      </div>
    );
  return (
    <button
      type="button"
      className="group/preview touch:min-h-11 touch:min-w-11 w-full min-w-0 rounded-sm text-start"
      aria-label={doc.filename}
      aria-describedby={metadataId}
      title={doc.filename}
      onClick={() => onPreview(doc)}
    >
      {content}
    </button>
  );
}

/** Which document the file is a version of, which version, and whether a search reads it. */
function VersionMark({
  edition,
  filename,
  indexed,
}: {
  edition: NonNullable<KBDocument["edition"]>;
  filename: string;
  indexed: boolean;
}) {
  const t = useTranslations("editions");
  const { document, number, searched } = edition;
  const label = givenLabel(edition.label, filename);
  return (
    <div className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      <Badge
        variant="secondary"
        title={t(edition.decided_by === "pattern" ? "byPattern" : "byPerson")}
      >
        {label ?? t("versionBadge", { number })}
      </Badge>
      <SearchBadge
        state={
          searched ? "current" : !indexed ? "waiting" : edition.duplicate ? "duplicate" : "older"
        }
      />
      <span className="text-muted-foreground flex max-w-full min-w-0 items-center gap-1">
        <Layers className="size-3 shrink-0" aria-hidden />
        <span className="truncate" title={document}>
          {document}
        </span>
      </span>
    </div>
  );
}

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
  uploads = [],
  documents,
  documentsTotal,
  query = {},
  onQuery,
  page,
  pageSize,
  isLoading,
  mayEdit,
  onPage,
  onPreview,
  onRemove,
  onRetry,
  onParse,
  onChooseFiles,
  onGroup,
  onEditVersions,
  onNotAVersion,
}: {
  kbId: string;
  /** Files on their way here, drawn above the ones that have arrived. */
  uploads?: UploadProgress[];
  documents: KBDocument[];
  query?: KBDocumentQuery;
  onQuery?: (next: KBDocumentQuery) => void;
  /** Matching documents across all pages. */
  documentsTotal: number;
  /** The page on screen, from 0. */
  page: number;
  pageSize: number;
  isLoading: boolean;
  mayEdit: boolean;
  onPage: (page: number) => void;
  onPreview: (doc: KBDocument) => void;
  onRemove: (doc: KBDocument) => void;
  /** Done rows retry only missing picture descriptions with their original settings. */
  onRetry: (doc: KBDocument) => Promise<void>;
  onParse: (ids: string[]) => Promise<string[]>;
  onChooseFiles: () => void;
  /** Say that files are versions of one document. Without it none can be chosen for that. */
  onGroup?: (docs: KBDocument[]) => void;
  onEditVersions?: (doc: KBDocument) => void;
  onNotAVersion?: (doc: KBDocument) => void;
}) {
  const t = useTranslations("pages.kb");
  const tVersions = useTranslations("editions");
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

  const tf = useTranslations("files");
  const tk = useTranslations("kb");
  const [checked, setChecked] = useState(new Set<string>());
  const [parsing, setParsing] = useState(false);
  const eligible = documents.filter(
    (doc) => mayEdit && doc.has_file && doc.status === "stored" && doc.parse_state !== "parsing",
  );
  const selected = eligible.filter((doc) => checked.has(doc.id));
  const allSelected = selected.length === eligible.length;
  const checkable = mayEdit && onGroup ? documents : eligible;
  const chosen = checkable.filter((doc) => checked.has(doc.id));

  const parse = async () => {
    setParsing(true);
    try {
      const queued = new Set(await onParse(selected.map((doc) => doc.id)));
      setChecked(new Set(selected.filter((doc) => !queued.has(doc.id)).map((doc) => doc.id)));
    } finally {
      setParsing(false);
    }
  };

  const filtered = query.name_contains || query.parser || query.status || query.versions;
  const header = (field: NonNullable<KBDocumentQuery["sort_by"]>, label: string) =>
    onQuery ? (
      <DocumentColumnMenu
        field={field}
        label={label}
        query={query}
        onQuery={(next) => {
          setChecked(new Set());
          onQuery(next);
        }}
      />
    ) : (
      label
    );
  // Named only where files here were read by different ones: a column that says one thing says nothing.
  // A page of a longer list cannot tell what read the rest.
  const parsers = new Set(documents.flatMap((doc) => doc.parser ?? []));
  const parsersKnown =
    !!query.parser ||
    query.sort_by === "parser" ||
    parsers.size > (documentsTotal > documents.length ? 0 : 1);
  const parserColumn: Column<KBDocument> = {
    key: "parser",
    header: header("parser", t("parsedWith")),
    stackedLabel: t("parsedWith"),
    className:
      "w-[22%] wrap-anywhere whitespace-normal @max-3xl/table:hidden [&_span]:max-w-full [&_span]:whitespace-normal",
    cell: (doc) => <DocumentProvenance doc={doc} />,
  };
  const columns: Column<KBDocument>[] = [
    {
      key: "filename",
      header: header("filename", t("name")),
      stackedLabel: t("name"),
      className:
        "min-w-0 ps-4 @max-md/table:w-auto @max-md/table:pb-0 [&>[data-slot=stacked-column-label]]:sr-only",
      cell: (doc) => (
        <div className="flex min-w-0 items-center gap-2 py-1.5">
          <DocumentFill doc={doc} />
          {/* With a mouse the box stands where the icon is, once the row is pointed at or one is picked. */}
          <span className="relative flex shrink-0 items-center gap-2">
            {checkable.includes(doc) && (
              <Checkbox
                className={cn(
                  "@max-md/table:mx-0.5 pointer-fine:absolute pointer-fine:inset-0 pointer-fine:z-10 pointer-fine:m-auto",
                  checked.size === 0 &&
                    "pointer-fine:opacity-0 pointer-fine:group-hover/row:opacity-100 pointer-fine:focus-visible:opacity-100",
                )}
                checked={checked.has(doc.id)}
                aria-label={tf("selectNamed", { name: doc.filename })}
                disabled={parsing || retryingId !== null}
                onCheckedChange={(value) =>
                  setChecked((previous) => {
                    const next = new Set(previous);
                    if (value) next.add(doc.id);
                    else next.delete(doc.id);
                    return next;
                  })
                }
              />
            )}
            <FileIcon
              name={doc.filename}
              mimeType={doc.filetype}
              className={cn(
                "size-5 shrink-0",
                checkable.includes(doc) &&
                  "pointer-coarse:@max-md/table:hidden pointer-fine:group-hover/row:opacity-0 pointer-fine:in-[[class~='group/row']:has(button[role=checkbox]:focus-visible)]:opacity-0",
                checkable.includes(doc) && checked.size > 0 && "pointer-fine:opacity-0",
              )}
            />
          </span>
          <div className="flex min-w-0 flex-1 flex-col items-start gap-0.5">
            <DocumentName doc={doc} onPreview={onPreview} />
            <ReadingPages progress={doc.status === "processing" ? doc.ingestion_progress : null} />
            {doc.edition && (
              <VersionMark
                edition={doc.edition}
                filename={doc.filename}
                indexed={doc.vector_document_id !== null}
              />
            )}
          </div>
        </div>
      ),
    },
    ...(parsersKnown ? [parserColumn] : []),
    {
      key: "status",
      header: header("status", t("status2")),
      stackedLabel: t("status2"),
      className:
        "w-[37%] @3xl/table:w-[30%] @max-md/table:w-auto @max-md/table:min-w-0 @max-md/table:pt-0 @max-md/table:ps-[2.875rem] @max-md/table:pe-2 [&>[data-slot=stacked-column-label]]:sr-only",
      cell: (doc) => (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 @max-md/table:flex-nowrap @max-md/table:justify-between @max-md/table:gap-x-2">
          <div className="flex min-w-0 flex-col items-start gap-1 text-xs wrap-anywhere whitespace-normal [&_span]:max-w-full [&_span]:whitespace-normal">
            {doc.parse_state === "parsing" ? (
              <span className="flex items-center gap-1">
                <Spinner className="size-3" />
                {tk("previewParsing")}
              </span>
            ) : (
              <RagStatusBadge
                status={doc.status}
                message={doc.error_message}
                className="max-w-full whitespace-normal [&>svg]:shrink-0"
              />
            )}
            {doc.status === "processing" && doc.ingestion_progress && (
              <DocumentProgress progress={doc.ingestion_progress} />
            )}
            <PictureWarning document={doc} />
            {doc.status === "done" &&
            doc.ingestion_warnings?.image_description?.failed &&
            doc.error_message ? (
              <span className="text-destructive">{doc.error_message}</span>
            ) : null}
          </div>
          {mayEdit &&
            doc.has_file &&
            doc.parse_state !== "parsing" &&
            (doc.status === "stored" ||
              doc.status === "error" ||
              (doc.status === "processing" && doc.ingestion_progress?.may_be_stuck) ||
              (doc.status === "done" &&
                (doc.ingestion_warnings?.image_description?.failed ?? 0) > 0)) && (
              <Button
                variant="secondary"
                size="sm"
                className="h-auto min-h-8 max-w-full shrink-0 gap-1.5 px-2.5 py-1 text-xs whitespace-normal @max-md/table:min-h-9 @max-md/table:max-w-[45%]"
                onClick={() => void handleRetry(doc)}
                disabled={retryingId !== null || parsing}
                aria-label={
                  doc.status === "done"
                    ? t("retryPicturesNamed", { name: doc.filename })
                    : t(doc.status === "stored" ? "indexDocumentNamed" : "retryDocumentNamed", {
                        name: doc.filename,
                      })
                }
                title={
                  doc.status === "done"
                    ? t("retryPicturesHint")
                    : t(doc.status === "stored" ? "indexDocumentHint" : "retryDocumentHint")
                }
              >
                {retryingId === doc.id ? (
                  <Spinner className="size-3" aria-hidden />
                ) : doc.status === "stored" ? (
                  <Play className="size-3" aria-hidden />
                ) : (
                  <RotateCw className="size-3" aria-hidden />
                )}
                {doc.status === "done"
                  ? t("retryPictures")
                  : t(doc.status === "stored" ? "indexDocument" : "retryDocument")}
              </Button>
            )}
        </div>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      className:
        "w-36 pe-4 @max-md/table:ms-auto @max-md/table:w-auto @max-md/table:ps-0 @max-md/table:pe-1",
      cell: (doc) => {
        const previewable = doc.has_file || doc.has_parsed_content;
        if (!previewable && !mayEdit) return null;
        return (
          <div className="flex items-center justify-end gap-1">
            {previewable && (
              <Button
                size="sm"
                variant="secondary"
                className="touch:h-11"
                aria-label={t("openCollection", { name: doc.filename })}
                onClick={() => onPreview(doc)}
              >
                {t("openDocument")}
              </Button>
            )}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-muted-foreground touch:size-11 size-8"
                  aria-label={tc("resourceActions", { name: doc.filename })}
                >
                  {downloadingId === doc.id ? (
                    <Spinner aria-hidden />
                  ) : (
                    <MoreHorizontal aria-hidden />
                  )}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                data-phone-actions
                align="end"
                className="touch:[&_[role=menuitem]]:min-h-11"
              >
                {previewable && (
                  <DropdownMenuItem onSelect={() => onPreview(doc)}>
                    <Eye aria-hidden />
                    {t("previewFile")}
                  </DropdownMenuItem>
                )}
                {doc.has_file && (
                  <DropdownMenuItem
                    disabled={!!downloadingId}
                    onSelect={() => void handleDownload(doc)}
                  >
                    <Download aria-hidden />
                    {t("downloadFile")}
                  </DropdownMenuItem>
                )}
                {mayEdit && onEditVersions && doc.edition && (
                  <DropdownMenuItem onSelect={() => onEditVersions(doc)}>
                    <Layers aria-hidden />
                    {tVersions("editVersions")}
                  </DropdownMenuItem>
                )}
                {mayEdit && onNotAVersion && doc.edition && (
                  <DropdownMenuItem onSelect={() => onNotAVersion(doc)}>
                    <Unlink aria-hidden />
                    {tVersions("notAVersion")}
                  </DropdownMenuItem>
                )}
                {mayEdit && onGroup && !doc.edition && (
                  <DropdownMenuItem onSelect={() => onGroup([doc])}>
                    <Layers aria-hidden />
                    {tVersions("addToDocument")}
                  </DropdownMenuItem>
                )}
                {mayEdit && (
                  <DropdownMenuItem className="text-destructive" onSelect={() => onRemove(doc)}>
                    <Trash2 aria-hidden />
                    {t("removeDocument")}
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        );
      },
    },
  ];

  return (
    <ListCard
      fill
      namedByPage
      data-tour="kb-documents"
      title={t("documents")}
      contentClassName="kb-document-list @container/documents p-0"
    >
      {onQuery && documents.length > 0 && (
        <div className="flex scrollbar-none items-center gap-4 overflow-x-auto border-b px-4 py-1 whitespace-nowrap @3xl/documents:hidden">
          <div className="@md/documents:hidden">{header("filename", t("name"))}</div>
          {parsersKnown && header("parser", t("parsedWith"))}
          <div className="@md/documents:hidden">{header("status", t("status2"))}</div>
        </div>
      )}
      <UploadingRows uploads={uploads} />
      {(uploads.length === 0 || documents.length > 0 || filtered) && (
        <DataTable<KBDocument>
          fillHeight
          stackOnNarrow
          columns={columns}
          rows={documents}
          isRowSelected={(doc) => chosen.includes(doc)}
          getRowKey={(doc) => doc.id}
          removal={(doc) => ({ key: `document:${doc.id}`, name: doc.filename })}
          loading={isLoading && documents.length === 0}
          empty={
            <ListCardEmpty
              icon={Upload}
              onClearFilters={filtered && onQuery ? () => onQuery({}) : undefined}
              title={t("noDocumentsYet")}
              description={mayEdit ? t("dragFilesAnywherePage") : t("nothingHasBeenUploaded")}
              cta={mayEdit ? { label: t("chooseFiles"), onClick: onChooseFiles } : undefined}
            />
          }
          className="[&_table]:table-fixed [&_tbody_td]:static! [&_tbody_td]:[--line-from:var(--row-edge)]! [&_tbody_td]:[--line-to:var(--row-edge)]! [&_tbody_tr]:relative"
        />
      )}
      {onGroup && chosen.length > 0 && (
        <ListCardFootRow className="flex min-h-12 flex-wrap items-center justify-end gap-2 px-4">
          <Button size="sm" variant="outline" onClick={() => onGroup(chosen)}>
            <Layers className="size-3.5" aria-hidden />
            {tVersions("groupSelected", { count: chosen.length })}
          </Button>
        </ListCardFootRow>
      )}
      {eligible.length > 0 && (
        <ListCardFootRow className="flex min-h-12 flex-wrap items-center justify-between gap-2 px-4">
          <label className="flex items-center gap-2 text-xs">
            <Checkbox
              aria-label={tk("selectStored")}
              checked={allSelected || (selected.length > 0 && "indeterminate")}
              disabled={parsing || retryingId !== null}
              onCheckedChange={(value) =>
                setChecked(new Set(value ? eligible.map((doc) => doc.id) : []))
              }
            />
            {tk("selectStored")}
          </label>
          <Button
            size="sm"
            disabled={selected.length === 0 || parsing || retryingId !== null}
            onClick={() => void parse()}
          >
            {parsing && <Spinner className="size-3.5" />}
            {tk("previewParseSelected", { count: selected.length })}
          </Button>
        </ListCardFootRow>
      )}
      {documents.length > 0 && documentsTotal > pageSize && (
        <ListCardFootRow>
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
          </PaginationFooter>
        </ListCardFootRow>
      )}
    </ListCard>
  );
}
