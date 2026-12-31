import type { Locator, Page, WebSocketRoute } from "@playwright/test";
import { test, expect } from "./fixtures";
import { AUTH_STATE, SEEDED_AGENT_NAME, readAppearanceAs, seededChatAgent } from "./helpers";

test.use({ storageState: AUTH_STATE });

function idFrom(value: unknown): string {
  if (!value || typeof value !== "object" || !("id" in value) || typeof value.id !== "string")
    throw new Error("Expected a persisted fixture ID");
  return value.id;
}

/** Every visible composer control must fit its row without covering a neighbour. */
async function expectComposerControlsFit(composer: Locator) {
  const actions = composer.locator(".chat-input-actions");
  // Named actions keep this check non-vacuous after Workspace moved into the floating strip.
  for (const control of [
    actions.getByRole("button", { name: "Add to message", exact: true }),
    actions.getByRole("button", { name: `Agent: ${SEEDED_AGENT_NAME}`, exact: true }),
    actions.getByRole("button", { name: "Voice input", exact: true }),
  ]) {
    await expect(control).toBeVisible();
  }
  const layout = () =>
    actions.evaluate((element) => {
      const bounds = element.getBoundingClientRect();
      const controls = Array.from(element.querySelectorAll("button"))
        .filter((button) => button.getClientRects().length > 0)
        .map((button) => ({
          name: button.getAttribute("aria-label"),
          rect: button.getBoundingClientRect(),
        }));
      const outside = controls.filter(
        ({ rect }) => rect.left < bounds.left - 0.5 || rect.right > bounds.right + 0.5,
      );
      const overlaps = controls.flatMap((one, index) =>
        controls
          .slice(index + 1)
          .flatMap((two) =>
            Math.min(one.rect.right, two.rect.right) - Math.max(one.rect.left, two.rect.left) >
              0.5 &&
            Math.min(one.rect.bottom, two.rect.bottom) - Math.max(one.rect.top, two.rect.top) > 0.5
              ? [[one.name, two.name]]
              : [],
          ),
      );
      return {
        outside: outside.map((control) => control.name),
        overlaps,
      };
    });
  await expect.poll(layout).toMatchObject({ outside: [], overlaps: [] });
}

/**
 * A phone's composer grows over several frames for its first draft, and a chat at its
 * end follows it up. The browser measures a wheel turn from the last painted frame, so
 * one that starts meanwhile ends short of the top by what the chat has just moved.
 */
async function composerStopsGrowing(composer: Locator) {
  await composer.evaluate(
    (element) =>
      new Promise<void>((resolve) => {
        let height = element.getBoundingClientRect().height;
        let still = 0;
        const frame = () => {
          const now = element.getBoundingClientRect().height;
          still = now === height ? still + 1 : 0;
          height = now;
          if (still < 10) requestAnimationFrame(frame);
          else resolve();
        };
        requestAnimationFrame(frame);
      }),
  );
}

// Persist real messages through the authenticated backend. Only the model's socket
// frames are controlled, so geometry and replay tests need no paid model calls.
async function openQuestionConversation(page: Page, conversationId: string) {
  for (let index = 1; index <= 6; index++) {
    const response = await page.request.post(`/api/conversations/${conversationId}/messages`, {
      data: {
        role: "user",
        content: `History fixture ${index}. ${"A paragraph to keep an earlier message on screen while later content grows. ".repeat(12)}`,
      },
    });
    expect(response.ok()).toBe(true);
  }
  let socket: WebSocketRoute | undefined;
  let answerRequest: { requestId: string; answers: unknown } | undefined;
  await page.routeWebSocket(/\/api\/v1\/ws\/agent/, (connection) => {
    socket = connection;
    connection.onMessage((raw) => {
      const frame: unknown = JSON.parse(String(raw));
      if (
        frame &&
        typeof frame === "object" &&
        "type" in frame &&
        frame.type === "ask_user_response" &&
        "request_id" in frame &&
        typeof frame.request_id === "string" &&
        "answers" in frame
      )
        answerRequest = { requestId: frame.request_id, answers: frame.answers };
    });
  });
  await page.goto(`/chat?id=${conversationId}`);
  await expect(page.getByText("Live", { exact: true })).toBeVisible();
  await expect.poll(() => !!socket).toBe(true);
  return {
    send(type: string, data: object) {
      if (!socket) throw new Error("Expected a connected chat socket");
      socket.send(JSON.stringify({ type, data }));
    },
    getAnswerRequest: () => answerRequest,
  };
}

