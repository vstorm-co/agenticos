import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

import {
  AUTH_STATE,
  DRAFT_AGENT_NAME,
  SEEDED_AGENT_HANDLE,
  SEEDED_AGENT_NAME,
  agentCard,
  nowListed,
} from "./helpers";

test.use({ storageState: AUTH_STATE });

/**
 * Chat.
 *
 * The composer is disabled until the websocket to the backend is up, which
 * makes it the one control in the product that states its own connectivity:
 * "Live" next to an enabled box is proof the browser reached the backend
 * directly, not merely that Next rendered a page. Every test here waits for
 * that rather than for a spinner to go away.
 *
 * What can be proven without a provider key is everything up to the model:
 * the message is accepted, a conversation is created for it, and both survive a
 * reload. The answer itself needs a key and real money, so it lives in
 * `journey.spec.ts`.
 */

/** What the conversation sidebar reads, newest first. */
const CONVERSATIONS = "/api/conversations?limit=30&sort_by=updated_at&sort_dir=desc&hide_api=true";

/** The composer, once the socket is up. Disabled means "not connected". */
async function readyComposer(page: Page) {
  await page.goto("/chat");
  await expect(page.getByText("Live")).toBeVisible();

  const input = page.getByRole("textbox", { name: "Type a message..." });
  await expect(input).toBeEnabled();
  return input;
}

