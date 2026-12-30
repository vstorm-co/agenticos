import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./fixtures";

import {
  agentCard,
  AUTH_STATE,
  DASHBOARD_GREETING,
  FAKE_KEY_LABEL,
  gotoRoleMatrix,
  json,
  openAgent,
  pageHeading,
  pageStatus,
  permissionRow,
  SEEDED_AGENT_HANDLE,
  SEEDED_AGENT_NAME,
  SEEDED_KB_NAME,
  SEEDED_SKILL_NAME,
  scopeInMatrix,
  skillCard,
} from "./helpers";

test.use({ storageState: AUTH_STATE });

/**
 * Every dashboard page gets past its loading state, says what it is, and shows
 * something that could only have come from the backend.
 *
 * The last part is what makes this more than a smoke test. These pages are
 * client components that fan out to several queries each, and every one of them
 * renders its empty state when a query fails — so a page that named itself and
 * listed nothing used to pass here while every request under it 502'd. Each
 * entry therefore carries a `proof`: one locator that is on screen only if the
 * data behind the page arrived.
 */

const DASHBOARD_PAGES: {
  path: string;
  heading: string | RegExp;
  proof: (page: Page) => Locator | Promise<Locator>;
}[] = [
  {
    // The seeded agent's name inside the "Your agents" card: the card frame
    // renders whatever happens, the name only once GET /agents answered.
    path: "/dashboard",
    // Everybody opens on their own view, headed by a greeting.
    heading: DASHBOARD_GREETING,
    proof: (page) => page.getByRole("main").getByText(SEEDED_AGENT_NAME).first(),
  },
  {
    path: "/agents",
    heading: "Agents",
    proof: (page) => agentCard(page, SEEDED_AGENT_HANDLE),
  },
  {
    // The plain grid: arranged into sections, the seeded skill may sit behind
    // its section's "show all", and the proof is that the listing loaded.
    path: "/skills?arrange=none",
    heading: "Skills",
    proof: (page) => skillCard(page, SEEDED_SKILL_NAME),
  },
  {
    // Activity's queries are asserted directly in `activity.spec.ts`; here the
    // proof is whichever answer the run history card drew.
    path: "/runs",
    heading: "Activity",
    proof: (page) =>
      // Both real outcomes, and neither is chrome: `journey.spec.ts` runs an
      // agent with a real key, so this suite sometimes has runs to list and
      // sometimes does not. A bare table locator would pass on the loading
      // skeleton, which draws a real <table> of empty cells (#32) - a *named*
      // column header only the loaded table has is the discriminator.
      page
        .getByRole("columnheader", { name: "Started" })
        .or(page.getByText("No runs in this window"))
        .or(page.getByText("Only platform work ran here"))
        .first(),
  },
  {
    path: "/rag",
    heading: "Knowledge bases",
    proof: (page) => page.getByText(SEEDED_KB_NAME, { exact: true }).first(),
  },
  {
    path: "/orgs",
    heading: "Organizations",
    proof: async (page) => {
      const organizations = await json<{ items: { name: string }[] }>(page.request, "/api/orgs");
      const organization = organizations.items[0];
      expect(organization, "bootstrap created no organization").toBeDefined();
      return page.getByRole("heading", { level: 2, name: organization!.name, exact: true });
    },
  },
  {
    path: "/vault",
    heading: "Vault",
    // A stored key, not a model profile. The Vault is secrets now - model
    // profiles moved to the Builder and the chat's model picker - so
    // `SEEDED_MODEL_LABEL` was proof of something this page no longer shows.
    proof: (page) => page.getByRole("main").getByText(FAKE_KEY_LABEL).first(),
  },
];

test.describe("Dashboard navigation", () => {
  for (const { path, heading, proof } of DASHBOARD_PAGES) {
    test(`${path} loads, names itself and has its data`, async ({ page }) => {
      await page.goto(path);

      await expect(pageHeading(page, heading)).toBeVisible();

      // A page that renders a heading but drops its main landmark is broken for
      // keyboard and screen-reader users, and the layout's skip link points at
      // nothing.
      await expect(page.getByRole("main")).toBeVisible();

      await expect(await proof(page), `${path} rendered its shell but not its data`).toBeVisible();
    });
  }

  test("the agent builder names the agent it is building", async ({ page }) => {
    await openAgent(page, SEEDED_AGENT_NAME);

    // The builder's title is the agent, and beside it its publish state — the one
    // piece of context that decides what every tab below it is allowed to do. The
    // state is the ring round the avatar: green, with the word for a screen reader.
    await expect(pageHeading(page)).toContainText(SEEDED_AGENT_NAME);
    const state = pageStatus(page);
    await expect(state).toHaveAttribute("data-status-ring", "live");
    await expect(state).toContainText("published");
    await expect(page.getByRole("tab", { name: "Build" })).toBeVisible();
  });

  /**
   * AI providers and the MCP catalog were under `/settings/` while also being
   * primary sidebar destinations, so a page lived in two navigations at once.
   * They moved to the top level; a bookmark or an older link still has to work.
   *
   * The provider page then became the vault, because provider keys were never
   * the whole of what it held. Both of its older spellings are here: a URL
   * someone bookmarked has no way of knowing which rename it predates.
   */
  const MOVED_ROUTES: readonly (readonly [string, string])[] = [
    ["/settings/providers", "/vault"],
    ["/providers", "/vault"],
    ["/settings/mcp-servers", "/mcp-servers"],
    // Apps were artifacts until #2071.
    ["/artifacts", "/apps"],
  ];

  for (const [from, to] of MOVED_ROUTES) {
    test(`${from} still reaches ${to}`, async ({ page }) => {
      await page.goto(from);

      await expect(page).toHaveURL(new RegExp(`${to}$`));
      await expect(page.getByRole("main")).toBeVisible();
    });
  }

  test("the role matrix is reachable from an organization", async ({ page }) => {
    await gotoRoleMatrix(page);

    await expect(page.getByText("Permission matrix")).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Permission" })).toBeVisible();

    // The matrix is served by the backend, so a row from the real catalog is
    // what separates "the table rendered" from "the table rendered empty".
    const edit = permissionRow(page, "agents:edit");
    await expect(edit.getByRole("rowheader")).toBeVisible();
    await expect(edit.getByRole("rowheader")).toContainText("Agents · Edit");
    await expect(page.getByRole("columnheader", { name: "owner" })).toBeVisible();
    // The console's select, not a native one: it shows the role it filters by
    // and offers the others as options.
    const roleFilter = page.getByRole("combobox", { name: "Filter by role", exact: true });
    await expect(roleFilter).toHaveText("owner");
    expect(await scopeInMatrix(page, "owner", "agents:edit")).toBe("all");
    await roleFilter.click();
    await page.getByRole("option", { name: "All roles", exact: true }).click();
    await expect(roleFilter).toHaveText("All roles");
    await expect(page.getByRole("columnheader", { name: "member", exact: true })).toBeVisible();

    // The scopes are the catalog's, not the component's: `member` may edit what
    // it owns and nothing wider. A table rendered from an empty response has the
    // headers and none of this.
    await expect(edit).toContainText("own");
    expect(await scopeInMatrix(page, "member", "agents:edit")).toBe("own");
    expect(await scopeInMatrix(page, "viewer", "agents:edit")).toBe("-");
  });
});
