"use client";

import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ArtifactTheme } from "@/types/artifact";
import { clientUuid } from "@/lib/ids";
import { liveAppFrame } from "./live-app-frame";
import MarkdownIt from "markdown-it";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";
import { inspectHtml } from "@/components/artifacts/html-editor-source";

// Treat every prefix as untrusted. Only the published viewer gets the App
// runtime. A partial script, binding or external asset must never run here.
function frameDocument(channel: string) {
  const nonce =
    document.querySelector<HTMLScriptElement>("script[nonce]")?.nonce ||
    clientUuid().replaceAll("-", "");
  return `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; script-src 'nonce-${nonce}'">
<meta name="referrer" content="no-referrer">
<style>
html{overflow-x:hidden!important;scrollbar-width:none!important;overflow-anchor:none;scroll-behavior:auto!important}
html::-webkit-scrollbar{display:none}
*{box-sizing:border-box;animation:none!important;transition:none!important}
:root{color-scheme:light dark;--paper:#fff;--ink:#242424;--subtle:#626262;--rule:#dedede;--wash:#f6f6f6}
@media (prefers-color-scheme:dark){
  :root{--paper:#101010;--ink:#ededed;--subtle:#aaa;--rule:#303030;--wash:#1b1b1b}
}
body{margin:0 auto;max-width:50rem;padding:clamp(18px,7vw,56px);font:16px/1.6 system-ui,sans-serif;color:var(--ink);background:var(--paper);overflow-wrap:anywhere;-webkit-font-smoothing:antialiased}
h1,h2,h3{font-family:Charter,Georgia,Cambria,serif;font-weight:500;line-height:1.2;letter-spacing:-.02em;margin:1.55em 0 .65em}
h1{font-size:clamp(1.75rem,5.5vw,2.25rem);margin-top:0}h2{font-size:1.5rem}h3{font-size:1.25rem}
img,svg{max-width:100%;height:auto}pre{white-space:pre-wrap;background:var(--wash);padding:.75rem}
table{width:100%;border-collapse:collapse;font-size:.9375rem}
td,th{padding:.45rem .65rem;border:1px solid var(--rule);vertical-align:top}
th{font-weight:500;text-align:start;color:var(--subtle);background:var(--wash)}
.ao-eyebrow,.ao-meta,.ao-muted,.ao-note,.ao-stat-label{color:var(--subtle);font-size:.85em}
.ao-eyebrow{letter-spacing:.08em;text-transform:uppercase;font-weight:600}
.ao-section,section[data-slide]{margin-block:1.5rem}
.ao-grid-2,.ao-grid-3{display:grid;gap:12px;grid-template-columns:repeat(2,minmax(0,1fr))}
@media(min-width:560px){.ao-grid-3{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:370px){.ao-grid-2,.ao-grid-3{grid-template-columns:minmax(0,1fr)}}
.ao-card,.ao-stat,.ao-callout{padding:1rem;border:1px solid #8884;border-radius:12px}
.ao-card>.ao-stat:only-child{padding:0;border:0}
.ao-stat-value{font-size:1.6em;font-weight:650}
.ao-callout,blockquote{background:#8582d510;border-left:3px solid #8582d5;padding:.75em 1em;margin-inline:0}
</style><body><script nonce="${nonce}" data-channel="${channel}">${liveAppFrame}</script></body>`;
}

const markdown = new MarkdownIt({ html: false });

export default function LiveAppPreview({
  content,
  format,
  title,
  theme,
  cursor,
  painted,
  onPaint,
}: {
  content: string;
  format: string;
  title: string;
  theme: ArtifactTheme;
  cursor?: ReactNode;
  painted: boolean;
  onPaint: (painted: boolean) => void;
}) {
  const page = useMemo(() => {
    const isMarkdown = format === "markdown" || (!format && !content.trimStart().startsWith("<"));
    const html = isMarkdown ? markdown.render(content) : content;
    return inspectHtml(html).previewNodes();
  }, [content, format]);

  // Once published, the streaming store drops the arguments. Keep the
  // painted DOM through this gap without retaining a second copy of the input.
  const showFrame = !!page || (painted && !content);
  const frame = useRef<HTMLIFrameElement>(null);
  const marker = useRef<HTMLSpanElement>(null);
  const [channel] = useState(() => clientUuid());
  const [source] = useState(() => frameDocument(channel));
  const [port, setPort] = useState<MessagePort | null>(null);

  useLayoutEffect(() => {
    if (!showFrame) {
      onPaint(false);
      return;
    }
    let current: MessagePort | undefined;
    function connect(e: MessageEvent<unknown>) {
      if (
        e.source !== frame.current?.contentWindow ||
        e.origin !== "null" ||
        e.data !== channel ||
        !e.ports[0]
      )
        return;
      current?.close();
      current = e.ports[0];
      current.onmessage = ({ data }: MessageEvent<unknown>) => {
        onPaint(true);
        const point = marker.current;
        if (!point) return;
        if (
          !Array.isArray(data) ||
          data.length !== 3 ||
          !Number.isFinite(data[0]) ||
          !Number.isFinite(data[1]) ||
          typeof data[2] !== "boolean"
        ) {
          point.hidden = true;
          return;
        }
        // Move only the cursor. Scrolling never re-renders the document.
        point.style.transform = `translate3d(${data[0]}px,${data[1]}px,0)`;
        point.toggleAttribute("data-end", data[2]);
        point.hidden = false;
      };
      setPort(current);
    }
    window.addEventListener("message", connect);
    return () => {
      window.removeEventListener("message", connect);
      current?.close();
    };
  }, [channel, onPaint, showFrame]);

  useLayoutEffect(() => {
    if (page) port?.postMessage(page);
  }, [port, page]);

  if (!showFrame) return <PreviewSkeleton live className="rounded-none" />;

  return (
    <>
      <iframe
        ref={frame}
        className="min-h-0 w-full flex-1 border-0 [background-color:Canvas]"
        style={{ colorScheme: theme }}
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        title={title}
        srcDoc={source}
      />
      {!painted && <PreviewSkeleton live className="rounded-none" />}
      {cursor && (
        <span
          ref={marker}
          hidden
          aria-hidden
          data-app-cursor
          className="group/cursor pointer-events-none absolute top-0 left-0 z-10 size-px motion-safe:transition-transform motion-safe:duration-150 motion-safe:ease-out motion-reduce:hidden"
        >
          {cursor}
        </span>
      )}
    </>
  );
}
