import { describe, expect, it } from "vitest";

import { markdownAsText, withoutLeadingRule } from "./markdown-text";

describe("markdownAsText", () => {
  it("keeps the words and drops the marks", () => {
    expect(
      markdownAsText(
        "## Plan\nPublished the **v2.0 Checklist**: [Open the app](http://x/apps/1).\n- one _item_\n> `code`",
      ),
    ).toBe("Plan\nPublished the v2.0 Checklist: Open the app.\none item\ncode");
  });

  it("keeps an image's description and a fence's code", () => {
    expect(markdownAsText("![a chart](c.png)\n```ts\nconst a = 1;\n```")).toBe(
      "a chart\nconst a = 1;\n",
    );
  });

  it("leaves an asterisk inside a word alone", () => {
    expect(markdownAsText("2*3 and snake_case_name")).toBe("2*3 and snake_case_name");
  });
});

it("only removes a standalone opening rule from a work summary's answer", () => {
  const answer = "[Open the app](/apps/id)\n\n---\n\nNotes";
  expect(withoutLeadingRule("\n---\r\n\r\n" + answer)).toBe(answer);
  expect(withoutLeadingRule("Title\n---\nNext")).toBe("Title\n---\nNext");
  expect(withoutLeadingRule("---check")).toBe("---check");
  expect(withoutLeadingRule("    ---\n")).toBe("    ---\n");
});

it("reads a table as its cells, also from a quote already folded into one line", () => {
  const table = "Three offers.\n\n| Firm | Price |\n|---|:---:|\n| **Acme** | 1.84 |";
  const words = (text: string) => markdownAsText(text).split(/\s+/).join(" ").trim();
  expect(words(table)).toBe("Three offers. Firm Price Acme 1.84");
  expect(words(table.split(/\s+/).join(" "))).toBe("Three offers. Firm Price Acme 1.84");
  expect(markdownAsText("a | b")).toBe("a | b");
});
