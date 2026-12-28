import { test, expect } from "./fixtures";
import {
  AUTH_STATE,
  LIVE_TABLE_NAME,
  PYTHON_EDITOR_WORKFLOW,
  SEEDED_AGENT_NAME,
  SEEDED_CONTEXT_NAME,
  SEEDED_KB_NAME,
  SEEDED_SKILL_NAME,
  nowListed,
  submitDialog,
} from "./helpers";
import { expectTouchTarget } from "./touch-hit";

test.use({ storageState: AUTH_STATE, hasTouch: true, isMobile: true, reducedMotion: "reduce" });

test("phone knowledge base shows every section without scrolling the tabs", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto("/rag");
  await page.getByRole("link", { name: `Open ${SEEDED_KB_NAME}`, exact: true }).click();
  await expect(page.getByRole("heading", { name: SEEDED_KB_NAME, exact: true })).toBeVisible();
  const sections = page.getByRole("tablist").filter({
    has: page.getByRole("tab", { name: "Sync sources", exact: true }),
  });
  const tabs = sections.getByRole("tab");
  await expect(tabs).toHaveCount(4);
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 844 });
    const bounds = await sections.boundingBox();
    expect(bounds).not.toBeNull();
    for (const tab of await tabs.all()) {
      await expect(tab).toBeInViewport({ ratio: 1 });
      expect(await tab.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      );
      const box = await tab.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(bounds!.x - 1);
      expect(box!.x + box!.width).toBeLessThanOrEqual(bounds!.x + bounds!.width + 1);
      expect(box!.height).toBeGreaterThanOrEqual(44);
    }
  }
  const sources = sections.getByRole("tab", { name: "Sync sources", exact: true });
  await sources.tap();
  await expect(sources).toHaveAttribute("aria-selected", "true");
  await expect(page).toHaveURL(/[?&]tab=sync/);
});

test("phone browser preview fits the final frame after a browse ends", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const image = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 750;
    canvas.height = 400;
    return canvas.toDataURL("image/jpeg");
  });
  const callId = "mobile-preview";
  await page.routeWebSocket("**/api/v1/ws/browse/mobile-audit/mobile-preview", (socket) => {
    socket.send(
      JSON.stringify({
        type: "browser_snapshot",
        task: "Read the handoff",
        can_control: false,
        trace: [
          { kind: "browser_opened", call_id: callId, step: 0 },
          { kind: "browser_finished", call_id: callId, step: 1, outcome: "done" },
        ],
        frame: { kind: "browser_frame", call_id: callId, step: 1, image },
      }),
    );
  });
  await page.goto("/browse/mobile-audit/mobile-preview");
  await expect(page.getByText("Read the handoff")).toBeVisible();
  const frame = page.getByRole("img", { name: "The agent's browser, as it is now" });
  await expect(frame).toBeVisible();
  const panel = page.getByRole("region").filter({ has: frame });
  const [panelBox, frameBox] = await Promise.all([panel.boundingBox(), frame.boundingBox()]);
  expect(panelBox).not.toBeNull();
  expect(frameBox).not.toBeNull();
  expect(panelBox!.y + panelBox!.height).toBeCloseTo(frameBox!.y + frameBox!.height, 0);
});

