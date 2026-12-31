import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { AUTH_STATE, walkPageTour } from "./helpers";

/**
 * A page's "?" walked from its first stop to its last. A stop that names a tab
 * opens that tab itself, and no stop holds the walk with its buttons greyed.
 */
test.use({ storageState: AUTH_STATE });

/** The organization the console has made active, once its store has recorded it. */
async function activeOrganization(page: Page): Promise<string> {
  const read = () =>
    page.evaluate(() => {
      const value: unknown = JSON.parse(localStorage.getItem("org-storage") ?? "null");
      if (typeof value !== "object" || value === null || !("state" in value)) return "";
      const state = value.state as { activeOrgId?: unknown };
      return typeof state.activeOrgId === "string" ? state.activeOrgId : "";
    });
  await expect.poll(read).not.toBe("");
  return read();
}

test("a dataset's tour opens each tab it describes and runs to its end", async ({ page }) => {
  await page.goto("/datasets");
  const organizationId = await activeOrganization(page);
  const headers = { "X-Organization-Id": organizationId };
  const created = await page.request.post("/api/datasets", {
    headers,
    data: { name: `Tour walk ${Date.now().toString(36)}` },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  const { id } = (await created.json()) as { id: string };
  const added = await page.request.post(`/api/datasets/${id}/cases`, {
    headers,
    data: { input: "How long is the refund window?", checks: [{ type: "contains", value: "30" }] },
  });
  expect(added.ok(), await added.text()).toBeTruthy();

  await page.goto(`/datasets/${id}`);
  const tabFor: Record<string, string> = {
    "Have cases drafted": "Cases",
    "How cases are graded": "Settings",
    "The judge": "Settings",
    Review: "Results",
    "Configure the evaluation helpers": "Settings",
  };
  const seen = await walkPageTour(page, async (title) => {
    const tab = tabFor[title];
    if (tab)
      await expect(page.getByRole("tab", { name: tab })).toHaveAttribute("data-state", "active");
  });
  expect(seen).toEqual(
    expect.arrayContaining([
      "Write a case",
      "How cases are graded",
      "The judge",
      "Review",
      "Configure the evaluation helpers",
    ]),
  );
});

test("an organization's tour opens each settings tab it describes", async ({ page }) => {
  await page.goto("/dashboard");
  const organizationId = await activeOrganization(page);

  await page.goto(`/orgs/${organizationId}/members`);
  const tabFor: Record<string, string> = {
    "Budget and approvals": "Budget and approvals",
    "Assistant suggestions and monitoring": "AI & services",
    Voice: "AI & services",
    "The AI Architect": "AI & services",
  };
  const seen = await walkPageTour(page, async (title) => {
    if (title === "Name and face")
      await expect(page.getByRole("button", { name: "Edit workspace", exact: true })).toBeVisible();
    const tab = tabFor[title];
    if (tab)
      await expect(
        page
          .getByRole("navigation", { name: "Organizations", exact: true })
          .getByRole("link", { name: tab, exact: true }),
      ).toHaveAttribute("aria-current", "page");
  });
  expect(seen).toEqual(
    expect.arrayContaining([
      "Name and face",
      "Budget and approvals",
      "Assistant suggestions and monitoring",
      "Voice",
    ]),
  );
});
