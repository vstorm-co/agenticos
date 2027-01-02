import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

import { AUTH_STATE, OWNER_EMAIL, openPhoneMenu, readAppearanceAs, submitDialog } from "./helpers";

/**
 * The column is the whole chrome now.
 *
 * Search, language, theme, the organization and the account used to live in a
 * top bar. They are all in the sidebar, and above `md` there is no top bar at
 * all — so every one of those controls is now reachable from exactly one place,
 * and a mistake in the move does not degrade the layout, it removes the ability
 * to switch organization or sign out.
 *
 * The organization is the one worth the most attention. Nothing about picking
 * the wrong one looks like an error: the agents, the keys and the run history
 * all render, they are simply somebody else's.
 */

test.use({ storageState: AUTH_STATE });

/** A second organization, so "switch" has somewhere to switch to. */
const SECOND_ORG = "E2E Second Org";

const ACCOUNT = new RegExp(OWNER_EMAIL);
const ORGANIZATION = /^Switch organization, current:/;

/** The persistent column. `<aside>` is the only complementary landmark here. */
function column(page: Page) {
  return page.getByRole("complementary");
}

test.describe("Sidebar", () => {
  test("carries every control the top bar used to, and the top bar is gone", async ({ page }) => {
    await page.goto("/dashboard");

    const sidebar = column(page);
    // The column's own row is the two *actions*: find something, and see what
    // happened. The language and the theme are settings, and they moved into
    // the account menu below - which is where somebody looks for a preference,
    // and where each one can be named rather than being an unlabelled glyph.
    await expect(sidebar.getByRole("button", { name: "Search" })).toBeVisible();
    // Notifications are the Inbox's own rows now, so the column has no bell.
    await expect(sidebar.getByRole("link", { name: /^Inbox/ })).toBeVisible();
    await expect(sidebar.getByRole("button", { name: /notifications/i })).toHaveCount(0);
    await expect(sidebar.getByRole("button", { name: ACCOUNT })).toBeVisible();
    await expect(sidebar.getByRole("button", { name: ORGANIZATION })).toBeVisible();
    await expect(sidebar.getByRole("button", { name: "Language" })).toHaveCount(0);

    // Organization context stays visible at the top, with account preferences below.
    await sidebar.getByRole("button", { name: ORGANIZATION }).click();
    await expect(page.getByRole("menuitem", { name: "Manage organizations" })).toBeVisible();
    await page.keyboard.press("Escape");

    await sidebar.getByRole("button", { name: ACCOUNT }).click();
    await expect(page.getByRole("menuitem", { name: "Manage organizations" })).toHaveCount(0);
    await expect(page.getByRole("menuitem", { name: /Appearance/ })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: /Language/ })).toBeVisible();
    await page.keyboard.press("Escape");

    // The point of the move: a 56px strip carrying one logo, on every page, is
    // vertical space nothing was buying.
    await expect(page.getByRole("banner")).toBeHidden();
  });

  test("search opens the palette ⌘K opens, not a second search", async ({ page }) => {
    await page.goto("/dashboard");

    await column(page).getByRole("button", { name: "Search" }).click();

    await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
  });

  test("switching organization from the sidebar persists after reload", async ({ page }) => {
    // Established on entry rather than cleaned up afterwards: a run that fails
    // half way leaves the next one a working starting point, and bootstrap only
    // ever creates the owner's personal organization.
    await ensureSecondOrganization(page);

    await page.goto("/dashboard");
    await column(page).getByRole("button", { name: ORGANIZATION }).click();
    await page.getByRole("menuitem", { name: SECOND_ORG }).click();

    // Everything org-scoped reads the selection back on the next page load, so
    // a menu that closed and a selection that took are different things. The
    // reload is what tells them apart, and `aria-current` is where the menu says
    // which one it is on.
    await page.reload();
    const switcher = column(page).getByRole("button", {
      name: `Switch organization, current: ${SECOND_ORG}`,
    });
    await expect(switcher).toBeVisible();
    await switcher.click();
    await expect(page.getByRole("menuitem", { name: SECOND_ORG })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });

  test.describe("on a phone", () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test("keeps the same controls in the slide-over", async ({ page }) => {
      // Below `md` the column is a drawer and the bar at the foot opens it.
      // If the moved controls had not come with it, a phone would have no way
      // to switch organization or sign out at all.
      await page.goto("/dashboard");

      await expect(page.locator("[data-phone-nav]")).toBeVisible();
      await expect(visible(page, ACCOUNT)).toHaveCount(0);

      await openPhoneMenu(page);

      // Organization selection and account preferences are both available in the
      // drawer. Search is deliberately not asserted here: the bottom tab
      // bar has always carried its own entrance to the same palette, so counting
      // them proves nothing about the drawer.
      await expect(visible(page, ACCOUNT)).toHaveCount(1);
      await expect(visible(page, ORGANIZATION)).toHaveCount(1);
      await visible(page, ORGANIZATION).click();
      await expect(page.getByRole("menuitem", { name: "Manage organizations" })).toBeVisible();
      await page.getByRole("menuitem", { name: "Manage organizations" }).click();
      await expect(page).toHaveURL(/\/orgs$/);
      await expect(visible(page, ORGANIZATION)).toHaveCount(0);
    });
  });
});

