import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { buildAppIcon, buildDesktopIcon, LOGO_TS, wanted } from "./gen-logo";

/**
 * That every copy of the identity is still the one `brand/` holds.
 *
 * Derived files drift silently: the docs header, the README and the console all
 * still render, just a different face from the one beside them. So the files are
 * regenerated in memory and compared - `bun run gen:logo` rewrites them.
 */
describe("gen-logo", () => {
  it("keeps every derived file in step with brand/", () => {
    for (const [path, text] of wanted()) expect(readFileSync(path, "utf8"), path).toBe(text);
  });

  it("names the identity AgenticOS and nothing else", () => {
    // The designer's files carried their variant's name; a screen reader reads
    // the product's name, and a second A is never added to the full logo.
    for (const [, text] of wanted()) {
      expect(text).not.toMatch(/Blobby|Sygnet|<desc>/);
    }
    expect(buildAppIcon()).toContain('aria-label="AgenticOS"');
  });

  it("puts the app icon on its ground and the desktop icon on the dock's grid", () => {
    expect(buildAppIcon()).toContain('<rect width="1024" height="1024" fill="#201A3D"/>');
    const desktop = buildDesktopIcon();
    expect(desktop).toContain('<rect x="100" y="100" width="824" height="824" rx="185"');
    expect(desktop).not.toContain("<title>");
  });

  it("hands the console the icon, both characters and both full logos", () => {
    const generated = readFileSync(LOGO_TS, "utf8");
    for (const name of [
      "LOGO_DATA_URI",
      "MARK_DATA_URI",
      "MARK_DARK_DATA_URI",
      "WORDMARK_DATA_URI",
      "WORDMARK_DARK_DATA_URI",
      "WORDMARK_RATIO",
      "LOGO_VERSION",
    ])
      expect(generated).toContain(`export const ${name}`);
  });
});
