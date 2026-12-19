import { version } from "../package.json";
import { test, expect } from "./fixtures";
import { AUTH_STATE, json } from "./helpers";

test.use({ storageState: AUTH_STATE });

test("release notes appear after sign-in and stay dismissed on this device", async ({ page }) => {
  await page.route("**/api/releases/current", (route) =>
    route.fulfill({
      json: {
        release: {
          version,
          url: `https://github.com/vstorm-co/agenticos/releases/tag/v${version}`,
          body: "## Release improvements\n\nA deterministic release for this journey.",
        },
      },
    }),
  );
  // An account opened in the last day starts from the installed version, so the
  // owner bootstrap made minutes ago would never be shown these notes. This
  // device saw an earlier release instead: seeded once, before the app reads it,
  // and left alone on the reload below.
  const owner = await json<{ id: string }>(page.request, "/api/users/me");
  await page.addInitScript((userId) => {
    if (sessionStorage.getItem("e2e-release-notes-seeded")) return;
    sessionStorage.setItem("e2e-release-notes-seeded", "1");
    localStorage.setItem(
      "release-notes",
      JSON.stringify({ state: { acknowledged: { [userId]: "0.0.1" } }, version: 0 }),
    );
  }, owner.id);
  await page.goto("/dashboard");
  const notes = page.getByRole("dialog", { name: `What’s new in ${version}` });
  await expect(notes).toBeVisible();
  await expect(notes).toContainText("A deterministic release for this journey.");
  await notes.getByRole("button", { name: "Got it", exact: true }).click();
  await expect(notes).toBeHidden();
  await page.reload();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(notes).toBeHidden();
});
