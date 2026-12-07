"use client";

import dynamic from "next/dynamic";
import { createContext, memo, useContext } from "react";
import { MarkdownFallbackText } from "./markdown-fallback";

export interface MarkdownContentProps {
  content: string;
  onCiteClick?: (index: number) => void;
  /**
   * Render a fenced block as its `<pre>` alone - no box, no header, no copy button.
   *
   * For a caller that has already drawn chrome around the block and would otherwise
   * get a second one inside it: `run_python`, whose code sits in a collapsible block
   * paired with the output it produced. An answer's own code blocks never pass it.
   */
  bareCode?: boolean;
  /**
   * Draw an image as a link rather than loading it.
   *
   * For a surface where the reader is not the author. A run's timeline is the
   * case: an operator reviewing a colleague's conversation would otherwise
   * fetch whatever `![](https://…)` that conversation happens to contain, which
   * hands its host the reviewer's address, their agent, and the fact that this
   * run was read. Chat does not pass it - there the reader wrote the thread.
   */
  inertImages?: boolean;
  /** Show link and image destinations as text without opening or fetching them. */
  inertLinks?: boolean;
  /** Document media: render direct video links with playback controls. */
  documentMedia?: boolean;
  /**
   * The text is still arriving: each word is wrapped so it fades in as it
   * lands. Off once the turn ends, so a finished answer is plain markup.
   */
  streaming?: boolean;
  /** Highlight unresolved template variables when inspecting recorded prompts. */
  highlightVariables?: boolean;
}

/**
 * Public markdown renderer. The heavy markdown stack (react-markdown +
 * remark-gfm + rehype-highlight) is split into `markdown-content.impl.tsx` and
 * loaded on demand via `next/dynamic`, keeping it out of the initial bundle of
 * pages that never render chat markdown. The prop API is unchanged, so callers
 * (message rendering, file preview) need no changes.
 *
 * `ssr: false` is safe here - chat content is client-rendered and streamed in.
 * The fallback mirrors the streamed text so progressive rendering still shows
 * content immediately while the renderer chunk loads, then swaps to the rich
 * markdown output once ready.
 */
// next/dynamic does not pass the renderer's props to its loading component.
const PendingMarkdown = createContext({ content: "", showLinkDestinations: false });

function MarkdownFallback() {
  return <MarkdownFallbackText {...useContext(PendingMarkdown)} />;
}

const loadRenderer = () => import("./markdown-content.impl");

// Fetched once the page that renders markdown has loaded, rather than when its
// first message mounts: a reloaded conversation otherwise waits for this chunk
// with every answer already on screen.
if (typeof window !== "undefined") {
  const idle = window.requestIdleCallback ?? ((run: () => void) => window.setTimeout(run, 200));
  idle(() => void loadRenderer());
}

const MarkdownContentImpl = dynamic(() => loadRenderer().then((m) => m.MarkdownContent), {
  ssr: false,
  loading: MarkdownFallback,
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
}: MarkdownContentProps) {
  return (
    <PendingMarkdown.Provider value={{ content, showLinkDestinations: Boolean(inertLinks) }}>
      <MarkdownContentImpl
        content={content}
        onCiteClick={onCiteClick}
        bareCode={bareCode}
        inertImages={inertImages}
        inertLinks={inertLinks}
        documentMedia={documentMedia}
        streaming={streaming}
        highlightVariables={highlightVariables}
      />
    </PendingMarkdown.Provider>
  );
});
