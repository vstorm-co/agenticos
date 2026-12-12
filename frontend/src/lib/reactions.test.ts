import { describe, expect, it } from "vitest";

import { toggledGroups } from "./reactions";

const thumbs = { emoji: "👍", count: 2, mine: false, people: ["Anna", "Marek"] };

describe("toggledGroups", () => {
  it("adds a new emoji after the ones already there", () => {
    expect(toggledGroups([thumbs], "🎉", "Kacper")).toEqual([
      thumbs,
      { emoji: "🎉", count: 1, mine: true, people: ["Kacper"] },
    ]);
  });

  it("joins the reader to an emoji somebody else put there", () => {
    expect(toggledGroups([thumbs], "👍", "Kacper")).toEqual([
      { emoji: "👍", count: 3, mine: true, people: ["Anna", "Marek", "Kacper"] },
    ]);
  });

  it("takes the reader's own off, and the emoji with it when nobody else is left", () => {
    const shared = { emoji: "👍", count: 3, mine: true, people: ["Anna", "Marek", "Kacper"] };
    const alone = { emoji: "🎉", count: 1, mine: true, people: ["Kacper"] };

    expect(toggledGroups([shared, alone], "👍", "Kacper")).toEqual([thumbs, alone]);
    expect(toggledGroups([shared, alone], "🎉", "Kacper")).toEqual([shared]);
  });
});
