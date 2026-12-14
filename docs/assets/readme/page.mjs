/** Open a local artboard with the Playwright version pinned by frontend/bun.lock. */
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";

const require = createRequire(new URL("../../../frontend/package.json", import.meta.url));
const { chromium } = require("@playwright/test");

/**
 * @param {URL} file
 * @param {{ width: number, height: number }} viewport
 * @param {(page: import("playwright").Page) => Promise<void>} render
 */
export async function renderPage(file, viewport, render) {
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL });
  try {
    const page = await browser.newPage({ viewport, deviceScaleFactor: 2, offline: true });
    const failures = [];
    page.on("pageerror", (error) => failures.push(error.message));
    page.on("requestfailed", (request) => failures.push(request.url()));
    await page.goto(file.href);
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all([...document.images].map((image) => image.decode()));
      for (const font of document.fonts) {
        if (font.status === "error") throw new Error(`Missing font: ${font.family}`);
      }
    });
    if (failures.length) throw new Error(failures.join("\n"));
    await render(page);
  } finally {
    await browser.close();
  }
}

/**
 * A 2400px diagram stays readable on high-density screens. For captures, keep
 * the full source resolution so readers can open the image to inspect the UI.
 * @param {Buffer} png
 * @param {string} path
 * @param {number} width
 */
export function writeWebp(png, path, width) {
  // A file keeps large PNGs out of Node's synchronous pipe to ImageMagick.
  const scratch = mkdtempSync(join(tmpdir(), "readme-image-"));
  const file = join(scratch, "capture.png");
  try {
    writeFileSync(file, png);
    execFileSync(
      "magick",
      [
        file,
        "-filter",
        "Lanczos",
        "-resize",
        `${width}x`,
        "-quality",
        "92",
        "-define",
        "webp:use-sharp-yuv=true",
        path,
      ],
      { timeout: 60_000 },
    );
    console.log(`Wrote ${path}`);
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}
