"use client";

import { useMemo } from "react";
import MarkdownIt from "markdown-it";
import { inspectHtml } from "@/components/artifacts/html-editor-source";

// Treat every prefix as untrusted. Only the published viewer gets the App
// runtime. A partial script, binding or external asset must never run here.
const prefix = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<style>
*{box-sizing:border-box}
body{margin:0;padding:clamp(16px,5vw,40px);font:16px/1.6 system-ui;color:#20232b;overflow-wrap:anywhere}
h1,h2,h3{line-height:1.2;letter-spacing:-.03em}h1{font-size:clamp(1.65rem,6vw,2.4rem)}
h1:first-child{margin-top:0}img,svg{max-width:100%;height:auto}pre{white-space:pre-wrap}
table{width:100%;border-collapse:collapse;font-size:.9em}td,th{padding:.5rem;border-bottom:1px solid #8884}
.ao-eyebrow,.ao-meta,.ao-muted,.ao-note,.ao-stat-label{color:#686c79;font-size:.85em}
.ao-eyebrow{letter-spacing:.08em;text-transform:uppercase;font-weight:600}
.ao-section,section[data-slide]{margin-block:1.5rem}
.ao-grid-2,.ao-grid-3{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:12px}
.ao-card,.ao-stat,.ao-callout{padding:1rem;border:1px solid #8884;border-radius:12px}
.ao-stat-value{font-size:1.6em;font-weight:650}
.ao-callout,blockquote{background:#8582d510;border-left:3px solid #8582d5;padding:.75em 1em;margin-inline:0}
</style>`;
const markdown = new MarkdownIt({ html: false });

export default function LiveAppPreview({
  content,
  format,
  title,
}: {
  content: string;
  format: string;
  title: string;
}) {
  const page = useMemo(() => {
    const isMarkdown = format === "markdown" || (!format && !content.trimStart().startsWith("<"));
    const html = isMarkdown ? markdown.render(content) : content;
    return prefix + inspectHtml(html).markup;
  }, [content, format]);
  return (
    <iframe
      className="min-h-0 w-full flex-1 border-0 bg-white"
      sandbox=""
      referrerPolicy="no-referrer"
      title={title}
      srcDoc={page}
    />
  );
}
