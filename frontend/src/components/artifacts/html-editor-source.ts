import { appFile, type AppFile } from "@/types/app-file";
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
  "address",
  "output",
  "summary",
  "abbr",
  "cite",
  "kbd",
  "samp",
  "data",
  "legend",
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
  "details",
  "fieldset",
  "picture",
  "menu",
  "dialog",
  "article",
  "search",
  "progress",
  "meter",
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
  "open",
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
  file?: AppFile;
  after: number;
  slide: number | null;
  style: string;
}

function attribute(text: string) {
  return escapeText(text).replaceAll('"', "&quot;");
}
export function htmlFile(file: AppFile): string {
  return (
    '<figure data-app-file="' +
    file.src +
    '" data-name="' +
    attribute(file.name) +
    '" data-mime="' +
    file.mime +
    '" data-size="' +
    file.size +
    '" data-display="' +
    file.display +
    '" data-width="' +
    file.width +
    '"></figure>'
  );
}

const shapes = new Set([
  "svg",
  "g",
  "path",
  "rect",
  "circle",
  "ellipse",
  "polygon",
  "polyline",
  "line",
  "text",
  "tspan",
]);
const shapeAttrs = new Set([
  "viewBox",
  "d",
  "points",
  "fill",
  "stroke",
  "stroke-width",
  "x",
  "y",
  "x1",
  "y1",
  "x2",
  "y2",
  "cx",
  "cy",
  "r",
  "rx",
  "ry",
  "transform",
  "text-anchor",
  "opacity",
  "font-size",
]);

// Only this fixed bridge can run. No script, URL, event handler or nonce from
// the App is copied. A private port carries offsets and validated media blobs.
const bridge = `
const {port1,port2}=new MessageChannel();
parent.postMessage(document.currentScript.dataset.channel,"*",[port2]);
document.currentScript.remove();
const blocks=new Map();
addEventListener("DOMContentLoaded",()=>{
 for (const element of document.querySelectorAll("[data-app-block]")){
   blocks.set(Number(element.dataset.appBlock),element);
 }
 port1.onmessage=({data})=>{
   if(data.preview){
     document.documentElement.dataset.preview="";
     document.querySelector("[data-selected]")?.removeAttribute("data-selected");
     return;
   }
   const element=blocks.get(data.offset);
   if(!element)return;
   if(data.blob){
     const media=document.createElement(data.kind);
     media.src=URL.createObjectURL(data.blob);
     if(data.kind!=="img"){media.controls=true;media.preload="metadata";}
     media.style.cssText="width:100%;max-height:60vh;object-fit:contain;display:block";
     element.prepend(media);
   }else{
     document.querySelector("[data-selected]")?.removeAttribute("data-selected");
     document.documentElement.removeAttribute("data-preview");
     element.dataset.selected="";
     element.scrollIntoView({block:"nearest"});
   }
 };
});
document.addEventListener("click",event=>{
 const block=event.target.closest("[data-app-block]");
 if(block && !document.documentElement.hasAttribute("data-preview"))port1.postMessage(Number(block.dataset.appBlock));
});
`;

// The live frame receives the filtered tree as data. No streamed string is
// interpolated into its bootstrap or interpreted as HTML a second time.
type PreviewNode =
  | string
  | {
      tag: string;
      svg: boolean;
      attrs: [string, string][];
      children: PreviewNode[];
    };

function previewNodes(page: Nodes.ParentNode): PreviewNode[] | null {
  let visible = false;
  function collect(parent: Nodes.ParentNode, inStyle = false): PreviewNode[] {
    const children: PreviewNode[] = [];
    for (const node of parent.childNodes) {
      if (tree.isTextNode(node)) {
        if (!inStyle && node.value.trim()) visible = true;
        children.push(node.value);
      } else if (tree.isElementNode(node)) {
        const tag = node.tagName;
        if (tag === "html" || tag === "head" || tag === "body") {
          for (const child of collect(node)) children.push(child);
          continue;
        }
        if (tag === "img" || tag === "svg" || tag === "hr") visible = true;
        children.push({
          // HTML parsing accepts names that createElement would reject.
          tag: /^[a-z][a-z0-9._-]*$/i.test(tag) ? tag : "div",
          svg: node.namespaceURI === html.NS.SVG,
          attrs: node.attrs.map(({ name, value }) => [name, value]),
          children: collect(node, tag === "style"),
        });
      }
    }
    return children;
  }
  const nodes = collect(page);
  return visible ? nodes : null;
}

