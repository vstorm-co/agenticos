import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { OWNER_EMAIL, OWNER_PASSWORD } from "./helpers";

/** Validate only the listing fields this pointer regression actually uses. */
function listingItems(value: unknown): Record<string, unknown>[] {
  if (!value || typeof value !== "object" || !("items" in value) || !Array.isArray(value.items)) {
    throw new Error("Expected a paginated listing");
  }
  return value.items.map((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      throw new Error("Expected a listing item");
    }
    return Object.fromEntries(Object.entries(item));
  });
}

function listingText(value: unknown): string {
  if (typeof value !== "string") throw new Error("Expected a string listing field");
  return value;
}

/** Wait for finite entrance animations, leaving live activity indicators alone. */
async function settleEntrances(page: Page) {
  await page.evaluate(async () => {
    const entrances = document
      .getAnimations()
      .filter((animation) => animation.effect?.getComputedTiming().iterations !== Infinity);
    await Promise.allSettled(entrances.map((animation) => animation.finished));
  });
}

/** Click where a person clicks, without Playwright scrolling around an overlay. */
async function clickCenter(page: Page, control: Locator) {
  await expect(control).toBeVisible();
  await expect(control).toBeEnabled();
  await settleEntrances(page);
  const box = await control.boundingBox();
  if (!box) throw new Error("The control has no visible bounds");
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
}

/** Visible controls must receive their own pointer events, including after scrolling. */
async function expectReachableButtons(page: Page): Promise<number> {
  await settleEntrances(page);
  const inspected = await page.getByRole("button").evaluateAll((buttons) =>
    buttons.flatMap((button) => {
      if (button.matches(":disabled, [aria-disabled='true']")) return [];
      const rect = button.getBoundingClientRect();
      const x = rect.x + rect.width / 2;
      const y = rect.y + rect.height / 2;
      if (!rect.width || !rect.height || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight)
        return [];
      // Overflow-clipped descendants of collapsed groups are still in the DOM.
      for (let parent = button.parentElement; parent; parent = parent.parentElement) {
        const style = getComputedStyle(parent);
        const bounds = parent.getBoundingClientRect();
        if (
          (style.overflowX !== "visible" && (x < bounds.left || x >= bounds.right)) ||
          (style.overflowY !== "visible" && (y < bounds.top || y >= bounds.bottom))
        )
          return [];
      }
      const hit = document.elementFromPoint(x, y);
      return hit && button.contains(hit)
        ? [null]
        : [
            {
              control: button.getAttribute("aria-label") || button.textContent?.trim(),
              blocker: hit?.getAttribute("class"),
            },
          ];
    }),
  );
  expect(
    inspected.filter((item) => item !== null),
    "another layer intercepts the center of a visible button",
  ).toEqual([]);
  return inspected.length;
}

