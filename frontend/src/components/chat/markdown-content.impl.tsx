"use client";

import {
  Children,
  isValidElement,
  memo,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { Components, Options } from "react-markdown";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeHighlight from "rehype-highlight";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import { ExternalLink, ImageOff } from "lucide-react";
import { AppIcon as PanelsTopLeft } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";

import { BrandIcon } from "@/components/icons/brand-icon";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell } from "@/lib/desktop/shell";
import { appLinkFromChat } from "@/lib/app-return";
import {
  brandForUrl,
  consolePageIcon,
  hostOf,
  isAppLink,
  offsiteUrl,
  publishedAppPath,
} from "@/lib/link-brands";
import { createBlockSplitter, rehypeBlockOffset } from "@/lib/markdown-blocks";
import { remarkBreakTags } from "@/lib/markdown-breaks";
import { rehypePromptVariables } from "@/lib/prompt-variables";
import { rehypeStreamWords } from "@/lib/stream-words";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores/org-store";
import { useMediaSurface } from "@/lib/generated-media";
import { serverOrigin } from "@/lib/server-origin";

import { useAnswerInfo } from "./answer-context";
import { AnswerPreview, InsideLink, AnswerImage, PreviewSource } from "./answer-preview";
import { CollapsibleBlock } from "./collapsible-block";
import { CitationMark, DiffFence, MarkdownStreaming, MermaidDiagram } from "./markdown-extras";
import { LinkFavicon } from "./link-favicon";
import { MarkdownFences } from "./markdown-fences";
import { MarkdownQuote } from "./markdown-quote";
import { MarkdownTable } from "./markdown-table";
import { TurnFileLink } from "./turn-file-links";
import type { MarkdownContentProps } from "./markdown-content";

// Math only between double dollars: an answer about money writes "$48,000 ...
// $5,760" on one line, and single-dollar math read that as a formula.
const PICTURE = /^picture:([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})$/i;

/** A document picture an answer shows as `![caption](picture:<id>)` survives sanitizing. */
function urlTransform(url: string): string {
  return PICTURE.test(url) ? url : defaultUrlTransform(url);
}

/** Where a document picture is read; an image element cannot send the organization header. */
export function pictureAddress(src: string, organizationId: string | null): string {
  const found = PICTURE.exec(src);
  if (!found) return src;
  const base = `/api/rag/pictures/${found[1]}`;
  return organizationId ? `${base}?organization_id=${encodeURIComponent(organizationId)}` : base;
}

const REMARK_PLUGINS: Options["remarkPlugins"] = [
  remarkGfm,
  [remarkMath, { singleDollarTextMath: false }],
  remarkBreakTags,
];
/** Attaching `rehypeHighlight` registers every language again, on each render of a block. */
const highlightCode = rehypeHighlight();
const rehypeCode = () => highlightCode;
const REHYPE_PLUGINS = [rehypeKatex, rehypeCode];
const PROMPT_PLUGINS = [rehypeCode, rehypePromptVariables];
const STREAM_PLUGINS = [rehypeKatex, rehypeCode, rehypeStreamWords];

/** Parse `language-xyz` from a `<code>` className that rehype-highlight emits. */
function languageLabel(className: string | undefined): string | null {
  if (!className) return null;
  const match = /(?:^|\s)language-([a-z0-9+\-]+)/i.exec(className);
  return match && match[1] ? match[1].toLowerCase() : null;
}

/**
 * How far an ordered list is indented, from the widest number it will draw.
 *
 * A `list-outside` marker is painted to the *left* of the content box, so the
 * indent has to be padding rather than margin - and it has to be wide enough for
 * the last item's number, because a turn is wrapped in `overflow-hidden`
 * (`message-item.tsx`) and anything leaving the box is clipped rather than
 * overflowing. A 120-item list on 20px of margin lost the leading digit of every
 * item past nine.
 */
function orderedIndent(children: React.ReactNode, start: unknown): string {
  const items = Children.toArray(children).filter(isValidElement).length;
  const last = (typeof start === "number" ? start : 1) + Math.max(items - 1, 0);
  if (last >= 1000) return "pl-12";
  if (last >= 100) return "pl-10";
  if (last >= 10) return "pl-8";
  return "pl-6";
}