/** Only the disposable preview is serialized. Source edits use the original offsets. */
export function inspectHtml(source: string) {
  const page = parse(source, { sourceCodeLocationInfo: true });
  const blocks: Block[] = [];
  const slides: number[] = [];
  let bodyEnd = source.length;
  let mainEnd: number | undefined;
  function visit(parent: Nodes.ParentNode, depth: number, current: number | null) {
    // Limit nesting before parse5's recursive serializer sees user-authored markup.
    parent.childNodes = parent.childNodes.filter((node) => {
      if (tree.isTextNode(node)) return true;
      if (!tree.isElementNode(node) || depth >= 128) return false;
      const tag = node.tagName;
      const shape = node.namespaceURI === html.NS.SVG && shapes.has(tag);
      const custom = node.namespaceURI === html.NS.HTML && tag.includes("-");
      if (
        !shape &&
        (node.namespaceURI !== html.NS.HTML || (!custom && !editable.has(tag) && !layout.has(tag)))
      )
        return false;
      const start = node.sourceCodeLocation?.startTag;
      const end = node.sourceCodeLocation?.endTag?.startOffset;
      const after = node.sourceCodeLocation?.endTag?.endOffset;
      if (tag === "body" && end !== undefined) bodyEnd = end;
      if (tag === "main" && end !== undefined) mainEnd = end;
      const child = node.childNodes[0];
      const attr = (name: string) => node.attrs.find((a) => a.name === name)?.value;
      let slide = current;
      if (
        current === null &&
        end !== undefined &&
        (attr("data-slide") !== undefined ||
          attr("aria-roledescription") === "slide" ||
          attr("class")?.split(/\s+/).includes("slide"))
      ) {
        slide = slides.push(end) - 1;
        node.attrs = node.attrs.filter((a) => a.name !== "hidden");
      }
      const file =
        tag === "figure" && attr("data-app-file")
          ? appFile.safeParse({
              src: attr("data-app-file"),
              name: attr("data-name"),
              mime: attr("data-mime"),
              size: Number(attr("data-size")),
              display: attr("data-display"),
              width: Number(attr("data-width") ?? 100),
            }).data
          : undefined;
      node.attrs = node.attrs.filter(
        ({ name, value }) =>
          (shape && shapeAttrs.has(name)) ||
          presentation.has(name) ||
          (tag === "img" &&
            name === "src" &&
            /^data:image\/(?:png|jpeg|gif|webp|avif);base64,/i.test(value)),
      );
      if (slide !== null && current === null)
        node.attrs.push({ name: "data-frame-slide", value: String(slide) });
      if (
        file &&
        start &&
        end !== undefined &&
        after !== undefined &&
        !source.slice(start.endOffset, end).trim()
      ) {
        blocks.push({ tag, start, end, after, file, style: "", text: file.name, slide });
        node.attrs.push(
          { name: "data-app-block", value: String(start.startOffset) },
          { name: "data-frame-file", value: file.display },
        );
        node.attrs.push({ name: "data-file-width", value: String(file.width) });
        tree.insertText(node, file.name);
        return true;
      }
      // Never replace nested markup or tokens ignored by the HTML parser.
      if (
        (editable.has(tag) || custom) &&
        after !== undefined &&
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
          after,
          slide,
          style: node.attrs.find((a) => a.name === "style")?.value ?? "",
        });
        node.attrs.push({ name: "data-app-block", value: String(start.startOffset) });
      }
      visit(node, depth + 1, slide);
      return true;
    });
  }
  visit(page, 0, null);
  function preview(activeSlide: number, nonce: string, channel: string) {
    const policy =
      `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; media-src blob:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; script-src 'nonce-` +
      nonce +
      `'">`;
    const css =
      `<style>
      :where(:root){color-scheme:light dark}
      html:not([data-preview]) [data-app-block]{cursor:pointer}
      html:not([data-preview]) [data-app-block]:hover,[data-selected]{outline:2px solid #8388fc;outline-offset:3px;border-radius:4px}
      [data-frame-file]{margin:12px auto;font:500 14px/1.5 system-ui;overflow-wrap:anywhere}
      [data-frame-file=card]{padding:16px;border:1px solid #8886;border-radius:12px}
      [data-frame-file=link]{text-decoration:underline}
      [data-file-width="25"]{width:25%}[data-file-width="50"]{width:50%}[data-file-width="75"]{width:75%}
      [data-frame-slide]:not([data-frame-slide="` +
      activeSlide +
      `"]){display:none!important}
      [data-frame-slide="` +
      activeSlide +
      `"]{visibility:visible!important;opacity:1!important;display:revert!important}
    </style>`;
    return (
      policy +
      css +
      '<script nonce="' +
      nonce +
      '" data-channel="' +
      channel +
      '">' +
      bridge +
      "</script>" +
      serialize(page)
    );
  }
  function insertion(active: Block | undefined, index: number) {
    if (
      active &&
      ["h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "figure", "blockquote"].includes(active.tag)
    )
      return active.after;
    return slides[index] ?? mainEnd ?? bodyEnd;
  }
  return { blocks, preview, slides, insertion, previewNodes: () => previewNodes(page) };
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
