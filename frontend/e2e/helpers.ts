import {
  expect,
  type APIRequestContext,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from "@playwright/test";

/**
 * Shared vocabulary for the E2E suite.
 *
 * Not a `.spec.ts`, so Playwright never collects it as a test file.
 */

/**
 * The signed-in session written by `auth.setup.ts`.
 *
 * Every dashboard route sits behind `AuthGuard`. A spec that forgets this is
 * redirected to /login and then fails on a missing heading — a confusing way to
 * learn that the test, not the page, was misconfigured.
 */
export const AUTH_STATE = ".playwright/.auth/user.json";

/**
 * The owner `agenticos cmd bootstrap` creates.
 *
 * The whole suite asserts against that seed rather than against whatever
 * happens to be in the database, because "the list rendered" and "the list
 * rendered nothing because the request failed" are the same screen. Anything
 * the seed does not create is created by `seed.setup.ts`, through the UI.
 */
export const OWNER_EMAIL = process.env.E2E_OWNER_EMAIL ?? "admin@example.com";
export const OWNER_PASSWORD = process.env.E2E_OWNER_PASSWORD ?? "admin123";

/** The published agent bootstrap leaves behind, by name and by handle. */
export const SEEDED_AGENT_NAME = "AgenticOS";

/** The phone title combines the selected agent and the chat menu. */
export function seededChatAgent(page: Page): Locator {
  const viewport = page.viewportSize();
  if (viewport && viewport.width < 768) {
    return page.locator("[data-phone-chat-bar]").getByRole("button", {
      name: `${SEEDED_AGENT_NAME} · Chat controls`,
      exact: true,
    });
  }
  return page.getByRole("button", { name: `Agent: ${SEEDED_AGENT_NAME}`, exact: true });
}
export const SEEDED_AGENT_HANDLE = "@agenticos";
/** The default model profile bootstrap creates, and the model it points at. */
export const SEEDED_MODEL_LABEL = "openai default";
export const SEEDED_MODEL_ID = "gpt-4.1";

/* ------------------------------------------------------------------ *
 * Fixtures `seed.setup.ts` creates through the UI, because bootstrap  *
 * does not. Named as constants so a spec asserts on the same string   *
 * the setup typed.                                                    *
 * ------------------------------------------------------------------ */

/** A skill, so the gallery has a row and the editor has something to open. */
// Version the name when its contract changes: persistent E2E databases reuse rows.
export const SEEDED_SKILL_NAME = "e2e-refund-policy-long-description";
export const SEEDED_SKILL_DESCRIPTION =
  "How refunds and their exceptions are handled. Check the purchase date, the payment method, " +
  "the delivery status and the customer’s previous requests before choosing a policy. " +
  "Explain the evidence for the decision and record any exception so another teammate can " +
  "understand it later. Escalate conflicting policy documents rather than guessing which one applies.";
export const SEEDED_SKILL_CONTENT = "## When a customer asks for a refund\n\nCheck the order date.";

/** A knowledge base, so /rag has a row rather than only an empty state. */
export const SEEDED_KB_NAME = "E2E Handbook";
export const SEEDED_PROJECT_NAME = "E2E Workspace";
export const SEEDED_CONTEXT_NAME = "e2e-company-guide.md";

export const PYTHON_EDITOR_WORKFLOW = "E2E Python editor";
export const PYTHON_EDITOR_STEP = "Python editor fixture";
export const PYTHON_EDITOR_ARGS = Array.from(
  { length: 60 },
  (_, index) => `field_${String(index).padStart(2, "0")}_for_the_python_editor`,
);
export const PYTHON_EDITOR_CODE = [
  `# ${"0123456789 ".repeat(12).trimEnd()}`,
  ...Array.from({ length: 45 }, (_, index) => `# Line ${index + 2}`),
  'result = args["field_"]',
].join("\n");

/**
 * The judge every organization is created with: a system agent, seeded by the
 * backend rather than by this suite, and found by its key, which no rename moves.
 */
export const SEEDED_JUDGE_KEY = "eval_judge";
export const SEEDED_JUDGE_NAME = "Eval judge";

/** A draft agent: the only thing that can prove an unpublished agent will not run. */
export const DRAFT_AGENT_NAME = "E2E Draft";
export const DRAFT_AGENT_SLUG = "e2e-draft";
export const DRAFT_AGENT_HANDLE = `@${DRAFT_AGENT_SLUG}`;

/**
 * A capability that exposes tools, and the tool it exposes.
 *
 * Per-tool approval can only be proved against a capability that has tools, and
 * the one bootstrap puts on the seeded agent (`clock`) deliberately has none —
 * it writes the time into the instructions. Knowledge search is registered in
 * code rather than seeded, so it is in every deployment's catalog, and the tool
 * name is the one its toolset registers.
 */
export const CAPABILITY_WITH_TOOLS = "Knowledge search";
export const CAPABILITY_TOOL = "search_documents";

/**
 * What the Builder renames that tool to, and back from.
 *
 * A name the model would treat differently rather than a nonsense string: the
 * feature exists because `search_refund_policy` is reached for on questions
 * `search_documents` is passed over for.
 */
export const RENAMED_TOOL = "search_refund_policy";

/**
 * A second member, so a grant has somebody to be granted to.
 *
 * Sharing's whole promise is that it lifts one person's access to one row. In a
 * single-member organization that promise cannot be exercised at all, only
 * described.
 */
export const COLLEAGUE_EMAIL = "colleague@example.com";
export const COLLEAGUE_PASSWORD = "ColleaguePassword123!";

/**
 * A table, a shared view of it and the record the view shows, for the pages
 * bound to live data.
 *
 * Created through the API rather than the Tables editor, which is not what the
 * live-data spec tests. The table stays `private` to the owner: the colleague
 * not being able to read it is exactly what the spec's refusal asserts.
 */
export const LIVE_TABLE_NAME = "E2E Live Tickets";
export const LIVE_RECORD_TITLE = "E2E-LIVE-ALPHA";
/** A record the view's filter leaves out: on a page, it means the table was read, not the view. */
export const LIVE_CLOSED_RECORD_TITLE = "E2E-LIVE-CLOSED";
export const LIVE_VIEW_NAME = "E2E open tickets";

/**
 * The stub model's endpoint, as a model profile names it.
 *
 * `E2E_STUB_MODEL_URL` for an API that cannot reach the host's loopback - one in
 * a container dials `host.docker.internal` instead. `journey.spec.ts` and
 * `delegation.spec.ts` keep their own constant: both run against the host-uvicorn
 * topology only.
 */
export const STUB_MODEL_ENDPOINT =
  process.env.E2E_STUB_MODEL_URL ??
  `http://127.0.0.1:${process.env.E2E_STUB_MODEL_PORT ?? 4010}/v1`;

/**
 * A stored provider credential that is deliberately not a working one.
 *
 * Nothing calls a model with it — its only job is to exist, so the pages that
 * join credentials into other data have a credential to leak. A page swept for
 * secrets while no secret is stored proves nothing.
 */
export const FAKE_KEY_LABEL = "e2e-vault-probe";
export const FAKE_KEY_SECRET = "sk-e2eFAKEnotarealkeyatall9XZ7";
export const FAKE_KEY_HINT = "9XZ7";

/**
 * The OpenRouter key the seeded knowledge base pays for its embeddings with.
 *
 * There is no deployment-wide embedding key: a new collection is refused until
 * it names a vault key for its provider, and the create dialog preselects the
 * first catalogued provider, OpenRouter. So the seed stores this one before it
 * creates its collection, and every spec that creates a collection chooses it
 * through `chooseEmbeddingKey`, so the dialog's shape is written down once.
 */
export const SEEDED_EMBEDDING_KEY_LABEL = "e2e-embeddings-key";
export const SEEDED_EMBEDDING_KEY_SECRET = "sk-e2eEMBEDnotarealkeyatallQ3M8";

/**
 * The LlamaParse key a collection parsing with LlamaParse is billed to.
 *
 * There is no deployment-wide LlamaParse key: a collection whose parser is
 * LlamaParse is refused until it names a vault key for it, so the ingestion spec
 * - which chooses that parser to prove the choice survives the round trip -
 * needs one in the vault first.
 */
export const SEEDED_LLAMAPARSE_KEY_LABEL = "e2e-llamaparse-key";
export const SEEDED_LLAMAPARSE_KEY_SECRET = "llx-e2eLLAMAnotarealkeyatallV6R2";

/**
 * A stored secret, which is the other half of the vault and not a provider key.
 *
 * A capability binds one of these by id, so it is what proves the vault holds
 * more than the credentials the model resolver reads — and it is the only row
 * that can be rotated, since there is no PATCH for a provider credential.
 */
export const SEEDED_SECRET_NAME = "e2e-capability-token";

/**
 * The AWS key pair an S3 sync source authenticates with.
 *
 * A sync source's credential is a vault secret it references rather than a field
 * it carries (#937), so the integration spec needs one in the vault before it can
 * create a source at all - and it has to be an `aws_credentials` pair, since the
 * wizard offers only the kind the connector takes.
 */
export const SEEDED_AWS_SECRET_NAME = "e2e-s3-key-pair";
export const SEEDED_SECRET_VALUE = "sk-e2eSECRETnotarealtokenP7KD";
export const SEEDED_SECRET_HINT = "P7KD";

/**
 * An MCP server the organization owns, and the credential sealed with it.
 *
 * It exists for two assertions that need a row rather than an empty state: that
 * the Builder offers the organization's servers (and only those), and that a
 * page joining connections into anything else does not render the token.
 *
 * The URL is never dialled, but it *is* resolved: the SSRF check refuses a
 * hostname it cannot look up at all, not only a private one, so this has to be a
 * name that exists. It used to be `mcp.example.com`, which does not — nothing
 * under `example.com` resolves except the apex — and this fixture failed on that
 * for every run, taking the whole seed and every spec depending on it with it.
 */
export const SEEDED_ORG_MCP_NAME = "e2e-org-server";
export const SEEDED_ORG_MCP_URL = "https://example.com/mcp";
export const SEEDED_ORG_MCP_SECRET = "sk-e2eORGmcpnotarealtoken4KQ2";

/**
 * What a provider secret looks like once it has reached the page.
 *
 * The prefix plus the length is specific enough that a match is a leak rather
 * than a coincidence: no label, model id or trace id in this product looks like
 * this.
 */
export const RENDERED_SECRET = /sk-[A-Za-z0-9]{20,}/;

/**
 * A new browser context signed in as somebody else, through the login form.
 *
 * Its own context, so the session it holds is not the owner's `AUTH_STATE`. The
 * caller closes it.
 */
export async function signInAs(
  browser: Browser,
  email: string,
  password: string,
  organizationId?: string,
): Promise<BrowserContext> {
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  try {
    const page = await context.newPage();
    await page.goto("/login");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/chat(\?.*)?$/);
    if (organizationId) {
      const organizations = await rowsAt(context.request, "/api/orgs");
      expect(
        organizations.some((organization) => organization.id === organizationId),
        "the signed-in account does not belong to the fixture's organization",
      ).toBe(true);
      // Select a UI preference, not authority: membership comes from the API.
      await page.evaluate((id) => {
        localStorage.setItem(
          "org-storage",
          JSON.stringify({ state: { activeOrgId: id }, version: 0 }),
        );
      }, organizationId);
      await page.reload();
      await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
    }
    await page.close();
    return context;
  } catch (error) {
    await context.close();
    throw error;
  }
}

