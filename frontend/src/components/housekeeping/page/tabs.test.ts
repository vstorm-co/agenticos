import { describe, expect, it } from "vitest";

import { itemRef, parseItemRef, parsePageTab } from "./tabs";

const ID = "6f1c2a4e-0000-4000-8000-000000000001";

describe("the page's URL values", () => {
  it("reads a tab, falling back to To review", () => {
    expect(parsePageTab("history")).toBe("history");
    expect(parsePageTab("nope")).toBe("review");
  });

  it("reads a resource as its type and id, and writes it back the same way", () => {
    expect(parseItemRef(itemRef("knowledge_base", ID))).toEqual({ type: "knowledge_base", id: ID });
  });

  it.each([null, "", "user:" + ID, "routine", "routine:not-an-id", `routine:${ID}:x`])(
    "ignores %s",
    (value) => {
      expect(parseItemRef(value)).toBeNull();
    },
  );
});
