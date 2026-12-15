/** A fenced block includes the opening line while the closing fence is still being typed. */
export function* codeBlocks(text: string) {
  for (const match of text.matchAll(
    /^ {0,3}```([^\n`]*)\n([\s\S]*?)(?:^ {0,3}```[ \t]*$|(?![\s\S]))/gm,
  )) {
    yield {
      start: match.index,
      end: match.index + match[0].length,
      contentStart: match.index + match[0].indexOf("\n") + 1,
      language: match[1]!
        .trim()
        .replace(/\s[\s\S]*$/, "")
        .toLowerCase(),
      code: match[2]!,
    };
  }
}

/** Plain Markdown edits. A null result leaves the key to the browser or the usual newline. */
export function listEdit(
  value: string,
  caret: number,
  key: string,
  shift: boolean,
): { text: string; caret: number } | null {
  const start = value.slice(0, caret).lastIndexOf("\n") + 1;
  const next = value.indexOf("\n", caret);
  const end = next < 0 ? value.length : next;
  const line = value.slice(start, end);
  const marker = /^([ \t]*)([-*]|(\d{1,9})\.)[ \t]+/.exec(line);
  if (!marker) return null;
  for (const block of codeBlocks(value)) {
    if (start >= block.start && start < block.end) return null;
  }
  const [, indent, bullet, number] = marker;
  if (key === "Tab") {
    const remove = shift ? (/^(?:\t| {1,2})/.exec(indent!)?.[0].length ?? 0) : 0;
    const add = shift ? "" : "  ";
    return {
      text: value.slice(0, start) + add + value.slice(start + remove),
      caret: Math.max(start, caret + add.length - remove),
    };
  }
  if (line.length === marker[0].length && caret === end) {
    return { text: value.slice(0, start) + value.slice(end), caret: start };
  }
  if (key !== "Enter" || caret < start + marker[0].length) return null;
  const prefix = "\n" + indent + (number ? `${Number(number) + 1}.` : bullet) + " ";
  return {
    text: value.slice(0, caret) + prefix + value.slice(caret),
    caret: caret + prefix.length,
  };
}