/** The page's own title, as `PageHeader` renders it. */
/**
 * The dashboard's heading on the view everybody opens on, their own: a
 * greeting for the time of day rather than the page's name. Unanchored, because
 * the heading opens on the date above the greeting.
 */
export const DASHBOARD_GREETING = /Good (morning|afternoon|evening)|Up late|Hello/;

export function pageHeading(page: Page, name?: string | RegExp): Locator {
  return page.getByRole("heading", { level: 1, name });
}

/**
 * The state a page header shows as the ring round the page's picture - an
 * agent's `published`, say. The ring replaced the status word under the title;
 * its word stays in the DOM for a screen reader (and shows under the pointer),
 * so `toContainText("published")` still reads it. The "Status" group under the
 * title now holds only what the draft is against production ("Up to date with
 * agent v1"), never the agent's own state.
 */
export function pageStatus(page: Page): Locator {
  // Inside the title row, not its child: an icon with an audience mark is
  // wrapped so the mark can sit on its corner.
  return page.getByRole("main").locator("div:has(> h1) [data-status-ring]");
}

/** Close what a first publish offers next, which covers the page while it is open. */
export async function closePublished(page: Page, name: string): Promise<void> {
  const next = page.getByRole("dialog", { name: `${name} is published`, exact: true });
  await expect(next).toBeVisible({ timeout: 30_000 });
  // Two controls close it: the corner's and the one beside "Open in chat".
  await next.getByRole("button", { name: "Close", exact: true }).first().click();
  await expect(next).toBeHidden();
}

