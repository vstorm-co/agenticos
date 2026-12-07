"use client";

import { useEffect, useId, useState } from "react";
import { Check, Copy, Download, FileText } from "lucide-react";
import { useTranslations } from "next-intl";

import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { draftsAsText } from "@/lib/drafts";
import { cn } from "@/lib/utils";
import {
  documentKey,
  useDocumentPanelStore,
  type PanelDocument,
} from "@/stores/document-panel-store";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { AnswerContext } from "./answer-context";
import { ChatPanelHeader, ChatSidePanel } from "./chat-side-panel";
import { DraftSegment } from "./draft-segment";
import { MarkdownContent } from "./markdown-content";

/**
 * A document beside the chat: an answer read as a page, or a draft with its
 * versions. Several stay open as tabs, so the review and the e-mail it led to
 * sit side by side the way the conversation produced them.
 */
export function DocumentPanel({
  contained,
  conversationId,
}: {
  contained: boolean;
  conversationId: string | null;
}) {
  const t = useTranslations("chat.document");
  const { doc, tabs, open, close } = useDocumentPanelStore();
  const openSources = useSourcesPanelStore((state) => state.open);
  const sourcesOpen = useSourcesPanelStore((state) => state.isOpen);
  const closeSources = useSourcesPanelStore((state) => state.close);

  // One panel at a time: the sources panel takes the side when it opens.
  useEffect(() => {
    if (sourcesOpen) close();
  }, [sourcesOpen, close]);
  useEffect(() => close, [conversationId, close]);

  if (doc === null) return null;
  const text = doc.kind === "answer" ? doc.markdown : draftsAsText([doc.card]);
  const title = doc.kind === "answer" ? doc.title : doc.card.title;

  return (
    <ChatSidePanel label={title} contained={contained} onClose={close} sizing="wide">
      <ChatPanelHeader
        title={title}
        icon={<FileText className="size-4" />}
        closeLabel={t("close")}
        onClose={close}
        actions={<DocumentActions text={text} title={title} />}
      />
      {tabs.length > 1 && (
        <div
          role="tablist"
          aria-label={t("open")}
          className="border-border flex gap-1 overflow-x-auto border-b px-3 py-2"
        >
          {tabs.map((tab) => {
            const selected = documentKey(tab) === documentKey(doc);
            return (
              <button
                key={documentKey(tab)}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => open(tab)}
                className={cn(
                  "focus-visible:ring-ring max-w-56 shrink-0 truncate rounded-lg px-2.5 py-1.5 text-xs font-medium focus-visible:ring-2 focus-visible:outline-none",
                  selected
                    ? "bg-muted text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.kind === "answer" ? tab.title : tab.card.title}
              </button>
            );
          })}
        </div>
      )}
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain">
        {doc.kind === "answer" ? (
          <AnswerContext value={{ messageId: doc.messageId, sources: doc.sources }}>
            <article className="mx-auto max-w-[44rem] px-8 py-8 text-[15px] leading-relaxed">
              <h1 className="font-display mb-5 text-3xl leading-tight font-bold tracking-tight">
                {doc.title}
              </h1>
              <MarkdownContent
                content={doc.markdown}
                onCiteClick={
                  doc.sources.length > 0
                    ? (index) => {
                        closeSources();
                        openSources([...doc.sources], index, doc.messageId);
                      }
                    : undefined
                }
              />
            </article>
          </AnswerContext>
        ) : (
          <DraftDocument doc={doc} />
        )}
      </div>
    </ChatSidePanel>
  );
}

function DraftDocument({ doc }: { doc: Extract<PanelDocument, { kind: "draft" }> }) {
  const t = useTranslations("chat.document");
  const [selected, setSelected] = useState(doc.card.versions.length - 1);
  const id = useId();
  const version = doc.card.versions[Math.min(selected, doc.card.versions.length - 1)]!;
  return (
    <div className="mx-auto max-w-[44rem] px-4 py-6">
      <div className="mb-4 flex flex-wrap items-center gap-2 px-4">
        <span className="text-muted-foreground bg-muted rounded-md px-2 py-1 text-xs">
          {doc.card.kind}
        </span>
        {doc.card.versions.length > 1 && (
          <div role="tablist" aria-label={t("versions")} className="flex gap-1">
            {doc.card.versions.map((one, index) => (
              <button
                key={index}
                id={`${id}-${index}`}
                type="button"
                role="tab"
                aria-selected={index === selected}
                onClick={() => setSelected(index)}
                className={cn(
                  "rounded-lg px-2.5 py-1 text-xs",
                  index === selected
                    ? "bg-muted text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {one.label ?? t("version", { number: index + 1 })}
              </button>
            ))}
          </div>
        )}
      </div>
      {version.fields.map((field, index) => (
        <DraftSegment
          key={`${selected}:${index}`}
          field={field}
          named={version.fields.length > 1}
        />
      ))}
    </div>
  );
}

function DocumentActions({ text, title }: { text: string; title: string }) {
  const t = useTranslations("chat.document");
  const { copy, copied } = useCopyToClipboard();
  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${title.replace(/[^\p{L}\p{N} _-]+/gu, "").trim() || "document"}.md`;
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <>
      <button
        type="button"
        onClick={() => void copy(text)}
        aria-label={copied ? t("copied") : t("copy")}
        className="text-muted-foreground hover:bg-muted hover:text-foreground flex size-8 items-center justify-center rounded-lg"
      >
        {copied ? (
          <Check className="size-4" aria-hidden />
        ) : (
          <Copy className="size-4" aria-hidden />
        )}
      </button>
      <button
        type="button"
        onClick={download}
        aria-label={t("download")}
        className="text-muted-foreground hover:bg-muted hover:text-foreground flex size-8 items-center justify-center rounded-lg"
      >
        <Download className="size-4" aria-hidden />
      </button>
    </>
  );
}