/**
 * Pre-process markdown to turn bare citation markers [N] into markdown links
 * with a special `#cite-N` href. The `a` component override below detects this
 * and renders an interactive CitationBadge instead of a regular link.
 *
 * Three shapes are left alone, because in Markdown they already mean something
 * and rewriting them corrupts the answer:
 *
 *   - `[N](url)` is a link somebody wrote - the lookahead for `(`.
 *   - `[N]: url` is a link reference definition - the lookahead for `:`.
 *   - `[text][N]` is a *use* of one, and this is the one that was broken:
 *     rewriting its label turned `See [the docs][1].` into `See [the docs][`
 *     followed by a stray link. The first alternative matches that whole form
 *     and hands it back untouched.
 *
 * The label check is `(?!\d{1,3}\])` so that consecutive citations - `[1][2]`,
 * which an agent writes when two sources agree - are still both marked.
 *
 * Fenced blocks are left as they were written: a `[3]` in code is code.
 */
const CITATION = /(\[(?!\d{1,3}\])[^\]]*\]\[\d{1,3}\])|\[(\d{1,3})\](?![\(:])/g;
const FENCE_LINE = /^ {0,3}(`{3,}|~{3,})/;

function preprocessCitations(content: string): string {
  let fence: string | null = null;
  return content
    .split("\n")
    .map((line) => {
      const marker = FENCE_LINE.exec(line)?.[1];
      if (fence === null) {
        if (marker !== undefined) {
          fence = marker;
          return line;
        }
        return line.replace(CITATION, (_, referenceLink: string | undefined, n: string) =>
          referenceLink === undefined ? `[[${n}]](#cite-${n})` : referenceLink,
        );
      }
      // A fence closes on a bare run of its own character, at least as long.
      if (
        marker !== undefined &&
        marker[0] === fence[0] &&
        marker.length >= fence.length &&
        line.trim() === marker
      ) {
        fence = null;
      }
      return line;
    })
    .join("\n");
}

/**
 * The text of a fenced block, whatever shape the highlighter left it in.
 *
 * `rehype-highlight` replaces the code's single text child with a tree of
 * `<span>` tokens, so reading `children` as a string found one only for a block
 * whose language nothing recognised - which is why the copy button, the single
 * most-used control on a code block, was missing from every highlighted one.
 */
/** A header this short reads better on one line than wrapped to fit its column. */
const SHORT_HEADER = 24;

/**
 * Whether a cell is a figure - `1 922`, `48 / 134 / 639`, `12.5%`, `$0.91`.
 *
 * A figure is kept on one line and in tabular digits: `148 420` broken after
 * its thousands separator reads as two numbers, and a column of figures that
 * do not line up is a column nobody can compare down.
 */
function isFigure(text: string): boolean {
  return /\d/.test(text) && /^[\s\d.,:%/+\-\u2212\u2013$€£x×]+$/.test(text);
}

/**
 * How a cell may be laid out. A figure never wraps; a word or two needs no rule;
 * a longer text gets a floor, because with the figures beside it unable to give
 * way it was the one column left to squeeze - down to a letter a line.
 */
function cellWidth(text: string): string | false {
  if (isFigure(text)) return "whitespace-nowrap tabular-nums";
  return text.length > SHORT_CELL && "min-w-[9rem]";
}

/** A cell this short is a word or two and fits whatever column it lands in. */
const SHORT_CELL = 16;

