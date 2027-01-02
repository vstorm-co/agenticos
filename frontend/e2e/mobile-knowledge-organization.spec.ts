import { test, expect } from "./fixtures";
import {
  AUTH_STATE,
  COLLEAGUE_EMAIL,
  confirmItIsYou,
  nowMatching,
  submitDialog,
  readWithoutModel,
  openPhoneMenu,
} from "./helpers";
import { expectTouchTarget } from "./touch-hit";
import { readFile } from "node:fs/promises";
import type { Locator, Page } from "@playwright/test";

test.use({
  storageState: AUTH_STATE,
  viewport: { width: 320, height: 740 },
  hasTouch: true,
  isMobile: true,
  reducedMotion: "reduce",
});

async function switchOrg(page: Page, name: string): Promise<void> {
  await openPhoneMenu(page);
  await page.getByRole("button", { name: /^Switch organization/ }).click();
  await page.getByRole("menuitem", { name: new RegExp(name) }).click();
  await page.keyboard.press("Escape");
}

test("phone knowledge forms preserve a refused save, then index and search a file", async ({
  page,
}) => {
  test.setTimeout(150_000);
  await page.goto("/rag");
  const serverName = `Embedding fixture ${Date.now().toString(36)}`;
  const createdServer = await page.request.post("/api/service-connections", {
    data: {
      name: serverName,
      kind: "embedding",
      provider: "ollama",
      base_url: `http://127.0.0.1:${process.env.E2E_STUB_MODEL_PORT ?? 4010}/v1`,
    },
  });
  expect(createdServer.ok()).toBe(true);
  const server: { id: string } = await createdServer.json();
  await page.getByRole("button", { name: "New knowledge base", exact: true }).click();
  const create = page.getByRole("dialog");
  const name = `Knowledge journey ${Date.now().toString(36)}`;
  await create.getByLabel("Name", { exact: true }).fill(name);
  await create.getByLabel("Embedding provider", { exact: true }).click();
  await page.getByRole("option", { name: "Ollama", exact: true }).click();
  await create.getByLabel("Server", { exact: true }).click();
  await page.getByRole("option", { name: serverName, exact: true }).click();
  await readWithoutModel(create);
  await submitDialog(page, {
    dialog: create,
    submit: create.getByRole("button", { name: "Create", exact: true }),
    path: "/api/kb",
  });
  const kb = await nowMatching(page.request, "/api/kb", (row) => row.name === name, name);
  const kbId = String(kb.id);
  await page.goto(`/rag/${kbId}`);
  // Keep the upload shortcut and put its one-off settings in the same sheet as Edit.
  await expectTouchTarget(page.getByRole("button", { name: "Upload", exact: true }));
  await expect(page.getByRole("button", { name: "Upload options", exact: true })).toBeHidden();
  await page.getByRole("button", { name: "More page actions", exact: true }).click();
  await expectTouchTarget(page.getByRole("button", { name: /Upload with different settings/ }));
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "More page actions" })).toBeHidden();
  const ingestion = page.getByRole("dialog");
  await ingestion.getByRole("button", { name: "Chunking and parsing details" }).click();
  await ingestion.getByLabel("Chunk size", { exact: true }).fill("1200");
  let release!: () => void;
  let started!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  const writing = new Promise<void>((resolve) => {
    started = resolve;
  });
  await page.route(`**/api/kb/${kbId}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    started();
    await held;
    await route.fulfill({ status: 403, json: { detail: "Controlled settings refusal" } });
  });
  await ingestion.getByRole("button", { name: "Save", exact: true }).click();
  await writing;
  await expect(ingestion.getByRole("button", { name: "Close", exact: true })).toBeDisabled();
  await expect(ingestion.getByRole("button", { name: "Cancel", exact: true })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(ingestion).toBeVisible();
  release();
  await expect(ingestion.getByRole("button", { name: "Save", exact: true })).toBeEnabled();
  await expect(ingestion.getByLabel("Chunk size", { exact: true })).toHaveValue("1200");
  await page.unroute(`**/api/kb/${kbId}`);
  await submitDialog(page, {
    dialog: ingestion,
    submit: ingestion.getByRole("button", { name: "Save", exact: true }),
    path: `/api/kb/${kbId}`,
    method: "PATCH",
  });
  await page.reload();
  await page.getByRole("button", { name: "More page actions", exact: true }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Chunking and parsing details" })
    .click();
  await expect(page.getByRole("dialog").getByLabel("Chunk size", { exact: true })).toHaveValue(
    "1200",
  );
  await page.getByRole("dialog").getByRole("button", { name: "Cancel", exact: true }).click();
  const policy =
    "The refund policy allows returns within 30 days. Contact support to request a refund.";
  const upload = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname.includes(`/api/kb/${kbId}/`) &&
      response.request().method() === "POST",
  );
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({
      name: "refund-policy.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(policy),
    });
  expect((await upload).ok()).toBe(true);
  // A file added on the page is stored and shown in the upload preview first.
  await page.getByRole("dialog").getByRole("button", { name: "Index 1 file", exact: true }).click();
  await expect(page.getByRole("row").filter({ hasText: "refund-policy.txt" })).toContainText(
    "Done",
    { timeout: 45_000 },
  );
  await page.reload();
  await expect(page.getByRole("row").filter({ hasText: "refund-policy.txt" })).toContainText(
    "Done",
  );
  const fileRow = page.getByRole("row").filter({ hasText: "refund-policy.txt" });
  const preview = fileRow.getByRole("button", { name: "refund-policy.txt", exact: true });
  const more = fileRow.getByRole("button", {
    name: "More actions for refund-policy.txt",
    exact: true,
  });
  const download = page.getByRole("menuitem", { name: "Download file", exact: true });
  const expectFileActionFits = async (control: Locator) => {
    await expectTouchTarget(control);
    const action = await control.boundingBox();
    if (!action) throw new Error("Expected a visible document action");
    expect(action.x).toBeGreaterThanOrEqual(0);
    expect(action.x + action.width).toBeLessThanOrEqual(320);
  };
  await expectFileActionFits(preview);
  await expectFileActionFits(more);
  await expect(preview).toHaveAccessibleDescription(/txt · \d+ B · 1 chunk/);
  await preview.getByText(/1 chunk$/).tap();
  await expect(page.getByRole("dialog")).toContainText(policy);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const downloadPath = `**/api/kb/${kbId}/documents/*/download`;
  await page.route(downloadPath, (route) =>
    route.fulfill({ status: 403, json: { detail: "Controlled download refusal" } }),
  );
  await more.tap();
  await expectFileActionFits(page.getByRole("menuitem", { name: "Preview file", exact: true }));
  await expectFileActionFits(download);
  await expectFileActionFits(page.getByRole("menuitem", { name: "Remove document", exact: true }));
  await download.click();
  await expect(page.getByText("Controlled download refusal", { exact: true })).toBeVisible();
  await page.unroute(downloadPath);
  await more.tap();
  const downloading = page.waitForEvent("download");
  await download.click();
  const downloaded = await downloading;
  expect(downloaded.suggestedFilename()).toBe("refund-policy.txt");
  const downloadedPath = await downloaded.path();
  expect(downloadedPath).not.toBeNull();
  expect(await readFile(downloadedPath!, "utf8")).toBe(policy);
  await page.goto(`/rag/${kbId}?tab=search`);
  const query = page.getByRole("textbox", { name: "Search query", exact: true });
  await query.fill(policy);
  await page.route("**/api/rag/search", (route) =>
    route.fulfill({ status: 409, json: { detail: "Search temporarily refused" } }),
  );
  await page.getByRole("main").getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("main")).toContainText("Couldn't run the search");
  await page.unroute("**/api/rag/search");
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(page.getByRole("main")).toContainText(policy);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "refund-policy.txt", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText(policy);
  await page.keyboard.press("Escape");
  await query.fill("Annual leave entitlement");
  await expect(page.getByRole("main").getByText(policy, { exact: true })).toHaveCount(0);
  expect((await page.request.delete(`/api/kb/${kbId}`)).ok()).toBe(true);
  expect((await page.request.delete(`/api/service-connections/${server.id}`)).ok()).toBe(true);
});

