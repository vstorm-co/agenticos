import type { Locator, Page } from "@playwright/test";

import type { WorkflowDetail, WorkflowList } from "@/lib/workflows/types";

import { expect, test } from "./fixtures";
import {
  AUTH_STATE,
  PYTHON_EDITOR_ARGS,
  PYTHON_EDITOR_CODE,
  PYTHON_EDITOR_STEP,
  PYTHON_EDITOR_WORKFLOW,
  json,
} from "./helpers";

test.use({
  storageState: AUTH_STATE,
  viewport: { width: 320, height: 740 },
  reducedMotion: "reduce",
});

async function openStep(page: Page): Promise<Locator> {
  const path = "/api/workflows";
  const workflows = await json<WorkflowList>(page.request, path);
  const workflow = workflows.items.find((item) => item.name === PYTHON_EDITOR_WORKFLOW);
  expect(workflow, "the seeded Python editor workflow").toBeDefined();
  const detail = await json<WorkflowDetail>(page.request, `${path}/${workflow!.id}`);
  const step = detail.draft_graph?.nodes.find((node) => node.label === PYTHON_EDITOR_STEP);
  expect(step, "the seeded script step").toBeDefined();
  await page.goto(`/workflows/${detail.id}`);
  await page.locator(`[data-node-id="${step!.id}"]`).dblclick();
  const dialog = page.getByRole("dialog", { name: PYTHON_EDITOR_STEP, exact: true });
  await expect(dialog.getByRole("textbox", { name: "Code", exact: true })).toHaveValue(
    PYTHON_EDITOR_CODE,
  );
  return dialog;
}

function caretPoint(highlight: Locator, offset: number) {
  return highlight.evaluate((layer, offset) => {
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      const { length } = node as Text;
      if (offset >= length) {
        offset -= length;
        continue;
      }
      const range = document.createRange();
      range.setStart(node, offset);
      range.collapse(true);
      const rect = range.getBoundingClientRect();
      return { x: rect.left, y: rect.top + rect.height / 2 };
    }
    throw new Error("The highlight does not contain the selected character");
  }, offset);
}

test("tapping highlighted Python places the caret at that character on a phone", async ({
  page,
}) => {
  const step = await openStep(page);
  await step.getByRole("button", { name: "Full view", exact: true }).click();
  const full = page.getByRole("dialog", { name: "Code", exact: true });
  const code = full.getByRole("textbox", { name: "Code", exact: true });
  await expect(code).toBeFocused();
  const offset = 16;
  const point = await caretPoint(full.locator("pre.hljs"), offset);
  const bounds = await code.boundingBox();
  if (bounds === null) throw new Error("The expanded code field has no visible bounds");
  await code.tap({ position: { x: point.x - bounds.x, y: point.y - bounds.y } });
  await expect
    .poll(() => code.evaluate((area: HTMLTextAreaElement) => area.selectionStart))
    .toBe(offset);
});

test("a long Python argument menu scrolls to the active option on a phone", async ({ page }) => {
  const step = await openStep(page);
  await step.getByRole("button", { name: "Full view", exact: true }).click();
  const full = page.getByRole("dialog", { name: "Code", exact: true });
  const code = full.getByRole("textbox", { name: "Code", exact: true });
  await code.press("Control+End");
  await code.press("ArrowLeft");
  await code.press("ArrowLeft");
  const menu = full.getByRole("listbox", { name: "Keys of args", exact: true });
  await expect(menu.getByRole("option")).toHaveCount(PYTHON_EDITOR_ARGS.length);
  await expect
    .poll(() => menu.evaluate((list) => list.scrollHeight > list.clientHeight))
    .toBe(true);
  await expect(code).toBeInViewport();
  await expect(full.getByRole("button", { name: "Done", exact: true })).toBeInViewport();

  await code.press("ArrowUp");
  const last = menu.getByRole("option").last();
  await expect(last).toHaveAttribute("aria-selected", "true");
  await expect(last).toBeInViewport({ ratio: 0.9 });
});
