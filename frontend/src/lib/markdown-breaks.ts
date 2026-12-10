/**
 * Line breaks written as `<br>`, the one piece of HTML a Markdown table cell
 * needs: a cell is one line of the table's source, so a document parser marks
 * where a cell's own lines break with `<br>`, as GitHub reads it.
 *
 * The renderer shows any other HTML as the text it is, so this turns a `<br>`
 * alone, and nothing else, into a Markdown line break.
 */

interface MdNode {
  type: string;
  value?: string;
  children?: MdNode[];
}

const BREAK = /^<br\s*\/?>$/i;

function breaks(node: MdNode): void {
  if (!node.children) return;
  node.children = node.children.map((child) =>
    child.type === "html" && BREAK.test(child.value ?? "") ? { type: "break" } : child,
  );
  node.children.forEach(breaks);
}

export function remarkBreakTags() {
  return breaks;
}