/**
 * Submit a dialog, and do not return until the page has acted on what it wrote.
 *
 * This replaces `click(submit)` followed straight away by
 * `expect(theNewRow).toBeVisible()`. That shape sat at six sites, was seen to
 * flake at four of them, and cost three separate diagnoses (#132) — always with
 * the same useless message, `element(s) not found`, sixteen seconds later.
 *
 * The message is why it cost three. **An open Radix dialog takes the rest of the
 * page out of the accessibility tree**: while one is on screen,
 * `page.getByRole("main")`, `getByRole("row")` and `skillCard()` resolve to
 * *nothing at all*, whether or not the row they are looking for exists. So the
 * assertion that timed out could only ever have reported the absence of the
 * page, and it named the one thing that was certainly not the cause. Proved with
 * a probe: `main` counts 1 before the dialog opens, 0 while it is open, and 1
 * again 87ms later — in the same sample that first sees the new row.
 *
 * Two things are waited on, and both are signals rather than hopes:
 *
 * 1. **The write's own response.** Its status and body are the diagnosis the old
 *    shape never printed. A refused create now reads `409 … name already in
 *    use`; a submit that never reached the network reads as a missing response
 *    rather than as a missing row.
 * 2. **The dialog closing.** Every one of these dialogs closes only after the app
 *    has finished the work it does around the write: five of the six write
 *    through a `useMutation` whose `onSuccess` *awaits* `invalidateQueries`, and
 *    TanStack resolves `mutateAsync` only once that callback has returned; the
 *    knowledge base is the exception, where `useKnowledgeBases.createKB` writes
 *    the row into the cache with `setQueryData` and the dialog closes after that.
 *    Either way an open dialog means the app is not done, and waiting for it to
 *    shut is what stops a spec asserting into the middle of a mutation.
 *
 * **What this does not promise, and cannot:** that the row is now on the page.
 * The list's refetch can be answered with the pre-write list even though the row
 * is committed and both server layers return it — about once in eight runs, and
 * filed as #230. So a closed dialog is the app saying it is finished, not proof
 * that it finished correctly, and a caller that needs the row rendered must
 * either be a spec whose subject *is* that rendering (and take #230's flake, or
 * reload first, as `vault.spec.ts` does) or ask the API instead (as every step of
 * `seed.setup.ts` now does, because a fixture step's job is that the fixture
 * exists).
 *
 * The list's own `GET` is deliberately not waited on as a third step. The
 * knowledge base never makes one, so a caller waiting for it would hang — and
 * where one is made, waiting for it buys nothing the dialog does not already
 * give, since #230 is about the answer being wrong rather than late.
 */
