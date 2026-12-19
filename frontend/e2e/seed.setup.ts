import type { APIRequestContext, Page } from "@playwright/test";

import type { WorkflowDetail, WorkflowGraph } from "@/lib/workflows/types";

// `./fixtures`, not `@playwright/test` — so the seed gets the same net every
// spec has: a step whose page took a 5xx from `/api/*` fails naming that,
// instead of succeeding at the write and then timing out on a row the failed
// request could not have rendered. The seed had no net at all, which is part of
// why a failure here has never said why (#132).
import { expect, test as setup } from "./fixtures";

import {
  AUTH_STATE,
  COLLEAGUE_EMAIL,
  COLLEAGUE_PASSWORD,
  DRAFT_AGENT_SLUG,
  DRAFT_AGENT_NAME,
  FAKE_KEY_LABEL,
  FAKE_KEY_SECRET,
  LIVE_CLOSED_RECORD_TITLE,
  LIVE_RECORD_TITLE,
  LIVE_TABLE_NAME,
  LIVE_VIEW_NAME,
  PYTHON_EDITOR_ARGS,
  PYTHON_EDITOR_CODE,
  PYTHON_EDITOR_STEP,
  PYTHON_EDITOR_WORKFLOW,
  SEEDED_EMBEDDING_KEY_LABEL,
  SEEDED_EMBEDDING_KEY_SECRET,
  SEEDED_KB_NAME,
  SEEDED_PROJECT_NAME,
  SEEDED_CONTEXT_NAME,
  SEEDED_LLAMAPARSE_KEY_LABEL,
  SEEDED_LLAMAPARSE_KEY_SECRET,
  SEEDED_AWS_SECRET_NAME,
  SEEDED_SECRET_NAME,
  SEEDED_SECRET_VALUE,
  SEEDED_ORG_MCP_NAME,
  SEEDED_ORG_MCP_SECRET,
  SEEDED_ORG_MCP_URL,
  SEEDED_SKILL_CONTENT,
  SEEDED_SKILL_DESCRIPTION,
  SEEDED_SKILL_NAME,
  STUB_MODEL_ENDPOINT,
  chooseEmbeddingKey,
  confirmItIsYou,
  json,
  nowListed,
  nowMatching,
  pageHeading,
  rowsAt,
  signInAs,
  submitDialog,
  readWithoutModel,
} from "./helpers";

/**
 * The fixtures `agenticos cmd bootstrap` does not create.
 *
 * Bootstrap walks a fresh install to *one published agent* and stops there, on
 * purpose — it is the shortest path to seeing the product work, not a demo
 * database. That leaves the rest of the suite with nothing to assert on, and a
 * spec with nothing to assert on quietly becomes a spec that asserts on chrome.
 *
 * So everything else is created here, through the product: a skill, a knowledge
 * base, a draft agent, both halves of the vault (a provider credential and a
 * secret) and a second member. Each step checks
 * before it creates, because this runs against a database that may already have
 * been through it — and a setup that fails the second time you run it is a
 * setup people learn to skip.
 *
 * Two things use the HTTP API rather than the UI, and only because the UI has
 * no path for them: registering the colleague (their first sign-in has to
 * happen before they can be invited anywhere), and reading the invitation token
 * off the reply to sending it (it is emailed, the inviter's screen deliberately
 * never prints it, and a test has no inbox).
 *
 * **A step asserts through the API, not by finding the new row on screen**, and
 * that line is the whole of #132. A step whose job is "the fixture exists"
 * used to prove it by waiting for the row to appear in a list — which fails when
 * the list has not caught up, and a failure here skips every product spec behind
 * it, so a browser-side staleness bug arrived on pull requests looking like a
 * product regression. It reproduces locally about once in eight runs of this
 * file, and is filed as #230: the write is accepted, the row is committed, both
 * server layers answer a list containing it, and the page goes on rendering the
 * one without it.
 *
 * Asking the API used to be necessary and not sufficient: a 2xx meant the
 * request was answered, not that the write was readable, because the commit ran
 * in a dependency FastAPI unwinds after the response has gone out — measured at
 * 21.7ms on one acceptance. That is #353, and it is fixed: the commit now lands
 * before the answer does. A check that follows a write is still a poll
 * (`nowThere`) rather than a single read, deliberately and no longer for that
 * reason — a fixture is the wrong place to find out that some other write is
 * slower than its acknowledgement, and a poll says what it did see where a
 * single read says nothing. The `alreadyThere` guard at the head of each step is
 * one read on purpose: it runs *before* the write, and the worst a stale answer
 * costs there is doing work that was already done. `a draft agent exists` is the
 * remaining exception in either direction — it waits on the Builder's heading.
 *
 * Whether the row *renders* is a product claim and belongs to a product spec —
 * `vault.spec.ts` and `skills.spec.ts` assert exactly that against the rows this
 * file leaves behind, on a page they loaded themselves. The MCP step has said so
 * in its own comment for a while; the rest of the file now agrees with it.
 */

