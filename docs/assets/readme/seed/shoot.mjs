/**
 * Screenshot console pages as the Northwind owner, for checking a seed and for the
 * README's sources.
 *
 *     node docs/assets/readme/seed/shoot.mjs <out-dir> <name>=<path>[@dark][!Button] ...
 *
 * Signs in on the local console (:3059), makes Northwind the active organization,
 * dismisses What's new, and shoots each path at 1440 x 900 at device scale 2.
 *
 * `TURN=<file.json>` holding `{prompt, frames}` types `prompt` into the page's last
 * text box after the presses and answers it with `frames` on the agent socket,
 * the frames a run streams, so a live chat such as the Builder's test panel is
 * pictured without a model call. Every other frame still reaches the API.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "../../../../frontend/package.json"));
const { chromium } = require("@playwright/test");

const BASE = process.env.CONSOLE ?? "http://127.0.0.1:3059";
const state = JSON.parse(readFileSync(join(here, ".northwind.json"), "utf8"));
const [out, ...shots] = process.argv.slice(2);

const API = process.env.API ?? "http://127.0.0.1:8059/api/v1";
const login = await fetch(`${API}/auth/login`, {
  method: "POST",
  headers: { "content-type": "application/x-www-form-urlencoded" },
  body: "username=admin%40example.com&password=admin123",
});
const { access_token: token } = await login.json();
/** The console takes the theme saved on the account over the browser's own. */
async function saveTheme(theme) {
  await fetch(`${API}/users/me`, {
    method: "PATCH",
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: JSON.stringify({ theme }),
  });
}

const browser = await chromium.launch();
const turn = process.env.TURN ? JSON.parse(readFileSync(process.env.TURN, "utf8")) : null;

async function session(theme) {
  await saveTheme(theme);
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
    colorScheme: theme,
  });
  const page = await context.newPage();
  if (turn) {
    await page.routeWebSocket(/\/api\/v1\/ws\/agent/, (socket) => {
      const server = socket.connectToServer();
      socket.onMessage((raw) => {
        const frame = JSON.parse(String(raw));
        if (frame.message !== turn.prompt) return server.send(raw);
        turn.frames.forEach((reply, n) => setTimeout(() => socket.send(JSON.stringify(reply)), 120 * (n + 1)));
      });
    });
  }
  await page.goto(`${BASE}/login`, { timeout: 120000 });
  await page.getByLabel(/email/i).fill("admin@example.com");
  await page.getByLabel(/password/i).first().fill("admin123");
  await page.getByRole("button", { name: /sign in|log in/i }).first().click();
  await page.waitForURL((u) => !u.pathname.includes("login"), { timeout: 120000 });
  await page.evaluate(
    ([org, theme]) => {
      localStorage.setItem("theme-storage", JSON.stringify({ state: { theme, look: "standard" }, version: 0 }));
      // Northwind's admin has seen the setup checklist and put it away.
      localStorage.setItem(`agenticos:finish-setup:${org}`, JSON.stringify({ hidden: true }));
    },
    [state.org, theme],
  );
  return page;
}
const pages = {};
for (const shot of shots) {
  const cut = shot.indexOf("=");
  const [name, rest] = [shot.slice(0, cut), shot.slice(cut + 1)];
  // `!Label` presses that button before the shot, in order: `!Hide the summary!Fit to view`.
  const [target, ...presses] = rest.split("!");
  const [path, theme = "light"] = target.split("@");
  pages[theme] ??= await session(theme);
  const page = pages[theme];
  await saveTheme(theme);
  // `?org=` makes Northwind the active organization, as an alert's link does.
  const url = new URL(BASE + path);
  url.searchParams.set("org", state.org);
  await page.goto(url.toString());
  // The dev console compiles a route on its first visit; wait for the skeletons to go.
  await page.waitForTimeout(3000);
  await page
    .waitForFunction(() => document.querySelectorAll('[data-slot="skeleton"], .animate-pulse').length === 0, null, { timeout: 60000 })
    .catch(() => console.log(`${name}: still loading`));
  await page.waitForTimeout(Number(process.env.WAIT ?? 2500));
  const got = page.getByRole("button", { name: "Got it" });
  if (await got.isVisible().catch(() => false)) {
    await got.click();
    await page.waitForTimeout(600);
  }
  for (const label of presses) {
    // `!~words` presses the first button or menu item whose name contains them.
    const name = label.startsWith("~") ? label.slice(1) : label;
    const options = { name, exact: !label.startsWith("~") };
    await page.getByRole("button", options).or(page.getByRole("menuitem", options)).first().click();
    await page.waitForTimeout(900);
  }
  if (turn) {
    const box = page.getByRole("textbox").last();
    await box.fill(turn.prompt);
    await box.press("Enter");
    await page.waitForTimeout(120 * turn.frames.length + 2500);
  }
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log(`${name} <- ${path}`);
}
await browser.close();
await saveTheme("light");
