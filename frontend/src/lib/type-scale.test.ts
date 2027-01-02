import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
/** Drawings, documents and developer previews set type of their own. */
const OWN_TYPE = /capability-art|document-editor|\/dev\/|markdown-content|code-area|\.test\./;

describe("the type scale", () => {
  it("has no text size of its own between 11 and 17 pixels", () => {
    const odd = readdirSync(SRC, { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".tsx") && !OWN_TYPE.test(`/${file}`))
      .flatMap((file) =>
        [...readFileSync(join(SRC, file), "utf8").matchAll(/text-\[([\d.]+)(px|rem)\]/g)]
          .filter(([, size, unit]) => {
            const pixels = Number(size) * (unit === "rem" ? 16 : 1);
            return pixels > 10 && pixels < 18;
          })
          .map(([name]) => `${file}: ${name}`),
      );
    // `text-xs`, `text-sm` and `text-base` cover what a reader reads; smaller
    // sizes are left to initials inside an avatar.
    expect(odd).toEqual([]);
  });
});
