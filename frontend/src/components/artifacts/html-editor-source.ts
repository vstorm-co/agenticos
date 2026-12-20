import { parse as parseCss, type DeclarationPlain } from "css-tree";
import {
  defaultTreeAdapter as tree,
  html,
  parse,
  serialize,
  type DefaultTreeAdapterTypes as Nodes,
  type Token,
} from "parse5";

const editable = new Set([
  "h1",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "p",
  "li",
  "td",
  "th",
  "caption",
  "figcaption",
  "blockquote",
  "dt",
  "dd",
  "div",
  "span",
  "a",
  "label",
  "button",
  "strong",
  "em",
  "b",
  "i",
  "small",
  "time",
]);
const layout = new Set([
  "html",
  "head",
  "style",
  "body",
  "main",
  "article",
  "aside",
  "section",
  "nav",
  "header",
  "footer",
  "ul",
  "ol",
  "dl",
  "figure",
  "table",
  "thead",
  "tbody",
  "tfoot",
  "tr",
  "colgroup",
  "col",
  "br",
  "hr",
  "img",
  "form",
  "input",
  "pre",
  "code",
  "sub",
  "sup",
  "mark",
  "del",
  "ins",
  "u",
]);
const presentation = new Set([
  "class",
  "id",
  "style",
  "dir",
  "lang",
  "hidden",
  "alt",
  "width",
  "height",
  "colspan",
  "rowspan",
]);

interface Block {
  tag: string;
  start: Token.LocationWithAttributes;
  end: number;
  text: string;
  style: string;
}

const policy = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">`;

/** Only the disposable preview is serialized. Source edits use the original offsets. */
export function inspectHtml(source: string) {
  const page = parse(source, { sourceCodeLocationInfo: true });
  const blocks: Block[] = [];
  function visit(parent: Nodes.ParentNode, depth: number) {
    // Limit nesting before parse5's recursive serializer sees user-authored markup.
    parent.childNodes = parent.childNodes.filter((node) => {
      if (tree.isTextNode(node)) return true;
      if (!tree.isElementNode(node) || depth >= 128 || node.namespaceURI !== html.NS.HTML)
        return false;
      const tag = node.tagName;
      if (!editable.has(tag) && !layout.has(tag)) return false;
      const start = node.sourceCodeLocation?.startTag;
      const end = node.sourceCodeLocation?.endTag?.startOffset;
      const child = node.childNodes[0];
      node.attrs = node.attrs.filter(
        ({ name, value }) =>
          presentation.has(name) ||
          (tag === "img" &&
            name === "src" &&
            /^data:image\/(?:png|jpeg|gif|webp|avif);base64,/i.test(value)),
      );
      // Never replace nested markup or tokens ignored by the HTML parser.
      if (
        editable.has(tag) &&
        start &&
        end !== undefined &&
        end >= start.endOffset &&
        node.childNodes.length <= 1 &&
        (!child || tree.isTextNode(child)) &&
        !source.slice(start.endOffset, end).includes("<")
      ) {
        blocks.push({
          tag,
          start,
          end,
          text: child?.value ?? "",
          style: node.attrs.find((a) => a.name === "style")?.value ?? "",
        });
        node.attrs.push({ name: "data-app-block", value: String(start.startOffset) });
      }
      visit(node, depth + 1);
      return true;
    });
  }
  visit(page, 0);
  const markup = serialize(page);
  function preview(active: Block | undefined): string {
    const highlight = active
      ? `<style>[data-app-block="${active.start.startOffset}"]{outline:2px dashed currentColor;outline-offset:3px}</style>`
      : "";
    return policy + highlight + markup;
  }
  return { blocks, preview };
}

function escapeText(text: string): string {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

export function replaceText(source: string, block: Block, text: string): string {
  return source.slice(0, block.start.endOffset) + escapeText(text) + source.slice(block.end);
}

type Formatting = "color" | "font-size";

/** CSS may contain quoted semicolons and duplicate declarations with different priority. */
export function inlineFormat(source: string, block: Block) {
  const { style, start, tag } = block;
  const ast = parseCss(style, {
    context: "declarationList",
    positions: true,
    parseValue: false,
    list: false,
  });
  const declarations = new Map<Formatting, DeclarationPlain>();
  if (ast.type === "DeclarationList") {
    for (const node of ast.children) {
      if (node.type !== "Declaration") continue;
      const key = node.property.toLowerCase();
      if (
        (key === "color" || key === "font-size") &&
        (node.important || !declarations.get(key)?.important)
      )
        declarations.set(key, node);
    }
  }
  function read(key: Formatting) {
    const loc = declarations.get(key)?.value.loc;
    return loc ? style.slice(loc.start.offset, loc.end.offset).trim() : "";
  }
  function set(key: Formatting, value: string): string {
    const loc = declarations.get(key)?.value.loc;
    const css = loc
      ? style.slice(0, loc.start.offset) + value + style.slice(loc.end.offset)
      : style + (style && !style.trimEnd().endsWith(";") ? ";" : "") + key + ":" + value;
    const position = start.attrs?.style;
    const insertion = start.startOffset + 1 + tag.length;
    const attribute = 'style="' + escapeText(css).replaceAll('"', "&quot;") + '"';
    return position
      ? source.slice(0, position.startOffset) + attribute + source.slice(position.endOffset)
      : source.slice(0, insertion) + " " + attribute + source.slice(insertion);
  }
  const color = read("color").replace(/^#([a-f\d])([a-f\d])([a-f\d])$/i, "#$1$1$2$2$3$3");
  return {
    color: /^#[a-f\d]{6}$/i.test(color) ? color : "#000000",
    size: /^(\d+)px$/i.exec(read("font-size"))?.[1] ?? "",
    set,
  };
}
