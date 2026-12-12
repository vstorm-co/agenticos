"use client";

import { useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { CopyButton } from "@/components/chat/copy-button";
import { BesideOriginal, ParsedCounts, ParsedPreview } from "@/components/kb/beside-original";
import { NothingReadable, ParseFacts, ParsedPages } from "@/components/kb/parsed-pages";
import { FileViewer as SharedFileViewer, type ViewerTab } from "@/components/files";
import { JsonView } from "@/components/ui/json-view";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  Tabs,
  TabsList,
  TabsTrigger,
  TabsContent,
} from "@/components/ui";
import { DIALOG_WINDOW } from "@/lib/dialog-sizes";
import { resolveFileKind } from "@/lib/file-kinds";
import { qk } from "@/lib/query-keys";
import { getParsedKBDocument, kbDocumentAccess } from "@/lib/rag-api";
import type { KBParsedContent } from "@/types";
import { getErrorMessage } from "@/lib/api-error";

interface FileViewerDoc {
  id: string;
  filename: string;
  filetype: string | null;
  filesize?: number | null;
  created_at?: string;
  has_file?: boolean;
  has_parsed_content?: boolean;
}

interface FileViewerProps {
  kbId: string;
  doc: FileViewerDoc | null;
  open: boolean;
  onClose: () => void;
}

/**
 * One knowledge base document, opened.
 *
 * 545 lines of this were a fourth file viewer - its own kind resolver, its own eight
 * render branches, its own blob-URL lifecycle. All of that is now `FileViewer`, which
 * every surface opens, and what is left here is the one thing that is genuinely about
 * a knowledge base: the *parsed* tab.
 *
 * That tab is the comparison this dialog exists for. What a person sees and what the
 * ingestion pipeline extracted are two different documents often enough - a scanned
 * PDF looks fine and parses to nothing - and only this surface knows there is a
 * parser at all. So it arrives as an extra tab rather than as something the shared
 * component was taught about.
 */
export function FileViewer({ kbId, doc, open, onClose }: FileViewerProps) {
  const t = useTranslations("kb");
  if (!open || doc === null) return null;

  if (doc.has_file === false)
    return <SnapshotViewer key={doc.id} kbId={kbId} doc={doc} onClose={onClose} />;

  return (
    <SharedFileViewer
      // Keyed on the document, so opening a second one starts with its own state
      // rather than inheriting the first one's tab and its fetched parse.
      key={doc.id}
      file={{
        name: doc.filename,
        mimeType: doc.filetype,
        size: doc.filesize ?? null,
        modifiedAt: doc.created_at ?? null,
      }}
      access={kbDocumentAccess(kbId, doc)}
      extraTabs={
        doc.has_parsed_content === false
          ? []
          : [
              // A PDF reads beside its drawn pages, as in the upload preview, in
              // place of both the browser's viewer and a parsed tab on its own.
              resolveFileKind(doc.filename, doc.filetype) === "pdf"
                ? ({
                    value: "preview",
                    label: t("documentSideBySide"),
                    content: <BesideTab kbId={kbId} doc={doc} />,
                  } satisfies ViewerTab)
                : ({
                    value: "parsed",
                    label: t("parsed"),
                    content: <ParsedTab kbId={kbId} docId={doc.id} />,
                  } satisfies ViewerTab),
              {
                value: "json",
                label: t("json"),
                content: <StoredJsonTab kbId={kbId} docId={doc.id} />,
              } satisfies ViewerTab,
            ]
      }
      onClose={onClose}
    />
  );
}

function SnapshotViewer({
  kbId,
  doc,
  onClose,
}: {
  kbId: string;
  doc: FileViewerDoc;
  onClose: () => void;
}) {
  const t = useTranslations("kb");
  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className={DIALOG_WINDOW}>
        <DialogHeader className="shrink-0 pr-10">
          <DialogTitle className="truncate">{doc.filename}</DialogTitle>
          <DialogDescription>{t("parsedSnapshotOnly")}</DialogDescription>
        </DialogHeader>
        <Tabs defaultValue="parsed" className="flex min-h-0 min-w-0 flex-1 flex-col">
          <TabsList>
            <TabsTrigger value="parsed">{t("parsed")}</TabsTrigger>
            <TabsTrigger value="json">{t("json")}</TabsTrigger>
          </TabsList>
          <TabsContent value="parsed" className="min-h-0 flex-1 scrollbar-thin overflow-y-auto">
            <ParsedTab kbId={kbId} docId={doc.id} />
          </TabsContent>
          <TabsContent value="json" className="min-h-0 flex-1 scrollbar-thin overflow-y-auto">
            <StoredJsonTab kbId={kbId} docId={doc.id} />
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  );
}