setup.use({ storageState: AUTH_STATE });

setup("the owner has finished onboarding", async ({ page }) => {
  // The first-run tour auto-opens on /dashboard for a user whose
  // onboarding_completed_at is null (`useOnboardingTour`), and its full-page
  // driver.js overlay intercepts every click behind it. Bootstrap leaves the
  // owner mid-onboarding, so a product spec that lands on the dashboard and
  // reaches for the sidebar, the account menu or a period toggle times out
  // against the "Welcome to AgenticOS" popover instead. Mark it done — exactly
  // as the product does on dismiss — so every product spec runs as a returning
  // user. A spec that wants the tour nulls the flag itself.
  const me = await json<{ onboarding_completed_at: string | null }>(page.request, "/api/users/me");
  if (me.onboarding_completed_at) return;

  const response = await page.request.patch("/api/users/me", {
    data: { onboarding_completed_at: new Date().toISOString() },
  });
  expect(response.ok(), `marking onboarding done answered ${response.status()}`).toBe(true);
});

setup("a workflow draft has a Python action and many mapped inputs", async ({ page }) => {
  const request = page.request;
  const path = "/api/workflows";
  if (await alreadyThere(request, path, "name", PYTHON_EDITOR_WORKFLOW)) return;

  const entry = crypto.randomUUID();
  const step = crypto.randomUUID();
  const graph: WorkflowGraph = {
    entry_node_id: entry,
    nodes: [
      {
        id: entry,
        definition_id: "trigger.manual",
        definition_version: 1,
        config: {},
        layout: { x: 0, y: 0 },
      },
      {
        id: step,
        definition_id: "code.python.actions",
        definition_version: 1,
        label: PYTHON_EDITOR_STEP,
        config: { code: PYTHON_EDITOR_CODE },
        layout: { x: 300, y: 0 },
      },
    ],
    edges: [
      {
        id: crypto.randomUUID(),
        source_node_id: entry,
        source_port: "out",
        target_node_id: step,
        target_port: "in",
      },
    ],
    bindings: [
      {
        target_node_id: step,
        target_field: "args",
        source: {
          kind: "literal",
          value: Object.fromEntries(["field_", ...PYTHON_EDITOR_ARGS].map((key) => [key, 0])),
        },
      },
    ],
    scopes: [],
  };
  const imported = await request.post(`${path}/import`, {
    data: { name: PYTHON_EDITOR_WORKFLOW, graph },
  });
  expect(imported.ok(), `importing the Python editor fixture answered ${imported.status()}`).toBe(
    true,
  );
  const { workflow } = (await imported.json()) as { workflow: { id: string } };
  await nowListed(request, path, "id", workflow.id);
  const saved = await json<WorkflowDetail>(request, `${path}/${workflow.id}`);
  expect(saved.draft_graph?.nodes.find((node) => node.id === step)?.config.code).toBe(
    PYTHON_EDITOR_CODE,
  );
});

setup("a skill exists", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/skills", "name", SEEDED_SKILL_NAME)) return;

  await page.goto("/skills");
  await expect(pageHeading(page, "Skills")).toBeVisible();

  // The header action and the empty state's call to action are the same button.
  await page.getByRole("button", { name: "New skill" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill(SEEDED_SKILL_NAME);
  await dialog.getByLabel("Description").fill(SEEDED_SKILL_DESCRIPTION);
  // Creation opens directly on the source of the body, which the pane calls Instructions.
  await dialog.getByLabel(/Instructions source/).fill(SEEDED_SKILL_CONTENT);
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create" }),
    path: "/api/skills",
  });

  await nowThere(page, "/api/skills", "name", SEEDED_SKILL_NAME);
});

