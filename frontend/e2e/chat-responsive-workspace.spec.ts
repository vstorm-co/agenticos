import { test, expect } from "./fixtures";
import { AUTH_STATE } from "./helpers";

test.use({ storageState: AUTH_STATE });

test("sidebars yield in order before a workspace can cover the conversation", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto("/chat");
  // Preferences from other journeys must not change this test's starting layout.
  const expand = page.getByRole("button", { name: "Expand the sidebar", exact: true });
  if (await expand.isVisible()) await expand.click();
  const created = await page.request.post("/api/conversations", {
    data: { title: "Responsive workspace geometry" },
  });
  expect(created.ok()).toBe(true);
  const conversation: unknown = await created.json();
  if (
    !conversation ||
    typeof conversation !== "object" ||
    !("id" in conversation) ||
    typeof conversation.id !== "string"
  )
    throw new Error("Expected a conversation ID");
  const id = conversation.id;
  try {
    const message = await page.request.post(`/api/conversations/${id}/messages`, {
      data: { role: "user", content: "Keep this conversation visible beside its workspace." },
    });
    expect(message.ok()).toBe(true);
    await page.goto(`/chat?id=${id}`);
    await expect(page.getByRole("textbox", { name: "Type a message..." })).toBeVisible();
    await page.locator("[data-chat-files] button").click();
    const panel = page.locator("[data-workspace-panel]:visible");
    await expect(panel).toBeVisible();
    const nav = page.locator("[data-app-sidebar]");
    const list = page.locator("[data-conversation-sidebar]:visible");
    // The list starts folded until the reader opens it; opened, it stays open
    // wherever the width allows. Wide first, or the rail would open the sheet.
    await page.setViewportSize({ width: 1600, height: 900 });
    await page.getByRole("button", { name: "Expand conversations sidebar", exact: true }).click();
    for (const [width, navigationCollapsed, listCollapsed] of [
      [1600, false, false],
      [1340, false, true],
      [1100, true, true],
      [1024, true, true],
      [1600, false, false],
    ] as const) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(() => nav.getAttribute("data-collapsed"))
        .toBe(navigationCollapsed ? "" : null);
      if (listCollapsed)
        await expect(list).toHaveAttribute("data-conversation-sidebar", "collapsed");
      else await expect(list).not.toHaveAttribute("data-conversation-sidebar", "collapsed");
      await expect
        .poll(async () => {
          const chat = await page.locator("[data-chat-scroller]").boundingBox();
          const workspace = await panel.boundingBox();
          return chat && workspace && chat.width >= 360 && chat.x + chat.width <= workspace.x + 1;
        })
        .toBe(true);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(nav).not.toBeVisible();
    await expect(list).toHaveCount(0);
    await expect(panel).toBeVisible();
    await panel.getByRole("button", { name: "Close workspace", exact: true }).click();
    await expect(page.getByRole("textbox", { name: "Type a message..." })).toBeVisible();
  } finally {
    const deleted = await page.request.delete(`/api/conversations/${id}`);
    expect(deleted.ok()).toBe(true);
  }
});