/**
 * What the parser made of this document, fetched on the first look at either tab.
 *
 * Lazily and then kept: a stored parse does not change, and most people opening a
 * document never ask this question. Through the query layer rather than an effect
 * because two tabs read the same payload now - the parse as pages, and the same
 * records as the JSON that went into the store - and the second one must not fetch it
 * again.
 */
function useParsedDocument(kbId: string, docId: string) {
  return useQuery({
    queryKey: qk.kb.documentParsed(kbId, docId),
    queryFn: () => getParsedKBDocument(kbId, docId),
    staleTime: Infinity,
    // One attempt. The usual answer here is "No parsed content for this document" -
    // still processing, or ingestion failed - which is a fact about the document
    // rather than a flaky request, and retrying it three times only delays saying so.
    retry: false,
  });
}

/** The loading and refused states both tabs share, or null once there is a parse. */
function ParseState({ error, parsed }: { error: unknown; parsed: KBParsedContent | undefined }) {
  const t = useTranslations("kb");
  const tErrors = useTranslations("errors");

  if (error !== null)
    // Most often "No parsed content for this document": still processing, or
    // ingestion failed. A refusal to show a parse is not a broken screen.
    return (
      <div className="flex flex-col items-center gap-2 px-8 py-10 text-center">
        <p className="text-foreground text-sm font-medium">{t("noParsedContentShow")}</p>
        <p className="text-muted-foreground max-w-md text-xs">
          {getErrorMessage(error, tErrors, t("failedLoadParsedContent"))}
        </p>
      </div>
    );

  if (parsed === undefined)
    return (
      <div className="flex items-center justify-center py-10">
        <Loader2 className="text-muted-foreground h-6 w-6 animate-spin" />
      </div>
    );

  return null;
}

function ParsedTab({ kbId, docId }: { kbId: string; docId: string }) {
  const { data: parsed, error } = useParsedDocument(kbId, docId);

  if (parsed === undefined || error !== null) return <ParseState error={error} parsed={parsed} />;
  if (!parsed.has_text) return <NothingReadable parsed={parsed} />;

  return <ParsedPages parsed={parsed} />;
}

/** A PDF's drawn pages beside the chunks its index holds, scrolling together. */
function BesideTab({ kbId, doc }: { kbId: string; doc: FileViewerDoc }) {
  const { data: parsed, error } = useParsedDocument(kbId, doc.id);

  return (
    <BesideOriginal
      kbId={kbId}
      documentId={doc.id}
      filename={doc.filename}
      kind="pdf"
      pictures={parsed?.pictures ?? []}
      parsedMeta={parsed === undefined ? undefined : <ParsedCounts parsed={parsed} />}
      className="h-full"
    >
      {parsed === undefined || error !== null ? (
        <ParseState error={error} parsed={parsed} />
      ) : (
        <ParsedPreview kbId={kbId} documentId={doc.id} parsed={parsed} readsPictures={false} />
      )}
    </BesideOriginal>
  );
}

/**
 * The records this document became, as JSON.
 *
 * The same payload the parsed tab renders, unrendered: one object per chunk the
 * store holds, in the order it holds them. That is the thing somebody debugging
 * retrieval is actually asking about - a chunk that came back for a query it should
 * not have, a boundary that split a table in half - and reading it out of prose with
 * markdown applied means guessing where one record ends.
 *
 * Derived here rather than fetched separately: the parsed endpoint *is* the store's
 * chunks, grouped into pages, so flattening the grouping is the whole difference.
 * `chunks` is the flat list because that is what was stored; the page each came from
 * stays on the record rather than becoming nesting a reader has to unpick.
 */
function StoredJsonTab({ kbId, docId }: { kbId: string; docId: string }) {
  const { data: parsed, error } = useParsedDocument(kbId, docId);

  if (parsed === undefined || error !== null) return <ParseState error={error} parsed={parsed} />;

  const records = {
    id: parsed.id,
    filename: parsed.filename,
    parser: parsed.parser,
    chunk_count: parsed.chunk_count,
    has_text: parsed.has_text,
    chunks: parsed.pages.flatMap((page) =>
      page.chunks.map((content) => ({
        page_num: page.page_num,
        characters: content.length,
        content,
      })),
    ),
  };
  const characters = records.chunks.reduce((total, chunk) => total + chunk.characters, 0);

  return (
    <div>
      <ParseFacts
        parsed={parsed}
        characters={characters}
        trailing={
          /* The raw text, still one click away: a reader that cannot be pasted
             into `jq` has taken something away. */
          <CopyButton text={JSON.stringify(records, null, 2)} />
        }
      />
      <div className="py-4">
        {/* Open to the fields of each record: a chunk's page and length are the
            two things being scanned for, and the long value they sit beside is
            clamped rather than folded. */}
        <JsonView value={records} initialDepth={3} />
      </div>
    </div>
  );
}