setup("an embedding key is stored", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/secrets", "name", SEEDED_EMBEDDING_KEY_LABEL)) return;

  // OpenRouter, because that is the provider the create dialog preselects. A
  // new collection is refused until it names a vault key for its provider -
  // there is no deployment-wide embedding key - so this runs before the
  // knowledge base below, and every spec that creates a collection picks it.
  await storeSecret(page, {
    group: "Model provider",
    service: "OpenRouter",
    name: SEEDED_EMBEDDING_KEY_LABEL,
    value: SEEDED_EMBEDDING_KEY_SECRET,
  });
});

setup("a knowledge base exists", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/kb", "name", SEEDED_KB_NAME)) return;

  await page.goto("/rag");
  await expect(pageHeading(page, "Knowledge bases")).toBeVisible();

  await page.getByRole("button", { name: "New knowledge base" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill(SEEDED_KB_NAME);
  await chooseEmbeddingKey(page, dialog, SEEDED_EMBEDDING_KEY_LABEL);
  await readWithoutModel(dialog);
  // The one site of this shape that has never flaked — because `getByText` does
  // not consult the accessibility tree, so an open dialog does not hide the row
  // from it. The refusal it cannot report is the same one, so it goes through
  // the same helper. It is also the only caller whose write is not a
  // `useMutation`: `createKB` writes the row into the cache and returns, and the
  // dialog closes after that.
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create", exact: true }),
    path: "/api/kb",
  });

  await nowThere(page, "/api/kb", "name", SEEDED_KB_NAME);
});

setup("a draft agent exists", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/agents", "slug", DRAFT_AGENT_SLUG)) return;

  await page.goto("/agents");
  await expect(pageHeading(page, "Agents")).toBeVisible();

  await page.getByRole("button", { name: "New agent" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill(DRAFT_AGENT_NAME);
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create", exact: true }),
    path: "/api/agents",
  });

  // Creating navigates straight into the Builder for the new draft.
  await expect(pageHeading(page, new RegExp(DRAFT_AGENT_NAME))).toBeVisible();
});

/**
 * Store one secret through the Vault's dialog.
 *
 * There is one dialog and one button for every kind of key now. A provider
 * credential is not a separate resource with its own endpoint - it is a secret
 * whose *purpose* says which service it is for, which is why both callers below
 * differ only in the group they pick and the name they give it.
 *
 * `/api/providers/credentials` is what the idempotency check used to poll. That
 * route never existed after provider keys moved into the vault, so the check
 * asserted on a 404 and this step failed before touching the UI.
 */
async function storeSecret(
  page: Page,
  {
    group,
    service,
    name,
    value,
    endpoints = [],
  }: { group: string; service?: string; name: string; value: string; endpoints?: string[] },
) {
  await page.goto("/vault");
  await expect(pageHeading(page, "Vault")).toBeVisible();

  await page.getByRole("button", { name: "Add key" }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Add a key" })).toBeVisible();

  // Two steps rather than one list of thirty-one: the family first, which rules
  // out most of the second question.
  await dialog.getByRole("button", { name: new RegExp(`^${group}`) }).click();
  if (service) {
    await dialog.getByLabel(/^(Which one|Service)$/).click();
    await page.getByRole("option", { name: service, exact: true }).click();
  }

  await dialog.getByLabel("Name").fill(name);
  // Generated from the chosen service's own secret schema, so it is named by the
  // schema rather than by this form - "API key", and marked required, so the
  // match has to be loose at both ends. Scoped to the textbox because the
  // reveal button beside it is named "Show API key" and matches too.
  await dialog.getByRole("textbox", { name: /API key/i }).fill(value);
  if (endpoints.length > 0) {
    await dialog.getByLabel("Addresses this key may be sent to").fill(endpoints.join("\n"));
  }
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Store key" }),
    path: "/api/secrets",
  });

  await nowThere(page, "/api/secrets", "name", name);
}

