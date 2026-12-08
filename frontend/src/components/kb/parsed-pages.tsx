"use client";

import type { ComponentType, ReactNode } from "react";
import { AlignLeft, Layers, ScanText } from "lucide-react";
import { useTranslations } from "next-intl";

import { MarkdownContent } from "@/components/chat/markdown-content";
import type { KBParsedContent } from "@/types";

/**
 * What the parse amounts to, as facts rather than as a sentence.
 *
 * It was one line of prose joined by middots - "What was indexed: 4 chunks ·
 * parsed with liteparse · adjacent chunks repeat their overlap, so boundary text
 * appears twice" - which reads as a paragraph pretending to be a status bar and
 * put a caveat, a count and a tool name at the same weight. Three counted things
 * are three counted things; the caveat is a sentence and belongs under them, on
 * the tab that shows the repetition it is about.
 *
 * Both tabs draw this, because both are about the same parse: two differently
 * shaped headers over one document is what made the pair look unfinished.
 */
export function ParseFacts({
  parsed,
  characters,
  trailing,
}: {
  parsed: KBParsedContent;
  /** Total length of what was stored. Omitted where the tab does not count it. */
  characters?: number;
  trailing?: ReactNode;
}) {
  const t = useTranslations("kb");

  return (
    <div className="border-border bg-card sticky top-0 z-10 flex items-center gap-4 border-b py-2">
      <Fact icon={Layers} label={t("chunks")}>
        {t("chunkCount", { count: parsed.chunk_count })}
      </Fact>
      {parsed.parser !== null && (
        <Fact icon={ScanText} label={t("parser")}>
          {parsed.parser}
        </Fact>
      )}
      {characters !== undefined && (
        <Fact icon={AlignLeft} label={t("characters")}>
          {t("characterCount", { count: characters })}
        </Fact>
      )}
      {trailing !== undefined && <span className="ml-auto">{trailing}</span>}
    </div>
  );
}

/** One counted thing: its mark, its value, and what the mark means read aloud. */
function Fact({
  icon: Icon,
  label,
  children,
}: {
  icon: ComponentType<{ className?: string }>;
  label: string;
  children: ReactNode;
}) {
  return (
    <span className="text-muted-foreground flex items-center gap-1.5 text-xs">
      <Icon className="h-3.5 w-3.5 shrink-0 opacity-70" aria-label={label} />
      <span className="text-foreground/80 font-mono">{children}</span>
    </span>
  );
}

/**
 * A document that indexed nothing readable.
 *
 * `has_text` comes from the server, which knows that an unreadable scan comes back as
 * an empty fenced block rather than as whitespace - so this is not something a
 * `.trim()` here could reproduce, and it must not be shown as a document that parsed
 * fine.
 */
export function NothingReadable({ parsed }: { parsed: KBParsedContent }) {
  const t = useTranslations("kb");

  return (
    <div className="flex flex-col items-center gap-4 px-8 py-10 text-center">
      <span className="bg-muted text-muted-foreground inline-flex h-12 w-12 items-center justify-center rounded-xl">
        <ScanText className="h-5 w-5" />
      </span>
      <div>
        <p className="text-foreground text-sm font-medium">{t("nothingReadableCameOut")}</p>
        <p className="text-muted-foreground mx-auto mt-1 max-w-md text-xs">
          {parsed.chunk_count > 0 ? t("everyPageCameBack") : t("nothingIndexedDocumentIts")}
        </p>
        {parsed.parser && (
          <p className="text-muted-foreground mt-2 font-mono text-xs">
            {t("parsedWith", { parser: parsed.parser })}
          </p>
        )}
      </div>
    </div>
  );
}

/**
 * The reconstructed markdown a document parsed into, page by page.
 *
 * Chunks render separately with hairline dividers rather than joined, because that is
 * what was actually indexed: adjacent chunks repeat their configured overlap, and a
 * silent join would present the duplication as a parse bug.
 *
 * `numbered` frames each chunk with its number and length - the upload preview's
 * question is where the splitter cut, which a hairline answers less plainly. It
 * leaves the document's counts to the pane around it, which shows them in its
 * header.
 */
