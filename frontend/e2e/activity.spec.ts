import { expect, test } from "./fixtures";

import type { AgentRun, AgentRunList } from "../src/types/runs";
import { AUTH_STATE, pageHeading } from "./helpers";

test.use({ storageState: AUTH_STATE });

/**
 * Activity is the page an operator opens when something has gone wrong or a
 * bill has arrived. Every one of its three views has to be reachable and none
 * of them may render as an empty rectangle — "nothing here" and "this failed to
 * load" look identical when a page says nothing at all.
 *
 * This is the one page in the suite with no seeded row to assert on. A run
 * costs a model call, and a model call needs a real provider key: without one
 * the backend refuses before it writes a run, so there is nothing to list. The
 * journey that does have a key asserts the run *and* its cost end to end
 * (`journey.spec.ts`); what is left here has to prove the queries resolved
 * some other way, and the only honest one is the response itself. Hence the
 * explicit status assertions below, on top of the suite-wide 5xx guard.
 */

/** The three requests this page fans out to, and what each one feeds. */
const QUERIES = ["/api/runs", "/api/approvals", "/api/spend"];

test.describe("Activity", () => {
  test("loads spend, runs and approvals, rather than defaulting to zero", async ({ page }) => {
    // Every tile on this page renders "0" or "$0.00" from a failed query just as
    // readily as from an empty organization, so the numbers prove nothing on
    // their own. What distinguishes the two is whether the request answered.
    const answered = QUERIES.map((path) =>
      page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === path && response.request().method() === "GET",
      ),
    );

    await page.goto("/runs");
    await expect(pageHeading(page, "Activity")).toBeVisible();

    for (const [index, pending] of answered.entries()) {
      const response = await pending;
      expect(response.status(), `${QUERIES[index]} did not answer`).toBe(200);
    }

    // The summary card's figures, not its "Spend" label - the tab strip says
    // "Spend" too, and an exact-text locator would match both. The month's
    // figure and the per-run caption are drawn only from an answered spend read
    // (a refused one draws the error state instead), and the caption counts the
    // agents' own runs in that read. They live on the Spend tab, so they are
    // reached the way a person reaches them.
    await page.getByRole("tab", { name: "Spend", exact: true }).click();
    const panel = page.getByRole("tabpanel", { name: "Spend" });
    await expect(panel.getByText("Month to date", { exact: true })).toBeVisible();
    await expect(
      panel.getByText(/^Over (no runs|1 run|[\d,]+ runs) in this window, without platform work\.$/),
    ).toBeVisible();
  });

  test("offers approvals, runs and spend", async ({ page }) => {
    await page.goto("/runs");
    await expect(pageHeading(page, "Activity")).toBeVisible();

    await expect(page.getByRole("tab", { name: /^Approvals/ })).toBeVisible();

    await page.getByRole("tab", { name: "Runs", exact: true }).click();
    await expect(page.getByText("Run history")).toBeVisible();

    await page.getByRole("tab", { name: "Spend", exact: true }).click();
    // The facet table's own title - "Spend by agent" died with the tile cards.
    await expect(page.getByText("Where the money went")).toBeVisible();
  });

  test("an empty approval queue says so", async ({ page }) => {
    await page.goto("/runs");
    await expect(pageHeading(page, "Activity")).toBeVisible();

    // The page opens on Runs now; the queue is one tab over. The panel is one
    // table for the queue and the decided record together - the old
    // "Waiting for a decision" card died with the split.
    const approvals = page.getByRole("tab", { name: /^Approvals/ });
    await approvals.click();
    await expect(page.getByRole("tabpanel")).toBeVisible();

    // The tab carries a count badge only when something is queued, so its label
    // is the cheapest read of whether this environment can prove the empty case.
    const label = (await approvals.innerText()).trim();
    if (label !== "Approvals") {
      test.skip(true, `${label.replace(/\s+/g, " ")} — this environment has a non-empty queue`);
    }

    // An operator seeing a blank panel cannot tell "no agent needed you" from
    // "the approvals request failed", so the empty queue is said in words
    // either way, and once: the standalone empty state ("No approvals pending")
    // when the whole table is empty, the counted line above it ("Nothing
    // waiting · N decided") when the window still holds decided rows (which
    // earlier specs in this suite legitimately leave behind). A failed request
    // draws neither sentence.
    const panel = page.getByRole("tabpanel");
    const empty = panel.getByText(/^(No approvals pending|Nothing waiting ·)/);
    await expect(empty).toHaveCount(1);
    await expect(empty).toBeVisible();
  });

  for (const way of ["its close button", "Back"] as const) {
    test(`closing a run with ${way} keeps what was chosen beside it`, async ({ page }) => {
      const run: AgentRun = {
        id: "00000000-0000-4000-8000-000000000003",
        agent_id: "00000000-0000-4000-8000-000000000001",
        agent_version_id: null,
        user_id: null,
        surface: "web",
        surface_name: "web",
        status: "completed",
        model_label: null,
        provider: null,
        input_tokens: 40,
        output_tokens: 10,
        cost_usd: "0.05",
        cost_is_partial: false,
        logfire_trace_id: null,
        error: null,
        preview: "Compare the renewal terms for the next quarter.",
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
        background_left_out: { run_count: 3, cost_usd: "0.42", partial_run_count: 0 },
      };
      await page.route(/\/api\/runs(?:\?|$)/, (route) => route.fulfill({ json: runs }));
      await page.goto("/runs");
      await page.getByRole("cell", { name: "Completed" }).click();
      const detail = page.getByRole("complementary", { name: "Run detail" });
      await expect(detail).toBeVisible();
      await expect(page).toHaveURL(`/runs?run=${run.id}`);

      await page.getByRole("button", { name: "Show them", exact: true }).click();
      await expect(page).toHaveURL(`/runs?run=${run.id}&background=show`);
      if (way === "Back") await page.goBack();
      else await page.getByRole("button", { name: "Close the run detail" }).click();

      await expect(detail).toHaveCount(0);
      await expect(page).toHaveURL("/runs?background=show");
      await expect(page.getByRole("button", { name: "Leave them out", exact: true })).toBeVisible();
    });
  }
});