setup("a provider key is stored", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/secrets", "name", FAKE_KEY_LABEL)) return;

  // OpenAI specifically: the specs assert this key is a model provider's, and
  // which provider decides what `add-model` offers. Stored for the stub model,
  // because a key is sent only to an address stored with it and the specs point
  // their model profiles there.
  await storeSecret(page, {
    group: "Model provider",
    service: "OpenAI",
    name: FAKE_KEY_LABEL,
    value: FAKE_KEY_SECRET,
    endpoints: [STUB_MODEL_ENDPOINT],
  });
});

setup("a LlamaParse key is stored", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/secrets", "name", SEEDED_LLAMAPARSE_KEY_LABEL)) return;

  // The family alone: "Something else" with no service chosen falls through to
  // the first service in it, which is LlamaParse - the purpose the ingestion
  // spec's LlamaParse collection has to be billed to, now that there is no
  // deployment-wide key it could fall back on.
  await storeSecret(page, {
    group: "Something else",
    name: SEEDED_LLAMAPARSE_KEY_LABEL,
    value: SEEDED_LLAMAPARSE_KEY_SECRET,
  });
});

setup("a secret is stored", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/secrets", "name", SEEDED_SECRET_NAME)) return;

  // "Something else" twice over - the family, and then the purpose inside it.
  // The family alone falls through to the first service in it (LlamaParse), and
  // a key with a named service is offered only to a capability configured for
  // that service. `custom` is the purpose that fits any of them, which is what a
  // capability binding needs to exist without this seed having to know which
  // search provider a spec will pick.
  await storeSecret(page, {
    group: "Something else",
    service: "Something else",
    name: SEEDED_SECRET_NAME,
    value: SEEDED_SECRET_VALUE,
  });
});

setup("an S3 key pair is stored", async ({ page }) => {
  // A sync source references a vault credential rather than carrying one, so the
  // integration spec cannot create an S3 source until one exists. Its own step
  // because `storeSecret` fills a single "API key" box and an AWS pair is three
  // fields generated from the kind's own schema.
  if (await alreadyThere(page.request, "/api/secrets", "name", SEEDED_AWS_SECRET_NAME)) return;

  await page.goto("/vault");
  await expect(pageHeading(page, "Vault")).toBeVisible();

  await page.getByRole("button", { name: "Add key" }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Add a key" })).toBeVisible();

  await dialog.getByRole("button", { name: /^Document source/ }).click();
  await dialog.getByLabel(/^(Which one|Service)$/).click();
  await page.getByRole("option", { name: "S3 / MinIO", exact: true }).click();

  await dialog.getByLabel("Name").fill(SEEDED_AWS_SECRET_NAME);
  await dialog.getByRole("textbox", { name: /Access key ID/i }).fill("AKIAE2ENOTAREALKEY");
  await dialog.getByRole("textbox", { name: /Secret access key/i }).fill("e2e-not-a-real-secret");
  await dialog.getByRole("textbox", { name: /Region/i }).fill("us-east-1");
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Store key" }),
    path: "/api/secrets",
  });

  await nowThere(page, "/api/secrets", "name", SEEDED_AWS_SECRET_NAME);
});

setup("the organization has connected an MCP server", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/mcp-connections", "name", SEEDED_ORG_MCP_NAME)) {
    return;
  }

  await page.goto("/mcp-servers");
  await expect(pageHeading(page, "Integrations")).toBeVisible();

  // The page is a catalog now, so a server that is not in it is reached through
  // the custom entry rather than through one "add" button.
  await page.getByRole("button", { name: "Add a custom server" }).click();
  const dialog = page.getByRole("dialog");
  // The tool prefix, not the display name beside it: the fixture is looked up
  // by `name`, which is what the model reads before a call.
  await dialog.getByLabel("Tool prefix").fill(SEEDED_ORG_MCP_NAME);
  await dialog.getByLabel("Server URL").fill(SEEDED_ORG_MCP_URL);
  await dialog.getByLabel("Access token").fill(SEEDED_ORG_MCP_SECRET);
  await dialog.getByRole("button", { name: "Connect & check" }).click();

  // Asserted through the API, not by looking for the row. The page is a
  // paginated catalog of every connectable server, so a custom connection is not
  // reliably on the first page - and this step's job is that the fixture exists,
  // not that it is visible from here. `mcp-servers.spec.ts` is what tests
  // whether a connected server the catalog does not carry shows up.
  //
  // The probe behind "Connect & check" dials a host that answers 405, so the
  // connection is stored with an error status. That is the correct outcome for a
  // fixture; a red dot is not a failed seed.
  await nowThere(page, "/api/mcp-connections", "name", SEEDED_ORG_MCP_NAME);
});