export async function submitDialog(
  page: Page,
  {
    dialog,
    submit,
    path,
    method = "POST",
  }: {
    /** The dialog being submitted. Its closing is the signal, so it is waited on. */
    dialog: Locator;
    /** The button that submits it, as a locator — each caller keeps its own match. */
    submit: Locator;
    /** Where the write goes, as a path prefix: `/api/secrets` also matches a PATCH to one. */
    path: string;
    method?: "POST" | "PUT" | "PATCH" | "DELETE";
  },
): Promise<void> {
  // Registered before the click, not after: a fast answer can arrive before
  // `click()` has returned, and a listener attached afterwards would then sit
  // waiting for a second write that nobody is going to make.
  const answered = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname.startsWith(path) &&
      response.request().method() === method &&
      // A 401 on this path is not the answer. `apiClient.send` recovers from an
      // expired access token by refreshing and re-issuing the same write, so the
      // app acts on the *retry* — and a helper that stopped at the first response
      // would fail a write that succeeded, which is precisely the class of flake
      // this exists to remove. A refresh that itself fails makes no second write,
      // so that arrives as a missing response and the `/api/auth/refresh` line in
      // the trace is what names it.
      response.status() !== 401,
    // Matched to `expect.timeout` rather than left at Playwright's 30s. A submit
    // that never reached the network should be reported no slower than the
    // assertion this replaces reported nothing at all.
    { timeout: 15_000 },
  );

  await submit.click();

  const response = await answered;
  if (!response.ok()) {
    // The body is read only here, and the guard is what makes that possible:
    // `text()` throws outright on a redirect, so a message built eagerly would
    // replace the diagnosis with a worse one than the shape this replaces had.
    expect(
      response.ok(),
      `${method} ${new URL(response.url()).pathname} answered ${response.status()}: ${await response.text()}`,
    ).toBe(true);
  }

  await expect(
    dialog,
    "the write was accepted but the dialog stayed open, so the page never finished acting on it",
  ).toBeHidden();
}

/**
 * Fail if a provider secret is reachable anywhere in the current page.
 *
 * The platform's promise is that a stored key can never be read back — not by
 * the API and not by the UI. That promise is only worth something if it is
 * checked, because the failure mode is silent: a key rendered in full looks
 * exactly like a key rendered correctly until someone reads it.
 */
export async function expectNoRenderedSecret(page: Page): Promise<void> {
  await expect(page.locator("body")).not.toContainText(RENDERED_SECRET);

  // Visible text is only half of it. A key parked in an attribute, a data-*
  // payload or the serialized server props is just as readable to anyone who
  // opens devtools, and none of that appears in textContent.
  expect(await page.content()).not.toMatch(RENDERED_SECRET);
}

