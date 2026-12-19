/**
 *     node docs/assets/readme/render.mjs                 # all README figures
 *     node docs/assets/readme/render.mjs rag-pipeline    # one or more names
 */
import { fileURLToPath } from "node:url";
import { renderPage, writeWebp } from "./page.mjs";

const width = 2400;
const selected = new Set(process.argv.slice(2));
await renderPage(
  new URL("figures.html", import.meta.url),
  { width, height: 1400 },
  async (page) => {
    const sections = await page.locator("section[data-figure]").all();
    const names = await Promise.all(sections.map((section) => section.getAttribute("data-figure")));
    for (const name of selected) {
      if (!names.includes(name)) throw new Error(`Unknown figure: ${name}`);
    }
    for (const [index, section] of sections.entries()) {
      const name = names[index];
      if (selected.size && !selected.has(name)) continue;
      const clipped = await section.evaluate((board, expectedWidth) => {
        const bounds = board.getBoundingClientRect();
        const height = parseFloat(board.style.getPropertyValue("--height"));
        if (bounds.width !== expectedWidth || bounds.height !== height) {
          throw new Error(String(board.dataset.figure) + " has unexpected dimensions");
        }
        return [...board.querySelectorAll("h2, h3, p, li, img")].some((item) => {
          const rect = item.getBoundingClientRect();
          return (
            rect.left < bounds.left ||
            rect.top < bounds.top ||
            rect.right > bounds.right ||
            rect.bottom > bounds.bottom
          );
        });
      }, width);
      if (clipped) throw new Error(`Content outside the ${name} artboard`);
      const png = await section.screenshot({ omitBackground: true });
      writeWebp(png, fileURLToPath(new URL(`${name}.webp`, import.meta.url)), width);
    }
  },
);
