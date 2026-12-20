"use client";

import { createContext, createElement, useContext, useMemo, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui";
import { cn } from "@/lib/utils";
import { AnswerChoice } from "./answer-choice";
import { choice } from "./answer-choice-model";
import { codeBlocks } from "./composer-markdown";
import { useAnswerBlock, useAnswerPreference } from "./use-answer-preference";

// Context keeps the markdown renderer identity stable as more prose arrives.
export const PreviewSource = createContext<string | null>(null);
export const InsideLink = createContext(false);

export function AnswerImage({ address, alt }: { address: string; alt: string }) {
  const linked = useContext(InsideLink);
  const [open, setOpen] = useState(false);
  const t = useTranslations("chat");
  const thumb = (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={address}
        alt={alt}
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        className="bg-muted my-1 h-16 w-24 shrink-0 rounded-xl object-cover"
      />
      {alt && (
        <span aria-hidden className="text-muted-foreground line-clamp-3 text-sm leading-5">
          {alt}
        </span>
      )}
    </>
  );
  const style = "inline-flex max-w-full items-center gap-3 align-middle text-left";
  if (linked) return <span className={style}>{thumb}</span>;
  return (
    <>
      <button
        className={style}
        type="button"
        aria-label={alt || t("answerMedia.image")}
        onClick={() => setOpen(true)}
      >
        {thumb}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-3xl" aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle className="text-base">{alt || t("answerMedia.image")}</DialogTitle>
          </DialogHeader>
          {open && (
            // eslint-disable-next-line @next/next/no-img-element -- never proxy a private image through the optimizer.
            <img
              src={address}
              alt={alt}
              referrerPolicy="no-referrer"
              className="mx-auto max-h-[75dvh] rounded-xl object-contain"
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

// XML keeps elements inert. Only recreate a small set of text tags, never
// transfer DOM nodes, URLs, CSS or event handlers into the document.
const tags = new Set([
  "p",
  "strong",
  "em",
  "b",
  "i",
  "h1",
  "h2",
  "h3",
  "h4",
  "div",
  "span",
  "ul",
  "ol",
  "li",
  "pre",
  "code",
  "blockquote",
  "details",
  "summary",
  "br",
  "hr",
  "small",
  "mark",
]);
function passiveMarkup(code: string): ReactNode {
  if (typeof DOMParser === "undefined" || /<[\?!]/.test(code)) return null;
  const body = code
    .replaceAll("<details open>", '<details open="">')
    .replace(/<(br|hr)>/g, "<$1/>");
  const root = new DOMParser().parseFromString(
    `<root>${body}</root>`,
    "application/xml",
  ).documentElement;
  if (
    root.tagName !== "root" ||
    !root.children.length ||
    root.getElementsByTagName("*").length > 200
  )
    return null;
  function children(parent: Element, depth: number): ReactNode[] | null {
    const out: ReactNode[] = [];
    for (const node of parent.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) {
        out.push(node.textContent);
        continue;
      }
      if (!(node instanceof Element) || depth >= 12 || !tags.has(node.tagName)) return null;
      const expanded = node.tagName === "details" && node.hasAttribute("open");
      if (node.attributes.length !== (expanded ? 1 : 0)) return null;
      const nested = children(node, depth + 1);
      if (!nested || ((node.tagName === "br" || node.tagName === "hr") && nested.length))
        return null;
      out.push(
        createElement(
          node.tagName,
          { key: out.length, ...(expanded ? { open: true } : {}) },
          ...nested,
        ),
      );
    }
    return out;
  }
  const rendered = children(root, 0);
  return (
    rendered && (
      <div className="[&_details]:bg-foreground/5 space-y-2 break-words [&_details]:rounded-xl [&_details]:p-3 [&_h1]:text-xl [&_h2]:text-lg [&_h3]:font-semibold [&_ol]:list-inside [&_ol]:list-decimal [&_pre]:overflow-x-auto [&_summary]:cursor-pointer [&_summary]:font-medium [&_ul]:list-inside [&_ul]:list-disc">
        {rendered}
      </div>
    )
  );
}

function preview(language: string, code: string, start: number): ReactNode {
  if (language === "html") return passiveMarkup(code);
  let json: unknown;
  try {
    json = JSON.parse(code);
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
  const parsed = choice.safeParse(json);
  return parsed.success ? <AnswerChoice key={code} spec={parsed.data} start={start} /> : null;
}

// CommonMark treats an unterminated fence as a block too. Wait for its own
// closing line before offering any preview, including on interrupted runs.
function closed(fragment: string) {
  const block = codeBlocks(fragment).next().value;
  return !!block && block.start === 0 && block.end > block.contentStart + block.code.length;
}

export function AnswerPreview({
  language,
  code,
  start,
  end,
  children,
}: {
  language: "html" | "ui";
  code: string;
  start?: number;
  end?: number;
  children: ReactNode;
}) {
  const source = useContext(PreviewSource);
  const block = useAnswerBlock("code", start);
  const ready =
    source !== null &&
    start !== undefined &&
    end !== undefined &&
    end - start <= 12000 &&
    closed(source.slice(start, end));
  const result = useMemo(
    () => (ready ? preview(language, code, start) : null),
    [ready, language, code, start],
  );
  if (!result) return children;
  return (
    <PreviewTabs
      key={block.renderKey}
      storageKey={block.storageKey}
      language={language}
      result={result}
    >
      {children}
    </PreviewTabs>
  );
}

function PreviewTabs({
  storageKey,
  language,
  result,
  children,
}: {
  storageKey?: string;
  language: "html" | "ui";
  result: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("chat.answerMedia");
  const [showCode, setShowCode] = useAnswerPreference(
    storageKey,
    (stored) => stored === "true" || (stored !== "false" && language === "html"),
  );
  return (
    <div className="border-foreground/10 my-3 overflow-hidden rounded-2xl border">
      <div
        role="group"
        aria-label={language}
        className="bg-foreground/4 flex items-center gap-1 p-1.5"
      >
        {[true, false].map((tab) => (
          <button
            type="button"
            key={String(tab)}
            aria-pressed={tab === showCode}
            onClick={() => setShowCode(tab)}
            className={cn(
              "min-h-10 rounded-xl px-4 text-sm font-medium transition-colors",
              tab === showCode
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {tab ? t("code") : t("preview")}
          </button>
        ))}
      </div>
      <div hidden={!showCode} className="[&>*]:my-0">
        {children}
      </div>
      <div hidden={showCode} className="p-4">
        {result}
      </div>
    </div>
  );
}
