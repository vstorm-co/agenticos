import { expect, test } from "./fixtures";

import { AUTH_STATE, SEEDED_AGENT_NAME } from "./helpers";

test.use({ storageState: AUTH_STATE });

/**
 * The chat on a phone (#2066).
 *
 * What a real device does with the keyboard - iOS sliding it over the page,
 * Android shrinking the layout - is not something an emulated browser
 * reproduces, so this asserts the conditions those behaviours depend on rather
 * than the behaviours: a field no smaller than iOS's zoom threshold, a page
 * that does not scroll sideways, Enter that breaks a line on a touch keyboard,
 * and the controls a thumb needs.
 */
test.describe("Chat on a phone", () => {
  test("has a composer that does not zoom, scroll sideways or send on Enter", async ({ page }) => {
    await page.goto("/chat");
    await expect(page.getByText("Live")).toBeVisible();
    const input = page.getByRole("textbox", { name: /^Message / });
    await expect(input).toBeEnabled();

    const size = await input.evaluate((element) => parseFloat(getComputedStyle(element).fontSize));
    expect(size).toBeGreaterThanOrEqual(16);

    await expect(
      page.getByRole("button", { name: `Agent: ${SEEDED_AGENT_NAME}`, exact: true }),
    ).toBeVisible();
    const hints = page.locator("[data-chat-welcome-hints]");
    await expect(hints).toBeVisible();
    await input.tap();
    await expect(input).toBeFocused();
    // The starters step aside while the keyboard is up, leaving room for the message.
    await expect(hints).toBeHidden();
    const composer = page.locator(".composer-box");
    const before = await composer.boundingBox();
    if (!before) throw new Error("Expected the live composer on screen");
    await input.pressSequentially("one");
    expect((await composer.boundingBox())?.y).toBeCloseTo(before.y, 0);
    await input.press("Enter");
    await input.pressSequentially("two");
    // A rich editor: the newline is a <br>, which only innerText reads.
    await expect(input).toHaveText(/^one\ntwo\n?$/, { useInnerText: true });

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });

  test("keeps attachments in the compact menu and dictation beside the composer", async ({
    page,
  }) => {
    await page.goto("/chat");
    await expect(page.getByText("Live")).toBeVisible();
    await expect(page.getByRole("button", { name: "Voice input", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Add to message" }).tap();
    // A phone's menu is a bottom sheet, and voice stays beside the composer
    // rather than repeated in it.
    const menu = page.getByRole("dialog", { name: "Add to message" });
    await expect(menu.getByRole("button", { name: "Attach file", exact: true })).toBeVisible();
    await expect(menu.getByRole("button", { name: "Voice input", exact: true })).toHaveCount(0);
  });

  test("presses the attachment button and rows softly and respects reduced motion", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      localStorage.setItem(
        "motion-storage",
        JSON.stringify({ state: { motion: "system" }, version: 0 }),
      );
    });
    await page.goto("/chat");
    await expect(
      page.getByRole("button", { name: `Agent: ${SEEDED_AGENT_NAME}`, exact: true }),
    ).toBeVisible();
    const add = page.getByRole("button", { name: "Add to message" });
    await add.hover();
    await page.mouse.down();
    await expect(add).toHaveCSS("scale", "0.91");
    await page.mouse.up();
    const menu = page.getByRole("dialog", { name: "Add to message" });
    const file = menu.getByRole("button", { name: "Attach file", exact: true });
    await file.hover();
    await page.mouse.down();
    await expect(file).toHaveCSS("scale", "0.982");
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(file).toHaveCSS("scale", "none");
    await page.mouse.move(1, 1);
    await page.mouse.up();
    await expect(menu).toBeVisible();
  });

  test("keeps dictation and model selection available with either Call or Send", async ({
    page,
  }) => {
    await page.route(/\/api\/agents\/[^/]+\/voice(?:\?|$)/, (route) =>
      route.fulfill({ json: { available: true, transport: "webrtc", unavailable: null } }),
    );
    await page.goto("/chat?answerer=agenticos");
    await expect(
      page.getByRole("button", { name: `Agent: ${SEEDED_AGENT_NAME}`, exact: true }),
    ).toBeVisible();
    const composer = page.locator(".composer-box");
    const call = composer.getByRole("button", { name: "Start a voice call" });
    const microphone = composer.getByRole("button", { name: "Voice input" });
    const checkModelInSettings = async () => {
      await expect(composer.locator("[data-chat-model]")).toBeHidden();
      await page
        .locator("[data-phone-chat-bar]")
        .getByRole("button", { name: "Chat controls", exact: true })
        .tap();
      const settings = page.getByRole("dialog", { name: "Chat controls", exact: true });
      await settings.getByText("Settings", { exact: true }).tap();
      await settings.getByRole("button", { name: "Model", exact: true }).tap();
      const model = page.getByRole("dialog", { name: "Model", exact: true });
      await expect(model).toBeVisible();
      await model.getByRole("button", { name: "Back", exact: true }).tap();
      await settings.getByRole("button", { name: "Close", exact: true }).tap();
    };
    await expect(call).toBeVisible();
    await expect(microphone).toBeVisible();
    await checkModelInSettings();
    await expect(call).toBeVisible();
    await composer.getByRole("textbox").fill("A draft");
    await expect(composer.getByRole("button", { name: "Send message" })).toBeVisible();
    await expect(call).toHaveCount(0);
    await expect(microphone).toBeVisible();
    await checkModelInSettings();
    await expect(composer.getByRole("textbox")).toHaveText("A draft");
    await composer.getByRole("textbox").clear();
    await expect(call).toBeVisible();
  });
});