test("phone table controls fit, switch formats and persist a default view", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/tables");
  await page.getByRole("button", { name: "New table", exact: true }).first().click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /^Blank table/ })
    .click();
  const dialog = page.getByRole("dialog");
  const name = `Phone controls ${Date.now().toString(36)}`;
  await dialog.getByRole("textbox", { name: /^Name/ }).fill(name);
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create table", exact: true }),
    path: "/api/tables",
  });
  await nowListed(page.request, "/api/tables", "name", name);
  await expect(page).toHaveURL(/\/tables\/[^/?]+$/);
  const path = new URL(page.url()).pathname;
  await page.setViewportSize({ width: 320, height: 844 });
  const format = page.getByRole("combobox", { name: "Format", exact: true });
  // The phone starts in the table format with one card per record.
  await expect(format).toHaveText("Table");
  const actions = page.locator("[data-table-view-toolbar]");
  await actions.getByRole("button", { name: "Table", exact: true }).click();
  await expect(actions.getByRole("button", { name: "Cards", exact: true })).toBeVisible();
  await page.goto(`${path}?view=table`);
  await expect(format).toHaveText("Table");
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 844 });
    const view = page.getByRole("combobox", { name: "Select a table view", exact: true });
    // Saving a new view is one of the views menu's items, behind this button.
    const create = page.getByRole("button", { name: "Views", exact: true });
    const bounds = await Promise.all([format, view, create].map((item) => item.boundingBox()));
    for (const control of [format, view, create]) await expectTouchTarget(control);
    for (const box of bounds) {
      expect(box).not.toBeNull();
      expect(box?.y).toBeCloseTo(bounds[0]!.y, 0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    }
    expect(
      await view
        .locator("span")
        .first()
        .evaluate((element) => element.scrollWidth <= element.clientWidth),
    ).toBe(true);
    expect(
      await format
        .locator("span")
        .first()
        .evaluate((element) => element.scrollWidth <= element.clientWidth),
    ).toBe(true);
    const buttons = ["Table", "Search records", "Filter", "Sort", "View settings"].map((action) =>
      actions.getByRole("button", { name: action, exact: true }),
    );
    for (const button of buttons) await expectTouchTarget(button);
    const row = await Promise.all(buttons.map((button) => button.boundingBox()));
    const toggle = actions.getByRole("button", { name: "Search records", exact: true });
    await toggle.click();
    const search = page.getByPlaceholder("Search records", { exact: true });
    await expect(search).toBeFocused();
    const field = await search.boundingBox();
    expect(field!.height).toBeGreaterThanOrEqual(44);
    expect(field!.width).toBeGreaterThan(width - 80);
    await expect(search).toBeInViewport({ ratio: 1 });
    await toggle.click();
    await expect(search).toHaveCount(0);
    for (const box of row) {
      expect(box).not.toBeNull();
      expect(box?.y).toBeCloseTo(row[0]!.y, 0);
    }
  }
  await page.getByRole("button", { name: "View settings", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Set as default", exact: true })
    .click();
  await expect
    .poll(async () => {
      const response = await page.request.get(`/api${path}`);
      expect(response.ok()).toBe(true);
      const saved: { default_view_id: string | null } = await response.json();
      return saved.default_view_id;
    })
    .toBeTruthy();
  await page.goto(path);
  await expect(format).toHaveText("Table");
  await format.click();
  await page.getByRole("option", { name: "List", exact: true }).click();
  await expect(format).toHaveText("List");
  await page.goto(path);
  await expect(format).toHaveText("Table");
  await page.setViewportSize({ width: 320, height: 844 });
  const formatBox = await format.boundingBox();
  const picker = await page
    .getByRole("combobox", { name: "Select a table view", exact: true })
    .boundingBox();
  expect(picker?.y).toBeCloseTo(formatBox!.y, 0);
  await page.getByRole("button", { name: "Views", exact: true }).click();
  await page.getByRole("menuitem", { name: "Rename", exact: true }).click();
  const rename = page.getByRole("dialog");
  await rename.getByRole("textbox").fill("Phone view");
  await submitDialog(page, {
    dialog: rename,
    submit: rename.getByRole("button", { name: "Save", exact: true }),
    path: `/api${path}/views`,
    method: "PATCH",
  });
  // The trigger also carries the view's record count; the name is its first span.
  await expect(
    page
      .getByRole("combobox", { name: "Select a table view", exact: true })
      .locator("span")
      .first(),
  ).toHaveText("Phone view");
  expect((await page.request.post(`/api${path}/archive`)).ok()).toBe(true);
});

