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

export interface Block {
  /** Its place in the page, which editing its text or style never moves. */
  index: number;
  tag: string;
  /** The elements around it, the nearest last. */
  parents: readonly number[];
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
// the App is copied. A private port carries block numbers, their boxes, the text
// and inline style of the one being edited, and validated media blobs.
const bridge = `
const {port1,port2}=new MessageChannel();
parent.postMessage(document.currentScript.dataset.channel,"*",[port2]);
document.currentScript.remove();
const blocks=new Map();
let selected=null,watched=[],preview=false,due=false;
const box=index=>{
  const element=blocks.get(index);
  if(!element)return [];
  const {left,top,width,height}=element.getBoundingClientRect();
  return [[index,left,top,width,height]];
};
function report(){
  due=false;
  const style=selected===null?null:getComputedStyle(blocks.get(selected));
  port1.postMessage({
    selected,
    size:style?Math.round(parseFloat(style.fontSize)):0,
    color:style?style.color:"",
    boxes:[...new Set(selected===null?watched:[selected,...watched])].flatMap(box),
  });
}
function later(){if(!due){due=true;requestAnimationFrame(report);}}
function mark(index){
  document.querySelector("[data-selected]")?.removeAttribute("data-selected");
  selected=!preview&&blocks.has(index)?index:null;
  if(selected!==null)blocks.get(selected).dataset.selected="";
  report();
}
addEventListener("DOMContentLoaded",()=>{
 for (const element of document.querySelectorAll("[data-app-block]")){
   blocks.set(Number(element.dataset.appBlock),element);
   element.tabIndex=0;
 }
 port1.onmessage=({data})=>{
   if("preview" in data){
     preview=data.preview;
     document.documentElement.toggleAttribute("data-preview",preview);
     for(const element of blocks.values())element.tabIndex=preview?-1:0;
     if(preview)mark(null);
     return;
   }
   if("watch" in data){watched=data.watch;later();return;}
   if("select" in data){
     mark(data.select);
     blocks.get(selected)?.scrollIntoView({block:"nearest"});
     return;
   }
   const element=blocks.get(data.index);
   if(!element)return;
   if(data.blob){
     const media=document.createElement(data.kind);
     media.src=URL.createObjectURL(data.blob);
     if(data.kind!=="img"){media.controls=true;media.preload="metadata";}
     media.style.cssText="width:100%;max-height:60vh;object-fit:contain;display:block";
     element.prepend(media);
   }else{
     if(element.textContent!==data.text)element.textContent=data.text;
     element.setAttribute("style",data.style);
   }
   later();
 };
 addEventListener("resize",later);
 document.addEventListener("scroll",later,true);
});
const pick=event=>{
 if(preview)return;
 const block=event.target.closest("[data-app-block]");
 mark(block?Number(block.dataset.appBlock):null);
};
document.addEventListener("click",pick);
document.addEventListener("keydown",event=>{
 if(event.key==="Enter")pick(event);
 else if(event.key==="Escape"&&!preview)mark(null);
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

/** More than this around a block is a section of the page, not one card. */
const MOST_TOGETHER = 6;

/** Only the disposable preview is serialized. Source edits use the original offsets. */
export function inspectHtml(source: string) {
  const page = parse(source, { sourceCodeLocationInfo: true });
  const blocks: Block[] = [];
  const slides: number[] = [];
  const inside: number[] = [];
  const add = (block: Omit<Block, "index" | "parents">, parents: readonly number[]) => {
    for (const parent of parents) inside[parent] = (inside[parent] ?? 0) + 1;
    return String(blocks.push({ ...block, index: blocks.length, parents }) - 1);
  };
  let bodyEnd = source.length;
  let mainEnd: number | undefined;
  function visit(
    parent: Nodes.ParentNode,
    depth: number,
    current: number | null,
    parents: readonly number[],
  ) {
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
        const place = add(
          { tag, start, end, after, file, style: "", text: file.name, slide },
          parents,
        );
        node.attrs.push(
          { name: "data-app-block", value: place },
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
        const place = add(
          {
            tag,
            start,
            end,
            text: child?.value ?? "",
            after,
            slide,
            style: node.attrs.find((a) => a.name === "style")?.value ?? "",
          },
          parents,
        );
        node.attrs.push({ name: "data-app-block", value: place });
      }
      // The page itself is not a card: what is in it belongs together only further in.
      const whole = tag === "html" || tag === "body" || tag === "main";
      visit(node, depth + 1, slide, whole ? [] : [...parents, inside.push(0) - 1]);
      return true;
    });
  }
  visit(page, 0, null, []);
  /** What is edited together with a block: the smallest card, row or list around it. */
  function group(block: Block): Block[] {
    const card = block.parents.findLast((parent) => {
      const size = inside[parent] ?? 0;
      return size > 1 && size <= MOST_TOGETHER;
    });
    return card === undefined ? [block] : blocks.filter((one) => one.parents.includes(card));
  }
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
  return { blocks, group, preview, slides, insertion, previewNodes: () => previewNodes(page) };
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
  /** Null takes the declaration out, back to what the page says on its own. */
  function set(key: Formatting, value: string | null): string {
    const declared = declarations.get(key);
    const loc = value === null ? declared?.loc : declared?.value.loc;
    if (value === null && !loc) return source;
    const css = loc
      ? style.slice(0, loc.start.offset) +
        (value ?? "") +
        (value === null
          ? style.slice(loc.end.offset).replace(/^\s*;\s*/, "")
          : style.slice(loc.end.offset))
      : style + (style && !style.trimEnd().endsWith(";") ? ";" : "") + key + ":" + value;
    const position = start.attrs?.style;
    // Nothing left of our own: the page is again as it was written.
    if (position && !css.trim())
      return source.slice(0, position.startOffset).trimEnd() + source.slice(position.endOffset);
    const insertion = start.startOffset + 1 + tag.length;
    const attribute = 'style="' + escapeText(css).replaceAll('"', "&quot;") + '"';
    return position
      ? source.slice(0, position.startOffset) + attribute + source.slice(position.endOffset)
      : source.slice(0, insertion) + " " + attribute + source.slice(insertion);
  }
  return { set };
}

/** The page's own colours, the most used first: what a swatch offers. */
export function pageColours(source: string, most: number): string[] {
  const counts = new Map<string, number>();
  for (const [, , hex = ""] of source.matchAll(
    /(color|background|fill)[^;:{}]*:\s*#([a-f\d]{6}|[a-f\d]{3})\b/gi,
  )) {
    const full = "#" + (hex.length === 3 ? hex.replace(/./g, "$&$&") : hex).toLowerCase();
    counts.set(full, (counts.get(full) ?? 0) + 1);
  }
  return [...counts]
    .sort((a, b) => b[1] - a[1])
    .slice(0, most)
    .map(([hex]) => hex);
}