setup("a live-data table and a shared view exist", async ({ page }) => {
  // Through the API: what a page bound to live data reads is under test, not the
  // Tables editor, which has its own specs. Each part is checked on its own, so a
  // run that stopped halfway finishes the fixture instead of duplicating it.
  const request = page.request;
  if (!(await alreadyThere(request, "/api/tables", "name", LIVE_TABLE_NAME))) {
    const created = await request.post("/api/tables", {
      data: {
        name: LIVE_TABLE_NAME,
        // Left `private`: the colleague not being able to read it is the
        // refusal the live-data spec asserts.
        columns: [
          { label: "Title", type: "text" },
          {
            label: "Status",
            type: "single_select",
            options: [{ label: "Open" }, { label: "Closed" }],
          },
        ],
      },
    });
    expect(created.ok(), `creating the live table answered ${created.status()}`).toBe(true);
    await nowThere(page, "/api/tables", "name", LIVE_TABLE_NAME);
  }

  const table = (await rowsAt(request, "/api/tables")).find((row) => row.name === LIVE_TABLE_NAME);
  const tableId = String(table!.id);
  const columns = (await json<{ columns: LiveColumn[] }>(request, `/api/tables/${tableId}`))
    .columns;
  const title = columns.find((column) => column.label === "Title")!;
  const status = columns.find((column) => column.label === "Status")!;
  const optionId = (label: string) => status.options.find((option) => option.label === label)!.id;

  const recordsPath = `/api/tables/${tableId}/records`;
  for (const [name, state] of [
    [LIVE_RECORD_TITLE, "Open"],
    [LIVE_CLOSED_RECORD_TITLE, "Closed"],
  ] as const) {
    const titles = (await rowsAt(request, recordsPath)).map(
      (record) => (record.values as Record<string, unknown>)[title.id],
    );
    if (titles.includes(name)) continue;
    const created = await request.post(recordsPath, {
      data: { values: { [title.id]: name, [status.id]: optionId(state) } },
    });
    expect(created.ok(), `creating the record ${name} answered ${created.status()}`).toBe(true);
    await nowMatching(
      request,
      recordsPath,
      (record) => (record.values as Record<string, unknown>)[title.id] === name,
      `a record titled ${name}`,
    );
  }

  const viewsPath = `/api/tables/${tableId}/views`;
  if (await alreadyThere(request, viewsPath, "name", LIVE_VIEW_NAME)) return;
  const view = await request.post(viewsPath, {
    data: {
      name: LIVE_VIEW_NAME,
      kind: "table",
      // Shared, so a page bound to it serves somebody other than its owner - and
      // filtered, so a page that shows the closed record read the table rather
      // than the view.
      visibility: "shared",
      config: { filters: [{ column_id: status.id, op: "eq", value: optionId("Open") }] },
    },
  });
  expect(view.ok(), `creating the shared view answered ${view.status()}`).toBe(true);
  await nowThere(page, viewsPath, "name", LIVE_VIEW_NAME);
});

/** As much of a column as the live-data fixture reads. */
interface LiveColumn {
  id: string;
  label: string;
  options: { id: string; label: string }[];
}

setup("a colleague is a member of the organization", async ({ page, browser }) => {
  const organizationId = await activeOrganizationId(page.request);
  const membersPath = `/api/orgs/${organizationId}/members`;
  if (await alreadyThere(page.request, membersPath, "email", COLLEAGUE_EMAIL)) return;

  await registerColleague(page.request);
  const token = await ensurePendingInvitation(page, organizationId);
  await acceptAsColleague(browser, token);

  // Acceptance navigates to onboarding, so its success text may disappear
  // before Playwright observes it. The response acknowledges the write; this
  // poll proves the member exists independently of the screen's navigation.
  await nowThere(page, membersPath, "email", COLLEAGUE_EMAIL);
});

