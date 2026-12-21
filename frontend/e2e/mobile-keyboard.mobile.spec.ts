import { expect, test } from "./fixtures";
import { AUTH_STATE, seededChatAgent } from "./helpers";

declare global {
  interface Window {
    keyboardViewportFixture: { setGeometry(height: number, offsetTop: number): void };
  }
}

test.use({ storageState: AUTH_STATE, viewport: { width: 390, height: 844 } });

// Controls viewport measurements, not a real OS keyboard. This regression checks
// the product's layout when Safari's measurements change without timely events.
test("keeps the focused composer in a panned viewport and restores the header on blur", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const viewport = new (class extends EventTarget {
      height = 844;
      offsetTop = 0;
      scale = 1;
    })();
    Object.defineProperty(window, "visualViewport", { value: viewport });
    window.keyboardViewportFixture = {
      setGeometry(height, offsetTop) {
        viewport.height = height;
        viewport.offsetTop = offsetTop;
      },
    };
  });
  await page.goto("/chat?answerer=agenticos");
  await expect(seededChatAgent(page)).toBeVisible();
  const composer = page.locator(".composer-box");
  const editor = composer.getByRole("textbox");
  await expect(editor).toBeEditable();
  const header = page.locator("[data-phone-chat-top]");
  const menu = header.getByRole("button", { name: "Toggle menu", exact: true });
  await expect(menu).toBeVisible();
  await editor.focus();
  await page.evaluate(() => window.keyboardViewportFixture.setGeometry(420, 70));
  const shell = page.locator('[class*="top-[var(--app-top"]');
  await expect.poll(async () => (await shell.boundingBox())?.y).toBe(70);
  await expect.poll(async () => (await shell.boundingBox())?.height).toBe(420);
  // The keyboard, rather than a second CSS animation, provides the motion.
  await expect(page.locator("[data-chat-composer-region]")).toHaveCSS("transition-duration", "0s");
  await expect(page.locator("[data-chat-composer-region]")).toHaveCSS("padding-block-end", "8px");
  const box = await composer.boundingBox();
  if (!box) throw new Error("The focused composer must have visible bounds");
  expect(box.y).toBeGreaterThanOrEqual(70);
  expect(box.y + box.height).toBeLessThanOrEqual(490);
  // The floating controls move away while the keyboard occupies the viewport.
  await expect(header).toHaveCSS("visibility", "hidden");
  await expect(menu).toBeHidden();
  await expect(editor).toBeEmpty();
  await editor.fill("An unsent draft");
  await expect.poll(async () => (await composer.boundingBox())?.y).toBeCloseTo(box.y, 0);
  await editor.evaluate((element) => element.blur());
  await page.evaluate(() => window.keyboardViewportFixture.setGeometry(844, 0));
  await expect.poll(async () => (await shell.boundingBox())?.y).toBe(0);
  await expect.poll(async () => (await shell.boundingBox())?.height).toBe(844);
  await expect(menu).toBeInViewport({ ratio: 1 });
  await expect(menu).toBeVisible();
  await expect(editor).toHaveText("An unsent draft");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    ),
  ).toBe(0);
});

test("keeps the chat edge untinted above the rounded iOS keyboard", async ({ page }) => {
  await page.goto("/chat?answerer=agenticos");
  await expect(seededChatAgent(page)).toBeVisible();
  await page.evaluate(() => {
    const root = document.documentElement;
    root.dataset.shell = "ios";
    root.classList.remove("light");
    root.classList.add("dark");
  });
  const editor = page.locator(".composer-box").getByRole("textbox");
  await expect(editor).toBeEditable();
  await editor.focus();
  await expect(editor).toBeFocused();
  await page.setViewportSize({ width: 390, height: 509 });
  const dock = page.locator('html.dark[data-shell="ios"][data-typing] [data-chat-dock]');
  await expect(dock).toBeVisible();
  // The host continues the page colour around the keyboard. A gradient at
  // the bottom of the web view would introduce a seam at that boundary.
  expect(await dock.evaluate((el) => getComputedStyle(el, "::after").backgroundImage)).toBe("none");
});

