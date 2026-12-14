/**
 * Screenshot the actual website widget on the fictional Haven hotel's page.
 *
 *     node docs/assets/readme/seed/widget.mjs <out-dir>
 *
 * Serves `haven/` on the origin the `widget` stage of northwind.py allowed, loads
 * the widget script from the local API, and answers the widget's socket with the
 * frames a run streams, so the picture needs no model call. Writes
 * `store-widget.png` at 1440 x 900, device scale 2.
 */
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "../../../../frontend/package.json"));
const { chromium } = require("@playwright/test");

const API = process.env.API_BASE ?? "http://127.0.0.1:8059";
const PORT = 8091;
const key = JSON.parse(readFileSync(join(here, ".northwind.json"), "utf8")).widget;
const [out] = process.argv.slice(2);

const QUESTION = "Can I check out at 2 pm on Sunday?";
const ANSWER =
  "Yes. On Sundays late checkout until 14:00 is free for returning guests and €25 for everyone else. " +
  "Tell the front desk your room number at breakfast (8:00 - 11:00 on weekends) and they will note it.";
const FRAMES = [
  { type: "model_request_start", data: {} },
  { type: "tool_call", data: { tool_name: "search_documents", tool_call_id: "c1" } },
  { type: "tool_result", data: { tool_call_id: "c1" } },
  { type: "sources", data: { names: ["House rules.pdf", "Breakfast and spa hours.md"] } },
  { type: "text_delta", data: { content: ANSWER } },
  { type: "final_result", data: { output: ANSWER } },
  { type: "complete", data: {} },
];

const page_ = readFileSync(join(here, "haven", "index.html"), "utf8").replace(
  "__WIDGET__",
  `<script src="${API}/api/v1/embed/${key}/widget.js" async></script>`,
);
const server = createServer((request, response) => {
  if (request.url === "/hero.webp") {
    response.writeHead(200, { "content-type": "image/webp" });
    response.end(readFileSync(join(here, "haven", "hero.webp")));
    return;
  }
  response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
  response.end(page_);
}).listen(PORT, "127.0.0.1");

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
await page.routeWebSocket(/\/embed\/.*\/ws/, (socket) => {
  socket.onMessage(() => {
    FRAMES.forEach((frame, n) => setTimeout(() => socket.send(JSON.stringify(frame)), 150 * (n + 1)));
  });
});
await page.goto(`http://127.0.0.1:${PORT}/`);
await page.locator(".aos-launcher").click();
const input = page.getByRole("textbox").last();
await input.fill(QUESTION);
await input.press("Enter");
await page.waitForTimeout(2500);
await page.screenshot({ path: join(out, "store-widget.png") });
console.log("store-widget");
await browser.close();
server.close();