/**
 * The card for one agent on /agents, found by the handle printed on it.
 *
 * The card *root* rather than its link, because callers assert on what the card
 * shows — the name, the status badge — and those are siblings of the link, not
 * inside it.
 *
 * That is also why this cannot be `a[href^="/agents/"]` filtered by text, which
 * is what it used to be and matched nothing: the anchor is an empty `absolute
 * inset-0` overlay whose only accessible name is its `aria-label`, and every
 * word on the card is printed by a sibling. Nine of this suite's eleven agent
 * specs were failing on it. Anchoring on `:has(> a[href^="/agents/"])` picks out
 * exactly the card roots, since the overlay is a direct child of one.
 */
export function agentCard(page: Page, text: string): Locator {
  const cards = page.locator('div:has(> a[href^="/agents/"])');
  return text.startsWith("@")
    ? cards.filter({ has: page.getByTitle(text, { exact: true }) })
    : cards.filter({ hasText: text });
}

/**
 * Open the Builder for the agent whose card shows `handle`.
 *
 * Asserting the card is visible first is what makes the click meaningful: it
 * fails on "the agent list is empty" rather than timing out on a click, which
 * is the difference between a readable failure and a mystery.
 *
 * The click targets the overlay link rather than the card, because the card's
 * footer carries Edit, Duplicate and Archive buttons — a click aimed at the
 * container is one layout change away from opening a menu instead.
 */
export async function openAgent(page: Page, name: string): Promise<void> {
  await page.goto("/agents");
  await expect(pageHeading(page, "Agents")).toBeVisible();
  const card = agentCard(page, name);
  await expect(card).toBeVisible();
  await card.getByRole("link", { name: `Open ${name}`, exact: true }).click();
  await expect(pageHeading(page)).toContainText(name);
  // A card opens an agent needing attention on its Evals tab, and whether a
  // seeded agent does depends on what earlier specs ran; the callers mean Build.
  await openBuilderTab(page, "Build");
}

/**
 * Move the Builder to one of its tabs.
 *
 * The Builder is seven tabs now, not one column: capabilities and MCP servers
 * are under Toolbox, sharing and channels under Availability, versions under
 * History. A spec that reaches straight for a control times out on a panel that
 * simply is not mounted, which reads like the control was removed.
 */
export async function openBuilderTab(page: Page, name: string): Promise<void> {
  await page.getByRole("tab", { name, exact: true }).click();
}

/** The Builder's own word for "what is on screen is not what the server holds". */
export function unsaved(page: Page): Locator {
  return page.getByText("unsaved");
}

/**
 * Wait until the Builder has stored the draft.
 *
 * There is no Save button - the draft stores itself 1.2s after the last edit -
 * and that is a trap for a spec rather than for a person: anything that reloads
 * the page before the timer fires reloads the draft the edit replaced, and the
 * assertion that follows describes the wrong state. The badge going quiet is not
 * enough while it has been replaced by “Saving…”. Wait until both
 * are absent, so a reload cannot discard an edit queued behind an earlier save.
 */
export async function saveDraft(page: Page): Promise<void> {
  await expect(
    unsaved(page).or(page.getByText(/^saving(?:…|\.\.\.)?$/i)),
    "the Builder is still dirty or saving; wait until its latest edit is stored",
  ).toHaveCount(0);
}

/**
 * The card for one skill in the gallery.
 *
 * A card is a link to the skill's page, labelled by the skill's own name and
 * description — there is no heading or test id to aim at. Anchoring the name to
 * the start is what separates it from the controls beside it, whose accessible
 * names repeat the skill's.
 */
export function skillCard(page: Page, name: string): Locator {
  return page.getByRole("main").getByRole("button", { name: new RegExp(`^${name}\\b`) });
}

/**
 * Navigate to the permission matrix of the first organization the user belongs
 * to.
 *
 * It used to return false when no organization was on screen, so callers could
 * skip. That guard was reached far more often than it was true: `count()` does
 * not wait, so an organization list that had simply not arrived yet read as an
 * organization that did not exist, and the tests behind it skipped themselves
 * green. The seeded owner always has one, so this waits and fails instead.
 */
export async function gotoRoleMatrix(page: Page): Promise<void> {
  await page.goto("/orgs");
  await expect(pageHeading(page, "Organizations")).toBeVisible();

  // The whole card is the link now, labelled "Open <name>", and it lands on the
  // members page directly - there is no intermediate "Manage" button. The
  // "Switch" / "Current" button beside it changes the active organization rather
  // than navigating, which is why the link carries its own accessible name.
  const open = page.getByRole("link", { name: /^Open / }).first();
  await expect(open, "the seeded owner has no organization; was bootstrap run?").toBeVisible();

  await open.click();
  // The card lands on the organization, whose own nav carries Roles.
  await page
    .getByRole("navigation", { name: "Organizations", exact: true })
    .getByRole("link", { name: "Roles", exact: true })
    .click();
  await openPermissionMatrix(page);
}