test("reveals the phone menu from the greeting and remembers Developer", async ({ page }) => {
  await page.goto("/chat?answerer=agenticos");
  await expect(seededChatAgent(page)).toBeVisible();
  const greeting = page.locator("[data-chat-welcome-heading]");
  await expect(greeting).toBeVisible();
  const drag = (type: "touchstart" | "touchmove" | "touchend", x: number) =>
    greeting.evaluate(
      (target, { type, x }) => {
        const touch = new Touch({ identifier: 1, target, clientX: x, clientY: 300 });
        target.dispatchEvent(
          new TouchEvent(type, {
            bubbles: true,
            changedTouches: [touch],
            touches: type === "touchend" ? [] : [touch],
          }),
        );
      },
      { type, x },
    );
  await drag("touchstart", 160);
  const drawer = page.locator("[data-edge-drawer-panel]");
  const content = page.locator("[data-drawer-page]");
  for (const distance of [120, 65, 192]) {
    await drag("touchmove", 160 + distance);
    await expect(drawer).toBeVisible();
    expect((await content.boundingBox())?.x).toBeCloseTo(distance, 0);
    const width = await drawer.evaluate((el) => el.getBoundingClientRect().width);
    expect(width).toBeCloseTo(390 * 0.86, 0);
    const clipped = await drawer.evaluate((el) =>
      parseFloat(getComputedStyle(el).clipPath.split(" ")[1] ?? ""),
    );
    expect(clipped).toBeCloseTo(width - distance, 0);
  }
  await drag("touchend", 352);
  const developer = drawer.getByRole("button", { name: "Developer", exact: true });
  await expect(developer).toBeVisible();
  await expect(drawer.locator("[data-drawer-chats]")).toBeVisible();
  await expect(drawer.getByRole("link", { name: "Guided setup" })).toBeVisible();
  await expect(drawer.getByRole("link", { name: "Chat", exact: true })).toHaveCount(0);
  const agents = drawer.getByRole("link", { name: "Agents", exact: true });
  await expect(agents).toHaveCount(0);
  await expect(drawer.getByRole("link", { name: /^Inbox/ })).toBeVisible();
  await developer.tap();
  await expect(drawer.getByRole("button", { name: "Chat", exact: true })).toBeVisible();
  await expect(drawer.locator("[data-drawer-chats]")).toHaveCount(0);
  await expect(agents).toBeVisible();
  await drawer.getByRole("button", { name: "Close", exact: true }).tap();
  await expect(drawer).toHaveCount(0);
  await page.reload();
  await page.getByRole("button", { name: "Toggle menu" }).tap();
  await expect(agents).toBeVisible();
});

test("swipes back to the previous settings section without opening the drawer", async ({
  page,
}) => {
  await page.goto("/settings/profile");
  const section = page.locator("[data-phone-index]");
  await section.tap();
  const index = page.getByRole("dialog").getByRole("navigation");
  await expect(index.locator('a[aria-current="page"]')).toHaveAttribute(
    "href",
    /\/settings\/profile$/,
  );
  const account = index.getByRole("link").filter({ hasText: "Account & security" });
  await expect(account).toHaveAttribute("href", /\/settings\/account$/);
  await account.tap();
  await expect(page).toHaveURL(/\/settings\/account$/);
  await expect(index).toHaveCount(0);
  await expect(section).toHaveAccessibleName("Section: Account & security");
  await page.getByRole("main").evaluate((target) => {
    for (const [type, clientX] of [
      ["touchstart", 20],
      ["touchmove", 205],
      ["touchend", 205],
    ] as const) {
      const touch = new Touch({ identifier: 1, target, clientX, clientY: 240 });
      target.dispatchEvent(
        new TouchEvent(type, {
          bubbles: true,
          changedTouches: [touch],
          touches: type === "touchend" ? [] : [touch],
        }),
      );
    }
  });
  await expect(page).toHaveURL(/\/settings\/profile$/);
  await expect(section).toHaveAccessibleName("Section: Profile");
  await expect(page.locator("[data-edge-drawer-panel]")).toHaveCount(0);
});
