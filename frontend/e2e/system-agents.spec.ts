import { expect, test } from "./fixtures";
import { AUTH_STATE, submitDialog } from "./helpers";

test.use({ storageState: AUTH_STATE });

test("pipeline models and instructions belong to the dataset", async ({ page }) => {
  await page.goto("/agents");
  await expect(page.getByText("System agents", { exact: true })).toHaveCount(0);
  await page.goto("/datasets");
  await page.getByRole("button", { name: "New dataset", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox", { name: /^Name/ }).fill(`Pipeline settings ${Date.now()}`);
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create", exact: true }),
    method: "POST",
    path: "/api/datasets",
  });
  await page.waitForURL(/\/datasets\/[^/?]+$/);
  await page.getByRole("button", { name: "More actions", exact: true }).click();
  await page.getByRole("menuitem", { name: "Settings", exact: true }).click();
  const generator = page.locator('[data-tour="datasets-generator-settings"]');
  await generator.getByRole("combobox").click();
  await page.getByRole("option").first().click();
  await generator.getByRole("button", { name: "Dataset-specific guidance", exact: true }).click();
  const guidance =
    "Generate cases from the published refund policy. Include a clear expected answer.";
  await generator
    .getByRole("textbox", { name: "Dataset-specific guidance", exact: true })
    .fill(guidance);
  const save = generator.getByRole("button", { name: "Save", exact: true });
  const saved = page.waitForResponse(
    (response) =>
      response.request().method() === "PATCH" &&
      /\/api\/datasets\/[^/]+$/.test(new URL(response.url()).pathname),
  );
  await save.click();
  expect((await saved).ok()).toBe(true);
  await expect(save).toBeVisible();
  await expect(save).toBeDisabled();
  await page.reload();
  await expect(
    generator.getByRole("textbox", { name: "Dataset-specific guidance", exact: true }),
  ).toHaveValue(guidance);
  await expect(page.locator('[data-tour="datasets-grading"]')).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Which judge", exact: true })).toHaveCount(0);
});
