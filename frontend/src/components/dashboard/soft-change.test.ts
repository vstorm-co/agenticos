import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { partnerOf, SoftChange } from "./soft-change";

/** Which frame goes where, and what is on the page while and after it does. */

const box = (left: number, top: number, width = 300, height = 200) => ({
  left,
  top,
  width,
  height,
});

describe("partnerOf", () => {
  it("takes the nearest card of the same column", () => {
    expect(partnerOf([box(0, 0), box(320, 0), box(320, 220)], box(322, 240))).toBe(2);
  });
  it.each([
    ["another column", box(320, 0)],
    ["another width", box(0, 0, 620)],
    ["a place too far down", box(0, 900)],
  ])("lets nothing cross the page from %s", (_, from) => {
    expect(partnerOf([from], box(0, 0))).toBe(-1);
  });
});

interface Run {
  element: Element;
  frames: Keyframe[];
  options: KeyframeAnimationOptions;
  cancel: ReturnType<typeof vi.fn>;
  finish: () => void;
}
let runs: Run[];
let rects: Map<Element, ReturnType<typeof box>>;

function setUp() {
  document.body.innerHTML = '<div id="stage"><div id="under"></div><div id="over"></div></div>';
  const soft = new SoftChange();
  soft.attach(document.getElementById("stage"));
  return soft;
}
function panel(cards: ReturnType<typeof box>[], attributes = "") {
  const node = document.createElement("div");
  node.innerHTML = `<div data-dashboard-view="x" ${attributes}>${cards
    .map(() => "<div data-ui-card><h3>Title</h3><p>Body</p></div>")
    .join("")}</div>`;
  node.querySelectorAll("[data-ui-card]").forEach((card, index) => rects.set(card, cards[index]!));
  document.getElementById("under")!.after(node);
  return node;
}
const under = () => [...document.getElementById("under")!.children];
const over = () => [...document.getElementById("over")!.children];
const runsOf = (element: Element) => runs.filter((run) => run.element === element);

beforeEach(() => {
  runs = [];
  rects = new Map();
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const at = rects.get(this) ?? box(0, 0, 0, this.id === "stage" ? 900 : 0);
    return { ...at, x: at.left, y: at.top } as DOMRect;
  });
  Element.prototype.animate = function (this: Element, frames, options) {
    let finish = () => {};
    let fail = () => {};
    const finished = new Promise<Animation>((resolve, reject) => {
      finish = () => resolve({} as Animation);
      fail = () => reject(new Error("cancelled"));
    });
    const cancel = vi.fn(() => fail());
    runs.push({
      element: this,
      frames: frames as Keyframe[],
      options: options as KeyframeAnimationOptions,
      cancel,
      finish,
    });
    return { cancel, finished } as unknown as Animation;
  };
});
afterEach(() => {
  Reflect.deleteProperty(Element.prototype, "animate");
  delete document.documentElement.dataset.motion;
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

function change(soft: SoftChange, from: HTMLElement, to: () => HTMLElement): HTMLElement {
  soft.leave(from);
  from.remove();
  const next = to();
  soft.arrive(next);
  return next;
}

describe("SoftChange", () => {
  it("glides a frame with a partner, fades the rest, and cleans up", async () => {
    const soft = setUp();
    const first = panel([box(0, 0), box(320, 0)]);
    soft.pick();
    const next = change(soft, first, () => panel([box(0, 0, 300, 400), box(0, 420, 620)]));

    const [kept, fresh, gone] = under();
    expect(runsOf(kept!)[0]?.frames).toEqual([
      { left: "0px", top: "0px", width: "300px", height: "200px" },
      { left: "0px", top: "0px", width: "300px", height: "400px" },
    ]);
    expect(runsOf(fresh!)[0]?.frames.at(-1)).toEqual({ opacity: 1 });
    expect(runsOf(gone!)[0]?.frames.at(-1)).toEqual({ opacity: 0 });
    expect(kept!.childElementCount).toBe(0);
    // The page keeps its length while the shorter one arrives.
    expect(document.getElementById("under")!.style.height).toBe("900px");
    expect(over()).toHaveLength(1);
    expect(document.querySelectorAll("[data-dashboard-view]")).toHaveLength(1);
    expect(runsOf(next.querySelector("h3")!)[0]?.options.delay).toBe(70);

    runs.forEach((run) => run.finish());
    await vi.waitFor(() => expect(under()).toHaveLength(0));
    expect(over()).toHaveLength(0);
    expect(document.getElementById("stage")!.hasAttribute("data-changing")).toBe(false);
    expect(document.getElementById("under")!.style.height).toBe("");
  });

  it("brings outlines late, and goes on from where their frames are", () => {
    const soft = setUp();
    const first = panel([box(0, 0)]);
    soft.pick();
    const outlines = change(soft, first, () =>
      panel([box(0, 0, 300, 260)], "data-dashboard-loading"),
    );
    expect(runsOf(outlines.querySelector("h3")!)[0]?.options.delay).toBe(150);
    rects.set(under()[0]!, box(0, 0, 300, 230));
    runs = [];
    change(soft, outlines, () => panel([box(0, 0, 300, 500)]));
    expect(runsOf(under()[0]!)[0]?.frames[0]).toMatchObject({ height: "230px" });
    // Never seen, so there is nothing to fade out.
    expect(over()).toHaveLength(0);
  });

  it("leaves a control both views have as it is, and brings in one only the next has", () => {
    const soft = setUp();
    const control = (id: string) =>
      document.body.insertAdjacentHTML("beforeend", `<i id="${id}" data-soft-control></i>`);
    control("period");
    const first = panel([box(0, 0)]);
    soft.pick();
    change(soft, first, () => {
      control("new");
      return panel([box(0, 0)]);
    });
    expect(runsOf(document.getElementById("period")!)).toHaveLength(0);
    expect(runsOf(document.getElementById("new")!)).toHaveLength(1);
  });

  it("finishes the running change when another view is picked", () => {
    const soft = setUp();
    const first = panel([box(0, 0)]);
    soft.pick();
    const second = change(soft, first, () => panel([box(0, 0)]));
    const running = [...runs];
    soft.pick();
    change(soft, second, () => panel([box(0, 0)]));
    expect(running.every((run) => run.cancel.mock.calls.length === 1)).toBe(true);
    expect(under()).toHaveLength(1);
  });

  it("only fades for somebody who asked for less motion", () => {
    document.documentElement.dataset.motion = "reduce";
    const soft = setUp();
    const first = panel([box(0, 0)]);
    soft.pick();
    const next = change(soft, first, () => panel([box(0, 0)]));
    expect(runs).toHaveLength(1);
    expect(runs[0]).toMatchObject({ element: next, options: { duration: 120 } });
    expect(under()).toHaveLength(0);
  });

  it("changes at once where nobody picked, and where nothing can animate", () => {
    const soft = setUp();
    const second = change(soft, panel([box(0, 0)]), () => panel([box(0, 0)]));
    expect(runs).toHaveLength(0);
    soft.pick();
    soft.still();
    const third = change(soft, second, () => panel([box(0, 0)]));
    expect(runs).toHaveLength(0);
    Reflect.deleteProperty(Element.prototype, "animate");
    soft.pick();
    change(soft, third, () => panel([box(0, 0)]));
    expect(under()).toHaveLength(0);
    expect(document.getElementById("under")!.style.height).toBe("");
  });

  it("brings a page without cards in as a whole", () => {
    const soft = setUp();
    const first = panel([box(0, 0)]);
    soft.pick();
    const next = change(soft, first, () => panel([]));
    expect(runsOf(next.firstElementChild!)).toHaveLength(1);
  });
});
