import { highlighter } from "../files/code-highlight";
import { codeBlocks } from "./composer-markdown";

type Token = ReturnType<Awaited<ReturnType<typeof highlighter>>["highlight"]>["children"][number];

/** Paint over plain text. Wrapping tokens in spans breaks browser editing and selection offsets. */
export function highlightComposer(root: HTMLElement) {
  if (!globalThis.CSS?.highlights) return;
  // Chromium can put characters typed after Shift+Enter in a sibling of
  // the opening fence. Merge adjacent text nodes while keeping live ranges.
  if (root.textContent?.includes("```")) root.normalize();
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
    if (!(node instanceof Text) || node.length > 20_000 || !node.data.includes("```")) continue;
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