export function ParsedPages({
  parsed,
  numbered = false,
  lead,
  pageLead,
  renderChunk,
}: {
  parsed: KBParsedContent;
  numbered?: boolean;
  /** Said once, above the pages. */
  lead?: ReactNode;
  /** Shown at the top of a page, before its chunks. */
  pageLead?: (pageNum: number) => ReactNode;
  /** A numbered chunk's body, in place of its markdown. */
  renderChunk?: (chunk: string, pageNum: number) => ReactNode;
}) {
  const t = useTranslations("kb");
  const multiPage = parsed.pages.length > 1 || (parsed.pages[0]?.page_num ?? 1) !== 1;
  // Where each page's chunks start counting, so the numbers run across the document.
  const firstChunk = parsed.pages.reduce<number[]>(
    (starts, page, index) => [
      ...starts,
      index === 0 ? 1 : starts[index - 1]! + parsed.pages[index - 1]!.chunks.length,
    ],
    [],
  );

  return (
    <div>
      {!numbered && <ParseFacts parsed={parsed} />}
      {/* Under the facts rather than joined to them: it is the one thing here that
          is a caveat rather than a number, and it explains something visible a few
          lines down - the same words repeated across a chunk boundary. */}
      {!numbered && parsed.chunk_count > 1 && (
        <p className="text-muted-foreground/80 pt-2 text-xs">{t("overlapRepeats")}</p>
      )}
      {lead}
      <div className="space-y-6 py-4">
        {parsed.pages.map((page, pageIndex) => (
          <section key={page.page_num} data-page={page.page_num}>
            {multiPage &&
              (numbered ? (
                <p className="text-muted-foreground mb-2 flex items-center gap-2.5 text-xs">
                  <span className="font-medium tracking-wide uppercase">
                    {t("pageNumber", { number: page.page_num })}
                  </span>
                  <span className="bg-border h-px flex-1" />
                  <span className="font-mono">
                    {t("chunkCount", { count: page.chunks.length })}
                  </span>
                </p>
              ) : (
                <p className="text-muted-foreground mb-2 text-xs font-medium tracking-wide uppercase">
                  {t("pageNumber", { number: page.page_num })}
                </p>
              ))}
            {pageLead?.(page.page_num)}
            {!page.has_text && (
              <p className="text-muted-foreground border-border mb-2 rounded-lg border border-dashed px-3 py-2 text-xs">
                {t("pageParsedNothingReadable")}
              </p>
            )}
            {numbered ? (
              <ol className="space-y-3">
                {page.chunks.map((chunk, index) => {
                  const number = (firstChunk[pageIndex] ?? 1) + index;
                  return (
                    <li
                      key={index}
                      aria-label={t("chunkNumber", { number })}
                      className="border-border bg-card grid grid-cols-[2rem_minmax(0,1fr)] rounded-lg border"
                    >
                      <span
                        aria-hidden="true"
                        className="text-muted-foreground border-border border-r pt-3 text-center font-mono text-xs"
                      >
                        {number}
                      </span>
                      <div className="min-w-0">
                        {renderChunk === undefined ? (
                          <div className="prose prose-sm dark:prose-invert max-w-none px-3 py-2">
                            <MarkdownContent content={chunk} />
                          </div>
                        ) : (
                          renderChunk(chunk, page.page_num)
                        )}
                        <p className="text-muted-foreground px-3 pb-2 text-right font-mono text-xs">
                          {t("characterCount", { count: chunk.length })}
                        </p>
                      </div>
                    </li>
                  );
                })}
              </ol>
            ) : (
              <div className="divide-border divide-y">
                {page.chunks.map((chunk, index) => (
                  <div key={index} className="py-4 first:pt-0 last:pb-0">
                    <div className="prose prose-sm dark:prose-invert max-w-none">
                      <MarkdownContent content={chunk} />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        ))}
      </div>
    </div>
  );
}
