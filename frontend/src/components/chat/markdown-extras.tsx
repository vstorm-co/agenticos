"use client";

import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { FileText, Globe } from "lucide-react";
import { useTranslations } from "next-intl";

import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui";
import type { SourceItem } from "@/lib/chat-sources";
import { cn } from "@/lib/utils";
import { CollapsibleBlock } from "./collapsible-block";
import { LinkFavicon } from "./link-favicon";

/** The width a diagram is drawn at before it shrinks: its own, up to a page's. */
function readableWidth(svg: string | null): number {
  const width = svg === null ? NaN : Number(/viewBox="[-\d.]+ [-\d.]+ ([\d.]+)/.exec(svg)?.[1]);
  return Number.isFinite(width) ? Math.min(Math.round(width), 520) : 0;
}

/**
 * Whether the answer around a diagram is still streaming. A context rather than
 * a prop read through a ref: the renderer's components are memoized, and the
 * frame that ends the stream has to reach the diagram in the same render.
 */
export const MarkdownStreaming = createContext(false);

/** Is this URL something the page already holds, rather than a request out? */
const inline = (url: string | null) => url === null || /^(data|blob):/i.test(url.trim());

/**
 * The SVG with every image that would load from elsewhere taken out, and any
 * style that would fetch a URL. Mermaid's strict level sanitises scripts, not
 * requests: a diagram from a tool result could otherwise tell a server who is
 * reading it, which an answer's own images are kept from doing too.
 */
export function withoutRemoteImages(svg: string): string {
  const template = document.createElement("template");
  template.innerHTML = svg;
  for (const element of template.content.querySelectorAll("img, image, use")) {
    const urls = ["src", "href", "xlink:href", "srcset"].map((name) => element.getAttribute(name));
    if (!urls.every(inline)) element.remove();
  }
  for (const element of template.content.querySelectorAll("[style]")) {
    if (/url\(/i.test(element.getAttribute("style") ?? "")) element.removeAttribute("style");
  }
  return template.innerHTML;
}

/**
 * A Mermaid diagram, drawn from the fenced source the agent wrote.
 *
 * Mermaid is loaded only when an answer has a diagram, and draws with
 * `securityLevel: "strict"`, which sanitises the SVG it returns - the source is
 * the model's text and is treated like any other untrusted markup. A diagram
 * that does not parse falls back to its source, the way an unknown language does.
 */
export function MermaidDiagram({ source }: { source: string }) {
  const t = useTranslations("chat.markdown");
  const streaming = useContext(MarkdownStreaming);
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [svg, setSvg] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [showSource, setShowSource] = useState(false);

  useEffect(() => {
    if (streaming) return;
    let cancelled = false;
    void (async () => {
      const { default: mermaid } = await import("mermaid");
      const dark = document.documentElement.classList.contains("dark");
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        theme: dark ? "dark" : "neutral",
        fontFamily: "inherit",
      });
      try {
        const drawn = await mermaid.render(`mermaid-${id}`, source);
        if (!cancelled) setSvg(withoutRemoteImages(drawn.svg));
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [id, source, streaming]);

  if (failed || showSource) {
    return (
      // i18n-exempt: the fence's language name, as every other code block shows it.
      <CollapsibleBlock className="my-3" label="mermaid" copyText={source}>
        <pre className="overflow-x-auto p-3.5 text-[12.5px] leading-relaxed">{source}</pre>
      </CollapsibleBlock>
    );
  }
  return (
    <figure className="group/diagram my-4">
      <div
        className={cn(
          "flex min-h-24 overflow-x-auto overscroll-x-contain py-2 [&_svg]:mx-auto [&_svg]:h-auto [&_svg]:max-w-full [&_svg]:min-w-[var(--diagram-min)]",
          svg === null && "bg-muted/40 items-center justify-center rounded-xl",
        )}
        // A wide diagram keeps a readable size and scrolls sideways on a phone,
        // instead of shrinking its labels to the width of the screen.
        style={{ "--diagram-min": `${readableWidth(svg)}px` } as CSSProperties}
        // Mermaid's own output, sanitised by it under securityLevel "strict",
        // with nothing left that loads from another server.
        dangerouslySetInnerHTML={svg === null ? undefined : { __html: svg }}
      >
        {svg === null ? (
          <span className="text-muted-foreground shimmer-text text-xs">{t("drawing")}</span>
        ) : undefined}
      </div>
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
      <div className="overflow-x-auto py-1.5 font-mono text-[12.5px] leading-[1.65]">
        {lines.map((line, index) => {
          const removed = line.startsWith("-") && !line.startsWith("---");
          const added = line.startsWith("+") && !line.startsWith("+++");
          const hunk = line.startsWith("@@");
          return (
            <div
              key={index}
              className={cn(
                "px-3.5 whitespace-pre-wrap",
                removed && "bg-destructive/10 text-destructive-ink",
                added && "bg-success/12 text-success-ink",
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
      className="bg-foreground/10 text-foreground/70 hover:bg-foreground/20 mx-0.5 inline-flex h-[1.1em] cursor-pointer items-center rounded px-1 align-middle font-mono text-[0.72em] font-semibold tabular-nums transition-colors"
      title={source ? undefined : title}
    >
      {children}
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
          <p className="text-foreground/85 line-clamp-5 text-[13px] leading-5">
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
