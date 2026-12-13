/**
 * Screenshot console pages as the Northwind owner, for checking a seed and for the
 * README's sources.
 *
 *     node docs/assets/readme/seed/shoot.mjs <out-dir> <name>=<path>[@dark] ...
 *
 * Signs in on the local console (:3059), makes Northwind the active organization,
 * dismisses What's new, and shoots each path at 1440 x 900 at device scale 2.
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

const browser = await chromium.launch();
async function session(theme) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
    colorScheme: theme,
  });
  const page = await context.newPage();
  await page.goto(`${BASE}/login`, { timeout: 120000 });
  await page.getByLabel(/email/i).fill("admin@example.com");
  await page.getByLabel(/password/i).first().fill("admin123");
  await page.getByRole("button", { name: /sign in|log in/i }).first().click();
  await page.waitForURL((u) => !u.pathname.includes("login"), { timeout: 120000 });
  await page.evaluate(
    ([, theme]) => {
      localStorage.setItem("theme", theme);
    },
    [state.org, theme],
  );
  return page;
}
const pages = {};
for (const shot of shots) {
  const cut = shot.indexOf("=");
  const [name, rest] = [shot.slice(0, cut), shot.slice(cut + 1)];
  const [path, theme = "light"] = rest.split("@");
  pages[theme] ??= await session(theme);
  const page = pages[theme];
  // `?org=` makes Northwind the active organization, as an alert's link does.
  const url = new URL(BASE + path);
  url.searchParams.set("org", state.org);
  await page.goto(url.toString());
  await page.waitForTimeout(Number(process.env.WAIT ?? 12000));
  const got = page.getByRole("button", { name: "Got it" });
  if (await got.isVisible().catch(() => false)) {
    await got.click();
    await page.waitForTimeout(600);
  }
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log(`${name} <- ${path}`);
}
await browser.close();