test.describe("Chat", () => {
  test("the composer is live, not merely rendered", async ({ page }) => {
    const input = await readyComposer(page);
    await expect(
      page.getByRole("button", { name: `Agent: ${SEEDED_AGENT_NAME}`, exact: true }),
    ).toBeVisible();
    // A confirmed empty Inbox keeps its space without exposing an empty region.
    const briefing = page.locator(".chat-home-inbox");
    await expect(briefing).toBeVisible();
    await expect(briefing).not.toHaveAttribute("aria-busy", "true");
    const hint = page.getByTestId("composer-hints");
    await expect(hint).toBeVisible();
    await input.focus();
    await expect(hint).toBeVisible();
    const composer = page.locator(".composer-box");
    const before = await composer.boundingBox();
    if (!before) throw new Error("Expected the live composer on screen");

    // Dictation stays available before a first message; Send appears for a draft.
    await expect(page.getByRole("button", { name: "Voice input" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Send message" })).toHaveCount(0);

    await input.fill("Hello, AI assistant!");
    await expect(input).toHaveText("Hello, AI assistant!");
    await expect(page.getByRole("button", { name: "Send message" })).toBeEnabled();
    await expect(hint).toHaveCount(0);
    await expect(page.locator("[data-chat-welcome-hints]")).toBeHidden();
    expect((await composer.boundingBox())?.y).toBeCloseTo(before.y, 0);
    await input.press("ControlOrMeta+A");
    await input.press("Backspace");
    await expect(hint).toBeVisible();
    await expect(page.locator("[data-chat-welcome-hints]")).toBeVisible();
    expect((await composer.boundingBox())?.y).toBeCloseTo(before.y, 0);
  });

  test("a file picked through the paperclip is attached, not silently dropped", async ({
    page,
  }) => {
    // The handler kept the input's own live `FileList`, reset the input - which
    // empties that same object in every real browser - and only then read it,
    // so the composer uploaded nothing, said nothing, and made no request at
    // all. Only a real browser can see this: jsdom hands the input a fresh list
    // on reset, so the unit suite stayed green while the picker was dead.
    await readyComposer(page);

    await page.locator('input[type="file"]').setInputFiles({
      name: "e2e-attachment.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("A short attachment, so this asserts on the upload, not on the text."),
    });

    // The card is drawn from the upload's own response, so its appearance is
    // proof the request reached the backend - not merely that a file was picked.
    await expect(page.getByText("e2e-attachment.txt")).toBeVisible();
    // An attachment alone is enough to send, so the composer has to agree.
    await expect(page.getByRole("button", { name: "Send message" })).toBeEnabled();
  });

  test("a sent message becomes a conversation that outlives the page", async ({ page }) => {
    // Unique, so this asserts on the message this test sent rather than on one
    // left behind by a previous run.
    const message = `E2E hello ${Date.now().toString(36)}`;

    const input = await readyComposer(page);
    await input.fill(message);
    await page.getByRole("button", { name: "Send message" }).click();

    // Cleared, so the transcript assertion below cannot be satisfied by the box
    // the text was typed into.
    await expect(input).toHaveText("");
    await expect(page.getByText(message)).toBeVisible();

    // The title is derived server-side from the first message, so a conversation
    // listed under it is the proof that the message reached the backend rather
    // than only the DOM. The API is asked first: the sidebar's refetch right
    // after the write is sometimes answered with the list from before it.
    await nowListed(page.request, CONVERSATIONS, "title", message);

    // Then a fresh page load draws it, which no client-side state could fake.
    // Inside `main`: the layout's navigation is a `complementary` landmark too,
    // and it is the one that comes first in the DOM.
    await page.reload();
    // The list starts folded to its rail until the reader opens it.
    await page.getByRole("button", { name: "Expand conversations sidebar", exact: true }).click();
    const conversations = page.getByRole("main").getByRole("complementary");
    await expect(conversations.getByText(message)).toBeVisible();
    await conversations.getByRole("button", { name: message, exact: true }).click();
    await expect(page.getByRole("main").getByText(message).first()).toBeVisible();
  });

  test("Enter sends, Shift+Enter does not", async ({ page }) => {
    const message = `E2E keyboard ${Date.now().toString(36)}`;

    const input = await readyComposer(page);
    await input.fill("Line 1");
    await input.press("Shift+Enter");
    await input.pressSequentially("Line 2");
    // Still in the box: Shift+Enter is a newline, not a send.
    // The composer is a rich editor: a newline is a <br>, which only innerText reads.
    await expect(input).toHaveText(/Line 1\n+Line 2/, { useInnerText: true });

    await input.fill(message);
    await input.press("Enter");
    await expect(input).toHaveText("");
    await nowListed(page.request, CONVERSATIONS, "title", message);
  });
});

/**
 * Choosing who answers.
 *
 * A published agent brings its own capabilities, budget and run history, and
 * there is no general assistant behind it any more - the picker offers the
 * organization's published agents and nothing else, so an empty one is a chat
 * that can answer as nobody. It is its own control beside the composer rather
 * than a tab inside the settings popover, which is where it used to be: two
 * clicks behind a slider, for the one choice that decides which product
 * answered.
 */
test.describe("Agent selection", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/chat");
    // Named after whoever is selected, so it says who is about to answer
    // without being opened.
    await page.getByRole("button", { name: /^Agent:/ }).click();
  });

  test("offers the published agents, and nothing that cannot run", async ({ page }) => {
    // The picker reads the agent list from the backend, and an empty picker and
    // a failed request look the same - so this asserts on a seeded name.
    await expect(page.getByRole("radio", { name: new RegExp(SEEDED_AGENT_NAME) })).toBeVisible();

    // A draft has no published version and the backend refuses to run one, so
    // offering it would make the picker a trap.
    await expect(page.getByRole("radio", { name: new RegExp(DRAFT_AGENT_NAME) })).toHaveCount(0);
  });

  test("offers no more agents than are published", async ({ page }) => {
    // The seed leaves one draft and one published agent, which is what makes
    // this count worth taking at all.
    await expect(page.getByRole("radio", { name: new RegExp(SEEDED_AGENT_NAME) })).toBeVisible();
    const offered = await page.getByRole("radio").count();

    await page.goto("/agents");
    // Waited for, not counted straight away: `count()` does not retry, and an
    // agent list that has not arrived counts as an empty one.
    await expect(agentCard(page, SEEDED_AGENT_HANDLE)).toBeVisible();
    // Counted on the card roots, not the links: the anchor is an empty overlay
    // and every word on the card - the name, the status - is printed by a
    // sibling of it, so a filter on the link's text matches nothing.
    const cards = page.locator('div:has(> a[href^="/agents/"])');
    const published = await cards.filter({ hasText: "published" }).count();
    const drafts = await cards.filter({ hasText: "draft" }).count();

    expect(published, "the seed should leave at least one published agent").toBeGreaterThan(0);
    expect(
      drafts,
      "the seed should leave a draft, or this subtraction proves nothing",
    ).toBeGreaterThan(0);
    expect(offered).toBe(published);
  });

  test("names the agent that was picked, and keeps it across a reload", async ({ page }) => {
    const agent = page.getByRole("radio", { name: new RegExp(SEEDED_AGENT_NAME) });

    await agent.click();
    await expect(agent).toHaveAttribute("aria-checked", "true");

    // Surfaced on the closed control, not only inside the popover: who is about
    // to answer has to be readable before typing, not after opening a panel
    // there was no reason to open. And it survives a reload, because a
    // selection that resets silently is one somebody types past.
    await page.keyboard.press("Escape");
    await page.reload();
    await expect(page.getByRole("button", { name: /^Agent:/ })).toContainText(SEEDED_AGENT_NAME);
  });
});
