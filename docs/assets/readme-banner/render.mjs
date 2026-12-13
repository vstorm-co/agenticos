/**
 *     node docs/assets/readme-banner/render.mjs
 *     node docs/assets/readme-banner/render.mjs --still preview.png
 *
 * Playwright renders the landing page's six-column Blender turntable at 2x.
 * img2webp (libwebp) stores the changing area without repainting the headline.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { renderPage } from "../readme/page.mjs";

const {
  values: { still },
} = parseArgs({ options: { still: { type: "string" } } });
const scratch = mkdtempSync(join(tmpdir(), "readme-banner-"));
const output = fileURLToPath(new URL("../readme-banner.webp", import.meta.url));
const count = 80;
const duration = 50;
const files = Array.from({ length: count }, (_, i) => join(scratch, `frame-${i}.png`));

try {
  const template = new URL("template.html", import.meta.url);
  await renderPage(template, { width: 1200, height: 480 }, async (page) => {
    for (const [i, file] of files.entries()) {
      // Frame 9 is the resting pose. The turn and the hovering shadow share a
      // four-second cycle, so the first frame also works as the static preview.
      const angle = (2 * Math.PI * i) / count;
      const frame = Math.round(9 + 9 * Math.sin(angle) + 5 * (1 - Math.cos(angle)));
      const lift = Math.cos(angle);
      await page.evaluate(
        ({ frame, lift }) => {
          const actor = document.querySelector(".actor");
          const sheet = actor.querySelector("img");
          const shade = document.querySelector(".shade");
          sheet.style.transform = `translate(${(-(frame % 6) * 100) / 6}%, ${-Math.floor(frame / 6) * 20}%)`;
          actor.style.transform = `translateY(${-2 * lift}%)`;
          shade.style.opacity = String(0.86 - 0.14 * lift);
        },
        { frame, lift },
      );
      await page.screenshot({ path: still ?? file, omitBackground: true });
      if (still) return;
    }
  });
  if (!still) {
    execFileSync("img2webp", [
      "-loop",
      "0",
      "-lossy",
      "-q",
      "91",
      "-m",
      "5",
      "-d",
      String(duration),
      ...files,
      "-o",
      output,
    ]);
    console.log(`${count} frames -> ${output}`);
  }
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