/** One field of every row in a collection — what both checks below look at. */
async function valuesAt(
  request: APIRequestContext,
  path: string,
  field: string,
): Promise<unknown[]> {
  return (await rowsAt(request, path)).map((item) => item[field]);
}

/**
 * Whether a row with this value is already in a collection.
 *
 * Asked of the API rather than of the page, because `Locator.count()` does not
 * wait: a list that had not arrived yet reads as a list with nothing in it, and
 * a setup built on that answer creates a duplicate every time it runs. This one
 * seeded six knowledge bases before it was noticed.
 */
async function alreadyThere(
  request: APIRequestContext,
  path: string,
  field: string,
  value: string,
): Promise<boolean> {
  return (await valuesAt(request, path, field)).includes(value);
}

/**
 * The fixture this step promised now exists — asked of the API.
 *
 * Every step used to prove this by waiting for the new row to appear in the list
 * on screen, which is a claim about the page and not about the fixture. When the
 * page's list has not caught up (#230) the step fails, and because this file is a
 * project dependency the whole suite is reported red having run no product spec —
 * three branches paid a diagnosis for that in one day (#132).
 *
 * **Polled, though the API is no longer answered before the write is durable.**
 * It used to be: a dependency with `yield` has its exit code unwound by FastAPI
 * *after* `await response(...)`, and `get_db_session` is where the commit lives,
 * so a 2xx reached the client with the transaction still open — an acceptance
 * answered 204 and the membership it created was invisible to the very next read
 * for **21.7ms**. #353 moved that commit onto the exit stack FastAPI unwinds
 * *before* the send (`Depends(get_db_session, scope="function")`), and
 * `backend/tests/integration/test_commit_before_response.py` holds it there.
 *
 * The polling stays. Reverting these call sites to a single read is a change
 * only twenty green runs of this project can justify, and the ordering it would
 * be relying on is a backend property this file cannot see. It also costs
 * nothing when the write is already durable — the first poll answers — while
 * buying a failure message that names the rows that *were* there.
 *
 * Polling the list and matching on it, rather than polling a boolean, so a
 * failure prints the values that *were* there. "never listed a row whose email
 * is colleague@example.com" says the fixture lost; `Received array:
 * ["admin@example.com"]` says what it lost to, which is the difference between
 * a race and a write that never happened.
 */
async function nowThere(page: Page, path: string, field: string, value: string): Promise<void> {
  await nowListed(page.request, path, field, value);
}

/** The organization the seeded owner works in — bootstrap reuses their personal one. */
async function activeOrganizationId(request: APIRequestContext): Promise<string> {
  const orgs = await json<{ items: { id: string }[] }>(request, "/api/orgs");
  const first = orgs.items[0];
  expect(first, "the owner belongs to no organization; was bootstrap run?").toBeDefined();
  return first!.id;
}

/**
 * Register the colleague. Idempotent: a second run finds the account already
 * there, which the API reports as a 4xx rather than a surprise.
 */
async function registerColleague(request: APIRequestContext): Promise<void> {
  const response = await request.post("/api/auth/register", {
    data: {
      email: COLLEAGUE_EMAIL,
      password: COLLEAGUE_PASSWORD,
      full_name: "Colleague",
    },
  });
  expect(
    response.ok() || response.status() === 400 || response.status() === 409,
    `registering the colleague answered ${response.status()}`,
  ).toBe(true);
}

/**
 * The token of a fresh pending invitation for the colleague.
 *
 * The token is read from the response to *sending* the invitation, because that
 * is the only reply that carries one: listing an organization's invitations
 * deliberately returns everything except the token, since a token is a bearer
 * credential and the list is on screen for every admin. The invitation itself
 * is still sent the way an owner sends it, from the members page, because that
 * is a flow worth exercising rather than stubbing.
 *
 * A leftover pending invitation from a half-finished run is revoked rather than
 * reused — its token is not recoverable, and a second invitation to the same
 * address is refused as a duplicate.
 */
