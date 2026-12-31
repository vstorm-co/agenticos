import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const SOURCE = join(process.cwd(), "src");

function files(extension: RegExp): string[] {
  return readdirSync(SOURCE, { recursive: true, encoding: "utf8" })
    .filter((name) => extension.test(name) && !/\.test\.tsx?$/.test(name))
    .map((name) => join(SOURCE, name));
}

/**
 * A selector that ends in `*` after a `:has()` names no element the browser can look
 * for, so every node added anywhere under a match restyles the whole page. One such
 * rule cost a streamed answer 14 ms per word.
 */
describe("selectors after :has()", () => {
  it("never use Tailwind's group-has or peer-has, which end in `*`", () => {
    const found = files(/\.tsx?$/).filter((path) =>
      /(?:group|peer)-has-(?:\[|data|checked|focus|open)/.test(readFileSync(path, "utf8")),
    );

    // Write `in-[.group:has(...)]:` instead: the element itself is then the subject.
    expect(found).toEqual([]);
  });

  it("never end in `*` in a stylesheet", () => {
    const found = files(/\.css$/).flatMap((path) =>
      Array.from(
        readFileSync(path, "utf8")
          .replace(/\/\*[\s\S]*?\*\//g, "")
          .matchAll(/[^{};]*:has\([^{};]*[\s>+~]\*\s*(?=[,{])[^{};]*\{/g),
        ([selector]) => `${path}: ${selector.trim()}`,
      ),
    );

    expect(found).toEqual([]);
  });
});
