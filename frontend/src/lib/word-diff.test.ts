import { expect, it } from "vitest";
import { diffWords } from "./word-diff";

it("marks only the words that differ, on each side", () => {
  expect(diffWords("40 lamps are 4608 net", "40 lamps\nare 4800 gross")).toEqual({
    before: [
      { text: "40 lamps are", changed: false },
      { text: "4608 net", changed: true },
    ],
    after: [
      { text: "40 lamps are", changed: false },
      { text: "4800 gross", changed: true },
    ],
  });
});
