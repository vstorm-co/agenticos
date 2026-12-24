import { describe, expect, it } from "vitest";

import { withEmoji } from "./emoticons";

/** Type the last character of `text` at its end. */
const type = (text: string) =>
  withEmoji(text.slice(0, -1), { text, caret: text.length })?.text ?? null;

describe("faces typed in a room", () => {
  it.each([
    [":)", "🙂"],
    ["Thanks :)", "Thanks 🙂"],
    ["Thanks :-)", "Thanks 🙂"],
    ["a\n;)", "a\n😉"],
    ["I <3", "I ❤️"],
    ["oh :'(", "oh 😢"],
  ])("draws %j as it is typed", (typed, drawn) => {
    expect(type(typed)).toBe(drawn);
  });

  it.each(["https:/", "f(a:)", "plain", "`x :)", "```\n:)"])("leaves %j", (typed) => {
    expect(type(typed)).toBeNull();
  });

  it("draws one in the middle of what is written, with the caret after it", () => {
    const text = "a :) b";
    expect(withEmoji("a : b", { text, caret: 4 })).toEqual({ text: "a 🙂 b", caret: 4 });
  });

  it("leaves what was pasted or replaced", () => {
    expect(withEmoji("", { text: ":)", caret: 2 })).toBeNull();
    expect(withEmoji("x)", { text: ":)a", caret: 2 })).toBeNull();
  });
});