/**
 * The buttons on screen with this name.
 *
 * Both surfaces are in the DOM at every viewport — one of them display:none —
 * so a plain role query matches twice and says nothing about which one a phone
 * can actually reach.
 */
function visible(page: Page, name: string | RegExp) {
  return page.getByRole("button", { name }).locator("visible=true");
}

/** Create the second organization through the product, unless it is already there. */
async function ensureSecondOrganization(page: Page): Promise<void> {
  const response = await page.request.get("/api/orgs");
  expect(response.ok(), `/api/orgs answered ${response.status()}`).toBe(true);
  const { items } = (await response.json()) as { items: { name: string }[] };
  if (items.some((org) => org.name === SECOND_ORG)) return;

  await page.goto("/orgs?create=1");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Organization name").fill(SECOND_ORG);
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create", exact: true }),
    path: "/api/orgs",
  });
}

// A short visible viewport exercises the shared keyboard-height budget. This is
// a layout regression, not certification of a real device's virtual keyboard.
for (const theme of ["light", "dark"] as const) {
  test(`command palette keeps search and dismiss reachable in a short phone viewport in ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 420 });
    await readAppearanceAs(page, theme);
    await page.goto("/chat");
    await expect(page.getByRole("textbox", { name: /^Message / })).toBeEnabled();
    const beforeUrl = page.url();
    await page.keyboard.press("Control+k");
    const dialog = page.getByRole("dialog", { name: "Command palette" });
    await expect(dialog).toBeVisible();
    const input = dialog.getByRole("combobox");
    const close = dialog.getByRole("button", { name: "Close", exact: true });
    await expect(input).toBeFocused();
    await expect(close).toBeVisible();
    expect(
      await input.evaluate((element) => parseFloat(getComputedStyle(element).fontSize)),
    ).toBeGreaterThanOrEqual(16);
    const bounds = await dialog.boundingBox();
    const closeBounds = await close.boundingBox();
    const inputBounds = await input.boundingBox();
    if (!bounds || !closeBounds || !inputBounds)
      throw new Error("Expected reachable palette controls");
    expect(bounds.y).toBeGreaterThanOrEqual(0);
    expect(bounds.y + bounds.height).toBeLessThanOrEqual(420);
    expect(bounds.width).toBeLessThanOrEqual(390 - 16);
    // Controls keep their desktop size on a phone; a touch screen adds an
    // invisible 44px target round the close button (`touch-hit`).
    expect(closeBounds.width).toBeGreaterThanOrEqual(43.5);
    expect(closeBounds.height).toBeGreaterThanOrEqual(39.5);
    await expect(close).toHaveClass(/\btouch-hit\b/);
    expect(inputBounds.height).toBeGreaterThanOrEqual(39.5);
    expect(await dialog.evaluate((element) => getComputedStyle(element).boxShadow)).not.toBe(
      "none",
    );
    const footer = dialog.locator("[cmdk-root] > div").last();
    const footerBounds = await footer.boundingBox();
    if (!footerBounds) throw new Error("Expected a reachable palette footer");
    expect(footerBounds.y + footerBounds.height).toBeLessThanOrEqual(bounds.y + bounds.height);
    const results = dialog.getByRole("listbox");
    await expect
      .poll(() => results.evaluate((element) => element.scrollHeight > element.clientHeight))
      .toBe(true);
    await results.evaluate((element) => {
      element.scrollTop = element.scrollHeight;
    });
    expect((await input.boundingBox())?.y).toBeCloseTo(inputBounds.y, 0);
    expect((await footer.boundingBox())?.y).toBeCloseTo(footerBounds.y, 0);
    expect(await results.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await expect(close).toBeVisible();
    expect(page.url()).toBe(beforeUrl);
    await close.click();
    await expect(dialog).toBeHidden();
    expect(page.url()).toBe(beforeUrl);
  });
}
