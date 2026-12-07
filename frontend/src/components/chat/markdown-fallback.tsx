import { Fragment, type ReactNode } from "react";
import { markdownLines, type MdLine, type MdPiece } from "@/lib/markdown-tokens";

/** A piece as text, with its markers left out. */
function piece({ text, style }: MdPiece, key: number, showLinkDestinations: boolean): ReactNode {
  if (style === "marker") return null;
  if (style === "url")
    return showLinkDestinations ? (
      <Fragment key={key}>
        {" ("}
        <bdi>{text}</bdi>
        {")"}
      </Fragment>
    ) : null;
  if (style === "strong") return <strong key={key}>{text}</strong>;
  if (style === "code")
    return (
      <code key={key} className="bg-foreground/8 rounded px-1 font-mono text-[0.85em]">
        {text}
      </code>
    );
  return <Fragment key={key}>{text}</Fragment>;
}

function line(row: MdLine, key: number, showLinkDestinations: boolean): ReactNode {
  const render = (part: MdPiece, index: number) => piece(part, index, showLinkDestinations);
  switch (row.kind) {
    case "fence":
      return null;
    case "rule":
      return <hr key={key} className="border-foreground/10 my-3" />;
    case "code":
      return (
        <pre key={key} className="overflow-x-hidden font-mono text-[12.5px] whitespace-pre">
          {row.pieces[0]?.text || " "}
        </pre>
      );
    case "table": {
      const cells = row.pieces.filter((part) => part.style !== "marker");
      if (cells.every((part) => part.text.trim() === "")) return null;
      return (
        <p key={key} className="flex gap-6">
          {cells.map(render)}
        </p>
      );
    }
    case "heading":
      return (
        <p key={key} className="mt-3 mb-1 font-semibold first:mt-0">
          {row.pieces.map(render)}
        </p>
      );
    case "list": {
      const marker = row.pieces[0]?.text.trim() ?? "";
      return (
        <p key={key} className="pl-5 -indent-3.5">
          {/^\d/.test(marker) ? `${marker} ` : "• "}
          {row.pieces.slice(1).map(render)}
        </p>
      );
    }
    default:
      return row.pieces.length === 0 || row.pieces.every((part) => part.text.trim() === "") ? (
        <div key={key} className="h-3" aria-hidden />
      ) : (
        <p key={key}>{row.pieces.map(render)}</p>
      );
  }
}

/**
 * The answer as text while the markdown renderer loads: the same words, with
 * the syntax left out. Shown raw, a reloaded answer flashed `###` headings and
 * `| --- |` rows for as long as the renderer took to arrive.
 */
export function MarkdownFallbackText({
  content,
  showLinkDestinations = false,
}: {
  content: string;
  showLinkDestinations?: boolean;
}) {
  return (
    <div className="leading-relaxed break-words">
      {markdownLines(content).map((row, index) => line(row, index, showLinkDestinations))}
    </div>
  );
}
