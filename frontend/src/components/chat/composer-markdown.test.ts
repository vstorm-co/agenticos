import { describe, expect, it } from "vitest";

import { codeBlocks, listEdit } from "./composer-markdown";

describe("fenced Markdown drafts", () => {
  it.each(["~~~", "~~~~~", "```", "````", "``````"])(
    "preserves literal edits inside %s",
    (fence) => {
      for (const [line, key] of [
        ["- first", "Enter"],
        ["- ", "Backspace"],
        ["1. example", "Tab"],
      ] as const) {
        const draft = `${fence}yaml\n${line}`;
        expect(listEdit(draft, draft.length, key, key === "Enter")).toBeNull();
        expect(listEdit(draft + "\n" + fence, draft.length, key, key === "Enter")).toBeNull();
      }
    },
  );

  it("only closes with the same marker at least as long and no trailing info", () => {
    const code = "```\n~~~~~\n````extra\n    ````\n- first\n";
    const draft = "   ````MD title\n" + code + "  ````` \t\n- outside";
    const caret = draft.indexOf("first") + "first".length;
    expect([...codeBlocks(draft)]).toEqual([expect.objectContaining({ language: "md", code })]);
    expect(listEdit(draft, caret, "Enter", true)).toBeNull();
    expect(listEdit(draft, draft.length, "Enter", true)?.text).toBe(draft + "\n- ");
  });

  it("ignores invalid openings and tracks adjacent blocks with CRLF line breaks", () => {
    const text = "    ~~~\n```in`valid\n~~~JS `tag`\r\n1\r\n~~~\r\n```\n2\n```";
    expect([...codeBlocks(text)].map(({ language, code }) => [language, code])).toEqual([
      ["js", "1\r\n"],
      ["", "2\n"],
    ]);
  });
});
