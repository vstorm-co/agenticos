/**
 *     node docs/assets/readme/frames.mjs             # every highlight
 *     node docs/assets/readme/frames.mjs projects    # one or more names
 *
 * Retain the entire captured viewport, including navigation. The caption and
 * the landing page's characters sit above it, outside the application.
 */
import { fileURLToPath } from "node:url";
import { renderPage, writeWebp } from "./page.mjs";

/** @type {Record<string, {source: string, title: string, subject: string, art: string[]}>} */
const frames = {
  hero: {
    source: "chat-quote-dark",
    title: "Shared chat",
    subject: "Multiple agents in one conversation",
    art: ["milo", "atlas"],
  },
  projects: {
    source: "project-approval",
    title: "Project chat",
    subject: "Approval before sending",
    art: ["milo"],
  },
  reply: {
    source: "room-reply",
    title: "Replies",
    subject: "Shared context across agents",
    art: ["atlas", "milo"],
  },
  coding: {
    source: "coding-context-dark",
    title: "Coding agents",
    subject: "Code changes ready for review",
    art: ["sandbox"],
  },
  visuals: {
    source: "visual-tonnage",
    title: "Visuals",
    subject: "Flow diagrams in chat",
    art: ["lumi"],
  },
  research: {
    source: "research-table",
    title: "Research",
    subject: "Comparisons with sources",
    art: ["lumi"],
  },
  dashboard: {
    source: "dashboard",
    title: "Dashboard",
    subject: "Personal briefing",
    art: ["pip"],
  },
  subagents: {
    source: "subagents",
    title: "Subagents",
    subject: "A summary from multiple agents",
    art: ["lumi", "atlas", "milo"],
  },
  browser: {
    source: "browser-steps",
    title: "Browser",
    subject: "Browsing history for a task",
    art: ["browser_use"],
  },
  "builder-test": {
    source: "builder-test",
    title: "Agent builder",
    subject: "Test a draft",
    art: ["atlas"],
  },
  app: {
    source: "app-yard-operations",
    title: "Apps",
    subject: "Published dashboards",
    art: ["lumi"],
  },
  revenue: {
    source: "app-revenue-pulse",
    title: "Apps",
    subject: "Charts and key metrics",
    art: ["atlas"],
  },
  widget: {
    source: "store-widget",
    title: "Website widget",
    subject: "Answers from your documents",
    art: ["nova"],
  },
  "mcp-servers": {
    source: "mcp-servers",
    title: "Integrations",
    subject: "Accounts and MCP servers",
    art: ["server"],
  },
  "mcp-server": {
    source: "mcp-server",
    title: "MCP clients",
    subject: "Connect a coding assistant",
    art: ["sandbox"],
  },
  quote: {
    source: "app-client-quote",
    title: "Apps",
    subject: "Interactive calculators",
    art: ["milo"],
  },
  workflows: {
    source: "workflows",
    title: "Workflows",
    subject: "Human approval steps",
    art: ["atlas"],
  },
  tables: {
    source: "table-kanban",
    title: "Virtual Tables",
    subject: "Kanban view",
    art: ["milo"],
  },
};

const selected = new Set(process.argv.slice(2));
for (const name of selected) {
  if (!Object.hasOwn(frames, name)) throw new Error(`Unknown highlight: ${name}`);
}
await renderPage(
  new URL("frames.html", import.meta.url),
  { width: 1600, height: 1300 },
  async (page) => {
    for (const [name, frame] of Object.entries(frames)) {
      if (selected.size && !selected.has(name)) continue;
      const plans = name === "coding";
      await page.evaluate(
        async ({ frame, plans }) => {
          const screenshot = document.querySelector(".capture");
          screenshot.src = `sources/${frame.source}.webp`;
          screenshot.alt = frame.subject;
          document.querySelector("h1 strong").textContent = frame.title;
          document.querySelector("h1 span").textContent = frame.subject;
          document.querySelector(".plans").hidden = !plans;
          const crew = frame.art.map((id) => {
            const image = new Image();
            image.src = `studio/${id}.webp`;
            image.alt = "";
            return image;
          });
          document.querySelector(".crew").replaceChildren(...crew);
          await Promise.all([...crew, screenshot].map((image) => image.decode()));
          await document.fonts.ready;
        },
        { frame, plans },
      );
      const output = fileURLToPath(new URL(`highlight-${name}.webp`, import.meta.url));
      const png = await page.locator("main").screenshot({ omitBackground: true });
      writeWebp(png, output, 3200);
    }
  },
);
