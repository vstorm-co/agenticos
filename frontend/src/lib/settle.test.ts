import { afterEach, beforeEach, expect, it, vi } from "vitest";

const swap = vi.hoisted(() => ({ now: false }));
vi.mock("@/lib/page-swap", () => ({ isSwapping: () => swap.now }));

import { settleSkeletons } from "./settle";

let page: HTMLElement;
let stop: () => void;
const animate = vi.fn();

const element = (html: string) => {
  const host = document.createElement("div");
  host.innerHTML = html;
  const made = host.firstElementChild as HTMLElement;
  made.animate = animate;
  return made;
};
const told = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  page = document.createElement("main");
  document.body.append(page);
  stop = settleSkeletons(page);
});
afterEach(() => {
  stop();
  page.remove();
  swap.now = false;
  delete document.documentElement.dataset.motion;
  animate.mockReset();
});

async function replace(from: string, to: string) {
  page.replaceChildren(element(from));
  await told();
  animate.mockReset();
  page.replaceChildren(element(to));
  await told();
}

it.each(['<div aria-busy="true"></div>', '<ul><li class="skeleton"></li></ul>'])(
  "brings content up out of the placeholder it replaces: %s",
  async (placeholder) => {
    await replace(placeholder, "<p>Rows</p>");
    expect(animate).toHaveBeenCalledOnce();
  },
);

it("leaves everything else alone", async () => {
  await replace("<p>Old</p>", "<p>New</p>");
  await replace('<div aria-busy="true"></div>', '<div class="skeleton"></div>');
  expect(animate).not.toHaveBeenCalled();
});

it("touches only the place the placeholder was in", async () => {
  const [left, right] = [element("<section></section>"), element("<section></section>")];
  left.append(element('<div aria-busy="true"></div>'));
  page.append(left, right);
  await told();
  animate.mockReset();
  left.replaceChildren(document.createTextNode("Rows"));
  right.append(element("<p>Beside</p>"));
  await told();
  expect(animate).not.toHaveBeenCalled();
});

it("holds still for reduced motion and while the page itself is fading", async () => {
  document.documentElement.dataset.motion = "reduce";
  await replace('<div aria-busy="true"></div>', "<p>Rows</p>");
  delete document.documentElement.dataset.motion;
  swap.now = true;
  await replace('<div aria-busy="true"></div>', "<p>Rows</p>");
  expect(animate).not.toHaveBeenCalled();
});

it("keeps a table row's line and brings up what stands in its cells", async () => {
  const row = document.createElement("tr");
  const cells = [document.createElement("td"), document.createElement("td")];
  for (const cell of cells) cell.animate = animate;
  row.animate = vi.fn();
  row.append(...cells);
  page.replaceChildren(element('<div aria-busy="true"></div>'));
  await told();
  page.replaceChildren(row);
  await told();
  expect(animate).toHaveBeenCalledTimes(2);
  expect(row.animate).not.toHaveBeenCalled();
});