test("phone catalog filters leave room for search and keep their accessible state", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const catalogs = {
    "/agents": SEEDED_AGENT_NAME,
    "/skills": SEEDED_SKILL_NAME,
    "/context": SEEDED_CONTEXT_NAME,
    "/workflows": PYTHON_EDITOR_WORKFLOW,
    "/tables": LIVE_TABLE_NAME,
  };
  for (const [path, seed] of Object.entries(catalogs)) {
    await page.setViewportSize({ width: 320, height: 844 });
    await page.goto(path);
    // Measure after the page has replaced the loading state with the catalog rows.
    await expect(page.getByRole("main").getByText(seed, { exact: true })).toBeVisible();
    const row = page.locator('[data-slot="phone-resource-row"]').filter({ hasText: seed }).first();
    await expectTouchTarget(row);
    await expect(row.locator("svg.lucide-chevron-right")).toBeVisible();
    await expect(row.getByRole("img").last()).toHaveAccessibleName(/.+/);
    const search = page.locator("[data-search-input]").first();
    await expect(search).toBeVisible();
    const add = page.locator("[data-phone-create]");
    await expect(add).toBeVisible();
    const count = page.locator('[data-list-toolbar] [data-slot="list-count"]');
    await expect(count).toBeHidden();
    if (path === "/skills") {
      await search.fill(seed);
      await expect(add).toBeHidden();
      await expect(count).toBeVisible();
      await search.clear();
      await expect(count).toBeHidden();
      await search.blur();
      await expect(add).toBeVisible();
    }
    const filters = page.getByRole("button", { name: /^Filters/ }).first();
    const icon = filters.locator("svg").first();
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await expectTouchTarget(filters);
      const [box, input, target] = await Promise.all([
        filters.boundingBox(),
        search.boundingBox(),
        add.boundingBox(),
      ]);
      await expectTouchTarget(add);
      expect(input?.height).toBeCloseTo(box!.height, 0);
      expect(input!.y).toBeCloseTo(box!.y, 0);
      expect(input!.width).toBeGreaterThan(120);
      expect(input!.x + input!.width).toBeLessThanOrEqual(box!.x);
      expect(input!.y).toBeGreaterThan(844 - 150);
      expect(input!.y + input!.height).toBeLessThanOrEqual(844);
      expect(box!.x + box!.width).toBeLessThanOrEqual(target!.x - 8);
      expect(target!.y + target!.height / 2).toBeCloseTo(input!.y + input!.height / 2, 0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(width - 12);
      const mark = await icon.boundingBox();
      expect(mark!.y + mark!.height / 2).toBeCloseTo(box!.y + box!.height / 2, 0);
    }
    await expect(filters).toHaveAttribute("aria-haspopup", "dialog");
    await expect(filters).toHaveAttribute("aria-expanded", "false");
    await filters.tap();
    const panel = page.getByRole("dialog", { name: "Filters", exact: true });
    await expect(panel).toBeVisible();
    // Radix links the trigger only while the dialog exists and hides the background from AT.
    const panelId = await panel.getAttribute("id");
    expect(panelId).toBeTruthy();
    const trigger = page.locator(`button[aria-controls="${panelId}"]`);
    await expect(trigger).toHaveText("Filters");
    await expect(trigger).toHaveAttribute("aria-expanded", "true");
    if (path === "/agents") {
      await panel.getByRole("combobox", { name: "Filter by status" }).click();
      const published = page.getByRole("option", { name: "published", exact: true });
      await published.click();
    }
    await panel.getByRole("button", { name: "Done", exact: true }).click();
    await expect(panel).toHaveCount(0);
    await expect(filters).toHaveAttribute("aria-expanded", "false");
    if (path === "/agents") {
      await expect(filters).toHaveAccessibleName("Filters 1");
      const [buttonBox, iconBox, countBox] = await Promise.all([
        filters.boundingBox(),
        icon.boundingBox(),
        filters.getByText("1", { exact: true }).boundingBox(),
      ]);
      const centerY = buttonBox!.y + buttonBox!.height / 2;
      expect(iconBox!.y + iconBox!.height / 2).toBeCloseTo(centerY, 0);
      expect(countBox!.y + countBox!.height / 2).toBeCloseTo(centerY, 0);
    }
  }
});

