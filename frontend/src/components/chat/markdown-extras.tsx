"use client";

import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { FileText, Globe } from "lucide-react";
import { useTranslations } from "next-intl";

import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui";
import { hostOf } from "@/lib/link-brands";
import type { SourceItem } from "@/lib/chat-sources";
import { cn } from "@/lib/utils";
import { CollapsibleBlock } from "./collapsible-block";
import { LinkFavicon } from "./link-favicon";

import { ComposeContext } from "./compose-context";
import { VisualFrame } from "./visual-frame";

/** Give wide diagrams room to scroll without shrinking their labels. */
function readableWidth(svg: string): number {
  const width = Number(/viewBox="[-\d.]+ [-\d.]+ ([\d.]+)/.exec(svg)?.[1]);
  return Number.isFinite(width) ? Math.min(Math.round(width), 520) : 0;
}

/**
 * Whether the answer around a diagram is still streaming. A context rather than
 * a prop read through a ref: the renderer's components are memoized, and the
 * frame that ends the stream has to reach the diagram in the same render.
 */
export const MarkdownStreaming = createContext(false);

/** Render complete diagrams in the visual sandbox, including while Mermaid is
 * constructing the SVG. A refused or invalid diagram can still be read as source.
 */
export function MermaidDiagram({ source }: { source: string }) {
  const t = useTranslations("chat.markdown");
  const streaming = useContext(MarkdownStreaming);
  const [failed, setFailed] = useState(false);
  const [minimumWidth, setMinimumWidth] = useState(0);
  const [showSource, setShowSource] = useState(false);
  const compose = useContext(ComposeContext);

  if (failed || showSource) {
    return (
      // i18n-exempt: the fence's language name, as every other code block shows it.
      <CollapsibleBlock className="my-3" label="mermaid" copyText={source}>
        <pre className="overflow-x-auto p-3.5 text-xs leading-relaxed">{source}</pre>
      </CollapsibleBlock>
    );
  }
  return (
    <figure className="group/diagram my-4">
      {streaming ? (
        <div className="bg-muted/40 flex min-h-24 items-center justify-center rounded-xl">
          <span className="text-muted-foreground shimmer-text text-xs">{t("drawing")}</span>
        </div>
      ) : (
        <div className="overflow-x-auto overscroll-x-contain">
          <div style={{ minWidth: minimumWidth }}>
            <VisualFrame
              key={source}
              kind="mermaid"
              title={t("diagram")}
              content={source}
              done
              height={180}
              onSvg={(svg) => setMinimumWidth(readableWidth(svg))}
              onError={() => setFailed(true)}
              onStall={() => setFailed(true)}
              onFollowUp={compose && ((name) => compose(t("askAbout", { name })))}
            />
          </div>
        </div>
      )}
      <figcaption className="text-muted-foreground flex items-center gap-3 text-xs">
        <span>{t("diagram")}</span>
        <span className="flex-1" />
        <button
          type="button"
          onClick={() => setShowSource(true)}
          className="hover:text-foreground focus-visible:ring-ring rounded opacity-100 focus-visible:ring-2 focus-visible:outline-none sm:opacity-0 sm:group-hover/diagram:opacity-100"
        >
          {t("showSource")}
        </button>
      </figcaption>
    </figure>
  );
}

/**
 * A `diff` fence as a redline: removed lines on red, added on green, the rest
 * as context. Drawn as text, never markup - a diff is often of a document the
 * agent quoted, and its contents are not trusted.
 */
export function DiffFence({ source, label }: { source: string; label: string }) {
  const lines = source.split("\n");
  return (
    <CollapsibleBlock className="my-3" label={label} copyText={source}>
      <div className="overflow-x-auto py-1.5 font-mono text-xs leading-[1.65]">
        {lines.map((line, index) => {
          const removed = line.startsWith("-") && !line.startsWith("---");
          const added = line.startsWith("+") && !line.startsWith("+++");
          const hunk = line.startsWith("@@");
          return (
            <div
              key={index}
              className={cn(
                "px-3.5 whitespace-pre-wrap",
                removed && "bg-destructive-ink/10 text-destructive-ink",
                added && "bg-emerald-500/12 text-emerald-700 dark:text-emerald-400",
                hunk && "text-muted-foreground bg-muted/50",
              )}
            >
              {line === "" ? " " : line}
            </div>
          );
        })}
      </div>
    </CollapsibleBlock>
  );
}

/**
 * A citation number that shows its passage while the pointer rests on it, and
 * opens the sources panel at that passage when clicked - the panel stays the
 * place to read; the preview only answers "where is this from?" in place.
 */
export function CitationMark({
  n,
  source,
  onOpen,
  children,
  title,
}: {
  n: number;
  source: SourceItem | undefined;
  onOpen: () => void;
  children: ReactNode;
  title: string;
}) {
  const t = useTranslations("chat.markdown");
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);
  const later = (next: boolean, wait: number) => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(next), wait);
  };
  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );
  const domain = source?.type === "web" && source.url ? hostOf(source.url) : null;
  const button = (
    <button
      type="button"
      data-cite={n}
      onClick={(event) => {
        event.preventDefault();
        setOpen(false);
        onOpen();
      }}
      onPointerEnter={source ? () => later(true, 250) : undefined}
      onPointerLeave={source ? () => later(false, 150) : undefined}
      onFocus={source ? () => setOpen(true) : undefined}
      onBlur={source ? () => setOpen(false) : undefined}
      className="bg-foreground/10 text-foreground/70 hover:bg-foreground/20 mx-0.5 inline-flex h-[1.1em] cursor-pointer items-center rounded px-1 align-middle text-[0.72em] font-semibold tabular-nums transition-colors"
      title={source ? undefined : title}
    >
      {children}
      {domain && <span className="ml-1 max-w-36 truncate font-medium select-none">{domain}</span>}
    </button>
  );
  if (!source) return button;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>{button}</PopoverAnchor>
      <PopoverContent
        side="top"
        align="start"
        className="w-[22rem] space-y-2"
        onOpenAutoFocus={(event) => event.preventDefault()}
        onPointerEnter={() => later(true, 0)}
        onPointerLeave={() => later(false, 150)}
      >
        <div className="flex items-center gap-2 text-sm">
          <span className="bg-muted grid size-6 shrink-0 place-items-center rounded-md">
            {source.type === "rag" ? (
              <FileText className="size-3.5" aria-hidden />
            ) : source.url ? (
              <LinkFavicon url={source.url} className="size-3.5" />
            ) : (
              <Globe className="size-3.5" aria-hidden />
            )}
          </span>
          <span className="min-w-0 flex-1 truncate font-medium">{source.title}</span>
          <span className="text-muted-foreground shrink-0 font-mono text-xs">[{n}]</span>
        </div>
        {source.subtitle && <p className="text-muted-foreground text-xs">{source.subtitle}</p>}
        {source.content && (
          <p className="text-foreground/85 line-clamp-5 text-sm leading-5">
            “{source.content.trim()}”
          </p>
        )}
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            onOpen();
          }}
          className="text-foreground text-xs font-medium underline underline-offset-2"
        >
          {t("openSource")}
        </button>
      </PopoverContent>
    </Popover>
  );
}