/** The roles page leads with what each role means; the matrix is folded under it. */
export async function openPermissionMatrix(page: Page): Promise<void> {
  await page.getByRole("button", { name: /^Show permissions/ }).click();
  await expect(page.getByRole("region", { name: "Permission matrix", exact: true })).toBeVisible();
}

/** Locate the exact API ID regardless of the translated title and scope hint beside it. */
export function permissionRow(page: Page, permission: string): Locator {
  const header = page.getByRole("rowheader").getByText(permission, { exact: true });
  return page.getByRole("row").filter({ has: header });
}

/**
 * The scope the role catalog grants `role` for `permission`, read off the
 * matrix. Returns null when the permission or the role is not in the catalog.
 *
 * The accessible label "No" means there is no grant. Return "-" for this
 * state so callers can distinguish it from a missing role or permission.
 */
export async function scopeInMatrix(
  page: Page,
  role: string,
  permission: string,
): Promise<string | null> {
  const headers = (await page.getByRole("columnheader").allInnerTexts()).slice(1);
  const column = headers.findIndex((header) => header.trim().toLowerCase() === role.toLowerCase());
  if (column === -1) return null;

  const row = permissionRow(page, permission);
  if ((await row.count()) === 0) return null;
  const cell = row.getByRole("cell").nth(column);
  if (await cell.and(page.getByRole("cell", { name: "No", exact: true })).count()) {
    return "-";
  }
  return (await cell.innerText()).trim();
}

/** Expand the profile section only if its name field is still hidden. */
export async function nameModelProfile(page: Page, label: string): Promise<void> {
  const section = page.getByRole("button", { name: "Profile settings", exact: true });
  await expect(section).toBeVisible();
  if ((await section.getAttribute("aria-expanded")) !== "true") await section.click();
  await page.locator('[id$="-add-model-label"]:visible').fill(label);
}

/**
 * Unfolds the add-model form's endpoint settings. The key stays visible.
 *
 * An agent that already has a model keeps them folded behind a button; one with
 * none shows them open. Waiting for either before deciding matters: the button
 * renders a moment after a provider is picked, and checking for it sooner reads
 * an unfolded form and then waits forever for a field the fold hides.
 */
export async function openConnectionSettings(page: Page): Promise<void> {
  const fold = page.getByRole("button", { name: /^Connection settings ·/ });
  const endpoint = page.locator('[id$="-add-model-endpoint"]:visible');
  await expect(fold.or(endpoint).first()).toBeVisible();
  // The form redraws once the picked provider's keys arrive, folded again.
  await expect(async () => {
    if ((await fold.isVisible()) && (await fold.getAttribute("aria-expanded")) !== "true") {
      await fold.click();
    }
    await expect(endpoint).toBeVisible({ timeout: 1_000 });
  }).toPass();
}

export function savedModels(page: Page): Locator {
  return page.getByRole("radiogroup", { name: "Model" });
}

/**
 * Point the agent at a profile that already exists.
 *
 * Behind a disclosure on purpose — the panel leads with the form, because
 * choosing a model *is* choosing a provider, a model id and a key, and a list of
 * profiles somebody else created is not where that decision starts. Open the list
 * only when the target row is hidden.
 *
 * Shared rather than private to `models.spec.ts` because a model is what a spec
 * needs before it can publish anything at all: a draft created where the
 * organization has more than one model starts with none, and `No model
 * selected` is the first problem publish reports (#519, #2483).
 */
export async function selectSavedModel(page: Page, label: string): Promise<void> {
  const list = savedModels(page);
  const radio = list.getByRole("radio", { name: label, exact: true });
  if (!(await radio.isVisible())) {
    await page.getByText(/^Use a saved model \(\d+\)$/).click();
  }
  await expect(radio).toBeVisible();
  if ((await radio.getAttribute("aria-checked")) !== "true") await radio.click();
  await expect(radio).toHaveAttribute("aria-checked", "true");
}

/**
 * Choose the vault key a new collection embeds with, in the create dialog.
 *
 * The Embeddings section is folded away - creating a collection is a two-field
 * job - so it is opened first. The key select is empty until a key is chosen,
 * and the server refuses a collection that names none: there is no
 * deployment-wide embedding key to fall back to. Asserted on the trigger rather
 * than on the click, because a Radix select swallows a click on an option that
 * was still mounting.
 */
/**
 * Choose the LlamaParse key a collection is billed to, in the parsing section of
 * the create dialog. The section has to be open and the parser set to LlamaParse
 * already; the select is empty until a key is chosen and the server refuses a
 * LlamaParse collection that names none.
 */
