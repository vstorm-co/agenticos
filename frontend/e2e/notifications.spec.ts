import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

import { AUTH_STATE, json, nowMatching, submitDialog } from "./helpers";

/**
 * The news in the Inbox (#1598): what happened, read by going where it leads or
 * all at once.
 *
 * `seed.setup.ts` stores four secrets through the Vault dialog, and every one
 * of them writes a mandatory `security_event` - the seed's own vault fixtures
 * double as this spec's seeded rows, so there is no dedicated notification
 * fixture to add. A test that needs an unread one stores its own: an earlier
 * run may have read the seed's.
 */

test.use({ storageState: AUTH_STATE });

const SECURITY_EVENT_SUMMARY = "A vault secret was created.";

function newRows(page: Page) {
  return page.getByRole("region", { name: "New", exact: true });
}

/** Store one throwaway secret through the Vault dialog - the cheapest real
 * action that writes a fresh, unread `security_event`. */
async function storeThrowawaySecret(page: Page, name: string) {
  await page.goto("/vault");
  await page.getByRole("button", { name: "Add key" }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Add a key" })).toBeVisible();

  await dialog.getByRole("button", { name: /^Something else/ }).click();
  await dialog.getByLabel(/^(Which one|Service)$/).click();
  await page.getByRole("option", { name: "Something else", exact: true }).click();

  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("textbox", { name: /API key/i }).fill("sk-e2eNOTIFnotarealkeyatallZZ99");
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Store key" }),
    path: "/api/secrets",
  });
}

/** The unread security event for a secret stored just now, readable back before the
 * Inbox asks: the write's response is sent before its transaction has finished. */
async function freshSecurityEvent(page: Page, name: string) {
  const before = await json<{ items: { id: string }[] }>(page.request, "/api/notifications");
  const known = new Set(before.items.map((item) => item.id));
  await storeThrowawaySecret(page, name);
  return nowMatching(
    page.request,
    "/api/notifications",
    (row) =>
      !known.has(row.id as string) &&
      row.summary === SECURITY_EVENT_SUMMARY &&
      row.read_at === null,
    "the unread security event for the secret just stored",
  );
}

test.describe("Notifications", () => {
  test("lists a security event as news, and takes it off once all is marked read", async ({
    page,
  }) => {
    await freshSecurityEvent(page, `e2e-notif-markall-${Date.now().toString(36)}`);

    await page.goto("/inbox");
    await expect(newRows(page).getByText(SECURITY_EVENT_SUMMARY).first()).toBeVisible();
    await newRows(page).getByRole("button", { name: "Mark all read" }).click();
    await expect(newRows(page)).toHaveCount(0);

    // Read is not gone: it is listed under Done.
    await page.getByRole("tab", { name: "Done" }).click();
    await expect(page.getByText(SECURITY_EVENT_SUMMARY).first()).toBeVisible();
  });

  test("a row leads where it happened without a reload, and is read by going there", async ({
    page,
  }) => {
    // Only this test's event is left unread, so it stands alone rather than stacked.
    await page.request.post("/api/notifications/mark-all-read");
    const fresh = await freshSecurityEvent(page, `e2e-notif-${Date.now().toString(36)}`);

    await page.goto("/inbox?filter=new");
    const row = newRows(page).getByRole("link", { name: new RegExp(SECURITY_EVENT_SUMMARY) });
    await expect(row).toHaveAttribute("href", /^\/vault(\?org=[0-9a-f-]{36})?$/);
    await page.evaluate(() => {
      (window as Window & { __survivedTheClick?: true }).__survivedTheClick = true;
    });

    await row.click();

    await expect(page).toHaveURL(/\/vault/);
    // A reloaded document loses this; a sub-route navigation keeps it.
    expect(
      await page.evaluate(
        () => (window as Window & { __survivedTheClick?: true }).__survivedTheClick,
      ),
    ).toBe(true);
    // Polled, not read once: the navigation and the server's acceptance of the
    // mark-read write are two different moments.
    await expect
      .poll(
        async () =>
          (
            await json<{ items: { id: string; read_at: string | null }[] }>(
              page.request,
              "/api/notifications",
            )
          ).items.find((item) => item.id === fresh.id)?.read_at,
        { message: "the row just opened was never marked read" },
      )
      .toBeTruthy();
  });
});
