import { highlighter } from "../files/code-highlight";
import { codeBlocks } from "./composer-markdown";

type Token = ReturnType<Awaited<ReturnType<typeof highlighter>>["highlight"]>["children"][number];

/** Paint over plain text. Wrapping tokens in spans breaks browser editing and selection offsets. */
export function highlightComposer(root: HTMLElement) {
  if (!globalThis.CSS?.highlights) return;
  // Chromium can put characters typed after Shift+Enter in a sibling of
  // the opening fence. Merge adjacent text nodes while keeping live ranges.
  if (!/`{3}|~{3}/.test(root.textContent)) return;
  root.normalize();
  const painted: [string, Range][] = [];
  let active = true;
  function paint(node: Text, start: number, length: number, token: string) {
    const name = "composer-" + token;
    const range = new Range();
    range.setStart(node, start);
    range.setEnd(node, start + length);
    if (!CSS.highlights.has(name)) CSS.highlights.set(name, new Highlight());
    CSS.highlights.get(name)?.add(range);
    painted.push([name, range]);
  }

  for (const node of root.childNodes) {
    if (!(node instanceof Text) || node.length > 20_000) continue;
    const target = node;
    const source = node.data;
    for (const block of codeBlocks(source)) {
      paint(node, block.start, block.contentStart - block.start, "fence");
      const end = block.contentStart + block.code.length;
      if (end < block.end) paint(node, end, block.end - end, "fence");
      if (!block.language || !block.code) continue;
      void highlighter().then((grammar) => {
        if (!active || node.data !== source || !grammar.registered(block.language)) return;
        let cursor = block.contentStart;
        function visit(tokens: readonly Token[], parent?: string) {
          for (const token of tokens) {
            if (token.type === "element") {
              const classes = token.properties.className;
              visit(token.children, Array.isArray(classes) ? String(classes[0]) : parent);
            } else if (token.type === "text") {
              if (parent) paint(target, cursor, token.value.length, parent);
              cursor += token.value.length;
            }
          }
        }
        visit(grammar.highlight(block.language, block.code).children);
      });
    }
  }
  return () => {
    active = false;
    for (const [name, range] of painted) {
      const group = CSS.highlights.get(name);
      group?.delete(range);
      if (!group?.size) CSS.highlights.delete(name);
    }
  };
}

/** A short wave over the recognised words. Highlight ranges leave caret,
 * the user's undo stack and the plain text consumed by Send untouched. */
export function highlightDictation(root: HTMLElement, from: number, to: number, limit: number) {
  if (!globalThis.CSS?.highlights || typeof Highlight === "undefined") return;
  // Skip decorated drafts: an address chip has different displayed offsets.
  if (Array.from(root.childNodes).some((child) => !(child instanceof Text))) return;
  const ranges: Range[] = [];
  let base = 0;
  for (const child of root.childNodes) {
    if (!(child instanceof Text)) continue;
    const start = Math.max(0, from - base);
    const end = Math.min(child.length, to - base);
    if (end > start) {
      for (const hit of child.data.slice(start, end).matchAll(/\S+/g)) {
        const range = new Range();
        range.setStart(child, start + hit.index);
        range.setEnd(child, start + hit.index + hit[0].length);
        ranges.push(range);
        if (ranges.length > limit) ranges.shift();
      }
    }
    base += child.length;
  }
  if (!ranges.length) return;
  const name = "composer-transcript";
  const mark = CSS.highlights.get(name) ?? new Highlight();
  CSS.highlights.set(name, mark);
  const timers = ranges.map((range, index) => {
    mark.add(range);
    return window.setTimeout(() => mark.delete(range), 90 + index * 44);
  });
  return () => {
    timers.forEach((id) => window.clearTimeout(id));
    ranges.forEach((range) => mark.delete(range));
    if (!mark.size) CSS.highlights.delete(name);
  };
}
