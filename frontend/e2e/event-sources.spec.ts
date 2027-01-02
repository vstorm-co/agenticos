import { randomUUID } from "node:crypto";

import { expect, test } from "./fixtures";
import { AUTH_STATE } from "./helpers";
import { expectTouchTarget } from "./touch-hit";

test.use({ storageState: AUTH_STATE, hasTouch: true });

test("source forms pin actions on taller screens and scroll the whole sheet on short phones", async ({
  page,
}) => {
  const name = `Viewport source ${randomUUID()}`;
  const created = await page.request.post("/api/event-sources", {
    data: {
      name,
      provider: "webhook",
      auth: { method: "hmac" },
      credentials: { secret: "example-only" },
    },
  });
  expect(created.ok()).toBe(true);
  const { id } = (await created.json()) as { id: string };
  try {
    await page.goto("/event-sources");
    await expect(page.getByRole("heading", { name })).toBeVisible();
    for (const viewport of [
      { width: 1100, height: 540 },
      { width: 390, height: 540 },
      { width: 390, height: 480 },
    ]) {
      await page.setViewportSize(viewport);
      const phone = viewport.width === 390;
      const scrollsAsSheet = viewport.height === 480;
      const details = page.getByRole("dialog", { name: `Details — ${name}`, exact: true });
      const more = (phone ? details : page).getByRole("button", {
        name: `More actions for ${name}`,
        exact: true,
      });
      const edit = async () => {
        await more.click();
        await page.getByRole("menuitem", { name: "Edit", exact: true }).click();
      };
      if (phone) {
        const row = page.getByRole("main").getByRole("button", { name, exact: true });
        await expectTouchTarget(row);
        await row.tap();
        await expectTouchTarget(more);
      }
      const create = page
        .getByRole("main")
        .getByRole("button", { name: "Create new source", exact: true });
      for (const [open, titleText, action] of [
        [edit, `Edit ${name}`, "Save"],
        [() => create.click(), "Create new source", "Create source"],
      ] as const) {
        await open();
        const dialog = page.getByRole("dialog", { name: titleText, exact: true });
        const title = dialog.getByRole("heading");
        const submit = dialog.getByRole("button", { name: action, exact: true });
        const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
        await expect(title).toBeInViewport({ ratio: 1 });
        if (scrollsAsSheet) {
          await expect(dialog).toHaveCSS("overflow-y", "auto");
          await expect(submit).not.toBeInViewport();
        } else {
          await expect(submit).toBeInViewport({ ratio: 1 });
        }

        const deliveryId = dialog.getByRole("textbox", { name: /Delivery ID header/ });
        await deliveryId.scrollIntoViewIfNeeded();
        await expect(deliveryId).toBeInViewport({ ratio: 1 });
        if (scrollsAsSheet) {
          await expect(title).not.toBeInViewport();
          await submit.scrollIntoViewIfNeeded();
          await expect(deliveryId).toBeInViewport({ ratio: 1 });
        } else {
          await expect(title).toBeInViewport({ ratio: 1 });
        }
        await expect(submit).toBeInViewport({ ratio: 1 });
        await expect(cancel).toBeInViewport({ ratio: 1 });
        await cancel.click();
        await expect(dialog).toBeHidden();
        if (phone && open === edit) {
          await details.getByRole("button", { name: "Close", exact: true }).tap();
          await expect(details).toBeHidden();
        }
      }
    }
  } finally {
    await page.request.delete(`/api/event-sources/${id}`);
  }
});