function textOf(node: React.ReactNode): string {
  if (typeof node === "string") return node;
  /* v8 ignore next -- react-markdown hands children through as strings */
  if (typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (node && typeof node === "object" && "props" in node) {
    return textOf((node as React.ReactElement<{ children?: React.ReactNode }>).props.children);
  }
  return "";
}

function CodeBody({
  diagram,
  className,
  codeClassName,
  children,
  ...props
}: React.ComponentPropsWithoutRef<"pre"> & { diagram: boolean; codeClassName?: string }) {
  return (
    <pre
      {...props}
      className={cn(
        "max-w-full overflow-x-auto px-4 py-3.5 font-mono text-[13px] leading-5 font-normal tracking-normal whitespace-pre [font-variant-ligatures:none]",
        diagram && "markdown-text-diagram",
        className,
      )}
    >
      <code className={cn("block w-max min-w-full [font:inherit]", codeClassName)}>{children}</code>
    </pre>
  );
}

function InertReference({ label, address }: { label: React.ReactNode; address?: string }) {
  return (
    <span>
      {label}
      {address && textOf(label) !== address && (
        <>
          {" ("}
          <bdi>{address}</bdi>
          {")"}
        </>
      )}
    </span>
  );
}

type RehypePlugins = NonNullable<Options["rehypePlugins"]>;

/** One finished or growing block. A finished one is never parsed or drawn again. */
const MarkdownBlock = memo(function MarkdownBlock({
  text,
  start,
  plugins,
  components,
}: {
  text: string;
  start: number;
  plugins: RehypePlugins;
  components: Components;
}) {
  const rehypePlugins = useMemo<RehypePlugins>(
    () => [[rehypeBlockOffset, start], ...plugins],
    [plugins, start],
  );
  return (
    <ReactMarkdown
      remarkPlugins={REMARK_PLUGINS}
      rehypePlugins={rehypePlugins}
      components={components}
      urlTransform={urlTransform}
    >
      {text}
    </ReactMarkdown>
  );
});

export const MarkdownContent = memo(function MarkdownContent({
  content,
  onCiteClick,
  bareCode,
  inertImages,
  inertLinks,
  documentMedia,
  streaming,
  highlightVariables,
  conversationAnswer,
}: MarkdownContentProps) {
  const t = useTranslations("chat");
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const surface = useMediaSurface();
  const phone = isMobileShell(useShell());
  const rich = Boolean(
    conversationAnswer &&
    !inertImages &&
    !inertLinks &&
    !documentMedia &&
    !highlightVariables &&
    !bareCode &&
    surface.kind !== "hosted",
  );
  const processed = onCiteClick ? preprocessCitations(content) : content;
  const [splitBlocks] = useState(createBlockSplitter);
  const blocks = splitBlocks(processed);
  const citable = onCiteClick !== undefined;
  // Read through a ref so a caller passing a fresh handler each render does not
  // hand ReactMarkdown a new `a` component every time.
  const cite = useRef(onCiteClick);
  useLayoutEffect(() => {
    cite.current = onCiteClick;
  }, [onCiteClick]);

  // Memoized, not a literal in the JSX: a new object is a new component type for
  // every `p`, `li` and heading, so React remounted the whole answer on each
  // streamed frame - restarting every fade-in, which is why a streaming answer
  // sat invisible and then appeared at once when the turn ended.
  // Each renderer drops `node`, the hast element react-markdown passes along:
  // spread onto a DOM element it became `node="[object Object]"` on every tag.
  const fences = useContext(MarkdownFences);
  const components = useMemo<Components>(
    () => ({
      pre({ children, className, node, ...props }) {
        // A fence without a language and an inline span both arrive as classless
        // code. The pre parent identifies a block, including during streaming.
        const code = isValidElement<{ children?: React.ReactNode; className?: string }>(children)
          ? children.props
          : undefined;
        const body = code ? code.children : children;
        const codeContent = textOf(body);
        const lang = languageLabel(code?.className);
        const block = (
          <CodeBody
            {...props}
            diagram={/[\u2500-\u257f]/u.test(codeContent)}
            className={className}
            codeClassName={code?.className}
          >
            {body}
          </CodeBody>
        );
        if (bareCode) return block;

        const fenced = lang ? fences[lang]?.(codeContent) : null;
        if (fenced) return fenced;
        if (lang === "mermaid") {
          return <MermaidDiagram source={codeContent} />;
        }
        if (lang === "diff") return <DiffFence source={codeContent} label={lang} />;

        const original = (
          <CollapsibleBlock
            className="my-3"
            // An unlabelled block is still called something, unless it is also
            // empty - which is what a half-streamed answer looks like for a moment,
            // and a bar reading "text" over nothing is chrome around nothing.
            label={lang ?? (codeContent === "" ? null : "text")}
            copyText={codeContent}
          >
            {block}
          </CollapsibleBlock>
        );
        if (!rich || (lang !== "html" && lang !== "ui")) return original;
        return (
          <AnswerPreview
            language={lang}
            code={codeContent}
            start={node?.position?.start.offset}
            end={node?.position?.end.offset}
          >
            {original}
          </AnswerPreview>
        );
      },
      code({ className, children, node: _node, ...props }) {
        return (
          <code
            className={cn(
              "bg-foreground/8 text-foreground rounded box-decoration-clone px-1.5 py-0.5 font-mono text-[0.85em]",
              className,
            )}
            {...props}
          >
            {children}
          </code>
        );
      },
      img({ src, alt }) {
        // A remote image in text somebody else wrote is a tracking pixel.
        // `inertImages` is set where the reader is not the author - the run
        // timeline, where an operator reviews a colleague's conversation - so
        // a `![](https://attacker/px.png)` appended to a run would otherwise
        // fetch on review and hand over the reviewer's address, agent and the
        // fact that this run was read. Drawn as a link instead: the reader
        // decides, and nothing loads until they do.
        const written = typeof src === "string" ? src : "";
        // A hosted visitor has no session to read a knowledge base with, so a
        // document picture is its caption alone rather than an image that cannot load.
        const unreadable = PICTURE.test(written) && surface.kind === "hosted";
        const address = pictureAddress(written, organizationId);
        if (inertLinks || unreadable) {
          return (
            <InertReference
              label={alt || t("imageNotLoaded")}
              address={unreadable ? undefined : address}
            />
          );
        }
        if (rich && address) return <AnswerImage address={address} alt={alt ?? ""} />;
        if (!inertImages) {
          // eslint-disable-next-line @next/next/no-img-element
          return <img src={address} alt={alt ?? ""} className="my-2 max-w-full rounded-lg" />;
        }
        return (
          <a
            href={address}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="text-muted-foreground hover:text-foreground border-border inline-flex items-center gap-1 rounded-md border border-dashed px-1.5 py-0.5 text-xs"
          >
            <ImageOff className="h-3 w-3 shrink-0" aria-hidden />
            {alt || t("imageNotLoaded")}
          </a>
        );
      },
      a: function MarkdownLink({ href: written, children, node: _node, ...props }) {
        // Read changing metadata here so each delta keeps the same renderer types.
        const answer = useAnswerInfo();
        const apps = answer?.publishedApps;
        if (inertLinks) return <InertReference label={children} address={written} />;
        const href = phone && written && apps ? publishedAppPath(written, apps) : written;
        if (
          documentMedia &&
          href &&
          /^https?:\/\/[^\s]+\.(?:mp4|webm|ogg)(?:[?#].*)?$/i.test(href)
        ) {
          return (
            <span className="my-4 block">
              <video
                src={href}
                controls
                preload="none"
                className="max-h-[32rem] w-full rounded-xl"
                aria-label={textOf(children) || href}
              >
                <a href={href}>{children}</a>
              </video>
            </span>
          );
        }
        if (href?.startsWith("#cite-") && citable) {
          const n = parseInt(href.slice(6), 10);
          if (!Number.isNaN(n)) {
            return (
              <CitationMark
                n={n}
                source={answer?.sources.find((source) => source.index === n)}
                onOpen={() => cite.current?.(n)}
                title={t("sourceNumber", { marker: `[${n}]` })}
              >
                {n}
              </CitationMark>
            );
          }
        }
        // An app this console published opens here, under the app's mark and a
        // name rather than the forty characters of its address; a page on a
        // service the reader knows leads with that service's logo.
        const app = !!href && isAppLink(href, serverOrigin());
        // Off-site by where the browser resolves it (#2550): `//host`, and
        // `https:host` on an `http:` console, leave it without starting
        // `https://`, and with no target they leave in this tab. An absolute `http(s)://` address on this
        // console still opens in a new tab, as before.
        const offsite = href ? offsiteUrl(href, serverOrigin()) : null;
        const external =
          app || !href ? null : (offsite ?? (/^https?:\/\//i.test(href) ? href : null));
        const isExternal = external !== null;
        const consoleLink =
          !!href && offsite === null && (href.startsWith("/") || /^https?:\/\//i.test(href));
        const brand = external ? brandForUrl(external) : null;
        // A console page the agent points at wears the sidebar's mark for it.
        const PageIcon = !app && href ? consolePageIcon(href, serverOrigin()) : null;
        const domain = rich && offsite ? hostOf(offsite) : null;
        const title = textOf(children);
        // Where a named link goes, on hover: its words alone do not say.
        const source = domain && title && !title.includes(domain) && title !== written;
        const label =
          app && title === written ? t("openApp") : domain && title === written ? domain : children;
        const destination =
          phone && app && href
            ? appLinkFromChat(
                href,
                window.location.pathname + window.location.search,
                serverOrigin(),
              )
            : href;
        return (
          <TurnFileLink href={href} label={children} title={props.title}>
            <a
              href={destination}
              target={isExternal && !(phone && consoleLink) ? "_blank" : undefined}
              rel={isExternal ? "noopener noreferrer" : undefined}
              data-console-link={consoleLink ? "" : undefined}
              className={cn(
                "text-foreground hover:text-brand-hover decoration-brand hover:decoration-brand font-medium underline decoration-2 underline-offset-[3px] transition-colors",
                rich && "break-words",
              )}
              title={source ? domain : undefined}
              {...props}
            >
              {app && (
                <PanelsTopLeft
                  aria-hidden
                  className="text-foreground/70 mr-1 inline h-[0.95em] w-[0.95em] align-[-0.1em]"
                />
              )}
              {PageIcon && (
                <PageIcon
                  aria-hidden
                  className="text-foreground/70 mr-1 inline h-[0.95em] w-[0.95em] align-[-0.1em]"
                />
              )}
              {brand && (
                <BrandIcon
                  name={brand}
                  className="mr-1 inline h-[0.95em] w-[0.95em] align-[-0.1em]"
                />
              )}
              {external && !brand && !inertImages && (
                <LinkFavicon
                  url={external}
                  className="mr-1 inline h-[0.95em] w-[0.95em] align-[-0.1em]"
                />
              )}
              <InsideLink value>{label}</InsideLink>
              {isExternal && !brand && inertImages && (
                <ExternalLink className="text-foreground/60 ml-1 inline h-[0.8em] w-[0.8em] shrink-0 -translate-y-[1px]" />
              )}
            </a>
          </TurnFileLink>
        );
      },
      p({ children, node: _node, ...props }) {
        return (
          <p className="mb-3 leading-relaxed last:mb-0" {...props}>
            {children}
          </p>
        );
      },
      // Padding, not margin - see `orderedIndent`.
      ul({ children, node: _node, ...props }) {
        return (
          <ul className="marker:text-foreground mb-3 list-disc space-y-1 pl-6 last:mb-0" {...props}>
            {children}
          </ul>
        );
      },
      ol({ children, node: _node, ...props }) {
        return (
          <ol
            className={cn(
              "marker:text-muted-foreground mb-3 list-decimal space-y-1 last:mb-0",
              orderedIndent(children, props.start),
            )}
            {...props}
          >
            {children}
          </ol>
        );
      },
      li({ children, node: _node, ...props }) {
        return (
          <li className="leading-relaxed" {...props}>
            {children}
          </li>
        );
      },
      h1({ children, node: _node, ...props }) {
        return (
          <h1 className="mt-4 mb-2 text-xl font-bold tracking-tight first:mt-0" {...props}>
            {children}
          </h1>
        );
      },
      h2({ children, node: _node, ...props }) {
        return (
          <h2 className="mt-4 mb-2 text-lg font-semibold tracking-tight first:mt-0" {...props}>
            {children}
          </h2>
        );
      },
      h3({ children, node: _node, ...props }) {
        return (
          <h3 className="mt-3 mb-2 text-base font-semibold first:mt-0" {...props}>
            {children}
          </h3>
        );
      },
      blockquote({ children, node: _node, ...props }) {
        return <MarkdownQuote {...props}>{children}</MarkdownQuote>;
      },
      table({ children, node, ...props }) {
        return (
          <MarkdownTable {...props} sourceOffset={node?.position?.start.offset}>
            {children}
          </MarkdownTable>
        );
      },
      thead({ children, node: _node, ...props }) {
        return (
          <thead className="bg-foreground/[0.03]" {...props}>
            {children}
          </thead>
        );
      },
      tr({ children, node: _node, ...props }) {
        return (
          <tr className="[tbody_&]:hover:bg-foreground/[0.025] transition-colors" {...props}>
            {children}
          </tr>
        );
      },
      // Sentence case, in the body font. Mono capitals made every header twice
      // its width, so a short one broke over three lines and an emoji in it
      // sat on a line of its own.
      th({ children, node: _node, ...props }) {
        return (
          <th
            className={cn(
              "border-foreground/10 text-muted-foreground border-b px-3 py-2 text-left align-bottom text-xs font-medium",
              textOf(children).length <= SHORT_HEADER ? "whitespace-nowrap" : "min-w-[9rem]",
            )}
            {...props}
          >
            {children}
          </th>
        );
      },
      td({ children, node: _node, ...props }) {
        return (
          <td
            className={cn(
              // The rule under every row but the last, which the frame draws.
              // `last:` on the cell removed it from the last *column* instead,
              // and left a gap in the rule under every row.
              "border-foreground/8 border-b px-3 py-2 align-top [tr:last-child>&]:border-b-0",
              cellWidth(textOf(children)),
            )}
            {...props}
          >
            {children}
          </td>
        );
      },
      hr({ node: _node, ...props }) {
        return <hr className="border-foreground/10 my-4" {...props} />;
      },
    }),
    [
      t,
      bareCode,
      inertImages,
      inertLinks,
      documentMedia,
      citable,
      organizationId,
      surface,
      fences,
      phone,
      rich,
    ],
  );

  const plugins =
    streaming === "replay" || (streaming && rich)
      ? STREAM_PLUGINS
      : highlightVariables
        ? PROMPT_PLUGINS
        : REHYPE_PLUGINS;

  return (
    <MarkdownStreaming value={Boolean(streaming)}>
      <PreviewSource value={rich ? processed : null}>
        {blocks.map((block) => (
          <MarkdownBlock
            key={block.start}
            text={block.text}
            start={block.start}
            plugins={plugins}
            components={components}
          />
        ))}
      </PreviewSource>
    </MarkdownStreaming>
  );
});
