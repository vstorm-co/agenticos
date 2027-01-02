import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import type { UsageStats } from "../src/types/stats";

import { AUTH_STATE, DASHBOARD_GREETING, pageHeading } from "./helpers";

test.use({ storageState: AUTH_STATE });

/**
 * Whether anything ever ran, which decides between the cards and the first steps.
 * The rest of the answer stays the server's: the journey spec may or may not have
 * created a run by now.
 */
async function answerFirstRun(page: Page, firstRunAt: string | null) {
  await page.route(/\/api\/stats\/usage(?:\?|$)/, async (route) => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    const usage = (await response.json()) as UsageStats;
    await route.fulfill({
      json: {
        ...usage,
        first_run_at: firstRunAt,
        total_runs: firstRunAt === null ? 0 : usage.total_runs,
      },
    });
  });
}

/**
 * The role-aware dashboard, as the seeded owner sees it.
 *
 * Deliberately not asserted: how many runs there are, or that there are none.
 * The journey spec creates a run and the suite may order itself either way -
 * and a lived-in dev database has real history. What is stable is the page's
 * core claim: every card resolves to data or to its empty state, and none of
 * them dresses a failed request as "no rows".
 */
test.describe("Dashboard", () => {
  // A usage read still in flight when a test ends must not fail it.
  test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

  test("slides one selection underline between dashboard views", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await page.goto("/dashboard?view=me");
    const strip = page.getByRole("group", { name: "Dashboard view" });
    await expect(strip).toHaveAttribute("data-indicator-ready");
    const transition = strip.evaluate(
      (element) =>
        new Promise<boolean>((resolve) => {
          const finish = (started: boolean) => {
            window.clearTimeout(timer);
            element.removeEventListener("transitionrun", onTransition);
            resolve(started);
          };
          const onTransition = (event: Event) => {
            if (
              event instanceof TransitionEvent &&
              event.pseudoElement === "::before" &&
              event.propertyName === "transform"
            )
              finish(true);
          };
          const timer = window.setTimeout(() => finish(false), 5_000);
          element.addEventListener("transitionrun", onTransition);
        }),
    );
    await strip.getByRole("button", { name: "Organization", exact: true }).click();
    expect(await transition).toBe(true);
    await expect(strip.getByRole("button", { name: "Organization", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  test("keeps the scope switcher in its place across views", async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem(
        "motion-storage",
        JSON.stringify({ state: { motion: "system" }, version: 0 }),
      );
    });
    await page.emulateMedia({ reducedMotion: "no-preference" });
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 });
      await page.goto("/dashboard?view=me");
      await expect(page.locator('[data-dashboard-view="me"]')).toBeVisible();
      const switcher = page.getByRole("group", { name: "Dashboard view" });
      const before = await switcher.boundingBox();
      expect(before).not.toBeNull();
      await switcher.getByRole("button", { name: "Organization", exact: true }).click();
      const panel = page.locator('[data-dashboard-view="org"]');
      await expect(panel).toBeVisible();
      await expect(page.locator("[data-changing]")).toHaveCount(0);
      if (width >= 768) {
        const period = await page
          .getByRole("button", { name: "Period", exact: true })
          .boundingBox();
        const tabs = await switcher.boundingBox();
        expect(period).not.toBeNull();
        expect(period?.y ?? Infinity).toBeLessThan((tabs?.y ?? 0) + (tabs?.height ?? 0));
        expect((period?.y ?? 0) + (period?.height ?? 0)).toBeGreaterThan(tabs?.y ?? Infinity);
      }
      await expect
        .poll(async () => Math.abs(((await switcher.boundingBox())?.y ?? -1) - (before?.y ?? 0)))
        .toBeLessThan(1);
      await page.emulateMedia({ reducedMotion: "reduce" });
      await switcher.getByRole("button", { name: "Me", exact: true }).click();
      await expect(page.locator('[data-dashboard-view="me"]')).toBeVisible();
      await expect(page.locator("[data-changing]")).toHaveCount(0);
      await page.emulateMedia({ reducedMotion: "no-preference" });
    }
  });

  test("loads a layout saved with a height, and never scrolls sideways", async ({ page }) => {
    await answerFirstRun(page, "2026-10-04T08:00:00Z");
    await page.route("**/api/me/dashboard-layout?*", (route) =>
      route.fulfill({
        json: {
          entries: [
            { widget: "agents", span: "s6", rows: "r3" },
            { widget: "spend", span: "s3", rows: "r2" },
          ],
        },
      }),
    );
    await page.goto("/dashboard?view=org");
    const heading = (name: string) => page.getByRole("heading", { name, exact: true });
    for (const width of [390, 1440, 2560]) {
      await page.setViewportSize({ width, height: 1000 });
      await expect(heading("Agents")).toBeVisible();
      await expect(heading("Costs")).toBeVisible();
      await expect(heading("When agents work")).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width,
      );
    }
  });

  test("offers the first steps before anything ran, on a phone too", async ({ page }) => {
    await answerFirstRun(page, null);
    await page.route("**/api/me/dashboard-layout?*", (route) =>
      route.fulfill({ status: 404, json: { error: { message: "No layout" } } }),
    );
    await page.route(
      (url) => url.pathname === "/api/me/onboarding",
      async (route) => {
        const response = await route.fetch();
        expect(response.ok()).toBe(true);
        await route.fulfill({
          json: { ...(await response.json()), dismissed: false, has_activity: false },
        });
      },
    );
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 });
      await page.goto("/dashboard?view=me");
      await expect(page.getByRole("heading", { name: "Get started", exact: true })).toBeVisible();
      await expect(page.getByRole("link", { name: "New chat", exact: true }).first()).toBeVisible();
      await expect(page.getByRole("heading", { name: "Agents to try", exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width,
      );
    }
    // A read still on its way would fail the next test.
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("shows the owner the organization, with data where the seed has any", async ({ page }) => {
    await answerFirstRun(page, "2026-10-04T08:00:00Z");
    const answered = page.waitForResponse(
      (response) => new URL(response.url()).pathname === "/api/stats/usage" && response.ok(),
    );
    // Everybody opens on their own view; the organization's is asked for.
    await page.goto("/dashboard?view=org");
    await answered;

    for (const name of ["Runs, results and costs", "Needs attention", "Agents", "Costs"])
      await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();

    // No agent is looked for by name: whether one ran before this spec depends on
    // the shard it lands in.
    await expect(page.getByText("Couldn't load this")).toHaveCount(0);
    // A read still on its way would fail the next test.
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("every card resolves, and none shows the error body", async ({ page }) => {
    // The view everybody opens on, their own.
    await page.goto("/dashboard");
    await expect(pageHeading(page, DASHBOARD_GREETING)).toBeVisible();

    // Settled: every widget skeleton is gone (they all carry role=status).
    await expect(page.getByRole("status", { name: "Loading" })).toHaveCount(0, {
      timeout: 20_000,
    });
    // Not one card shows the error body. A 502 rendering as an empty state is
    // the silent failure this page was designed against.
    await expect(page.getByText("Couldn't load this")).toHaveCount(0);
  });

  test("switching the period writes the URL, so the view travels", async ({ page }) => {
    // Their own view has no period to pick; the organization's has.
    await page.goto("/dashboard?view=org");

    await page.getByRole("button", { name: "Period", exact: true }).click();
    await page.getByRole("button", { name: "Last 7 days", exact: true }).click();

    await expect(page).toHaveURL(/period=7d/);
  });
});
