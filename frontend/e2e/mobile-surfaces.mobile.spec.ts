import type { Page } from "@playwright/test";
import type { ArtifactDetail } from "../src/types/artifact";
import type { KBDocument } from "../src/types/knowledge-base";
import type { AgentRun, AgentRunList, CostSummary, ToolApproval } from "../src/types/runs";

import { expect, test } from "./fixtures";
import {
  AUTH_STATE,
  DRAFT_AGENT_NAME,
  OWNER_EMAIL,
  SEEDED_AGENT_NAME,
  SEEDED_CONTEXT_NAME,
  SEEDED_KB_NAME,
  SEEDED_PROJECT_NAME,
  SEEDED_SKILL_NAME,
  openPermissionMatrix,
  seededChatAgent,
} from "./helpers";
import { contentFits, expectTouchTarget } from "./touch-hit";

async function expectContained(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    ),
  ).toBe(0);
  const main = page.locator("main");
  await expect(main).toBeVisible();
  expect(await main.evaluate((element) => element.scrollWidth - element.clientWidth)).toBe(0);
  expect((await main.boundingBox())?.y).toBeGreaterThanOrEqual(0);
}

for (const platform of ["ios", "android"] as const) {
  test.describe(`${platform} surfaces`, () => {
    test.use({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
      storageState: AUTH_STATE,
    });
    test.beforeEach(async ({ page }) => {
      await page.addInitScript((platform) => {
        window.__AGENTICOS_SHELL__ = {
          platform,
          window: "main",
          version: "0.1.0",
          vibrancy: false,
        };
        document.addEventListener("DOMContentLoaded", () => {
          // Exercise the layout contracts around a notch/status bar and home indicator.
          document.documentElement.style.setProperty(
            "--shell-inset-top",
            platform === "ios" ? "54px" : "28px",
          );
          document.documentElement.style.setProperty("--shell-inset-bottom", "24px");
        });
      }, platform);
      // Reuse the authenticated setup: these layout checks must not exhaust
      // the real sign-in rate limit with a new session before every test.
      await page.goto("/dashboard");
      await expect(page.getByRole("dialog", { name: "We use cookies" })).toHaveCount(0);
      await expect(page).toHaveURL(/\/dashboard(?:\?.*)?$/, { timeout: 30_000 });
      // The phone app opens the composer only after the account agreed to AI processing.
      expect((await page.request.post("/api/users/me/ai-processing/consent")).ok()).toBe(true);
    });

    test("leaves room for close next to a sheet title with an icon and help", async ({ page }) => {
      await page.setViewportSize({ width: 320, height: 660 });
      await page.goto("/datasets");
      await page.getByRole("button", { name: "New dataset", exact: true }).tap();
      const sheet = page.getByRole("dialog");
      const title = sheet.getByRole("heading", { name: "New dataset" });
      await expect(title).toBeVisible();
      const close = sheet.locator('[data-slot="dialog-close"]');
      const [headingBox, closeBox] = await Promise.all([title.boundingBox(), close.boundingBox()]);
      if (!headingBox || !closeBox) throw new Error("Missing dataset sheet controls");
      expect(closeBox.x).toBeGreaterThanOrEqual(headingBox.x + headingBox.width);
      await expectTouchTarget(close);
      await close.tap();
      await expect(sheet).toBeHidden();
    });

    test("keeps a short form usable when the phone keyboard takes half the screen", async ({
      page,
    }) => {
      await page.setViewportSize({ width: 320, height: 660 });
      await page.goto("/agents");
      await page.getByRole("button", { name: "New agent", exact: true }).tap();
      const sheet = page.getByRole("dialog");
      const name = sheet.getByRole("textbox").first();
      await name.tap();
      await page.setViewportSize({ width: 320, height: 373 });
      await name.fill("Test assistant");
      await expect(name).toBeFocused();
      // A pinned footer can cover the input even when its bounding box fits.
      await expect
        .poll(() =>
          name.evaluate((field) => {
            const box = field.getBoundingClientRect();
            return [box.top + 2, box.bottom - 2].every(
              (y) => document.elementFromPoint(box.left + box.width / 2, y) === field,
            );
          }),
        )
        .toBe(true);
      await sheet.getByRole("button", { name: "More options" }).tap();
      const cancel = sheet.getByRole("button", { name: "Cancel", exact: true });
      await cancel.scrollIntoViewIfNeeded();
      await expect(cancel).toBeInViewport({ ratio: 1 });
      await cancel.tap();
      await expect(sheet).toBeHidden();
    });

    test("opens notifications from the drawer and keeps the inbox inside the phone", async ({
      page,
    }) => {
      await page.route("**/api/notifications/unread-count", async (route) =>
        route.fulfill({ json: { count: 30, approximate: false } }),
      );
      await page.route("**/api/notifications?*", async (route) =>
        route.fulfill({ json: { items: [], next_cursor: null } }),
      );
      await page.route("**/api/notifications", async (route) =>
        route.fulfill({
          json: {
            items: Array.from({ length: 30 }, (_, index) => ({
              id: `phone-notification-${index}`,
              event_type: "run_completed",
              summary: `Notification ${index + 1}: an agent finished its work`,
              context_url: "/agents",
              read_at: "2026-10-24T00:00:00Z",
              created_at: "2026-10-24T00:00:00Z",
            })),
            next_cursor: null,
          },
        }),
      );
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await expect(
          page.getByRole("banner").getByRole("button", { name: /^Notifications/ }),
        ).toHaveCount(0);
        await page.getByRole("button", { name: "Toggle menu" }).tap();
        const drawer = page
          .getByRole("dialog")
          .filter({ has: page.getByRole("navigation", { name: "Primary" }) });
        const bell = drawer.getByRole("button", { name: "Notifications, 30 unread", exact: true });
        await expectTouchTarget(bell);
        await bell.tap();
        const panel = page.getByRole("dialog", { name: "Notifications", exact: true });
        await expect(panel).toBeVisible();
        await expect(
          panel.getByText("Notification 1: an agent finished its work", { exact: true }),
        ).toBeVisible();
        // The inbox can finish loading while its sheet is still sliding up.
        await expect(async () => {
          const box = await panel.boundingBox();
          if (!box) throw new Error("Notifications has no bounds");
          expect(box.x).toBeGreaterThanOrEqual(0);
          expect(box.x + box.width).toBeLessThanOrEqual(width);
          expect(box.y).toBeGreaterThanOrEqual(platform === "ios" ? 54 : 28);
          expect(box.y + box.height).toBeLessThanOrEqual(844);
        }).toPass({ timeout: 2000 });
        const list = panel.locator(".overflow-y-auto");
        expect(await list.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(
          true,
        );
        await list.evaluate((element) => {
          element.scrollTop = element.scrollHeight;
        });
        await expect(
          panel.getByText("Notification 30: an agent finished its work", { exact: true }),
        ).toBeInViewport();
        if (width === 320)
          await page.screenshot({ path: test.info().outputPath("notifications-drawer-320.png") });
        const close = panel.getByRole("button", { name: "Close", exact: true });
        await expectTouchTarget(close);
        await close.tap();
        await expect(panel).toHaveCount(0);
        await expect(bell).toHaveAttribute("aria-expanded", "false");
        await drawer.getByRole("button", { name: "Close", exact: true }).tap();
        await expect(drawer).toHaveCount(0);
      }
    });

    test("keeps core navigation, menus and phone actions reachable", async ({ page }) => {
      test.setTimeout(60_000);
      const views = page.getByRole("group", { name: "Dashboard view" });
      for (const name of ["Me", "Organization", "Deployment"]) {
        await expectTouchTarget(views.getByRole("button", { name, exact: true }));
      }
      const dismiss = page.getByRole("button", { name: /^Hide the tip/ }).first();
      if (await dismiss.count()) {
        // The dashboard can redraw the tip between finding and measuring its button.
        await expect(async () => {
          await expectTouchTarget(dismiss);
          await expect(dismiss).toHaveCSS("opacity", "1");
        }).toPass({ timeout: 5000 });
      }
      await page.goto("/agents");
      const draft = page.getByRole("link", { name: `Open ${DRAFT_AGENT_NAME}`, exact: true });
      await expectTouchTarget(draft);
      const clones: string[] = [];
      page.on("request", (request) => {
        if (request.method() === "POST" && /\/api\/agents\/[^/]+\/clone$/.test(request.url())) {
          clones.push(request.url());
        }
      });
      await draft.tap();
      await expect(page.getByRole("heading", { level: 1 })).toContainText(DRAFT_AGENT_NAME);
      const more = page.getByRole("button", { name: "More page actions", exact: true });
      await expectTouchTarget(more);
      await more.tap();
      const actions = page.getByRole("dialog", { name: "More page actions", exact: true });
      await expectTouchTarget(actions.getByRole("button", { name: "Duplicate", exact: true }));
      await page.keyboard.press("Escape");
      await expect(actions).toBeHidden();
      expect(clones).toEqual([]);
      await page.goto("/agents");
      await page.getByRole("button", { name: "New agent", exact: true }).tap();
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await expectContained(page);
      await dialog.getByRole("button", { name: "Cancel", exact: true }).tap();
      await expect(dialog).toBeHidden();

      await page.goto("/chat");
      const picker = seededChatAgent(page);
      await expectTouchTarget(picker);
      await picker.tap();
      const agents = page.getByRole("radiogroup", { name: "Agent", exact: true });
      await expect(agents.getByRole("radio", { name: SEEDED_AGENT_NAME })).toBeChecked();
      await page.keyboard.press("Escape");
      await expect(agents).toBeHidden();
      await page.getByRole("button", { name: "Add to message", exact: true }).tap();
      // On a phone the main chat's `+` is an action sheet from the bottom edge.
      const attachmentMenu = page.getByRole("dialog", { name: "Add to message", exact: true });
      const attachmentActions =
        platform === "ios" ? ["Camera", "Photos", "Files"] : ["Attach file"];
      for (const name of attachmentActions) {
        await expect(attachmentMenu.getByRole("button", { name, exact: true })).toBeVisible();
      }
      const close = attachmentMenu.getByRole("button", { name: "Close", exact: true });
      await expectTouchTarget(close);
      const bounds = await close.boundingBox();
      if (!bounds) throw new Error("Missing attachment sheet close button");
      expect(bounds.x).toBeGreaterThan((page.viewportSize()?.width ?? 390) / 2);
      await close.tap();
      await expect(attachmentMenu).toHaveCount(0);
      await expectContained(page);
    });

    test("uses touch targets throughout settings and preserves the viewport", async ({ page }) => {
      test.setTimeout(60_000);
      await page.goto("/settings/profile");
      await expectTouchTarget(page.getByRole("radio", { name: /^Standard/ }));
      const theme = page
        .locator('[data-tour="settings-appearance"]')
        .getByRole("radio", { name: "Dark", exact: true });
      await theme.scrollIntoViewIfNeeded();
      await expectTouchTarget(theme);
      await theme.tap();
      await expect(theme).toBeChecked();
      await expectContained(page);
      await page.setViewportSize({ width: 320, height: 844 });
      const section = page.getByRole("button", { name: "Section: Profile" });
      await expectTouchTarget(section);
      // Only the section picker should be visible. The desktop strip must
      // not reappear when the phone indicator styles load.
      const desktopTabs = page.locator('[data-tour="settings-tabs"] nav');
      await expect(desktopTabs).toBeHidden();
      await section.tap();
      const notifications = page
        .getByRole("dialog")
        .getByRole("link", { name: "Notifications", exact: true });
      await expectTouchTarget(notifications);
      await notifications.tap();
      await expect(page).toHaveURL(/\/settings\/notifications$/);
      const switches = page.getByRole("switch");
      await expect(switches.first()).toBeVisible();
      for (const control of await switches.all()) await expectTouchTarget(control);
      const description = await page
        .getByText("An agent run stops because a spending limit was reached.", { exact: true })
        .boundingBox();
      const toggle = await page.getByRole("switch", { name: "Budget alerts" }).boundingBox();
      expect(toggle).not.toBeNull();
      expect(description).not.toBeNull();
      expect(toggle!.x).toBeGreaterThanOrEqual(description!.x + description!.width);
      await expectContained(page);
      await page.goto("/settings/mcp");
      const browser = page.getByRole("radio", { name: "Through the browser", exact: true });
      await browser.scrollIntoViewIfNeeded();
      await expectTouchTarget(browser);
      const copy = page.getByRole("button", { name: "Copy", exact: true }).first();
      await expectTouchTarget(copy);
      await expect(desktopTabs).toBeHidden();
      const main = page.getByRole("main");
      await expect(main.getByRole("combobox").filter({ hasText: "Claude Code" })).toBeVisible();
      await expect(main.getByRole("tab", { name: "Claude Code", exact: true })).toHaveCount(0);
      await copy.scrollIntoViewIfNeeded();
      await expect(copy).toBeInViewport({ ratio: 1 });
      // The invisible touch ring must not intercept text selection in the URL.
      const serverUrl = page.getByRole("main").locator("pre").first();
      await expect(serverUrl).toBeInViewport({ ratio: 1 });
      expect(
        await serverUrl.evaluate((element) => {
          const { left, top, width, height } = element.getBoundingClientRect();
          return element.contains(document.elementFromPoint(left + width / 2, top + height / 2));
        }),
      ).toBe(true);
      await expectContained(page);
    });

    test("fits the search and status filter on the phone agent catalog", async ({ page }) => {
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto("/agents");
        // The toolbar mounts before the catalog query settles. Interact with
        // the loaded seeded page, including after the viewport/navigation change.
        const agent = page.getByRole("link", { name: `Open ${SEEDED_AGENT_NAME}`, exact: true });
        const draft = page.getByRole("link", { name: `Open ${DRAFT_AGENT_NAME}`, exact: true });
        const title = agent.getByText(SEEDED_AGENT_NAME, { exact: true });
        await expect(title).toBeVisible();
        await expect(draft).toBeVisible();
        await expectTouchTarget(agent);
        const search = page.getByRole("textbox", { name: "Search agents" });
        const filters = page.getByRole("button", { name: /^Filters(?: \d+)?$/ });
        await expectTouchTarget(search);
        await expectTouchTarget(filters);
        const [searchBox, filtersBox] = await Promise.all([
          search.boundingBox(),
          filters.boundingBox(),
        ]);
        if (!searchBox || !filtersBox) throw new Error("Expected the agent toolbar bounds");
        expect(searchBox.width).toBeGreaterThan(120);
        expect(filtersBox.y).toBeCloseTo(searchBox.y, 0);
        expect(searchBox.x + searchBox.width).toBeLessThanOrEqual(filtersBox.x);
        expect(filtersBox.x + filtersBox.width).toBeLessThanOrEqual(width);

        await filters.tap();
        const panel = page.getByRole("dialog", { name: "Filters", exact: true });
        const status = panel.getByRole("combobox", { name: "Filter by status" });
        await expectTouchTarget(status);
        await status.tap();
        await page.getByRole("option", { name: "published", exact: true }).tap();
        await expect(status).toContainText("published");
        await panel.getByRole("button", { name: "Done", exact: true }).tap();
        await expect(panel).toBeHidden();
        await expect(filters).toHaveAccessibleName("Filters 1");
        await expect(draft).toHaveCount(0);
        await expect(title).toBeVisible();
        expect(await title.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
          true,
        );
        await expectContained(page);
        await page.screenshot({ path: test.info().outputPath(`agent-filters-${width}.png`) });
      }
    });

    test("fits approval summaries and touch actions on a narrow Inbox", async ({ page }) => {
      const message =
        "The renewal proposal is ready. Could the account team check the updated terms before we share it with the customer?";
      const lastLine = "Let us also confirm the timeline before sending.";
      const approval: ToolApproval = {
        id: "00000000-0000-4000-8000-000000000003",
        run_id: "00000000-0000-4000-8000-000000000002",
        agent_id: "00000000-0000-4000-8000-000000000001",
        agent_name: "Account agent",
        tool_id: "send_chat_message",
        tool_args: { text: `${message.repeat(4)}\n\n${lastLine}` },
        may_approve: true,
        subagent_name: null,
        subagent_agent_id: null,
        status: "pending",
        decided_by_user_id: null,
        decided_at: null,
        decided_via: "click",
        note: null,
      };
      await page.route(/\/api\/approvals(?:\?|$)/, (route) =>
        route.fulfill({ json: { items: [approval], total: 1 } }),
      );
      await page.setViewportSize({ width: 320, height: 844 });
      await page.goto("/inbox");
      const queue = page.getByRole("region", { name: "Approval requests" });
      // The request itself unfolds the call's arguments; there is no Details button.
      const details = queue.getByRole("button", { name: /wants to/ });
      await expect(details).toHaveAttribute("aria-expanded", "false");
      await expectTouchTarget(queue.getByRole("button", { name: "Approve", exact: true }));
      await expectTouchTarget(queue.getByRole("button", { name: "Reject", exact: true }));
      await expectContained(page);
      await details.tap();
      await expect(details).toHaveAttribute("aria-expanded", "true");
      await expect(queue.getByText(lastLine, { exact: true })).toBeVisible();
    });

    test("keeps organization actions and sections reachable", async ({ page }) => {
      await page.goto("/orgs");
      const open = page.getByRole("link", { name: /^Open / }).first();
      await expect(open).toBeVisible();
      const href = await open.getAttribute("href");
      if (!href) throw new Error("Expected the seeded organization's member link");
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto(href);
        const members = page.getByRole("region", { name: "Members", exact: true });
        const owner = members
          .getByRole("button", { name: /^Details for / })
          .filter({ hasText: "(you)" });
        await expectTouchTarget(owner);
        await owner.tap();
        const details = page.getByRole("dialog").filter({ hasText: OWNER_EMAIL });
        await expect(details.getByText(OWNER_EMAIL, { exact: true })).toBeVisible();
        await details.getByRole("button", { name: "Close", exact: true }).tap();
        await expect(details).toBeHidden();
        const edit = page.getByRole("button", { name: "Edit workspace", exact: true });
        const invite = members.getByRole("button", { name: "Invite teammate", exact: true });
        const roles = page
          .getByRole("navigation", { name: "Organizations", exact: true })
          .getByRole("link", { name: "Roles", exact: true });
        const actions = page.getByRole("button", { name: "More page actions", exact: true });
        await expectTouchTarget(actions);
        await actions.tap();
        const sheet = page.getByRole("dialog", { name: "More page actions" });
        await expect(sheet).toBeVisible();
        await expect(async () => {
          const bounds = await sheet.boundingBox();
          expect(bounds?.width).toBe(width);
          if (bounds) expect(bounds.y + bounds.height).toBeCloseTo(844, 0);
        }).toPass({ timeout: 2000 });
        await expectTouchTarget(edit);
        await page.keyboard.press("Escape");
        await expect(sheet).toBeHidden();
        await expect(actions).toHaveAttribute("aria-expanded", "false");
        await expectTouchTarget(invite);
        await expect(page.getByRole("button", { name: "Invite link", exact: true })).toBeHidden();
        await invite.tap();
        for (const name of ["Invite teammate", "Invite link"]) {
          await expectTouchTarget(page.getByRole("menuitem", { name, exact: true }));
        }
        await page.keyboard.press("Escape");
        await expect(page.getByRole("menu")).toHaveCount(0);
        await expect(roles).toBeVisible();
        await expectContained(page);
        await page.screenshot({
          path: test.info().outputPath(`organization-actions-${width}.png`),
        });
        await roles.tap();
        await openPermissionMatrix(page);
        await expectContained(page);
      }
    });

    test("uses the full service header and contains collapsed settings and bottom menus", async ({
      page,
    }) => {
      await page.goto("/orgs");
      const open = page.getByRole("link", { name: /^Open / }).first();
      await expect(open).toBeVisible();
      const href = await open.getAttribute("href");
      if (!href) throw new Error("Expected the seeded organization's member link");
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto(`${href}?tab=assistant`);
        const heading = page.getByRole("button", { name: "Console for each role", exact: true });
        await expect(heading).toBeVisible();
        const card = page.locator('section[data-slot="service-card"]').filter({ has: heading });
        const header = card.locator("header");
        await header.click({ position: { x: 6, y: 6 } });
        await expect(heading).toHaveAttribute("aria-expanded", "true");
        await heading.press("Tab");
        await page.keyboard.press("Shift+Tab");
        await expect(heading).toBeFocused();
        await expect(heading).toHaveCSS("user-select", "none");
        expect(
          await heading.evaluate((element) => getComputedStyle(element, "::after").outlineStyle),
        ).toBe("solid");
        await heading.press("Space");
        await expect(heading).toHaveAttribute("aria-expanded", "false");
        await expect
          .poll(() =>
            card
              .locator(":scope > .disclosure-content")
              .evaluate((element) => element.getBoundingClientRect().height),
          )
          .toBe(0);
        const main = page.getByRole("main");
        await main.evaluate((element) => {
          element.scrollTop = element.scrollHeight;
        });
        const reminders = page
          .locator('section[data-slot="service-card"]')
          .filter({ has: page.getByRole("heading", { name: "Setup reminders", exact: true }) });
        await expect
          .poll(async () => {
            const bottom = await reminders.evaluate(
              (element) => element.getBoundingClientRect().bottom,
            );
            return main.evaluate((element, bottom) => {
              const gap = element.getBoundingClientRect().bottom - bottom;
              return gap >= 0 && gap <= 64;
            }, bottom);
          })
          .toBe(true);
        await expect(reminders).toBeInViewport();
        const frequency = page.getByRole("combobox", {
          name: "Remind again after dismissing",
          exact: true,
        });
        await frequency.tap();
        await expect(page.getByRole("listbox")).toBeInViewport();
        await expect(page.getByRole("listbox")).toHaveAttribute("data-side", "top");
        await page.keyboard.press("Escape");
        await expectContained(page);
      }
    });

    test("keeps the project resource list and both actions inside a small sheet", async ({
      page,
    }) => {
      await page.setViewportSize({ width: 320, height: 660 });
      await page.goto("/projects");
      await page.locator("main a[href*='/projects/']").first().tap();
      await page.getByRole("tab", { name: "Resources", exact: true }).tap();
      // The empty state replaces the toolbar action as soon as the list loads.
      const resources = page.locator('[data-tour="project-resources"]');
      await expect(resources.locator('[data-empty="none"], ul').first()).toBeVisible();
      await resources.getByRole("button", { name: "Add existing resources" }).tap();
      const sheet = page.getByRole("dialog", { name: "Add existing resources" });
      await expect(sheet.locator("[data-resource-candidates]")).toBeInViewport({ ratio: 1 });
      await expect(sheet.getByRole("button", { name: /^Add selected/ })).toBeInViewport({
        ratio: 1,
      });
      const cancel = sheet.getByRole("button", { name: "Cancel", exact: true });
      await expect(cancel).toBeInViewport({ ratio: 1 });
      await cancel.tap();
      await expect(sheet).toBeHidden();
    });

    test("keeps the project phone actions on one row with secondary actions in More", async ({
      page,
    }) => {
      await page.goto("/projects");
      const project = page.locator("main a[href*='/projects/']").first();
      await expect(project).toBeVisible();
      const href = await project.getAttribute("href");
      if (!href) throw new Error("Expected the project's detail link");
      const id = href.split("/").at(-1);
      await page.route(`**/api/projects/${id}/files`, (route) =>
        route.fulfill({
          json: {
            scope: "project",
            backend: "state",
            owner_label: "This project",
            items: [],
            total: 0,
            bytes_total: 0,
            unreadable_reason: null,
            truncated: false,
          },
        }),
      );
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto(href);
        await expect(page.getByRole("tab", { name: "Chats", exact: true })).toHaveAttribute(
          "aria-selected",
          "true",
        );
        await page.getByRole("tab", { name: "Files", exact: true }).tap();
        const add = page.getByRole("button", { name: "Upload files", exact: true });
        const more = page.getByRole("button", { name: "More", exact: true });
        await expectTouchTarget(add);
        await expectTouchTarget(more);
        // Read the shared row in one frame: separate protocol calls can straddle
        // the tab panel's entrance animation and compare different translations.
        const tops = await page
          .getByRole("button", { name: /^(Upload files|More)$/ })
          .evaluateAll((buttons) => buttons.map((button) => button.getBoundingClientRect().y));
        expect(tops).toHaveLength(2);
        expect(tops[0]).toBe(tops[1]);
        await expect(page.getByRole("button", { name: "Upload folder", exact: true })).toBeHidden();
        await expect(page.getByRole("button", { name: "New folder", exact: true })).toBeHidden();
        await more.tap();
        await page.getByRole("menuitem", { name: "New folder", exact: true }).tap();
        const dialog = page.getByRole("dialog");
        await expect(dialog).toBeVisible();
        await dialog.getByRole("button", { name: "Cancel", exact: true }).tap();
        await expect(dialog).toBeHidden();
        await expectContained(page);
        await page.screenshot({ path: test.info().outputPath(`project-actions-${width}.png`) });
      }
    });

    test("keeps long project file names and their actions together on a phone", async ({
      page,
    }) => {
      await page.goto("/projects");
      const card = page
        .getByRole("main")
        .getByRole("link")
        .filter({ hasText: SEEDED_PROJECT_NAME });
      await expect(card).toBeVisible();
      const href = await card.getAttribute("href");
      if (!href) throw new Error("Expected the seeded project's link");
      const id = href.split("/").at(-1);
      const name = "Customer-renewal-briefing-with-regional-terms-and-approval-checklist.md";
      await page.route(`**/api/projects/${id}/files`, (route) =>
        route.fulfill({
          json: {
            scope: "project",
            backend: "state",
            owner_label: "This project",
            items: [{ path: name, size: 1024, is_dir: false, modified_at: null }],
            total: 1,
            bytes_total: 1024,
            unreadable_reason: null,
            truncated: false,
          },
        }),
      );
      await page.setViewportSize({ width: 320, height: 844 });
      await page.goto(href);
      await page.getByRole("tab", { name: "Files", exact: true }).tap();
      const file = page.getByRole("button", { name, exact: true });
      await expectTouchTarget(file);
      expect(
        await file
          .locator("span")
          .last()
          .evaluate((node) => getComputedStyle(node).webkitLineClamp),
      ).toBe("2");
      await expect(page.getByRole("button", { name: `Download ${name}` })).toBeHidden();
      const actions = page.getByRole("button", { name: `Actions for ${name}` });
      await expectTouchTarget(actions);
      await actions.tap();
      await expectTouchTarget(page.getByRole("menuitem", { name: "Download", exact: true }));
      await page.keyboard.press("Escape");
      await page.getByRole("textbox", { name: "Search files by name" }).fill("checklist");
      await expect(file).toBeVisible();
      await actions.tap();
      await expect(page.getByRole("menuitem", { name: "Download", exact: true })).toBeVisible();
      await page.keyboard.press("Escape");
      await expectContained(page);
    });

    test("fits stored knowledge documents and their actions at 320px", async ({ page }) => {
      await page.goto("/rag");
      const base = page.getByRole("link", { name: `Open ${SEEDED_KB_NAME}` });
      const href = await base.getAttribute("href");
      if (!href) throw new Error("Expected the seeded knowledge base's link");
      const id = href.split("/").at(-1);
      const filename = "Customer-renewal-briefing-with-regional-terms-and-approval-checklist.pdf";
      const document: KBDocument = {
        id: "00000000-0000-4000-8000-000000000022",
        collection_name: "mobile-fixture",
        filename,
        filetype: "pdf",
        filesize: 2048,
        status: "stored",
        error_message: null,
        vector_document_id: null,
        chunk_count: 0,
        has_file: true,
        has_parsed_content: false,
        created_at: "2026-11-25T10:00:00Z",
        completed_at: null,
        parser: null,
        image_description_model: null,
        embedding_model: null,
        was_overridden: false,
        organizational_unit: null,
      };
      await page.route(new RegExp(`/api/kb/${id}/documents(?:\\?|$)`), (route) =>
        route.fulfill({ json: { items: [document], total: 1 } }),
      );
      await page.setViewportSize({ width: 320, height: 844 });
      await page.goto(href);
      const row = page.getByRole("row").filter({ hasText: filename });
      await expect(row.getByText(filename, { exact: true })).toBeVisible();
      await expect(row.getByText("pdf · 2.0 KB", { exact: true })).toBeVisible();
      await expect(page.getByText("drag files anywhere to add", { exact: true })).toBeHidden();
      await expectTouchTarget(row.getByRole("button", { name: filename, exact: true }));
      const index = row.getByRole("button", { name: `Index ${filename}` });
      await expectTouchTarget(index);
      const menu = row.getByRole("button", { name: `More actions for ${filename}` });
      await expectTouchTarget(menu);
      await menu.tap();
      await expectTouchTarget(page.getByRole("menuitem", { name: "Download file", exact: true }));
      await expectTouchTarget(page.getByRole("menuitem", { name: "Remove document", exact: true }));
      await page.keyboard.press("Escape");
      await expectContained(page);
    });

    test("keeps app controls clear of the preview and discloses sharing actions", async ({
      page,
    }) => {
      // This is a toolbar-layout contract. Publishing apps requires an agent
      // run, so use a typed display fixture rather than a live model call.
      const id = "00000000-0000-4000-8000-000000000001";
      const version = {
        id: "00000000-0000-4000-8000-000000000002",
        number: 1,
        media_type: "text/html" as const,
        size_bytes: 48,
        run_id: null,
        created_at: new Date().toISOString(),
        restored_from: null,
        consent_state: "not_needed" as const,
      };
      const artifact: ArtifactDetail = {
        id,
        name: "layout-report",
        title: "Layout report",
        visibility: "private",
        owner_user_id: null,
        agent_id: null,
        environment_id: null,
        environment_name: null,
        public_url: null,
        published_at: version.created_at,
        created_at: version.created_at,
        updated_at: null,
        current_version: version,
        can_edit: false,
        following: false,
        public_link: {
          expires_at: null,
          pinned_version_id: null,
          pinned_version: null,
          password_protected: false,
          view_count: 0,
          last_viewed_at: null,
          embed_origins: [],
          embed_url: null,
        },
        live: false,
        archived_at: null,
        may_change_owner: false,
        may_grant_edit_data: false,
        bindings: [],
        may_confirm_public_data: false,
        public_data: null,
        consent: null,
      };
      await page.route(`**/api/apps/${id}`, (route) => route.fulfill({ json: artifact }));
      await page.route(`**/api/apps/${id}/versions`, (route) =>
        route.fulfill({ json: { items: [version], total: 1 } }),
      );
      await page.route(`**/api/apps/${id}/view*`, (route) =>
        route.fulfill({
          json: {
            url: new URL("/e2e-app.html", page.url()).href,
            expires_at: new Date(Date.now() + 60_000).toISOString(),
            version,
          },
        }),
      );
      await page.route("**/e2e-app.html", (route) =>
        route.fulfill({ contentType: "text/html", body: "<!doctype html><h1>Layout report</h1>" }),
      );
      await page.route(`**/api/apps/${id}/sharing`, (route) =>
        route.fulfill({
          json: {
            resource_type: "artifact",
            resource_id: id,
            owner_user_id: null,
            visibility: "private",
            grants: [],
          },
        }),
      );
      const href = `/apps/${id}`;
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto(href);
        const controls = page.getByRole("button", { name: "App controls", exact: true });
        await expectTouchTarget(controls);
        const toolbar = await controls.boundingBox();
        if (!toolbar) throw new Error("Expected the app controls");
        expect(toolbar.y).toBeGreaterThanOrEqual((platform === "ios" ? 54 : 28) + 12);
        const frame = page.locator("iframe[title='Layout report']");
        await expect(frame).toBeVisible();
        const preview = await frame.boundingBox();
        if (!preview) throw new Error("Expected an app preview");
        expect(preview.y).toBeGreaterThanOrEqual(toolbar.y + toolbar.height);
        expect(preview.y + preview.height).toBeLessThanOrEqual(844);
        const share = page.getByRole("button", { name: "Share", exact: true });
        await expect(share).toBeHidden();
        await controls.tap();
        await expect(page.locator('[aria-label="App controls"][aria-expanded="true"]')).toHaveCount(
          1,
        );
        await expectTouchTarget(share);
        const follow = page.getByRole("button", { name: /^(Follow|Unfollow)$/ });
        await expectTouchTarget(follow);
        const bar = page.getByRole("dialog", { name: "App controls", exact: true });
        const bounds = await bar.boundingBox();
        const action = await share.boundingBox();
        if (!bounds || !action) throw new Error("Expected the app toolbar bounds");
        expect(action.y - bounds.y).toBeGreaterThanOrEqual(8);
        expect(bounds.y + bounds.height - action.y - action.height).toBeGreaterThanOrEqual(8);
        expect((await follow.boundingBox())?.height).toBe(action.height);
        await page.screenshot({ path: test.info().outputPath(`app-toolbar-${width}.png`) });
        await share.tap();
        await expect(bar).toBeHidden();
        await expect(page.getByRole("dialog")).toBeVisible();
        await page.keyboard.press("Escape");
        await expectContained(page);
      }
    });

    test("keeps resource filters folded and opens Add to an agent from each phone detail", async ({
      page,
    }) => {
      for (const [width, path] of [
        // The ungrouped catalog keeps the seeded skill on the first page.
        [320, "/skills?arrange=none"],
        [390, "/skills?arrange=none"],
        [320, "/context"],
        [390, "/context"],
      ] as const) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto(path);
        // The static toolbar arrives before the catalog; native scroll restoration
        // can still move it while the skeleton is replaced by the seeded rows.
        const skill = path.startsWith("/skills");
        const name = skill ? SEEDED_SKILL_NAME : SEEDED_CONTEXT_NAME;
        const seeded = page
          .getByRole("main")
          .getByRole(skill ? "link" : "button", { name, exact: true });
        await expectTouchTarget(seeded);
        await expect(seeded.getByText(name, { exact: true })).toBeVisible();
        await expect(
          page.getByRole("button", { name: "Add to an agent", exact: true }),
        ).toHaveCount(0);
        const filters = page.getByRole("button", { name: /^Filters/ });
        await filters.scrollIntoViewIfNeeded();
        await expectTouchTarget(filters);
        const sort = page.getByRole("button", { name: "Recently updated", exact: true });
        await expect(filters).toHaveAttribute("aria-expanded", "false");
        await expect(sort).toBeHidden();
        await filters.tap();
        const panel = page.getByRole("dialog", { name: "Filters", exact: true });
        await expect(panel).toBeVisible();
        await expect(sort).toBeVisible();
        await panel.getByRole("button", { name: "Done", exact: true }).tap();
        await expect(panel).toBeHidden();
        await expect(filters).toHaveAttribute("aria-expanded", "false");
        await expect(sort).toBeHidden();
        await expectContained(page);
        const shot = new URL(path, "http://console").pathname.slice(1);
        await page.screenshot({ path: test.info().outputPath(`${shot}-${width}.png`) });

        await seeded.tap();
        await expect(page.getByRole("heading", { name, level: 1, exact: true })).toBeVisible();
        await expectContained(page);
        if (!skill) {
          await page.getByRole("button", { name: "More page actions", exact: true }).tap();
        }
        const surface = skill
          ? page.getByRole("tabpanel", { name: "Agents", exact: true })
          : page.getByRole("dialog", { name: "More page actions", exact: true });
        const add = surface.getByRole("button", { name: "Add to an agent", exact: true });
        await expectTouchTarget(add);
        await add.tap();
        const choices = page.getByRole("dialog", { name: `Add ${name} to an agent`, exact: true });
        await expectTouchTarget(
          choices.getByRole("button", { name: DRAFT_AGENT_NAME, exact: true }),
        );
        await page.keyboard.press("Escape");
        await expect(choices).toBeHidden();
      }
    });

    test("contains CSV exports inside every Activity tab header", async ({ page }) => {
      // This layout probe must not depend on a journey in another CI shard creating spend.
      const request = "Compare the renewal terms for the next quarter.";
      const run: AgentRun = {
        id: "00000000-0000-4000-8000-000000000002",
        agent_id: "00000000-0000-4000-8000-000000000001",
        agent_version_id: null,
        user_id: null,
        surface: "slack",
        surface_name: "slack",
        status: "completed",
        model_label: null,
        provider: null,
        input_tokens: 40,
        output_tokens: 10,
        cost_usd: "0.05",
        cost_is_partial: true,
        logfire_trace_id: null,
        error: null,
        preview: request,
        down_rated: false,
        conversation_id: null,
        modality: "text",
        voice_chain: null,
        started_at: "2026-11-01T10:00:00Z",
        ended_at: "2026-11-01T10:00:01Z",
        parent_run_id: null,
        subagent_task_id: null,
      };
      const runs: AgentRunList = {
        items: [run],
        total: 1,
        background_left_out: { run_count: 1284, cost_usd: "0.42", partial_run_count: 0 },
      };
      await page.route(/\/api\/runs(?:\?|$)/, (route) => route.fulfill({ json: runs }));
      const spend: CostSummary = {
        period_days: 30,
        from_date: "2026-11-01T00:00:00Z",
        to_date: null,
        month_to_date_usd: "1.25",
        partial_run_count: 1,
        by_agent: [
          {
            agent_id: "00000000-0000-4000-8000-000000000001",
            agent_slug: "e2e-layout",
            agent_name: "E2E layout spend",
            model_label: null,
            cost_usd: "1.25",
            run_count: 41,
            partial_run_count: 1,
            background_usd: "0.25",
            background_run_count: 40,
            background_partial_run_count: 1,
            month_to_date_usd: "1.25",
            monthly_cap_usd: null,
          },
        ],
        by_provider: [],
        by_key: [],
        by_day: [],
        cache_by_agent_model: [],
      };
      await page.route(/\/api\/spend(?:\?|$)/, (route) => route.fulfill({ json: spend }));
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        await page.goto("/runs");
        for (const name of [/^Runs/, /^Approvals/, /^Spend/]) {
          await page.getByRole("tab", { name }).tap();
          const csv = page.getByRole("button", { name: "Export CSV", exact: true });
          await csv.scrollIntoViewIfNeeded();
          await expectTouchTarget(csv);
          expect(await contentFits(csv)).toBe(true);
          const bounds = await csv.boundingBox();
          if (!bounds) throw new Error("Expected the export button bounds");
          expect(bounds.x).toBeGreaterThanOrEqual(12);
          expect(bounds.x + bounds.width).toBeLessThanOrEqual(width - 12);
          await expectContained(page);
          if (name.source === "^Runs") {
            await expectTouchTarget(page.getByRole("button", { name: "Show them", exact: true }));
            const row = page.getByRole("row").filter({ hasText: request });
            await expect(
              row.getByText(request, { exact: true }).filter({ visible: true }),
            ).toBeVisible();
            await expect(
              row.getByText("Slack", { exact: true }).filter({ visible: true }),
            ).toBeVisible();
            const cell = row.getByRole("cell", { name: /^\$0\.05 .*no price/ });
            const cost = await cell.boundingBox();
            if (!cost) throw new Error("Expected the run cost to be visible");
            expect(cost.x + cost.width).toBeLessThanOrEqual(width);
            await expectTouchTarget(cell.getByRole("button"));
            const scroller = page.locator(".overflow-x-auto").filter({ has: cell });
            expect(await scroller.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
          }
          if (name.source === "^Spend") {
            const cost = await page
              .getByRole("columnheader", { name: "Cost", exact: true })
              .first()
              .boundingBox();
            if (!cost) throw new Error("Expected the spend cost column");
            expect(cost.x + cost.width).toBeLessThanOrEqual(width);
            const platformWork = await page
              .getByRole("cell", { name: /^\$0\.25 .*could not be priced/ })
              .boundingBox();
            if (!platformWork) throw new Error("Expected the platform work figure");
            expect(platformWork.x + platformWork.width).toBeLessThanOrEqual(width);
          }
        }
        await page.screenshot({ path: test.info().outputPath(`activity-${width}.png`) });
      }
      // The heading over the platform work figures is widest in Vietnamese.
      await page.setViewportSize({ width: 320, height: 844 });
      await page.goto("/vi/runs?tab=spend");
      const translated = await page.getByRole("cell", { name: /^\$0,25 ./ }).boundingBox();
      if (!translated) throw new Error("Expected the platform work figure in Vietnamese");
      expect(translated.x + translated.width).toBeLessThanOrEqual(320);
    });
  });
}