export async function chooseLlamaParseKey(
  page: Page,
  dialog: Locator,
  name: string,
): Promise<void> {
  const key = dialog.getByRole("combobox", { name: "LlamaParse key" });
  await key.click();
  await page.getByRole("option", { name: new RegExp(name) }).click();
  await expect(key).toHaveText(new RegExp(name));
}

/**
 * Turn off what a new knowledge base starts with on - pictures described and
 * scans read by a model - for a spec that has no image model to choose. Create
 * waits for one while either is on.
 */
export async function readWithoutModel(dialog: Locator): Promise<void> {
  const describe = dialog.getByRole("switch", { name: "Describe images", exact: true });
  await describe.click();
  await expect(describe).not.toBeChecked();
  const scans = dialog.getByRole("switch", { name: "Read scanned pages (OCR)", exact: true });
  await scans.click();
  await expect(scans).not.toBeChecked();
}

export async function chooseEmbeddingKey(page: Page, dialog: Locator, name: string): Promise<void> {
  // The section is open in the dialog: the model and the key are decided at
  // creation, so nothing has to be unfolded to reach them.
  const key = dialog
    .locator('[data-tour="kb-dialog-embeddings"]')
    .getByRole("combobox", { name: "Key" });
  await key.click();
  await page.getByRole("option", { name: new RegExp(name) }).click();
  await expect(key).toHaveText(new RegExp(name));
}

/**
 * A JSON GET that fails loudly, so a broken read reads as a broken read.
 *
 * `expect(response.ok(), ...)` rather than a bare parse: a 500 answered as
 * `{"detail": ...}` parses perfectly well and then fails three lines later on a
 * missing `items`, naming the wrong thing.
 */
export async function json<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(path);
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

/**
 * Confirm the shared session is the owner's, the way a person does before a
 * sensitive action.
 *
 * `AUTH_STATE` signed in when the run began. Inviting people, issuing an API key,
 * connecting an application and deleting an organization ask the person to type
 * their password again ten minutes after that, which a long run is well past.
 * The proof belongs to the session, so it holds for every spec sharing it.
 */
export async function confirmItIsYou(page: Page): Promise<void> {
  const response = await page.request.post("/api/auth/step-up", {
    data: { password: OWNER_PASSWORD },
  });
  expect(response.ok(), `confirming it is the owner answered ${response.status()}`).toBe(true);
}

/** Every row of a collection, as the API answers it. */
export async function rowsAt(
  request: APIRequestContext,
  path: string,
): Promise<Record<string, unknown>[]> {
  const list = await json<{ items: Record<string, unknown>[] }>(request, path);
  return list.items;
}

/**
 * Wait until a write this test made is readable, before asking the page about it.
 *
 * **This is the shared "the mutation has landed" step, and #162 is why it is
 * shared.** Four specs have flaked the same way - `toBeVisible()` on a row that
 * was just created, `element(s) not found`, and nothing saying which locator or
 * why. Individually each reads as bad luck; together they are one shape:
 * asserting on a screen that has not finished settling. The refetch after a
 * write is sometimes answered with the pre-write list (#230), which a reload
 * narrows rather than closes.
 *
 * So the order is: the API says the row is there, *then* the page is asked to
 * draw it. A failure before the page is involved says the write never landed; a
 * failure after says the page did not draw a row the API was serving, which are
 * two different defects and used to be the same message.
 *
 * It was `nowThere` in `seed.setup.ts`, private to the fixtures. Product specs
 * need it for the same reason the fixtures do, and a second copy would be a
 * second thing to fix.
 *
 * Polled on the *list* rather than on a boolean, so a failure prints the values
 * that were there: "never listed a row whose label is e2e-model-x" says the wait
 * lost, `Received array: [...]` says what it lost to.
 *
 * @param request The test's own `page.request` or an `APIRequestContext`.
 * @param path The collection to read.
 * @param field The field to match on.
 * @param value What it has to read.
 */
export async function nowListed(
  request: APIRequestContext,
  path: string,
  field: string,
  value: unknown,
): Promise<void> {
  await expect
    .poll(async () => (await rowsAt(request, path)).map((row) => row[field]), {
      message: `the write was accepted, but ${path} never listed a row whose ${field} is ${String(value)}`,
    })
    .toContain(value);
}

/**
 * Wait until some row of a collection satisfies `matches`, and answer with it.
 *
 * `nowListed`'s sibling, for a wait that is not one field equalling one value -
 * a run that has been *priced*, say, where the row appears before its cost is
 * recorded and the assertion on screen is about the cost rather than the row.
 *
 * @param describe What is being waited for, in the failure message. Write it as
 *   the thing that did not happen: "a run billed against e2e-model-x, with a
 *   cost".
 */
