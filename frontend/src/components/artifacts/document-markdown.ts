import { parseAppFile, type AppFile } from "@/types/app-file";
import MarkdownIt, { type Token } from "markdown-it";
import {
  MarkdownParser,
  MarkdownSerializer,
  defaultMarkdownParser,
  defaultMarkdownSerializer,
  schema as commonmark,
} from "prosemirror-markdown";
import { Schema, type Node as DocNode, type NodeSpec } from "prosemirror-model";
import { z } from "zod";

import type { VisualPreview } from "@/lib/visuals-api";

const preview = z.object({
  title: z.string(),
  kind: z.enum(["html", "svg", "mermaid"]),
  content: z.string(),
});

function readSnapshot(json: string): VisualPreview | null {
  try {
    return preview.safeParse(JSON.parse(json)).data ?? null;
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}

const cell: NodeSpec = {
  content: "inline*",
  isolating: true,
  attrs: { align: { default: "" } },
  parseDOM: [{ tag: "td" }, { tag: "th" }],
  toDOM(node) {
    return ["td", { align: node.attrs.align }, 0];
  },
};

// Arbitrary app Markdown is untrusted. External images and links remain inert
// in the signed-in editor. The original targets survive a round trip.
const nodes = commonmark.spec.nodes
  .update("image", {
    ...commonmark.nodes.image.spec,
    toDOM(node) {
      return ["span", { class: "text-muted-foreground" }, node.attrs.alt || "▧"];
    },
  })
  .append({
    table: {
      group: "block",
      content: "row+",
      isolating: true,
      parseDOM: [{ tag: "table" }],
      toDOM: () => ["table", ["tbody", 0]],
    },
    row: { content: "cell+", parseDOM: [{ tag: "tr" }], toDOM: () => ["tr", 0] },
    cell,
    attachment: {
      group: "block",
      atom: true,
      attrs: { snapshot: {} },
      toDOM: () => ["figure"],
    },
    visual: {
      group: "block",
      atom: true,
      attrs: { snapshot: {} },
      toDOM: () => ["figure"],
    },
  });
const marks = commonmark.spec.marks.update("link", {
  ...commonmark.marks.link.spec,
  parseDOM: [],
  toDOM() {
    return ["span", { class: "underline" }, 0];
  },
});

// OrderedMap keys describe its methods, so carry the CommonMark names explicitly.
type BaseNames =
  typeof commonmark extends Schema<infer N, infer M> ? { nodes: N; marks: M } : never;
export const documentSchema = new Schema<
  BaseNames["nodes"] | "table" | "row" | "cell" | "visual" | "attachment",
  BaseNames["marks"]
>({ nodes, marks });

const dialect = MarkdownIt("commonmark", { html: false, linkify: false }).enable("table");
dialect.core.ruler.after("block", "visual_fences", (state) => {
  for (const token of state.tokens) {
    if (
      token.type === "fence" &&
      token.info.trim() === "agenticos-file" &&
      parseAppFile(token.content)
    ) {
      token.type = "attachment";
    } else if (
      token.type === "fence" &&
      token.info.trim() === "agenticos-visual" &&
      readSnapshot(token.content)
    ) {
      token.type = "visual";
    }
  }
});

const cellToken = {
  block: "cell",
  getAttrs: (token: Token) => ({
    align: String(token.attrGet("style") ?? "").split(":")[1] ?? "",
  }),
};

const parser = new MarkdownParser(documentSchema, dialect, {
  ...defaultMarkdownParser.tokens,
  table: { block: "table" },
  thead: { ignore: true },
  tbody: { ignore: true },
  tr: { block: "row" },
  th: cellToken,
  td: cellToken,
  attachment: { node: "attachment", getAttrs: (token) => ({ snapshot: token.content.trim() }) },
  visual: { node: "visual", getAttrs: (token) => ({ snapshot: token.content.trim() }) },
});

// Tables split on pipes before parsing inline Markdown. Escape the completed
// cell once, including code spans and link titles that bypass text escaping.
const cellSerializer = new MarkdownSerializer(
  {
    ...defaultMarkdownSerializer.nodes,
    cell: (state, node) => state.renderInline(node),
  },
  defaultMarkdownSerializer.marks,
  { escapeExtraCharacters: /&/g },
);

const serializer = new MarkdownSerializer(
  {
    ...defaultMarkdownSerializer.nodes,
    table(state, node) {
      node.forEach((row, _, index) => {
        state.write("| ");
        row.forEach((column) => {
          const cell = documentSchema.nodes.row.create(null, column);
          state.write(cellSerializer.serialize(cell).replaceAll("|", "\\|"));
          state.write(" | ");
        });
        state.ensureNewLine();
        if (index === 0) {
          state.write("|");
          row.forEach((column) => {
            const align: unknown = column.attrs.align;
            state.write(
              align === "right"
                ? "---:|"
                : align === "center"
                  ? ":---:|"
                  : align === "left"
                    ? ":---|"
                    : "---|",
            );
          });
          state.ensureNewLine();
        }
      });
      state.closeBlock(node);
    },
    attachment(state, node) {
      state.write("~~~agenticos-file\n");
      state.text(node.attrs.snapshot, false);
      state.write("\n~~~");
      state.closeBlock(node);
    },
    visual(state, node) {
      state.write("~~~agenticos-visual\n");
      state.text(node.attrs.snapshot, false);
      state.write("\n~~~");
      state.closeBlock(node);
    },
  },
  defaultMarkdownSerializer.marks,
  // Preserve literal character references when the edited document is parsed again.
  { escapeExtraCharacters: /[|&]/g },
);

export function parseDocument(text: string): DocNode {
  return parser.parse(text);
}

export function asMarkdown(doc: DocNode): string {
  return serializer.serialize(doc);
}

/** A replacement is applied to source. Never offer an anchor made from rendered text alone. */
export function quoteMarkdown(doc: DocNode, source: string, from: number, to: number): string {
  const part = doc.cut(from, to);
  if (!part.textContent || part.textContent.length > 8000) return "";
  const serialized = asMarkdown(part);
  if (serialized.length <= 8000 && source.includes(serialized)) return serialized;
  // Partial words within one mark do not include the mark's delimiters in source.
  const start = doc.resolve(from);
  if (
    start.sameParent(doc.resolve(to)) &&
    start.parent.childCount === 1 &&
    start.parent.firstChild?.isText &&
    source.includes(part.textContent)
  )
    return part.textContent;
  return "";
}

export function visualNode(visual: VisualPreview): DocNode {
  return documentSchema.node("visual", { snapshot: JSON.stringify(visual) });
}

export function snapshotOf(node: DocNode): VisualPreview {
  return preview.parse(JSON.parse(node.attrs.snapshot));
}

export function attachmentNode(file: AppFile): DocNode {
  return documentSchema.node("attachment", { snapshot: JSON.stringify(file) });
}
