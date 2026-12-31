import { describe, expect, it } from "vitest";

import { createBlockSplitter, rehypeBlockOffset } from "./markdown-blocks";

const split = (content: string) => createBlockSplitter()(content);

const ANSWER = [
  "Intro with **bold**.",
  "",
  "- one",
  "",
  "  still one",
  "- two",
  "",
  "```python",
  "a = 1",
  "",
  "b = 2",
  "```",
  "",
  "| a | b |",
  "|---|---|",
  "| 1 | 2 |",
  "",
  "    indented code",
  "",
  "$$",
  "x",
  "",
  "y",
  "$$",
  "Last line",
].join("\n");

describe("createBlockSplitter", () => {
  it("cuts between top-level blocks and loses nothing", () => {
    const blocks = split(ANSWER);

    expect(blocks.map((block) => block.text.trim().split("\n")[0])).toEqual([
      "Intro with **bold**.",
      "- one",
      "```python",
      "| a | b |",
      "indented code",
      "$$",
      "Last line",
    ]);
    expect(blocks.map((block) => block.text).join("")).toBe(ANSWER);
    expect(blocks.every((block) => ANSWER.startsWith(block.text, block.start))).toBe(true);
    expect(blocks[4]!.text.startsWith("    ")).toBe(true);
  });

  it("splits an answer the same way however it arrives", () => {
    const streamed = createBlockSplitter();
    for (let end = 1; end <= ANSWER.length; end++) {
      expect(streamed(ANSWER.slice(0, end))).toEqual(split(ANSWER.slice(0, end)));
    }
  });

  it("keeps the finished blocks it already had", () => {
    const streamed = createBlockSplitter();
    const [first] = streamed("One\n\nTwo");

    expect(streamed("One\n\nTwo more\n\nThree")[0]).toBe(first);
    expect(streamed("One\n\nTwo more\n\nThree")).toHaveLength(3);
  });

  it("starts over when the text is replaced", () => {
    const streamed = createBlockSplitter();
    streamed("One\n\nTwo");

    expect(streamed("Other")).toEqual([{ start: 0, text: "Other" }]);
    expect(streamed("")).toEqual([]);
  });

  it.each([
    "See [docs][1].\n\nMore.\n\n[1]: https://example.com",
    "A claim.[^1]\n\nMore.\n\n[^1]: The note.",
  ])("keeps a document with definitions whole", (content) => {
    expect(split(content)).toEqual([{ start: 0, text: content }]);
  });
});

describe("rehypeBlockOffset", () => {
  it("moves every position into the document", () => {
    const child = { position: { start: { offset: 2 }, end: { offset: 4 } } };
    const tree = { children: [child, {}, { position: { start: {}, end: {} } }] };

    rehypeBlockOffset(10)(tree);

    expect(child.position).toEqual({ start: { offset: 12 }, end: { offset: 14 } });
    expect(tree.children[2]).toEqual({ position: { start: {}, end: {} } });
  });
});
