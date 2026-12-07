import { describe, expect, it } from "vitest";

import { blockText, hasBlocks, leadParagraph, parseBlock, segmentAnswer } from "./answer-blocks";

const METRICS =
  '{"type":"metrics","items":[{"label":"Today","value":"$48,000","delta":"+12%","tone":"negative"}]}';

describe("parseBlock", () => {
  it("reads a block the agent wrote", () => {
    expect(parseBlock(METRICS)).toEqual({
      type: "metrics",
      items: [{ label: "Today", value: "$48,000", delta: "+12%", tone: "negative" }],
    });
  });

  it("is null while the JSON is still arriving, and for a block it does not know", () => {
    expect(parseBlock('{"type":"metrics","items":[{"label"')).toBeNull();
    expect(parseBlock('{"type":"carousel","items":[]}')).toBeNull();
    expect(parseBlock('{"type":"comparison","options":[{"name":"A"}],"rows":[]}')).toBeNull();
  });

  it("reads an unknown tone as neutral rather than refusing the block", () => {
    const block = parseBlock(
      '{"type":"timeline","items":[{"date":"1 Jan","label":"Start","tone":"loud"},{"date":"2 Jan","label":"End"}]}',
    );
    expect(block?.type === "timeline" && block.items[0]?.tone).toBe("neutral");
  });

  it("refuses a link that is not a web address", () => {
    expect(parseBlock('{"type":"link","url":"javascript:alert(1)","title":"x"}')).toBeNull();
  });
});

describe("segmentAnswer", () => {
  it("cuts an answer at its fences, in order", () => {
    const answer = `Sign it after two changes.\n\n\`\`\`block\n${METRICS}\n\`\`\`\n\nThe clause:\n\n\`\`\`diff\n- 24 months\n+ 12 months\n\`\`\`\n\nDone.`;
    expect(segmentAnswer(answer).map((segment) => segment.kind)).toEqual([
      "text",
      "block",
      "text",
      "fence",
      "text",
    ]);
    expect(hasBlocks(answer)).toBe(true);
  });

  it("keeps an unclosed fence, and a block it cannot read, as what they are", () => {
    expect(segmentAnswer('Before\n\n```block\n{"type":')).toEqual([
      { kind: "text", markdown: 'Before\n\n```block\n{"type":' },
    ]);
    const broken = segmentAnswer('```block\n{"type":"metrics"}\n```');
    expect(broken[0]).toMatchObject({ kind: "fence", language: "block" });
    expect(hasBlocks("Plain text.")).toBe(false);
  });
});

describe("leadParagraph", () => {
  it("splits the first paragraph from the rest", () => {
    expect(leadParagraph("One.\nStill one.\n\nTwo.\n\nThree.")).toEqual({
      lead: "One.\nStill one.",
      rest: "Two.\n\nThree.",
    });
    expect(leadParagraph("Only.")).toEqual({ lead: "Only.", rest: "" });
  });
});

describe("blockText", () => {
  it("writes every block as Markdown a channel can show", () => {
    expect(blockText(parseBlock(METRICS)!)).toBe("- Today: $48,000 (+12%)");
    expect(
      blockText({
        type: "comparison",
        title: "Options",
        options: [{ name: "Sign" }, { name: "Counter", recommended: true }],
        rows: [{ label: "Lock-in", values: ["24 months", "12 months"] }],
      }),
    ).toBe("**Options**\n| | Sign | Counter |\n|---|---|---|\n| Lock-in | 24 months | 12 months |");
    expect(
      blockText({
        type: "choice",
        question: "Which one?",
        options: [{ label: "A" }, { label: "B" }],
      }),
    ).toBe("**Which one?**\n1. A\n2. B");
    expect(
      blockText({ type: "callout", tone: "warning", title: "Deadline.", text: "2 Oct." }),
    ).toBe("**Deadline.** 2 Oct.");
    expect(
      blockText({ type: "steps", items: [{ title: "Draft" }, { title: "Send", detail: "today" }] }),
    ).toBe("1. Draft\n2. Send - today");
    expect(
      blockText({
        type: "timeline",
        items: [
          { date: "1 Jan", label: "Start" },
          { date: "2 Jan", label: "End" },
        ],
      }),
    ).toBe("- 1 Jan: Start\n- 2 Jan: End");
    expect(
      blockText({ type: "link", url: "https://acme.com", title: "Acme", description: "Vendor" }),
    ).toBe("[Acme](https://acme.com) - Vendor");
  });
});