test("phone organization forms save identity, budget, voice and retention", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto("/orgs");
  const name = `Settings journey ${Date.now().toString(36)}`;
  await page.getByRole("button", { name: "New organization", exact: true }).click();
  const creation = page.getByRole("dialog");
  await creation.getByRole("textbox", { name: "Organization name", exact: true }).fill(name);
  await submitDialog(page, {
    dialog: creation,
    submit: creation.getByRole("button", { name: "Create", exact: true }),
    path: "/api/orgs",
  });
  const org = await nowMatching(page.request, "/api/orgs", (row) => row.name === name, name);
  await switchOrg(page, name);
  const path = `/orgs/${org.id}/members`;
  const sections = page.getByRole("navigation", { name: "Organizations", exact: true });
  await page.goto(`${path}?tab=profile`);
  const field = page.getByRole("textbox", { name: "Organization name", exact: true });
  const edited = `${name} edited`;
  // The name saves itself once typing stops; refused, it is held as a change to leave with.
  await page.route(`**/api/orgs/${org.id}`, (route) =>
    route.request().method() === "PATCH"
      ? route.fulfill({ status: 409, json: { detail: "Organization changed elsewhere" } })
      : route.continue(),
  );
  const refused = page.waitForResponse(
    (response) => response.url().endsWith(`/api/orgs/${org.id}`) && response.status() === 409,
  );
  await field.fill(edited);
  await refused;
  const nameBounds = await field.boundingBox();
  expect(nameBounds?.width).toBeGreaterThan(200);
  const avatarBounds = await page
    .getByRole("button", { name: "Change organization avatar", exact: true })
    .boundingBox();
  expect(avatarBounds!.x + avatarBounds!.width).toBeLessThanOrEqual(320);
  const workspace = page.getByRole("dialog", { name: "Edit workspace", exact: true });
  const closeWorkspace = () => workspace.getByRole("button", { name: "Close", exact: true }).tap();
  const organizations = page
    .getByRole("banner")
    .getByRole("link", { name: "Organizations", exact: true });
  await closeWorkspace();
  const guard = page.getByRole("dialog", { name: "You have unsaved changes" });
  await guard.getByRole("button", { name: "Stay", exact: true }).click();
  await expect(field).toHaveValue(edited);
  await closeWorkspace();
  await guard.getByRole("button", { name: "Save", exact: true }).click();
  await expect(guard).toBeHidden();
  await expect(field).toHaveValue(edited);
  await page.unroute(`**/api/orgs/${org.id}`);
  await closeWorkspace();
  await guard.getByRole("button", { name: "Save", exact: true }).click();
  await expect(workspace).toBeHidden();
  await expect(page.getByRole("heading", { name: edited, exact: true })).toBeVisible();
  await expectTouchTarget(organizations);
  await organizations.tap();
  await expect(page).toHaveURL(/\/orgs$/);
  await page.goto(`${path}?tab=governance`);
  const budget = page.getByRole("textbox", { name: "Limit (USD)", exact: true });
  await budget.fill("75.5");
  await sections.getByRole("link", { name: "AI & services", exact: true }).click();
  await page.getByRole("button", { name: "Speech to text", exact: true }).click();
  const length = page.getByRole("textbox", { name: "Max recording length", exact: true });
  await length.fill("8");
  await organizations.tap();
  await guard.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page).toHaveURL(/\/orgs$/);
  await page.goto(`${path}?tab=profile`);
  await expect(field).toHaveValue(edited);
  await closeWorkspace();
  await sections.getByRole("link", { name: "AI & services", exact: true }).click();
  await page.getByRole("button", { name: "Speech to text", exact: true }).click();
  await expect(length).toHaveValue("8");
  await sections.getByRole("link", { name: "Budget and approvals", exact: true }).click();
  await expect(budget).toHaveValue("75.5");
  await page.goto(`/orgs/${org.id}/retention`);
  // A period is picked from a list; 30 days is one of its presets.
  const runs = page.getByRole("combobox", { name: "Runs and their manifests", exact: true });
  await runs.selectOption("30");
  const back = () => sections.getByRole("link", { name: "Members", exact: true }).click();
  await back();
  await guard.getByRole("button", { name: "Stay", exact: true }).click();
  await expect(runs).toHaveValue("30");
  await page.route(`**/api/orgs/${org.id}/retention`, (route) =>
    route.request().method() === "PUT"
      ? route.fulfill({ status: 403, json: { detail: "Controlled retention refusal" } })
      : route.continue(),
  );
  await back();
  await guard.getByRole("button", { name: "Save", exact: true }).click();
  await expect(guard).toBeHidden();
  await expect(runs).toHaveValue("30");
  await page.unroute(`**/api/orgs/${org.id}/retention`);
  await back();
  await guard.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/orgs/${org.id}/members$`));
  await page.goto(`/orgs/${org.id}/retention`);
  await expect(runs).toHaveValue("30");
  await page.goto(path);
  // Wait for the member list to replace its empty state before opening the menu.
  await expect(
    page
      .getByRole("region", { name: "Members", exact: true })
      .getByRole("button", { name: /^Details for / })
      .first(),
  ).toBeVisible();
  const invite = page.getByRole("button", { name: "Invite teammate", exact: true });
  await expect(invite).toHaveAttribute("aria-haspopup", "menu");
  await invite.tap();
  const inviteByEmail = page.getByRole("menuitem", { name: "Invite teammate", exact: true });
  await expectTouchTarget(inviteByEmail);
  await inviteByEmail.tap();
  const invitation = page.getByRole("dialog", { name: "Invite member", exact: true });
  await invitation
    .getByRole("textbox", { name: "Email address", exact: true })
    .fill("phone-review@example.invalid");
  const inviteSubmit = invitation.getByRole("button", { name: "Send invite", exact: true });
  await expect(inviteSubmit).toBeEnabled();
  await expectTouchTarget(inviteSubmit);
  await invitation.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(invitation).toBeHidden();
  await organizations.tap();
  await expect(page).toHaveURL(/\/orgs$/);
  await switchOrg(page, "Personal");
  await confirmItIsYou(page);
  expect((await page.request.delete(`/api/orgs/${org.id}`)).ok()).toBe(true);
});

test("phone member actions stay in view and removal waits for confirmation", async ({ page }) => {
  const org = await nowMatching(
    page.request,
    "/api/orgs",
    (row) => row.is_personal === true,
    "personal organization",
  );
  const path = `/orgs/${org.id}/members`;
  const colleague = await nowMatching(
    page.request,
    `/api${path}`,
    (row) => row.email === COLLEAGUE_EMAIL,
    "seeded colleague",
  );
  await page.goto(path);
  const details = page
    .getByRole("region", { name: "Members", exact: true })
    .getByRole("button", { name: "Details for Colleague", exact: true });
  await expectTouchTarget(details);
  await details.tap();
  // The sheet is titled with the name over the email.
  const member = page.getByRole("dialog", { name: /^Colleague\b/ });
  await expect(member.getByText(COLLEAGUE_EMAIL, { exact: true })).toBeVisible();
  const role = member.getByRole("combobox", {
    name: `Role for ${COLLEAGUE_EMAIL}`,
    exact: true,
  });
  const fits = async (controls: Locator[]) => {
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 740 });
      for (const control of controls) {
        // The text is present while the sheet is still sliding into view.
        await expect(control).toBeInViewport({ ratio: 1 });
        await expectTouchTarget(control);
      }
    }
  };
  await fits([role]);
  // Removing and forgetting are on the sheet's own tab, each beside what it does.
  await member.getByRole("tab", { name: "Account actions", exact: true }).click();
  const remove = member.getByRole("button", { name: "Remove from organization", exact: true });
  const forget = member.getByRole("button", {
    name: "Forget what agents know about Colleague",
    exact: true,
  });
  await fits([remove, forget]);
  await forget.click();
  const forgetDialog = page.getByRole("dialog", {
    name: "Forget what agents know about Colleague",
    exact: true,
  });
  await expect(forgetDialog).toBeVisible();
  await forgetDialog.getByRole("button", { name: "Cancel", exact: true }).click();
  let removals = 0;
  await page.route(`**/api${path}/${colleague.user_id}`, (route) => {
    if (route.request().method() !== "DELETE") return route.continue();
    removals += 1;
    return route.fulfill({ status: 403, json: { detail: "Controlled member removal refusal" } });
  });
  const removalDialog = page.getByRole("dialog", { name: "Remove Colleague?", exact: true });
  await remove.click();
  await expect(removalDialog).toBeVisible();
  expect(removals).toBe(0);
  await removalDialog.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(removals).toBe(0);
  await remove.click();
  await removalDialog.getByRole("button", { name: "Remove Colleague", exact: true }).click();
  await expect.poll(() => removals).toBe(1);
  await expect(removalDialog).toBeVisible();
  await removalDialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await member.getByRole("button", { name: "Close", exact: true }).click();
  await expect(member).toBeHidden();
  await expect(details).toBeVisible();
});