async function ensurePendingInvitation(page: Page, organizationId: string): Promise<string> {
  await revokeAnyPendingInvitation(page, organizationId);
  await confirmItIsYou(page);

  await page.goto(`/orgs/${organizationId}/members`);
  await page.getByRole("button", { name: "Invite teammate" }).first().click();

  const sent = page.waitForResponse(
    (response) =>
      response.url().includes(`/api/orgs/${organizationId}/invitations`) &&
      response.request().method() === "POST",
  );

  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Email address").fill(COLLEAGUE_EMAIL);
  await dialog.getByRole("button", { name: "Send invite" }).click();
  // The link appearing is what says the server accepted it, and it is a better
  // signal than the one this used to wait for: the dialog stays open holding the
  // invitation link now, because it is the only copy anybody gets and a
  // deployment with no mail service has sent nobody anything (#1484). Closing on
  // success was the old confirmation, and it is what this step was reading.
  await expect(dialog.getByLabel("Invitation link")).toBeVisible();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toBeHidden();

  const body = (await (await sent).json()) as { invitation_token?: string };
  expect(body.invitation_token, "sending the invitation returned no token").toBeDefined();
  return body.invitation_token!;
}

/** Withdraw a pending invitation left by an earlier run, addressing it by id. */
async function revokeAnyPendingInvitation(page: Page, organizationId: string): Promise<void> {
  const invitations = await json<{ items: { id: string; email: string; status: string }[] }>(
    page.request,
    `/api/orgs/${organizationId}/invitations`,
  );
  const pending = invitations.items.find(
    (invitation) => invitation.email === COLLEAGUE_EMAIL && invitation.status === "pending",
  );
  if (!pending) return;

  const response = await page.request.delete(
    `/api/orgs/${organizationId}/invitations/${pending.id}`,
  );
  expect(response.ok(), `revoking the stale invitation answered ${response.status()}`).toBe(true);
}

/** Sign in as the colleague in their own context and accept, as they would. */
async function acceptAsColleague(
  browser: import("@playwright/test").Browser,
  token: string,
): Promise<void> {
  const context = await signInAs(browser, COLLEAGUE_EMAIL, COLLEAGUE_PASSWORD);
  try {
    const colleague = await context.newPage();
    await colleague.goto(`/invitations/${token}`);
    // The page stages the token on arrival and accepts through the staged handle.
    const accepted = colleague.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/invitations/pending/accept" &&
        response.request().method() === "POST" &&
        response.status() !== 401,
    );
    await colleague.getByRole("button", { name: "Accept invitation" }).click();
    const response = await accepted;
    expect(response.ok(), `accepting the invitation answered ${response.status()}`).toBe(true);
    await expect(colleague).toHaveURL(/\/onboarding(?:\?|$)/);
  } finally {
    await context.close();
  }
}

setup("a project exists for the phone file actions", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/projects", "name", SEEDED_PROJECT_NAME)) return;
  await page.goto("/projects");
  await page.getByRole("button", { name: "New project", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(SEEDED_PROJECT_NAME);
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create", exact: true }),
    path: "/api/projects",
  });
  await nowThere(page, "/api/projects", "name", SEEDED_PROJECT_NAME);
});

setup("a context file exists for the catalog", async ({ page }) => {
  if (await alreadyThere(page.request, "/api/context", "name", SEEDED_CONTEXT_NAME)) return;
  await page.goto("/context");
  await page.getByRole("button", { name: "New context file", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(SEEDED_CONTEXT_NAME);
  await dialog
    .getByLabel("Description", { exact: true })
    .fill("Company facts used by the E2E catalog.");
  await dialog
    .getByRole("textbox", { name: /e2e-company-guide\.md source/ })
    .fill("# Company guide\n\nUse the customer-facing company name.");
  await submitDialog(page, {
    dialog,
    submit: dialog.getByRole("button", { name: "Create", exact: true }),
    path: "/api/context",
  });
  await nowThere(page, "/api/context", "name", SEEDED_CONTEXT_NAME);
});
