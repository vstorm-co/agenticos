import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import { unified } from "unified";

/** A top-level piece of a document, and where it starts in it. */
export interface MarkdownBlock {
  start: number;
  text: string;
}

const parser = unified()
  .use(remarkParse)
  .use(remarkGfm)
  .use(remarkMath, { singleDollarTextMath: false });

/**
 * A definition, `[1]: https://...` or `[^1]: ...`, serves references anywhere in
 * the document, so a document with one is only ever rendered whole.
 */
const DEFINITION = /^(?:[ \t>]|[-+*][ \t]|\d+[.)][ \t])*\[[^\]\n]+\]:/m;

/**
 * Split a growing answer into its top-level blocks, so a renderer can keep the
 * finished ones and draw only the last again.
 *
 * Markdown is read from the top down: once another block has started, nothing
 * written later changes the one before it. So every block but the last is final,
 * and each call parses from the last one on rather than from the beginning.
 */
export function createBlockSplitter(): (content: string) => readonly MarkdownBlock[] {
  let source = "";
  let blocks: readonly MarkdownBlock[] = [];

  return (content) => {
    if (content === source) return blocks;
    const settled = content.startsWith(source) ? blocks.slice(0, -1) : [];
    const from = settled.length > 0 ? blocks[settled.length]!.start : 0;
    source = content;
    if (DEFINITION.test(content)) {
      blocks = [{ start: 0, text: content }];
      return blocks;
    }
    const tail = content.slice(from);
    const starts = parser.parse(tail).children.map((node, index) =>
      // The first keeps the blank lines above it, and every later one starts at its
      // line rather than its text, because an indent is what makes some blocks code.
      index === 0 ? 0 : tail.lastIndexOf("\n", node.position!.start.offset! - 1) + 1,
    );
    blocks = [
      ...settled,
      ...starts.map((start, index) => ({
        start: from + start,
        text: tail.slice(start, starts[index + 1]),
      })),
    ];
    return blocks;
  };
}

interface Positioned {
  position?: { start: { offset?: number }; end: { offset?: number } };
  children?: Positioned[];
}

function shift(node: Positioned, by: number): void {
  if (node.position?.start.offset !== undefined) node.position.start.offset += by;
  if (node.position?.end.offset !== undefined) node.position.end.offset += by;
  node.children?.forEach((child) => shift(child, by));
}

/** Report positions in the document a block was cut from, not in the block. */
export function rehypeBlockOffset(start: number) {
  return (tree: Positioned) => shift(tree, start);
}
