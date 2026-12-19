import { describe, expect, it } from "vitest";

import { sectionLabel } from "./sections";

describe("sectionLabel", () => {
  const t = (key: string) => `translated:${key}`;

  it("prefers the caption a person typed over the curated key", () => {
    expect(sectionLabel({ id: "a", titleKey: "usage", title: "Money", entries: [] }, t)).toBe(
      "Money",
    );
    expect(sectionLabel({ id: "b", titleKey: "usage", entries: [] }, t)).toBe(
      "translated:sections.usage",
    );
    expect(sectionLabel({ id: "c", titleKey: null, entries: [] }, t)).toBe("");
  });
});
