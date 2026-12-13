import { describe, expect, it } from "vitest";

import type { Mentionable } from "@/types/mention";
import {
  hasMentionToken,
  insertMention,
  matching,
  mentionSegments,
  shortlisted,
  stillMentioned,
} from "./mentions";

const NOTION: Mentionable = { kind: "mcp", id: "n", name: "Notion" };
const NOTION_WORK: Mentionable = { kind: "mcp", id: "nw", name: "Notion Work" };
const SEARCH: Mentionable = { kind: "capability", id: "web_research", name: "Web research" };

describe("a mention in the text", () => {
  it("replaces the typed query with the token and one space, wherever the caret was", () => {
    expect(insertMention("ask @no about it", { start: 4, query: "no" }, NOTION)).toEqual({
      text: "ask @Notion about it",
      caret: 12,
    });
  });

  it("cuts the text at each token, the longest name first and only as a whole word", () => {
    expect(
      mentionSegments("@Notion Work, then @Notion. Not @Notional or mail@Notion", [
        NOTION,
        NOTION_WORK,
      ]),
    ).toEqual([
      { text: "@Notion Work", item: NOTION_WORK },
      { text: ", then " },
      { text: "@Notion", item: NOTION },
      { text: ". Not @Notional or mail@Notion" },
    ]);
    expect(mentionSegments("plain", [])).toEqual([{ text: "plain" }]);
    expect(mentionSegments("", [])).toEqual([]);
  });

  it("keeps only what the text still names", () => {
    expect(stillMentioned("use @Notion", [NOTION, SEARCH])).toEqual([NOTION]);
  });

  it("matches however the name is typed", () => {
    expect(matching([NOTION, SEARCH], "webres")).toEqual([SEARCH]);
  });
});

describe("a whole mention token", () => {
  it("names a person only by their whole name", () => {
    expect(hasMentionToken("@Ann, please look", "Ann")).toBe(true);
    expect(hasMentionToken("Thanks @Ann", "Ann")).toBe(true);
    // #3959 review: replacing `@Ann` with `@Anna` still asked Ann.
    expect(hasMentionToken("@Anna please look", "Ann")).toBe(false);
    expect(hasMentionToken("mail ann@acme.example", "ann")).toBe(false);
    expect(hasMentionToken("@A.B. here", "A.B.")).toBe(true);
  });
});

describe("what the menu offers", () => {
  const ANN: Mentionable = { kind: "member", id: "u1", name: "Ann" };
  const SALES: Mentionable = { kind: "agent", id: "a1", name: "Sales" };
  const capabilities = Array.from({ length: 5 }, (_, index): Mentionable => ({
    kind: "capability",
    id: `c${index}`,
    name: `Tool ${index}`,
  }));

  it("puts people first, then agents, and capabilities after what the agent reads", () => {
    expect(matching([SEARCH, NOTION, SALES, ANN], "").map((item) => item.kind)).toEqual([
      "member",
      "agent",
      "mcp",
      "capability",
    ]);
  });

  it("shows three capabilities until something is typed, and counts the rest", () => {
    const offer = shortlisted([...capabilities, ANN], "");

    expect(offer.items.map((item) => item.id)).toEqual(["u1", "c0", "c1", "c2"]);
    expect(offer.more).toEqual({ capability: 2 });
  });

  it("shows every match once something is typed", () => {
    const offer = shortlisted(capabilities, "tool");

    expect(offer.items).toHaveLength(5);
    expect(offer.more).toEqual({});
  });
});
