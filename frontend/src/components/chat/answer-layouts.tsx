"use client";

import { useEffect, useId, useState } from "react";
import { ArrowUpRight, FileText } from "lucide-react";
import { useTranslations } from "next-intl";

import { leadParagraph, segmentAnswer, type AnswerSegment } from "@/lib/answer-blocks";
import type { SourceItem } from "@/lib/chat-sources";
import { cn } from "@/lib/utils";
import { BESIDE_THE_CHAT, useDocumentPanelStore } from "@/stores/document-panel-store";
import { useAnswerInfo } from "./answer-context";
import { MarkdownContent } from "./markdown-content";
import { SourceMark } from "./source-mark";

/** Long enough, or structured enough, to be laid out rather than read top to bottom. */
export function wantsLayout(markdown: string): boolean {
  return markdown.length > 700 || segmentAnswer(markdown).some((s) => s.kind === "block");
}

const DETAIL_BLOCKS = new Set(["comparison", "timeline"]);
const DETAIL_FENCES = new Set(["mermaid", "diff"]);

/** Paragraphs of a text segment, so a table can leave the prose it sits in. */
function paragraphs(markdown: string): string[] {
  return markdown.split(/\n\s*\n/).filter((one) => one.trim() !== "");
}

function isTable(paragraph: string): boolean {
  const lines = paragraph.trim().split("\n");
  return lines.length >= 2 && lines.every((line) => line.trim().startsWith("|"));
}

/** Where each stretch of the answer goes in the brief. */
function sortForBrief(segments: AnswerSegment[]) {
  const numbers: string[] = [];
  const overview: string[] = [];
  const details: string[] = [];
  for (const segment of segments) {
    if (segment.kind === "block") {
      if (segment.block.type === "metrics") numbers.push(segment.markdown);
      else if (DETAIL_BLOCKS.has(segment.block.type)) details.push(segment.markdown);
      else overview.push(segment.markdown);
    } else if (segment.kind === "fence") {
      (DETAIL_FENCES.has(segment.language) ? details : overview).push(segment.markdown);
    } else {
      for (const paragraph of paragraphs(segment.markdown)) {
        (isTable(paragraph) ? details : overview).push(paragraph);
      }
    }
  }
  return { numbers, overview, details };
}

/**
 * Brief first: the answer's first paragraph as its verdict, its numbers under
 * it, and the rest in tabs - the reading, the detail to check it against, and
 * where it came from. For an answer someone decides on rather than reads.
 */