test.describe("desktop pointer controls", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });
  test.beforeEach(async ({ page }) => {
    // A separate browser context exercises the actual console's desktop CSS,
    // without inspecting or controlling a running native app.
    await page.addInitScript(() => {
      window.__AGENTICOS_SHELL__ = {
        platform: "macos",
        window: "main",
        version: "0.2.0",
        vibrancy: false,
      };
    });
    await page.goto("/login");
    await page.getByLabel("Email", { exact: true }).fill(OWNER_EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(OWNER_PASSWORD);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/chat(?:\?.*)?$/, { timeout: 30_000 });
  });

  test("opens New agent and templates from their centers, then closes both dialogs", async ({
    page,
  }) => {
    const listing = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/agents" &&
        // The page also lists each kind of system agent, in a folded section.
        !new URL(response.url()).searchParams.has("kind") &&
        response.request().method() === "GET" &&
        // Dashboard's agent query may still be in flight after sign-in. Its
        // response body belongs to the document that goto is about to discard.
        new URL(response.request().headers()["referer"] ?? "about:blank").pathname.endsWith(
          "/agents",
        ),
    );
    await page.goto("/agents");
    const response = await listing;
    expect(response.ok()).toBe(true);
    const items = listingItems(await response.json());
    expect(items.length).toBeGreaterThan(0);
    await expect(page.locator("main")).toContainText(listingText(items[0]?.name));
    await expectReachableButtons(page);
    await clickCenter(page, page.getByRole("button", { name: "New agent", exact: true }));
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("textbox", { name: "Name", exact: true })).toBeVisible();
    await clickCenter(page, dialog.getByRole("button", { name: "Cancel", exact: true }));
    await expect(dialog).toBeHidden();
    await clickCenter(page, page.getByRole("button", { name: "Agent templates", exact: true }));
    await expect(dialog).toBeVisible();
    await clickCenter(page, dialog.getByRole("button", { name: "Close", exact: true }));
    await expect(dialog).toBeHidden();
  });

  for (const width of [1440, 900]) {
    test(`keeps buttons reachable across desktop pages and after scrolling at ${width}px`, async ({
      page,
    }) => {
      test.setTimeout(60_000); // Eight layouts with real data; keep each width independently bounded.
      await page.setViewportSize({ width, height: width === 900 ? 640 : 1000 });
      for (const [path, api] of [
        ["/agents", "/api/agents"],
        ["/projects", "/api/projects"],
        ["/skills", "/api/skills"],
        ["/context", "/api/context"],
        ["/rag", "/api/kb"],
        ["/documents", "/api/sandbox-workspaces/files"],
        ["/routines", "/api/triggers"],
        ["/runs", "/api/runs"],
      ] as const) {
        const data = page.waitForResponse(
          (response) =>
            new URL(response.url()).pathname === api && response.request().method() === "GET",
        );
        await page.goto(path);
        expect((await data).ok()).toBe(true);
        await expect(page.locator("main").getByRole("heading", { level: 1 }).first()).toBeVisible();
        const count = await expectReachableButtons(page);
        await page.locator("#main").evaluate((main) => {
          main.scrollTop = main.scrollHeight;
        });
        await expectReachableButtons(page);
        console.log(`${width}px ${path}: ${count} visible button elements checked`);
      }
    });
  }

  test("closes a recorded run from the center of its X button", async ({ page }) => {
    const listing = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/runs" &&
        response.request().method() === "GET" &&
        // Ignore Dashboard's still-in-flight listing from the previous document.
        new URL(response.request().headers()["referer"] ?? "about:blank").pathname.endsWith(
          "/runs",
        ),
    );
    await page.goto("/runs");
    const response = await listing;
    expect(response.ok()).toBe(true);
    const first = listingItems(await response.json())[0];
    test.skip(!first, "This deployment has no recorded runs yet");
    if (!first) return;
    await page.goto(`/runs?run=${encodeURIComponent(listingText(first.id))}`);
    const panel = page.getByRole("complementary", { name: "Run detail", exact: true });
    await expect(panel).toBeVisible();
    await expectReachableButtons(page);
    await clickCenter(
      page,
      panel.getByRole("button", { name: "Close the run detail", exact: true }),
    );
    await expect(panel).toBeHidden();
  });

  test("keeps an opened app below the native controls with a usable toolbar", async ({ page }) => {
    test.setTimeout(60_000);
    const listing = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/apps" && response.request().method() === "GET",
    );
    await page.goto("/apps");
    const response = await listing;
    expect(response.ok()).toBe(true);
    const app = listingItems(await response.json()).find(
      (item) => item.current_version !== null && typeof item.current_version === "object",
    );
    test.skip(!app, "This deployment has no published apps yet");
    if (!app) return;
    for (const width of [1440, 900]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(`/apps/${encodeURIComponent(listingText(app.id))}`);
      await expect(
        page.getByRole("heading", { name: listingText(app.title), exact: true }),
      ).toBeVisible();
      await expect(page.locator("iframe")).toBeVisible();
      const back = page.getByRole("link", { name: "Back to apps", exact: true });
      await expect(back).toBeVisible();
      const bounds = await back.boundingBox();
      expect(bounds?.y, "native controls occupy the first 48 pixels").toBeGreaterThanOrEqual(48);
      await expectReachableButtons(page);
      await clickCenter(page, page.getByRole("button", { name: "Share", exact: true }));
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();

      // The reserved row is native chrome; the web viewer stays edge to edge.
      await page.locator("html").evaluate((root) => root.removeAttribute("data-shell"));
      await expect(page.locator(".macos-window-controls")).toBeHidden();
      expect((await back.boundingBox())?.y).toBeLessThan(48);
      await clickCenter(page, back);
      await expect(page).toHaveURL(/\/apps$/);
    }
  });

  test("selects every desktop style from the account menu and keeps it after reload", async ({
    page,
  }, testInfo) => {
    test.setTimeout(60_000);
    await page.goto("/settings/profile");
    const appearance = page.locator('[data-tour="settings-appearance"]');
    await expect(appearance).toBeVisible();
    for (const theme of ["Light", "Dark"]) {
      await page.setViewportSize(
        theme === "Light" ? { width: 1440, height: 1000 } : { width: 900, height: 640 },
      );
      await appearance.getByRole("radio", { name: theme, exact: true }).click();
      for (const name of ["Standard", "Glass", "Graphite", "Midnight", "Paper"]) {
        await page
          .locator("aside")
          .getByRole("button", { name: new RegExp(OWNER_EMAIL) })
          .click();
        await page.getByRole("menuitem", { name: /^Appearance/ }).click();
        const item = page.getByRole("menuitemradio", { name, exact: true });
        await expect(item).toBeVisible();
        await item.click();
        if (name === "Standard")
          await expect(page.locator("html")).not.toHaveAttribute("data-look");
        else await expect(page.locator("html")).toHaveAttribute("data-look", name.toLowerCase());
        await expect(appearance.getByRole("radio", { name: new RegExp(`^${name}`) })).toBeChecked();
        await expect(appearance.getByRole("radio", { name: theme, exact: true })).toBeChecked();
      }
      await page.reload();
      await expect(appearance.getByRole("radio", { name: /^Paper/ })).toBeChecked();
      await expect(appearance.getByRole("radio", { name: theme, exact: true })).toBeChecked();
      await appearance.scrollIntoViewIfNeeded();
      await page
        .locator("aside")
        .getByRole("button", { name: new RegExp(OWNER_EMAIL) })
        .click();
      await page.getByRole("menuitem", { name: /^Appearance/ }).click();
      await expect(page.getByRole("menuitemradio", { name: "Paper", exact: true })).toBeChecked();
      await settleEntrances(page);
      await page.screenshot({ path: testInfo.outputPath(`appearance-${theme.toLowerCase()}.png`) });
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
    }
  });

  test("docks, resizes, maximizes and scrolls a large Files panel", async ({ page }) => {
    await page.setViewportSize({ width: 1680, height: 1000 });
    // Own the fixture: a fresh personal workspace need not contain any chats.
    const response = await page.request.post("/api/conversations", {
      data: { title: "Workspace scroll regression" },
    });
    expect(response.ok()).toBe(true);
    const conversation: unknown = await response.json();
    if (!conversation || typeof conversation !== "object" || !("id" in conversation)) {
      throw new Error("Expected a created conversation");
    }
    const id = listingText(conversation.id);
    let failed = false;
    try {
      // Files are intentionally disabled until a conversation has its first turn.
      const message = await page.request.post(`/api/conversations/${id}/messages`, {
        data: { role: "user", content: "Workspace scroll fixture" },
      });
      expect(message.ok()).toBe(true);
      await page.route(`**/api/conversations/${id}/workspace`, (route) =>
        route.fulfill({
          json: {
            scope: "conversation",
            backend: "state",
            owner_label: "This conversation",
            total: 120,
            bytes_total: 12000,
            bytes_limit: null,
            unreadable_reason: null,
            items: Array.from({ length: 120 }, (_, index) => ({
              path: `/report-${String(index).padStart(3, "0")}-${"long-name-".repeat(12)}.md`,
              size: 100,
              is_dir: false,
              modified_at: null,
              preview: null,
              thumbnail: null,
            })),
          },
        }),
      );
      await page.goto(`/chat?id=${encodeURIComponent(id)}&sidebar=workspace`);
      const composer = page.getByRole("textbox", { name: "Type a message...", exact: true });
      await expect(composer).toBeVisible();
      const expandConversations = page.getByRole("button", {
        name: "Expand conversations sidebar",
        exact: true,
      });
      const collapseConversations = page.getByRole("button", {
        name: "Collapse conversations sidebar",
        exact: true,
      });
      // Establish the wide-column starting point through the saved preference's own control.
      await expect(expandConversations.or(collapseConversations)).toBeVisible();
      if (await collapseConversations.isVisible()) await collapseConversations.click();
      await expect(expandConversations).toBeVisible();
      await settleEntrances(page);
      await page.getByRole("button", { name: "Open workspace", exact: true }).click();
      await page.getByRole("tab", { name: "Files", exact: true }).click();
      const panel = page.getByRole("tabpanel", { name: "Files", exact: true });
      const close = panel.getByRole("button", { name: "Close workspace", exact: true });
      await expect(panel.getByRole("treeitem")).toHaveCount(120);
      await settleEntrances(page);

      // The modal drawer hides background panels from the accessibility tree,
      // while their visible DOM geometry must remain unchanged behind it.
      const dockGeometry = () =>
        page.locator('[data-workspace-panel="files"]:visible').evaluate((element) => {
          const chat = element.closest(".chat-surface")?.getBoundingClientRect();
          const container = element.parentElement?.getBoundingClientRect();
          if (!chat || !container)
            throw new Error("The Files panel has no chat surface or container");
          const files = element.getBoundingClientRect();
          return {
            container: Math.round(container.width),
            files: Math.round(files.width),
            percentage: (100 * files.width) / container.width,
            rightGap: Math.round(chat.right - files.right),
          };
        });
      const resize = panel.getByRole("separator", { name: "Resize workspace" });
      const maximize = panel.getByRole("button", { name: "Expand workspace", exact: true });
      await expect.poll(async () => (await dockGeometry()).percentage).toBeCloseTo(55, 1);
      await expect.poll(async () => (await dockGeometry()).rightGap).toBe(0);
      const initialFiles = (await dockGeometry()).files;
      const handle = await resize.boundingBox();
      if (!handle) throw new Error("The docked Files panel has no visible resize handle");
      const x = handle.x + handle.width / 2;
      const y = handle.y + handle.height / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x - 40, y, { steps: 4 });
      await page.mouse.up();
      await expect
        .poll(async () => Math.abs((await dockGeometry()).files - initialFiles - 40))
        .toBeLessThanOrEqual(1);
      await expect.poll(async () => (await dockGeometry()).rightGap).toBe(0);
      const resizedFiles = (await dockGeometry()).files;
      await clickCenter(page, maximize);
      await expect.poll(async () => (await panel.boundingBox())?.width).toBe(1680);
      await clickCenter(page, panel.getByRole("button", { name: "Dock workspace" }));
      await expect.poll(dockGeometry).toMatchObject({ files: resizedFiles, rightGap: 0 });

      await resize.press("Home");
      await expect.poll(async () => (await dockGeometry()).percentage).toBeCloseTo(35, 1);
      await resize.press("End");
      await expect.poll(async () => (await dockGeometry()).percentage).toBeCloseTo(65, 1);

      const initialClose = await close.boundingBox();
      const before = await composer.boundingBox();
      const scrollport = panel.locator(".overflow-y-auto");
      const geometry = await panel.evaluate((element) => ({
        bottom: element.getBoundingClientRect().bottom,
        viewport: innerHeight,
        overflow: element.scrollWidth > element.clientWidth,
      }));
      expect(geometry.bottom).toBeLessThanOrEqual(geometry.viewport);
      expect(geometry.overflow).toBe(false);
      await scrollport.evaluate((element) => {
        element.scrollTop = element.scrollHeight;
      });
      await expect(panel.getByRole("treeitem").last()).toBeInViewport();
      expect(await close.boundingBox()).toEqual(initialClose);
      expect((await composer.boundingBox())?.y).toBe(before?.y);

      // At this width expansion uses a drawer, preserving room for both panes.
      await page.setViewportSize({ width: 1460, height: 1000 });
      await expect(expandConversations).toBeVisible();
      const beforeDrawer = await dockGeometry();
      await expandConversations.click();
      const conversations = page.getByRole("dialog", { name: "Chats", exact: true });
      await expect(conversations).toBeVisible();
      await expect(
        conversations.getByRole("button", { name: "Workspace scroll regression", exact: true }),
      ).toBeVisible();
      await expect.poll(dockGeometry).toEqual(beforeDrawer);
      await conversations.getByRole("button", { name: "Close", exact: true }).click();
      await expect(expandConversations).toBeVisible();
      await expect(resize).toBeVisible();
      expect(beforeDrawer.container - beforeDrawer.files).toBeGreaterThanOrEqual(360);

      // Only a genuinely narrow chat falls back to filling its own column.
      await page.setViewportSize({ width: 900, height: 1000 });
      await expect(maximize).toBeVisible();
      await expect(resize).toBeHidden();
      const constrained = await dockGeometry();
      expect(constrained.container).toBeLessThan(900);
      await expect
        .poll(() =>
          panel.evaluate((element) => {
            const column = element.parentElement?.getBoundingClientRect();
            if (!column) throw new Error("The workspace has no chat column");
            const bounds = element.getBoundingClientRect();
            return {
              left: Math.round(bounds.left - column.left),
              top: Math.round(bounds.top - column.top),
              right: Math.round(column.right - bounds.right),
              bottom: Math.round(column.bottom - bounds.bottom),
            };
          }),
        )
        .toEqual({ left: 0, top: 0, right: 0, bottom: 0 });
      await clickCenter(page, maximize);
      await expect
        .poll(() => panel.boundingBox())
        .toMatchObject({ x: 0, y: 0, width: 900, height: 1000 });
      await clickCenter(page, close);
      await expect(panel).toBeHidden();
    } catch (error) {
      failed = true;
      throw error;
    } finally {
      try {
        const removed = await page.request.delete(`/api/conversations/${id}`, { timeout: 5_000 });
        expect(removed.ok()).toBe(true);
      } catch (cleanupError) {
        if (!failed) throw cleanupError;
        // Preserve the geometry/pointer failure when the timed-out page cannot clean up.
        console.error(
          "Conversation fixture cleanup failed after the original test failure",
          cleanupError,
        );
      }
    }
  });
});