for (const theme of ["light", "dark"] as const) {
  for (const width of [1280, 390]) {
    test(`inline questions preserve reading position and replay in ${theme} at ${width}px`, async ({
      page,
    }) => {
      test.setTimeout(60_000);
      await page.setViewportSize({ width, height: 900 });
      await readAppearanceAs(page, theme);
      await page.goto("/chat?answerer=agenticos");
      await expect(seededChatAgent(page)).toBeVisible();
      const created = await page.request.post("/api/conversations", {
        data: { title: `Question geometry ${theme} ${width}` },
      });
      expect(created.ok()).toBe(true);
      const conversationId = idFrom(await created.json());
      try {
        const { send, getAnswerRequest } = await openQuestionConversation(page, conversationId);
        const scroller = page.locator("[data-chat-scroller]");
        const composer = page.locator(".composer-box");
        if (width === 390) {
          const actions = composer.locator(".chat-input-actions");
          const bar = page.locator("[data-phone-chat-bar]");
          const controls = bar.getByRole("button", { name: / · Chat controls$/ });
          const add = actions.getByRole("button", { name: "Add to message", exact: true });
          await expect(bar.getByRole("button", { name: "Open conversations" })).toHaveCount(0);
          const requiredControls = [
            add,
            page
              .locator("[data-phone-chat-top]")
              .getByRole("button", { name: "Inbox", exact: true }),
            page
              .locator("[data-phone-chat-top]")
              .getByRole("button", { name: "Toggle menu", exact: true }),
            controls,
          ];
          // Resolve each required control through hydration rather than taking a
          // one-shot collection snapshot while its context row is changing.
          for (const control of requiredControls) {
            await expect(control).toBeVisible();
            await expect
              .poll(async () => (await control.boundingBox())?.width ?? 0)
              .toBeGreaterThanOrEqual(43.5);
            await expect
              .poll(async () => (await control.boundingBox())?.height ?? 0)
              .toBeGreaterThanOrEqual(43.5);
          }
          await expect(composer.locator('[data-tour="chat-workspace-open"]')).toHaveCount(0);
          // With the buttons in the top bar the answer gets both margins back.
          const transcript = scroller.locator("[data-main-transcript]");
          await expect
            .poll(() =>
              transcript.evaluate((element) => {
                const style = getComputedStyle(element);
                return style.paddingInlineStart === style.paddingInlineEnd;
              }),
            )
            .toBe(true);
          // Message options share the add sheet, separately from conversation actions.
          await add.click();
          const options = page.getByRole("dialog", { name: "Add to message", exact: true });
          await expect(options.getByRole("button", { name: /^Permission mode:/ })).toBeVisible();
          await expect(options.getByRole("button", { name: "Model", exact: true })).toBeVisible();
          await options.getByRole("button", { name: "Close", exact: true }).click();
          await expect(options).toHaveCount(0);
          await controls.click();
          const settings = page.locator("[data-chat-settings-panel]");
          // The open conversation's less frequent actions are folded on phones.
          const rename = settings.getByRole("button", { name: "Rename", exact: true });
          await expect(rename).toBeHidden();
          await settings.getByText("More actions", { exact: true }).click();
          await expect(rename).toBeVisible();
          await expect(
            settings.getByRole("button", { name: "Workspace", exact: true }),
          ).toBeVisible();
          await expect(settings.getByRole("button", { name: /^Permission mode:/ })).toHaveCount(0);
          await settings.getByRole("button", { name: "Close", exact: true }).click();
          await expect(settings).toHaveCount(0);
        }
        await expect(scroller.getByText(/^History fixture 6\./)).toBeVisible();
        const draft = composer.getByRole("textbox");
        await draft.fill("Draft kept while answering");
        await composerStopsGrowing(composer);
        await scroller.hover();
        await page.mouse.wheel(0, -10000);
        const earlier = scroller.getByText(/^History fixture 1\./);
        // Visibility alone includes offscreen messages while the wheel is still settling.
        await expect.poll(() => scroller.evaluate((element) => element.scrollTop)).toBe(0);
        await expect(earlier).toBeInViewport();
        const original = await earlier.boundingBox();
        const inputBefore = await composer.boundingBox();
        if (!original || !inputBefore)
          throw new Error("Expected visible reading and composer anchors");
        send("model_request_start", {});
        send("thinking_delta", { content: "Preparing two format questions." });
        send("ask_user", {
          questions: [
            {
              header: "Format",
              question: "Which format?",
              options: [{ label: "List" }, { label: "Paragraph" }],
              allow_custom: true,
            },
            {
              header: "Length",
              question: "Which length?",
              options: [{ label: "Short" }, { label: "Detailed" }],
              allow_custom: true,
            },
          ],
        });
        const question = page.locator("[data-question-pending]");
        await expect(question).toHaveCount(1);
        await expect.poll(async () => (await earlier.boundingBox())?.y).toBeCloseTo(original.y, 0);
        await expect
          .poll(async () => (await composer.boundingBox())?.y)
          .toBeCloseTo(inputBefore.y, 0);
        await expect(draft).toBeVisible();
        await expect(draft).toBeEnabled();
        await expect(draft).toHaveText("Draft kept while answering");
        await expect(
          page.getByRole("button", { name: "Answer the agent’s question", exact: true }),
        ).toHaveCount(0);
        await question.scrollIntoViewIfNeeded();
        await expect(question).toBeInViewport();
        const revealed = await question.boundingBox();
        if (!revealed) throw new Error("Expected the question after scrolling");
        const expectQuestionStill = async () => {
          await expect
            .poll(async () => (await question.boundingBox())?.y)
            .toBeCloseTo(revealed.y, 0);
        };
        await question.getByRole("button", { name: /^1\s*List$/ }).click();
        await expectQuestionStill();
        await question.getByRole("button", { name: /^1\s*Short$/ }).click();
        await expectQuestionStill();
        await question.getByRole("button", { name: "Send answers", exact: true }).click();
        await expect(question.getByRole("status")).toHaveText("Sending your answers…");
        await expect(
          question.getByRole("button", { name: "Send answers", exact: true }),
        ).toBeDisabled();
        await expect.poll(getAnswerRequest).toBeDefined();
        const answerRequest = getAnswerRequest();
        if (!answerRequest) throw new Error("Expected a correlated answer submission");
        expect(answerRequest.answers).toEqual([
          { answer: "", selected: ["List"], skipped: false },
          { answer: "", selected: ["Short"], skipped: false },
        ]);
        const saved = await page.request.post(`/api/conversations/${conversationId}/messages`, {
          data: {
            role: "assistant",
            content: "A short list is selected.",
            thinking: "Preparing two format questions.",
            parts: [
              { type: "thinking", text: "Preparing two format questions." },
              { type: "ask_user", question: "Which format?", answer: "List" },
              { type: "ask_user", question: "Which length?", answer: "Short" },
              { type: "text", text: "A short list is selected." },
            ],
          },
        });
        expect(saved.ok()).toBe(true);
        const messageId = idFrom(await saved.json());
        send("ask_user_answered", { request_id: answerRequest.requestId });
        send("final_result", { output: "A short list is selected." });
        send("message_saved", { message_id: messageId });
        send("complete", {});
        await expect(page.locator("[data-question-pending]")).toHaveCount(0);
        const receipt = page.locator("[data-chat-question]");
        await expect.poll(async () => (await receipt.boundingBox())?.y).toBeCloseTo(revealed.y, 0);
        await expect(receipt).toContainText("List");
        await expect(receipt).toContainText("Short");
        // A turn that only thought, asked and answered leaves no thinking line
        // over its answer: the answer is what came of it.
        await expect(page.getByText(/^Thought/)).toHaveCount(0);
        await expect
          .poll(async () => (await composer.boundingBox())?.y)
          .toBeCloseTo(inputBefore.y, 0);
        await page.reload();
        await expect(page.getByText("A short list is selected.", { exact: true })).toBeVisible();
        await expect(page.locator("[data-chat-question]")).toHaveCount(1);
        await expect(receipt).toContainText("List");
        await expect(receipt).toContainText("Short");
        await expect(page.locator("[data-question-pending]")).toHaveCount(0);
        await expect(page.getByText(/^Thought/)).toHaveCount(0);
        await expect(page.locator("html")).toHaveClass(theme === "dark" ? /\bdark\b/ : /\blight\b/);
      } finally {
        const removed = await page.request.delete(`/api/conversations/${conversationId}`);
        expect(removed.ok()).toBe(true);
      }
    });
  }
}