export async function nowMatching(
  request: APIRequestContext,
  path: string,
  matches: (row: Record<string, unknown>) => boolean,
  describe: string,
): Promise<Record<string, unknown>> {
  let found: Record<string, unknown> | undefined;
  await expect
    .poll(
      async () => {
        const rows = await rowsAt(request, path);
        found = rows.find(matches);
        // Empty means matched; anything else is what was there instead, which
        // Playwright prints as `Received array: [ … ]`. Polling a boolean would
        // report `Received: false` and throw the rows away - and "no run at
        // all" and "a run that is not priced yet" are the two answers this step
        // exists to tell apart.
        return found === undefined ? rows : [];
      },
      { message: `${path} never listed ${describe}` },
    )
    .toHaveLength(0);
  return found!;
}

/**
 * Open the page's "?" walk and press Next to its end, failing on a stop that
 * greys its buttons or does not move on. `onStop` sees each stop's title, with
 * the page as that stop left it, so a caller can check a tab opened under it.
 */
export async function walkPageTour(
  page: Page,
  onStop: (title: string) => Promise<void> = async () => {},
): Promise<string[]> {
  const popover = page.locator(".driver-popover");
  const title = page.locator(".driver-popover-title");
  const next = page.locator(".driver-popover-next-btn");
  const back = page.locator(".driver-popover-prev-btn");
  const viewport = page.viewportSize();
  if (!viewport || viewport.width >= 768) {
    await page
      .getByRole("heading", { level: 1 })
      .locator("..")
      .getByRole("button", { name: "More information", exact: true })
      .click();
  }
  await page.getByRole("button", { name: "Show tips for this page", exact: true }).click();
  const seen: string[] = [];
  for (let stop = 0; stop < 40; stop += 1) {
    await expect(title).toBeVisible();
    const current = (await title.textContent()) ?? "";
    seen.push(current);
    await expect(next, `Next on "${current}"`).toBeEnabled();
    if (stop > 0) await expect(back, `Back on "${current}"`).toBeEnabled();
    await onStop(current);
    const finishing = (await next.textContent())?.trim() === "Finish";
    await next.click();
    if (finishing) break;
    await expect
      .poll(
        () =>
          popover.evaluateAll((elements) => {
            const visible = elements.find(
              (element) =>
                element.getClientRects().length > 0 &&
                getComputedStyle(element).visibility !== "hidden",
            );
            return visible?.querySelector(".driver-popover-title")?.textContent ?? null;
          }),
        {
          message: `the walk did not move on from "${current}"`,
          timeout: 15_000,
        },
      )
      .not.toBe(current);
    if (!(await popover.isVisible())) break;
  }
  await expect(popover).toBeHidden();
  return seen;
}

/**
 * One call to the API, renewing the session once when it answers 401.
 *
 * The page's own requests renew the 15-minute access cookie through `apiClient`;
 * these share its cookies but not that renewal, so a journey that outlives the
 * cookie it started with would read as signed out halfway through.
 */
export async function callApi(
  api: APIRequestContext,
  method: "get" | "post" | "put" | "patch",
  path: string,
  options: { headers: Record<string, string>; data?: object },
) {
  const response = await api[method](`/api${path}`, options);
  if (response.status() !== 401) return response;
  const renewed = await api.post("/api/auth/refresh");
  expect(renewed.ok(), `the session could not be renewed: ${await renewed.text()}`).toBeTruthy();
  return api[method](`/api${path}`, options);
}

/** Isolate appearance in a test context without mutating the shared owner's profile. */
export async function readAppearanceAs(page: Page, theme: "light" | "dark"): Promise<void> {
  for (const path of ["auth/me", "users/me/preferences"]) {
    await page.route(`**/api/${path}`, async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      const body: unknown = await response.json();
      if (!body || typeof body !== "object") throw new Error("Expected account appearance data");
      await route.fulfill({ response, json: { ...body, theme, look: "standard" } });
    });
  }
}

/** Open the phone's navigation drawer from the bar at the foot of the page. */
export async function openPhoneMenu(page: Page): Promise<void> {
  await page.locator("[data-phone-nav]").getByRole("button", { name: "More", exact: true }).click();
}

/** Picks `action` from the "…" of the row or card named `resource`. */
export async function chooseRowAction(
  page: Page,
  resource: string,
  action: string,
  scope: Page | Locator = page,
): Promise<void> {
  await scope.getByRole("button", { name: `More actions for ${resource}`, exact: true }).click();
  await page.getByRole("menuitem", { name: action, exact: true }).click();
}
