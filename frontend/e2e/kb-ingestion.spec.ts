import type { APIRequestContext, Page } from "@playwright/test";

import { expect, test } from "./fixtures";

import {
  AUTH_STATE,
  SEEDED_EMBEDDING_KEY_LABEL,
  SEEDED_KB_NAME,
  SEEDED_LLAMAPARSE_KEY_LABEL,
  chooseEmbeddingKey,
  chooseLlamaParseKey,
  pageHeading,
  readWithoutModel,
} from "./helpers";

test.use({ storageState: AUTH_STATE });

/** The collection this spec makes, parsed with something other than the default. */
const KB_NAME = "E2E Parser Choice";
/** Not the deployment default, and the only parser that reveals a tier control. */
const PARSER = "LlamaParse";
const CHUNK_SIZE = "1024";

interface KBRow {
  id: string;
  name: string;
}

/**
 * Remove any collection this spec left behind, so it starts from nothing.
 *
 * On entry rather than on exit, which is the convention here: a run that fails
 * halfway has to be followed by a run that still works, and an `afterEach` does
 * not survive a crashed worker.
 */
async function clearPrevious(request: APIRequestContext): Promise<void> {
  const response = await request.get("/api/kb");
  expect(response.ok(), `/api/kb answered ${response.status()}`).toBe(true);
  const { items } = (await response.json()) as { items: KBRow[] };
  for (const kb of items.filter((entry) => entry.name === KB_NAME)) {
    await request.delete(`/api/kb/${kb.id}`);
  }
}

/**
 * Open the collection named `name` from the list.
 *
 * By the link's accessible name, because the card's link carries no text of its
 * own: it is an empty overlay stretched across the card, and the name is printed
 * by a sibling. A `hasText` filter over the anchors matches nothing at all.
 */
async function openCollection(page: Page, name: string): Promise<void> {
  await page.goto("/rag");
  await expect(pageHeading(page, "Knowledge bases")).toBeVisible();
  const card = page.getByRole("link", { name: `Open ${name}` });
  await expect(card).toBeVisible();
  await card.click();
  await expect(pageHeading(page, name)).toBeVisible();
}

/**
 * The collection's own settings, as its Edit dialog shows them, with the parsing
 * details unfolded. The caller closes it.
 */
async function openSettings(page: Page) {
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Edit knowledge base" });
  await dialog.getByRole("button", { name: "Chunking and parsing details" }).click();
  return dialog;
}

/** That the collection reads with `parser` and chunks at `size`, then closes the dialog. */
async function expectReads(page: Page, parser: string, size: string) {
  const settings = await openSettings(page);
  await expect(
    settings
      .getByRole("radiogroup", { name: "PDF parser" })
      .getByRole("radio", { name: new RegExp(`^${parser}`) }),
  ).toBeChecked();
  await expect(settings.getByLabel("Chunk size")).toHaveValue(size);
  await settings.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(settings).toBeHidden();
}

/**
 * Choosing how a collection reads its documents, and being able to find out
 * later.
 *
 * The whole point of the feature is that both halves hold: a parser chosen in a
 * dialog has to survive the round trip, and somebody who did not choose it has
 * to be able to see what did. A spec that only asserted the form accepted a
 * click would pass against a backend that dropped the field on the floor.
 */