test("tall question review scrolls clear of the composer", async ({ page }) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 696, height: 640 });
  await readAppearanceAs(page, "light");
  await page.goto("/chat?answerer=agenticos");
  await expect(seededChatAgent(page)).toBeVisible();
  const created = await page.request.post("/api/conversations", {
    data: { title: "Tall question review" },
  });
  expect(created.ok()).toBe(true);
  const conversationId = idFrom(await created.json());
  try {
    const { send, getAnswerRequest } = await openQuestionConversation(page, conversationId);
    const scroller = page.locator("[data-chat-scroller]");
    await expect(scroller.getByText(/^History fixture 6\./)).toBeVisible();
    const labels = Array.from(
      { length: 6 },
      (_, index) =>
        `Detailed choice ${index + 1}. ${"Include the context, the constraints, and the reasoning behind this decision. ".repeat(4).trim()}`,
    );
    send("model_request_start", {});
    send("thinking_delta", { content: "Preparing six review questions." });
    send("ask_user", {
      questions: labels.map((label, index) => ({
        header: `Decision ${index + 1}`,
        question: `How should decision ${index + 1} be documented?`,
        options: [{ label }, { label: `Brief choice ${index + 1}` }],
      })),
    });

    const question = page.locator("[data-question-pending]");
    await question.scrollIntoViewIfNeeded();
    for (const [index] of labels.entries()) {
      await question
        .getByRole("button", { name: new RegExp(`^1\\s*Detailed choice ${index + 1}\\.`) })
        .click();
    }
    const submit = question.getByRole("button", { name: "Send answers", exact: true });
    await expect(submit).toBeEnabled();

    const panel = question.locator("[data-question-panel]");
    const dock = page.locator("[data-chat-dock]");
    const dockBox = await dock.boundingBox();
    if (!dockBox) throw new Error("Expected a visible composer dock");

    // Leave the lower end of the panel under the dock even when its review is scrolled to the end.
    const innerRange = await panel.evaluate((element, dockTop) => {
      const outer = element.closest<HTMLElement>("[data-chat-scroller]");
      if (!outer) throw new Error("Expected a transcript around the question panel");
      element.scrollTop = 0;
      outer.scrollTop += element.getBoundingClientRect().bottom - dockTop - 64;
      return element.scrollHeight - element.clientHeight;
    }, dockBox.y);
    expect(innerRange, "The review overflows its panel").toBeGreaterThan(0);
    const outerTop = () => scroller.evaluate((element) => element.scrollTop);
    expect(
      await scroller.evaluate(
        (element) => element.scrollHeight - element.clientHeight - element.scrollTop,
      ),
      "The transcript can scroll down",
    ).toBeGreaterThan(0);

    const panelBox = await panel.boundingBox();
    const scrollerBox = await scroller.boundingBox();
    if (!panelBox || !scrollerBox) throw new Error("Expected visible chat scroll panels");
    const exposedTop = Math.max(panelBox.y, scrollerBox.y);
    const exposedBottom = Math.min(panelBox.y + panelBox.height, dockBox.y);
    expect(exposedBottom, "The review is exposed above the dock").toBeGreaterThan(exposedTop);
    const pointer = { x: panelBox.x + panelBox.width / 2, y: (exposedTop + exposedBottom) / 2 };
    expect(
      await panel.evaluate(
        (element, { x, y }) => element.contains(document.elementFromPoint(x, y)),
        pointer,
      ),
      "The wheel targets the exposed review",
    ).toBe(true);
    await page.mouse.move(pointer.x, pointer.y);
    await page.mouse.wheel(0, innerRange);
    await expect
      .poll(() =>
        panel.evaluate(
          (element) => element.scrollHeight - element.clientHeight - element.scrollTop,
        ),
      )
      .toBeLessThan(1);
    const covered = await submit.boundingBox();
    if (!covered) throw new Error("Expected the review submit button");
    expect(covered.y + covered.height, "Send answers reaches behind the dock").toBeGreaterThan(
      dockBox.y,
    );
    expect(covered.y, "Send answers overlaps the dock").toBeLessThan(dockBox.y + dockBox.height);
    const before = await outerTop();

    // Let Chromium end the first wheel sequence so the next input can target the transcript.
    await page.waitForTimeout(600);
    await page.mouse.wheel(0, 160);
    await expect
      .poll(outerTop, { message: "Wheel at the review boundary scrolls the transcript" })
      .toBeGreaterThan(before);
    await expect
      .poll(async () => {
        const box = await submit.boundingBox();
        return box ? box.y + box.height : Infinity;
      })
      .toBeLessThanOrEqual(dockBox.y);
    expect(
      await submit.evaluate((element) => {
        const { x, y, width, height } = element.getBoundingClientRect();
        return element.contains(document.elementFromPoint(x + width / 2, y + height / 2));
      }),
      "Send answers receives pointer input before Playwright can scroll it",
    ).toBe(true);

    await submit.click();
    await expect
      .poll(() => getAnswerRequest()?.answers)
      .toEqual(labels.map((label) => ({ answer: "", selected: [label], skipped: false })));
  } finally {
    const removed = await page.request.delete(`/api/conversations/${conversationId}`);
    expect(removed.ok()).toBe(true);
  }
});