test("a phone picks a list's view in its Filters sheet, beside a full-width search", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const lists = [
    { path: "/skills", view: "Show", tour: "skills-archived" },
    { path: "/workflows", view: "Filter by status", tour: "workflows-list" },
    { path: "/mcp-servers", view: "Connection state", tour: "mcp-archived" },
    { path: "/routines", view: "Show routines", tour: "routines-archived" },
  ];
  for (const { path, view, tour } of lists) {
    await page.setViewportSize({ width: 320, height: 844 });
    await page.goto(path);
    const search = page.locator("[data-phone-search] [data-search-input]");
    const filters = page.locator("[data-phone-search]").getByRole("button", { name: /^Filters/ });
    await expect(filters).toHaveAccessibleName("Filters");
    await expect(page.getByRole("combobox", { name: view })).toHaveCount(0);
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await expectTouchTarget(filters);
      const [input, button] = await Promise.all([search.boundingBox(), filters.boundingBox()]);
      expect(input!.width).toBeGreaterThan(120);
      expect(input!.x + input!.width).toBeLessThanOrEqual(button!.x);
      expect(button!.x + button!.width).toBeLessThanOrEqual(width - 12);
      await expect(page.locator(`[data-tour="${tour}"]`)).toBeInViewport({ ratio: 1 });
    }

    await filters.tap();
    const panel = page.getByRole("dialog", { name: "Filters", exact: true });
    await panel.getByRole("combobox", { name: view }).click();
    await page.getByRole("option", { name: "Archived", exact: true }).click();
    await panel.getByRole("button", { name: "Done", exact: true }).click();
    await expect(panel).toHaveCount(0);
    await expect(filters).toHaveAccessibleName("Filters 1");
    expect((await search.boundingBox())!.width).toBeGreaterThan(120);
  }
});

test("a context file opens on its own phone screen and returns to the list", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/context");
  const file = page
    .locator('[data-slot="phone-resource-row"]')
    .filter({ hasText: SEEDED_CONTEXT_NAME })
    .first();
  await file.tap();
  await expect(page).toHaveURL(/[?&]file=.+/);
  await expect(page.getByRole("heading", { name: SEEDED_CONTEXT_NAME, exact: true })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.locator("[data-phone-back]").tap();
  await expect(file).toBeVisible();
  await expect(page).not.toHaveURL(/[?&]file=.+/);
});

test("phone workflow cards and canvas give actions separate touch targets", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto("/workflows");
  const open = page.getByRole("link", { name: `Open ${PYTHON_EDITOR_WORKFLOW}`, exact: true });
  const card = page.locator("[data-row-shortcuts]").filter({ has: open });
  await expectTouchTarget(open);
  await expect(open.locator("svg.lucide-chevron-right")).toBeVisible();
  await expect(card.getByRole("button").first()).not.toBeInViewport();
  await card.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
  });
  await expect(card.getByRole("button").last()).toBeInViewport();
  const actions = [
    card.getByRole("link", { name: `Runs of ${PYTHON_EDITOR_WORKFLOW}` }),
    card.getByRole("button", { name: `Duplicate ${PYTHON_EDITOR_WORKFLOW}` }),
    card.getByRole("button", { name: `More for ${PYTHON_EDITOR_WORKFLOW}` }),
  ];
  for (const action of actions) await expectTouchTarget(action);
  const [runs, duplicate, more] = await Promise.all(actions.map((action) => action.boundingBox()));
  expect(runs!.x + runs!.width).toBeLessThanOrEqual(duplicate!.x);
  expect(duplicate!.x + duplicate!.width).toBeLessThanOrEqual(more!.x);
  await card.evaluate((element) => {
    element.scrollLeft = 0;
  });
  await open.tap();
  await expectTouchTarget(page.locator('[data-tour="workflow-add-step"]'));
  await expectTouchTarget(page.getByRole("button", { name: "Canvas options", exact: true }));
});
