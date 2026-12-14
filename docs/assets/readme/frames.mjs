/**
 *     node docs/assets/readme/frames.mjs             # every highlight
 *     node docs/assets/readme/frames.mjs projects    # one or more names
 *
 * Preserve the original 1600 × 1000 layout and the full 16:10 viewport.
 * All artwork and subscription marks sit outside the application.
 */
import { fileURLToPath } from "node:url";
import { renderPage, writeWebp } from "./page.mjs";

/** @type {Record<string, {source: string, art: string[], wide?: boolean}>} */
const frames = {
  hero: { source: "chat-quote-dark", art: ["milo", "atlas"] },
  projects: { source: "project-approval", art: ["milo"] },
  reply: { source: "room-reply", art: ["atlas", "milo"] },
  coding: { source: "coding-context-dark", art: [] },
  visuals: { source: "visual-tonnage", art: ["lumi"] },
  research: { source: "research-table", art: ["lumi"] },
  dashboard: { source: "dashboard", art: ["pip"] },
  subagents: { source: "subagents", art: ["lumi", "atlas", "milo"] },
  browser: { source: "browser-steps", art: ["browser_use"] },
  "builder-test": { source: "builder-test", art: ["atlas"] },
  app: { source: "app-yard-operations", art: ["lumi"] },
  revenue: { source: "app-revenue-pulse", art: ["atlas"], wide: true },
  widget: { source: "store-widget", art: ["nova"], wide: true },
  "mcp-servers": { source: "mcp-servers", art: ["server"] },
  "mcp-server": { source: "mcp-server", art: ["sandbox"] },
  quote: { source: "app-client-quote", art: ["milo"], wide: true },
  workflows: { source: "workflows", art: ["atlas"], wide: true },
  tables: { source: "table-kanban", art: ["milo"], wide: true },
};

const selected = new Set(process.argv.slice(2));
for (const name of selected) {
  if (!Object.hasOwn(frames, name)) throw new Error(`Unknown highlight: ${name}`);
}
await renderPage(
  new URL("frames.html", import.meta.url),
  { width: 1600, height: 1000 },
  async (page) => {
    for (const [name, frame] of Object.entries(frames)) {
      if (selected.size && !selected.has(name)) continue;
      await page.evaluate(
        async ({ frame, coding }) => {
          const screenshot = document.querySelector(".capture");
          screenshot.src = `sources/${frame.source}.webp`;
          document.querySelector("main").classList.toggle("wide", Boolean(frame.wide));
          document.querySelector("header").hidden = !coding;
          const crew = frame.art.map((id) => {
            const image = new Image();
            image.src = `studio/${id}.webp`;
            image.alt = "";
            return image;
          });
          document.querySelector(".crew").replaceChildren(...crew);
          await Promise.all([...crew, screenshot].map((image) => image.decode()));
          await document.fonts.ready;
          if (screenshot.naturalWidth * 10 !== screenshot.naturalHeight * 16) {
            throw new Error(`Expected a full 16:10 capture for ${frame.source}`);
          }
        },
        { frame, coding: name === "coding" },
      );
      const output = fileURLToPath(new URL(`highlight-${name}.webp`, import.meta.url));
      const png = await page.screenshot({ omitBackground: true });
      writeWebp(png, output, 3200);
    }
  },
);