for (const theme of ["light", "dark"] as const) {
  test(`short phone home keeps one Inbox row and the full composer visible in ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 725 });
    await readAppearanceAs(page, theme);
    await page.route("**/api/branding/notice", (route) =>
      route.fulfill({
        json: {
          message: "Short phone announcement",
          level: "info",
          maintenance_mode: false,
          maintenance_message: null,
        },
      }),
    );
    let showInbox = true;
    await page.route("**/api/me/suggestions", (route) =>
      route.fulfill({
        json: {
          items: (showInbox ? [1, 2] : []).map((number) => ({
            id: `00000000-0000-4000-8000-00000000000${number}`,
            kind: "finding",
            status: "open",
            title: `Review useful Inbox finding ${number}`,
            detail: "A compact mobile finding",
            payload: {},
            urgent: number === 1,
            created_at: "2026-11-21T09:00:00Z",
          })),
          total: showInbox ? 2 : 0,
        },
      }),
    );
    for (const endpoint of ["approvals", "workflow-approvals"]) {
      await page.route(`**/api/${endpoint}?*`, (route) =>
        route.fulfill({ json: { items: [], total: 0 } }),
      );
    }
    await page.route("**/api/users/me/console-experience", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      const body: unknown = await response.json();
      if (!body || typeof body !== "object" || Array.isArray(body))
        throw new Error("Expected membership console preferences");
      await route.fulfill({
        response,
        json: {
          ...body,
          // What setup still needs would be an item of its own beside the findings.
          reminders: {
            availability: true,
            organization_defaults: {},
            preferences: {},
            effective: { enabled: false, snooze_days: 1 },
          },
          effective: {
            inbox: true,
            starters: true,
            greeting: true,
            feature_hints: true,
          },
        },
      });
    });
    await page.goto("/chat");
    await expect(page.getByText("Short phone announcement", { exact: true })).toBeVisible();
    const inbox = page.locator(".chat-home-timeline").getByRole("region", { name: "Inbox" });
    const firstFinding = inbox.getByText("Review useful Inbox finding 1", { exact: true });
    const secondFinding = inbox.getByText("Review useful Inbox finding 2", { exact: true });
    await expect(inbox).toHaveAttribute("aria-busy", "false");
    await expect(inbox.locator("li")).toHaveCount(2);
    const track = inbox.locator("ul");
    await expect(track).toHaveCSS("overflow-y", "hidden");
    await expect(track).toHaveCSS("overscroll-behavior-x", "none");
    await expect(track).toHaveCSS("touch-action", /pan-x/);
    await expect(firstFinding).toBeInViewport();
    await expect(secondFinding).not.toBeInViewport();
    await track.evaluate((list) => list.scrollTo({ left: list.clientWidth, behavior: "instant" }));
    await expect(secondFinding).toBeInViewport();
    await expect(firstFinding).not.toBeInViewport();
    await track.evaluate((list) => list.scrollTo({ left: 0, behavior: "instant" }));
    await expect(firstFinding).toBeInViewport();
    const controls = seededChatAgent(page);
    await expect(controls).toBeInViewport();
    const composer = page.locator(".composer-box");
    await expect
      .poll(async () => {
        const box = await composer.boundingBox();
        return box ? box.y >= 0 && box.y + box.height <= 725 : false;
      })
      .toBe(true);
    const controlsBox = await controls.boundingBox();
    expect(controlsBox?.width).toBeGreaterThanOrEqual(43.5);
    expect(controlsBox?.height).toBeGreaterThanOrEqual(43.5);
    await controls.click();
    const settings = page.locator("[data-chat-settings-panel]");
    await expect(settings).toBeVisible();
    await settings.getByRole("button", { name: "Close", exact: true }).click();
    await expect(settings).toHaveCount(0);
    // The text the person writes in stays put; an empty inbox only leaves its
    // line's room above the box.
    const editor = page.locator(".chat-input-editor");
    const populated = await editor.boundingBox();
    const input = page.getByRole("textbox", { name: /^Message / });
    await input.focus();
    await expect(input).toBeFocused();
    await expect(firstFinding).toBeVisible();
    await expect(secondFinding).not.toBeInViewport();
    expect((await editor.boundingBox())?.y).toBeCloseTo(populated?.y ?? -1, 0);
    showInbox = false;
    const suggestionsLoaded = page.waitForResponse(
      (response) => response.url().endsWith("/api/me/suggestions") && response.ok(),
    );
    await page.reload();
    await suggestionsLoaded;
    await expect(inbox).toHaveCount(0);
    await expect(page.locator("[data-chat-home-inbox] li")).toHaveCount(0);
    await expect
      .poll(async () => (await editor.boundingBox())?.y)
      .toBeCloseTo(populated?.y ?? -1, 0);
    const before = await composer.boundingBox();
    await page.getByRole("textbox", { name: /^Message / }).fill("An editable draft");
    expect((await composer.boundingBox())?.y).toBeCloseTo(before?.y ?? -1, 0);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ),
    ).toBeLessThanOrEqual(0);
  });
}

for (const columnWidth of [481, 640]) {
  test(`keeps desktop composer controls together in a ${columnWidth}px chat column`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/chat?answerer=agenticos");
    const agent = seededChatAgent(page);
    await expect(agent).toBeVisible();
    await page.locator(".chat-layout-content").evaluate((element, width) => {
      if (!(element instanceof HTMLElement)) throw new Error("Expected the chat layout element");
      element.style.maxWidth = `${width}px`;
    }, columnWidth);
    const composer = page.locator(".composer-box");
    const floating = page.locator("[data-chat-floating-controls]");
    const workspace = floating.getByRole("button", { name: "Open workspace", exact: true });
    await expect(
      composer.getByRole("button", { name: "Chat controls", exact: true }),
    ).toBeVisible();
    await expect(composer.getByRole("button", { name: /^Permission mode:/ })).toBeVisible();
    await expect(composer.locator("[data-chat-model]")).toBeVisible();
    await expect(workspace).toBeVisible();
    await expect(workspace).toBeDisabled();
    await expect(floating.getByRole("button", { name: "Chat controls", exact: true })).toBeHidden();
    await expect(composer.locator('[data-tour="chat-workspace-open"]')).toHaveCount(0);
    const box = await composer.boundingBox();
    if (!box) throw new Error("Expected the narrow composer");
    for (const control of await composer.getByRole("button").all()) {
      if (!(await control.isVisible())) continue;
      const item = await control.boundingBox();
      expect(item?.x).toBeGreaterThanOrEqual(box.x);
      expect((item?.x ?? 0) + (item?.width ?? 0)).toBeLessThanOrEqual(box.x + box.width);
    }
    await expectComposerControlsFit(composer);
  });
}

for (const columnWidth of [300, 400]) {
  test(`uses floating settings without overlapping controls in a ${columnWidth}px desktop chat`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 854, height: 900 });
    await page.goto("/chat?answerer=agenticos");
    await expect(seededChatAgent(page)).toBeVisible();
    await page.locator(".chat-layout-content").evaluate((element, width) => {
      if (!(element instanceof HTMLElement)) throw new Error("Expected the chat layout element");
      element.style.maxWidth = `${width}px`;
    }, columnWidth);
    const composer = page.locator(".composer-box");
    const floating = page.locator("[data-chat-floating-controls]");
    const controls = floating.getByRole("button", { name: "Chat controls", exact: true });
    await expect(controls).toBeVisible();
    const workspace = floating.getByRole("button", { name: "Open workspace", exact: true });
    await expect(workspace).toBeVisible();
    await expect(workspace).toBeDisabled();
    await expect(composer.locator('[data-tour="chat-workspace-open"]')).toHaveCount(0);
    const filesBox = await workspace.boundingBox();
    const settingsBox = await controls.boundingBox();
    expect(filesBox?.width).toBeGreaterThanOrEqual(44);
    expect(filesBox?.height).toBeGreaterThanOrEqual(44);
    // One pill, its 44px buttons 4px apart like the conversations pair: no overlap.
    expect(settingsBox!.x - (filesBox!.x + filesBox!.width)).toBeGreaterThanOrEqual(4);
    await expect(composer.locator("[data-chat-actions]")).toBeHidden();
    await expect(composer.getByRole("button", { name: /^Permission mode:/ })).toBeVisible();
    await expect(composer.getByRole("button", { name: "Model", exact: true })).toBeVisible();
    await expect
      .poll(() => composer.evaluate((element) => element.getBoundingClientRect().width))
      .toBeLessThanOrEqual(columnWidth);
    await expectComposerControlsFit(composer);
    // Nothing has been said in this chat, so there is nothing about it to open.
    await expect(controls).toBeDisabled();
  });
}

test("a live App follows the text without reloading or moving a reader", async ({ page }) => {
  await page.setViewportSize({ width: 1640, height: 940 });
  // A browser-wide media override also forces the scheme inside child frames.
  await page.emulateMedia({ reducedMotion: "no-preference", colorScheme: null });
  await readAppearanceAs(page, "dark");
  await page.goto("/chat?answerer=agenticos");
  await expect(seededChatAgent(page)).toBeVisible();
  const created = await page.request.post("/api/conversations", {
    data: { title: "Live App preview" },
  });
  expect(created.ok()).toBe(true);
  const conversationId = idFrom(await created.json());
  try {
    const { send } = await openQuestionConversation(page, conversationId);
    await expect(
      page.locator("[data-chat-scroller]").getByText(/^History fixture 6\./),
    ).toBeVisible();
    // The conversation has its full reading width until the App panel opens.
    await expect
      .poll(() =>
        page.locator("[data-main-transcript]").evaluate((transcript) => {
          const style = getComputedStyle(transcript);
          const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
          const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
          return (transcript.clientWidth - padding) / rem;
        }),
      )
      .toBeCloseTo(52, 1);
    send("model_request_start", {});
    const opening = {
      name: "revenue",
      title: "Revenue report",
      format: "html",
      content: "<h1>Revenue</h1><p>Quarter</p>",
    };
    send("part_start", {
      index: 0,
      part_type: "ToolCallPart",
      tool_call_id: "preview-10",
      tool_name: "publish_artifact",
      tool_id: "publish_artifact",
      presentation_kind: "platform",
      args_delta: JSON.stringify(opening).slice(0, -2),
    });
    const panel = page.locator("[data-workspace-panel=apps]:visible");
    const frame = panel.frameLocator("iframe");
    const card = page
      .locator("section")
      .filter({
        has: page.getByRole("button", { name: /Preview · Revenue report · Writing/ }),
      })
      .last();
    await expect(card).toBeVisible();
    await expect(card.locator("iframe")).toHaveCount(0);
    await expect(page.locator("html")).toHaveClass(/\bdark\b/);
    await expect(panel.locator("iframe")).toHaveCSS("color-scheme", "dark");
    await expect
      .poll(() =>
        frame.locator("body").evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches),
      )
      .toBe(true);
    const lastWord = frame.getByText("Quarter");
    await expect(lastWord).toBeVisible();
    const cursor = panel.locator("[data-app-cursor]");
    await expect(cursor).toBeVisible();
    const end = await lastWord.evaluate((node) => {
      const range = node.ownerDocument.createRange();
      range.selectNodeContents(node);
      const rect = range.getBoundingClientRect();
      return [Math.round(rect.right), Math.round(rect.top + rect.height / 2)];
    });
    await expect
      .poll(() =>
        cursor.evaluate((node) => {
          const matrix = new DOMMatrix(getComputedStyle(node).transform);
          return [Math.round(matrix.m41), Math.round(matrix.m42)];
        }),
      )
      .toEqual(end);
    const navigations: string[] = [];
    page.on("framenavigated", (f) => {
      if (f.url() === "about:srcdoc") navigations.push(f.url());
    });
    const more = (part: string) =>
      send("tool_call_delta", { index: 0, args_delta: JSON.stringify(part).slice(1, -1) });
    more("<p>Row</p>".repeat(45) + "<p>Last row</p>");
    await expect(frame.getByText("Last row")).toBeInViewport();
    await frame.locator("body").evaluate(() => window.scrollTo(0, 120));
    await expect(cursor).toBeHidden();
    more("<p>Next quarter</p>");
    await expect(frame.getByText("Next quarter")).toBeAttached();
    await expect(card.locator("iframe")).toHaveCount(0);
    expect(await frame.locator("html").evaluate((n) => n.scrollTop)).toBe(120);
    await expect(panel.locator("[data-preview-skeleton]")).toHaveCount(0);
    await expect(card.locator("[data-preview-skeleton]")).toHaveCount(0);
    expect(navigations).toEqual([]);

    // The title owns the click, but only its card-sized overlay should tint.
    const preview = card.getByRole("button", { name: /Preview · Revenue report/ });
    await preview.hover();
    await page.mouse.down();
    try {
      await expect(preview).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
      const overlay = await preview.evaluate((button) => {
        const style = getComputedStyle(button, "::after");
        const surface = button.closest("section")!;
        return [
          parseFloat(style.width) - surface.clientWidth,
          parseFloat(style.height) - surface.clientHeight,
        ];
      });
      for (const delta of overlay) expect(Math.abs(delta)).toBeLessThan(1);
    } finally {
      await page.mouse.up();
    }
    await expect(panel).toBeHidden();
    await preview.click();
    await expect(panel).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => {
      document.documentElement.style.setProperty("--fullscreen-inset-top", "59px");
      document.documentElement.style.setProperty("--shell-inset-bottom", "34px");
    });
    await expect
      .poll(() =>
        panel.evaluate((element) => {
          const header = element.querySelector("h2")!.getBoundingClientRect();
          const preview = element.querySelector("iframe")!.getBoundingClientRect();
          return (
            header.top >= 59 &&
            preview.width === element.clientWidth &&
            preview.bottom <= window.innerHeight - 34
          );
        }),
      )
      .toBe(true);
    await panel.getByRole("button", { name: "Close workspace" }).click();
    await expect(panel).toBeHidden();
  } finally {
    const removed = await page.request.delete(`/api/conversations/${conversationId}`);
    expect(removed.ok()).toBe(true);
  }
});

test("switches between live Apps in the same workspace on desktop and phone", async ({ page }) => {
  await page.goto("/chat?answerer=agenticos");
  await expect(seededChatAgent(page)).toBeVisible();
  const created = await page.request.post("/api/conversations", {
    data: { title: "Switching Apps" },
  });
  expect(created.ok()).toBe(true);
  const conversationId = idFrom(await created.json());
  try {
    const { send } = await openQuestionConversation(page, conversationId);
    // The rail beside the chat holds the same question, unseen until pointed at.
    await expect(page.getByText(/^History fixture 6\./).last()).toBeVisible();
    send("model_request_start", {});
    const start = (index: number, title: string, text: string) =>
      send("part_start", {
        index,
        part_type: "ToolCallPart",
        tool_call_id: `switch-${index}`,
        tool_name: "publish_artifact",
        tool_id: "publish_artifact",
        presentation_kind: "platform",
        args_delta: JSON.stringify({ title, format: "html", content: `<h1>${text}</h1>` }).slice(
          0,
          -2,
        ),
      });
    const panel = page.locator("[data-workspace-panel=apps]:visible");
    const preview = panel.frameLocator("iframe");
    const switcher = panel.getByRole("button", { name: /Switch app/ });
    start(0, "Revenue report", "Revenue by month");
    await expect(preview.getByText("Revenue by month")).toBeVisible();
    await expect(switcher).toHaveCount(0);
    start(1, "Sprint plan", "Next sprint");
    await expect(preview.getByText("Next sprint")).toBeVisible();
    await switcher.click();
    await expect(page.getByRole("menuitemradio", { name: /Sprint plan/ })).toBeChecked();
    await page.getByRole("menuitemradio", { name: /Revenue report/ }).click();
    await expect(preview.getByText("Revenue by month")).toBeVisible();
    await expect(switcher).toBeFocused();
    await page.setViewportSize({ width: 390, height: 844 });
    await switcher.click();
    await expect(page.getByRole("menuitemradio", { name: /Revenue report/ })).toBeChecked();
    await page.getByRole("menuitemradio", { name: /Sprint plan/ }).click();
    await expect(preview.getByText("Next sprint")).toBeVisible();
    await expect(panel.locator("iframe")).toHaveCount(1);
    await expect(page).toHaveURL(new RegExp(conversationId));
  } finally {
    const removed = await page.request.delete(`/api/conversations/${conversationId}`);
    expect(removed.ok()).toBe(true);
  }
});