test.describe("Ingestion settings", () => {
  test("a collection keeps the parser it was created with, and says so", async ({ page }) => {
    await clearPrevious(page.request);

    await page.goto("/rag");
    await expect(pageHeading(page, "Knowledge bases")).toBeVisible();
    // The seed's collection, so a passing spec cannot be one run against a list
    // that failed to load — an empty list and a refused request look the same.
    await expect(page.getByText(SEEDED_KB_NAME, { exact: true }).first()).toBeVisible();

    await page.getByRole("button", { name: "New knowledge base" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Name").fill(KB_NAME);
    await chooseEmbeddingKey(page, dialog, SEEDED_EMBEDDING_KEY_LABEL);
    await readWithoutModel(dialog);

    // The parser is the one choice offered up front, as cards; the rest of the
    // parsing settings wait in a fold that opens itself for LlamaParse's key.
    await dialog
      .getByRole("radiogroup", { name: "PDF parser" })
      .getByRole("radio", { name: new RegExp(`^${PARSER}`) })
      .click();
    if (!(await dialog.getByLabel("Chunk size").isVisible())) {
      await dialog.getByText("Chunking and parsing details").click();
    }

    // The tier belongs to this parser alone, so its appearance is the form
    // saying it understood the choice rather than merely recording a click.
    await expect(dialog.getByLabel("LlamaParse tier")).toBeVisible();
    // And a LlamaParse collection is billed to a vault key of the organization's
    // own - there is no deployment key - so one is chosen before Create.
    await chooseLlamaParseKey(page, dialog, SEEDED_LLAMAPARSE_KEY_LABEL);

    await dialog.getByLabel("Chunk size").fill(CHUNK_SIZE);
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(dialog).toBeHidden();

    await openCollection(page, KB_NAME);
    await expectReads(page, PARSER, CHUNK_SIZE);

    // Through the server, not through the state the dialog left behind. This is
    // the assertion the whole spec exists for: everything above would also pass
    // if `ingestion_config` were dropped on the way out.
    await page.reload();
    await expect(pageHeading(page, KB_NAME)).toBeVisible();
    await expectReads(page, PARSER, CHUNK_SIZE);

    // And it can be changed afterwards. The API replaces the object wholesale,
    // so this is also the only assertion that the dialog sent the nine fields
    // nobody touched alongside the one that was.
    const settings = await openSettings(page);
    await settings.getByLabel("Chunk size").fill("2048");
    await settings.getByRole("button", { name: "Save" }).click();
    await expect(settings).toBeHidden();

    await page.reload();
    await expectReads(page, PARSER, "2048");
  });

  test("the embedding model is stated as a fact and offered as no control", async ({ page }) => {
    // It is recorded once when the collection is made and cannot be changed:
    // the store writes `embedding vector(N)` at creation, and two models of the
    // same width write into different spaces that search goes on comparing. A
    // dropdown here would be an invitation to break a collection silently.
    // Its provider, key and address can move; the model itself cannot.
    await openCollection(page, SEEDED_KB_NAME);

    const settings = await openSettings(page);
    await expect(settings.getByText(/dimensions/).first()).toBeVisible();
    await expect(settings.getByRole("combobox", { name: "Model", exact: true })).toHaveCount(0);
    await expect(settings.getByRole("textbox", { name: "Model", exact: true })).toHaveCount(0);
  });

  test("a per-upload override says it is not changing the collection", async ({ page }) => {
    await openCollection(page, SEEDED_KB_NAME);
    let settings = await openSettings(page);
    const before = await settings.getByLabel("Chunk size").inputValue();
    await settings.getByRole("button", { name: "Cancel", exact: true }).click();

    await page.getByRole("button", { name: "Upload options" }).click();
    await page.getByRole("menuitem", { name: "Upload with different settings…" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Chunk size").fill("2048");
    await dialog.getByRole("button", { name: "Apply 1 change" }).click();
    await expect(dialog).toBeHidden();

    // Two claims, and the second is the one that matters: the departure applies
    // to documents, and the collection is exactly as it was.
    await expect(page.getByText("The collection itself is unchanged.")).toBeVisible();
    settings = await openSettings(page);
    await expect(settings.getByLabel("Chunk size")).toHaveValue(before);
    await settings.getByRole("button", { name: "Cancel", exact: true }).click();

    // And it can be put back, which is what stops it applying to whatever is
    // dropped on this page twenty minutes from now.
    await page.getByRole("button", { name: "Revert" }).click();
    await expect(page.getByText("The collection itself is unchanged.")).toBeHidden();
  });

  /**
   * What parsed one document, read off the document.
   *
   * Skipped, and not because the assertion is uncertain: nothing in this
   * environment can ingest a file at all. `docker-compose.yml` runs
   * `postgres:16-alpine`, which has no pgvector, so the first upload into any
   * collection fails inside `create_collection` with
   * `extension "vector" is not available` — a 500 before a document row is ever
   * committed. The suite's own `apiFailures` fixture already records that RAG is
   * out of reach here ("RAG needs an embedding provider, which a test deployment
   * has no key for").
   *
   * Unskip it once the compose file runs a pgvector image and the seeded
   * collection's vault key (`SEEDED_EMBEDDING_KEY_LABEL`) is one the provider
   * accepts - there is no deployment-wide embedding key to set instead. The
   * assertions below are the ones that matter: a document
   * records the parser that read it, and an overridden one is marked as such —
   * which is how "why did this one come out differently" gets answered months
   * later, when the collection's settings have moved on.
   */
  test.skip("a document records what parsed it", async ({ page }) => {
    await openCollection(page, SEEDED_KB_NAME);

    await page.getByRole("button", { name: "Upload options" }).click();
    await page.getByRole("menuitem", { name: "Upload with different settings…" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Chunk size").fill("2048");
    await dialog.getByRole("button", { name: "Apply 1 change" }).click();

    await page.locator('input[type="file"]').setInputFiles({
      name: "e2e-provenance.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("A short document, so the assertion is about the record, not the text."),
    });
    // A file added on the page is stored and shown in the upload preview first.
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Index 1 file", exact: true })
      .click();

    const row = page.getByRole("row").filter({ hasText: "e2e-provenance.txt" });
    await expect(row).toBeVisible();
    // The parser stored on the document, not the one the collection is set to.
    await expect(row).toContainText("pymupdf");
    await expect(row).toContainText("overridden");
  });
});
