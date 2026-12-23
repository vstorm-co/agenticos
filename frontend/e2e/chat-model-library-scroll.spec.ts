import type { Locator } from "@playwright/test";
import { expect, test } from "./fixtures";
import { AUTH_STATE, seededChatAgent } from "./helpers";

test.use({ storageState: AUTH_STATE });

/** A bottom sheet fills the width and stays within the viewport. */
async function expectPhoneSheet(panel: Locator): Promise<void> {
  await expect(panel).toBeVisible();
  await expect
    .poll(() =>
      panel.evaluate((element) => {
        const rect = element.getBoundingClientRect();
        return Math.max(
          Math.abs(rect.left),
          Math.abs(innerWidth - rect.right),
          Math.abs(innerHeight - rect.bottom),
          12 - rect.top,
        );
      }),
    )
    .toBeLessThanOrEqual(0.5);
}

for (const width of [1440, 390, 320]) {
  test(`model library keeps its header while its lists scroll at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    // The real seeded agent proves the backend is present. Only the vendor's
    // variable-length catalog is controlled for this layout regression.
    const items = Array.from({ length: 40 }, (_, index) => ({
      id: `gpt-layout-${index + 1}`,
      name: `Layout model ${index + 1}`,
      context_length: 128_000,
    }));
    await page.route("**/api/providers/openai/models*", (route) =>
      route.fulfill({ json: { items, total: items.length, source: "live" } }),
    );
    await page.goto("/chat?answerer=agenticos");
    await expect(seededChatAgent(page)).toBeVisible();
    const phone = width < 768;
    const actions = page.getByRole("dialog", { name: "Add to message", exact: true });
    if (phone) await page.getByRole("button", { name: "Add to message", exact: true }).click();
    const model = phone
      ? actions.getByRole("button", { name: "Model", exact: true })
      : page.locator("[data-chat-model]");
    await model.click();
    const picker = phone
      ? page.getByRole("dialog", { name: "Model", exact: true })
      : page.locator("[data-chat-popover]");
    if (phone) await expectPhoneSheet(picker);
    const providers = picker.getByRole("group", { name: "Provider", exact: true });
    const providerSelector = picker.getByRole("combobox", { name: "Provider", exact: true });
    if (width < 640) {
      await expect(providers).toBeHidden();
      await providerSelector.click();
      await page.getByRole("option", { name: "OpenAI", exact: true }).click();
      await expect(providerSelector).toHaveText("OpenAI");
    } else {
      await providers.getByRole("button", { name: "OpenAI", exact: true }).click();
    }
    const search = picker.getByRole("combobox", { name: "Search models…", exact: true });
    await expect(search).toBeHidden();
    const toolbar = picker.locator("[data-model-toolbar]");
    const modelHeight = await picker
      .getByRole("listbox")
      .evaluate((element) => element.clientHeight);
    await toolbar.getByRole("button", { name: "Search models…", exact: true }).click();
    await expect(search).toBeVisible();
    await expect(search).toBeFocused();
    expect(
      await picker.getByRole("listbox").evaluate((element) => element.clientHeight),
    ).toBeLessThan(modelHeight);
    const list = picker.getByRole("listbox");
    await expect(list.getByRole("option", { name: /Layout model 40/ })).toHaveCount(1);
    await expect
      .poll(() => picker.evaluate((element) => element.scrollHeight - element.clientHeight))
      .toBeLessThanOrEqual(1);
    const initialSearch = await search.boundingBox();
    if (!initialSearch) throw new Error("Expected the model search in the open picker");
    const initialProvider = width < 640 ? await providerSelector.boundingBox() : null;
    await list.evaluate((element) => {
      element.scrollTop = element.scrollHeight;
    });
    await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await expect(list.getByRole("option").last()).toBeInViewport();
    if (width < 640) {
      await expect(providerSelector).toBeInViewport();
      if (!initialProvider) throw new Error("Expected the mobile provider selector");
      expect((await providerSelector.boundingBox())?.y).toBeCloseTo(initialProvider.y, 0);
    } else {
      await providers.evaluate((element) => {
        element.scrollTop = element.scrollHeight;
      });
    }
    expect((await search.boundingBox())?.y).toBeCloseTo(initialSearch.y, 0);
    expect(await picker.evaluate((element) => element.scrollTop)).toBe(0);
    await expect(
      picker.getByRole("button", { name: phone ? "Back" : "Close", exact: true }),
    ).toBeInViewport();
    await page.keyboard.press("Escape");
    await expect(search).toBeHidden();
    await expect(
      toolbar.getByRole("button", { name: "Search models…", exact: true }),
    ).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(picker).toHaveCount(0);
    await expect(model).toBeFocused();
  });
}