export function BriefAnswer({
  markdown,
  onCiteClick,
}: {
  markdown: string;
  onCiteClick?: (index: number) => void;
}) {
  const t = useTranslations("chat.layouts");
  const id = useId();
  const sources = useAnswerInfo()?.sources ?? [];
  const { lead, rest } = leadParagraph(markdown);
  const { numbers, overview, details } = sortForBrief(segmentAnswer(rest));
  const tabs = [
    { key: "overview", label: t("overview"), shown: overview.length > 0 },
    { key: "details", label: t("details"), shown: details.length > 0 },
    { key: "sources", label: t("sources", { count: sources.length }), shown: sources.length > 0 },
  ].filter((tab) => tab.shown);
  const [tab, setTab] = useState(tabs[0]?.key ?? "overview");
  const body = tab === "details" ? details : overview;

  return (
    <div className="space-y-4">
      <div className="font-display text-[1.0625rem] leading-snug font-semibold tracking-tight sm:text-[1.4rem] sm:font-bold [&_p]:mb-0">
        <MarkdownContent content={lead} onCiteClick={onCiteClick} />
      </div>
      {numbers.length > 0 && <MarkdownContent content={numbers.join("\n\n")} />}
      {tabs.length > 0 && (
        <div>
          <div
            role="tablist"
            aria-label={t("answerParts")}
            className="border-border mb-3 flex gap-1 border-b"
          >
            {tabs.map((one) => (
              <button
                key={one.key}
                id={`${id}-${one.key}`}
                type="button"
                role="tab"
                aria-selected={one.key === tab}
                aria-controls={`${id}-panel`}
                onClick={() => setTab(one.key)}
                className={cn(
                  "-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors",
                  one.key === tab
                    ? "border-foreground text-foreground"
                    : "text-muted-foreground hover:text-foreground border-transparent",
                )}
              >
                {one.label}
              </button>
            ))}
          </div>
          <div
            id={`${id}-panel`}
            role="tabpanel"
            aria-labelledby={`${id}-${tab}`}
            className="chat-answer-copy text-[0.9375rem]"
          >
            {tab === "sources" ? (
              <SourceList sources={sources} onOpen={onCiteClick} />
            ) : (
              <MarkdownContent content={body.join("\n\n")} onCiteClick={onCiteClick} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function SourceList({
  sources,
  onOpen,
}: {
  sources: readonly SourceItem[];
  onOpen?: (index: number) => void;
}) {
  return (
    <ol className="space-y-2">
      {sources.map((source) => (
        <li key={`${source.index}:${source.title}`}>
          <button
            type="button"
            onClick={() => onOpen?.(source.index)}
            className="bg-card border-border hover:border-foreground/25 flex w-full gap-3 rounded-xl border p-3 text-left transition-colors"
          >
            <SourceMark type={source.type} title={source.title} url={source.url} />
            <span className="min-w-0 flex-1">
              <span className="flex items-baseline gap-2">
                <span className="truncate text-sm font-medium">{source.title}</span>
                {source.subtitle && (
                  <span className="text-muted-foreground shrink-0 text-xs">{source.subtitle}</span>
                )}
                <span className="text-muted-foreground ml-auto font-mono text-xs">
                  [{source.index}]
                </span>
              </span>
              {source.content && (
                <span className="text-foreground/80 mt-1 line-clamp-2 block text-[13px] leading-5">
                  {source.content}
                </span>
              )}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/**
 * The heading an answer opens with, or its first sentence, as a document's
 * title. A heading further down names one section, not the whole answer.
 */
export function documentTitle(markdown: string): string {
  const heading = /^\s*#{1,3}\s+(.+)/.exec(markdown)?.[1];
  if (heading) return heading.replace(/[*_`]/g, "").trim();
  // The first clause: an answer that opens "Sign it, but only after two
  // changes: ..." is titled by what comes before the colon.
  const first = leadParagraph(markdown)
    .lead.replace(/\[\[\d+\]\]\(#cite-\d+\)|\[\d+\]/g, "")
    .replace(/[*_`#>]/g, "")
    .split(/(?<=[.!?:;])\s/)[0]!
    .replace(/[.:;]$/, "")
    .trim();
  if (first.length <= 64) return first;
  const cut = first.slice(0, 61);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(" "), 40)).trimEnd()}…`;
}

/**
 * A long answer read as a document: its first paragraph stays in the chat, the
 * whole of it opens beside the chat. The newest one opens by itself, so the
 * conversation reads as a short exchange next to the page it produced.
 */
export function DocumentAnswer({
  markdown,
  onCiteClick,
}: {
  markdown: string;
  onCiteClick?: (index: number) => void;
}) {
  const t = useTranslations("chat.layouts");
  const info = useAnswerInfo();
  const open = useDocumentPanelStore((state) => state.open);
  const current = useDocumentPanelStore((state) => state.doc);
  const title = documentTitle(markdown);
  const { lead } = leadParagraph(markdown.replace(/^#{1,3}\s+.+\n+/, ""));
  const messageId = info?.messageId ?? title;
  const show = () =>
    open({ kind: "answer", messageId, title, markdown, sources: info?.sources ?? [] });
  useEffect(() => {
    // Once, when the answer is first drawn: a later close is the reader's choice.
    // Beside the chat only where there is a side: on a phone the panel covers
    // the conversation, so it waits for a tap on the chip.
    if (window.matchMedia(BESIDE_THE_CHAT).matches) show();
  }, []);
  const showing = current?.kind === "answer" && current.messageId === messageId;
  return (
    <div className="space-y-3">
      <div className="chat-answer-copy text-[0.9375rem]">
        <MarkdownContent content={lead} onCiteClick={onCiteClick} />
      </div>
      <button
        type="button"
        onClick={show}
        className={cn(
          "bg-card hover:border-foreground/30 flex w-full max-w-md items-center gap-3 rounded-xl border p-3 text-left transition-colors",
          showing ? "border-foreground/40" : "border-border",
        )}
      >
        <span className="bg-muted border-border grid h-10 w-8 shrink-0 place-items-center rounded border">
          <FileText className="text-muted-foreground size-4" aria-hidden />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{title}</span>
          <span className="text-muted-foreground block text-xs">
            {showing ? t("openBeside") : t("document")}
          </span>
        </span>
        <ArrowUpRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
      </button>
    </div>
  );
}
