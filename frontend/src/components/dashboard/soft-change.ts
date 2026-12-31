/**
 * One dashboard turning into the next.
 *
 * The frames of the cards stay: each glides to where a card of the next view
 * stands in the same column, and only what is inside them is exchanged. The
 * frames that move are empty copies laid under the page, so the cards' own
 * content is never laid out again while they do.
 *
 * Runs only when somebody picked a view. Where the next one still has something
 * to read, its outlines arrive the same way, and then what replaces them.
 */

const EASE = "cubic-bezier(0.22, 1, 0.36, 1)";
const MOVE_MS = 280;
const OUT_MS = 90;
const IN_MS = 200;
const WAIT_MS = 70;
/** An outline says "slow", so a quick answer never shows one. */
const OUTLINE_WAIT_MS = 150;
const STEP_MS = 14;
const MAX_STEPS = 6;
const REDUCED_MS = 120;
/** How far apart two cards still count as one column, and one place in it. */
const SAME_COLUMN_PX = 8;
const NEAR_PX = 420;

interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}
interface Frame {
  box: Box;
  /** The card's own element without its content: the same edge and corners. */
  shell: HTMLElement;
}
interface Left {
  frames: Frame[];
  /** What the page looked like, or null where nothing of it was visible yet. */
  picture: HTMLElement | null;
}

const px = (box: Box) => ({
  left: `${box.left}px`,
  top: `${box.top}px`,
  width: `${box.width}px`,
  height: `${box.height}px`,
});

/** The cards that stand on the page itself, not the ones drawn inside another. */
function cardsOf(panel: HTMLElement): HTMLElement[] {
  return [...panel.querySelectorAll<HTMLElement>("[data-ui-card]")].filter(
    (card) => !card.parentElement?.closest("[data-ui-card]"),
  );
}

/** What is waiting for its data is outlines and nothing else. */
const isOutline = (panel: HTMLElement) => panel.querySelector("[data-dashboard-loading]") !== null;

/** Which card a frame glides to: the nearest of the same column, or none. */
export function partnerOf(from: readonly Box[], to: Box): number {
  let best = -1;
  let distance = NEAR_PX;
  from.forEach((box, index) => {
    const away = Math.abs(box.top - to.top);
    if (
      away < distance &&
      Math.abs(box.left - to.left) < SAME_COLUMN_PX &&
      Math.abs(box.width - to.width) < SAME_COLUMN_PX
    ) {
      best = index;
      distance = away;
    }
  });
  return best;
}

export class SoftChange {
  /** `picked`: the next view has not arrived. `filling`: its outlines have. */
  private phase: "still" | "picked" | "filling" = "still";
  private left: Left | null = null;
  private moving: { frame: Frame; ghost: HTMLElement }[] = [];
  private runs: Animation[] = [];
  private started = 0;
  private stage: HTMLElement | null = null;
  /** The controls over the view being left: the next one may share them. */
  private shared: ReadonlySet<Element> = new Set();

  /** The element the panels stand in, between a layer under them and one over them. */
  attach(stage: HTMLElement | null): void {
    this.stage = stage;
  }

  private get under(): HTMLElement | null {
    return (this.stage?.firstElementChild ?? null) as HTMLElement | null;
  }

  private get over(): HTMLElement | null {
    return (this.stage?.lastElementChild ?? null) as HTMLElement | null;
  }

  /** Somebody chose another view: the one on screen is about to leave. */
  pick(): void {
    this.phase = "picked";
    this.shared = new Set(document.querySelectorAll("[data-soft-control]"));
  }

  /** The address changed by itself, so the page is simply there. */
  still(): void {
    this.phase = "still";
    this.settle();
  }

  /** Called while the panel being left is still in the document. */
  leave(panel: HTMLElement): void {
    if (this.phase === "still") return this.settle();
    const base = this.stage?.getBoundingClientRect();
    const under = this.under;
    if (!base || !under) return;
    const at = (element: HTMLElement): Box => {
      const rect = element.getBoundingClientRect();
      return {
        left: rect.left - base.left,
        top: rect.top - base.top,
        width: rect.width,
        height: rect.height,
      };
    };
    const filling = this.phase === "filling";
    // Outlines can be replaced before their frames have come to rest.
    const frames =
      filling && this.moving.length > 0
        ? this.moving.map(({ frame, ghost }) => ({ ...frame, box: at(ghost) }))
        : cardsOf(panel)
            .filter((card) => !("bare" in card.dataset))
            .map((card) => ({ box: at(card), shell: card.cloneNode(false) as HTMLElement }));
    const unseen = filling && performance.now() - this.started < OUTLINE_WAIT_MS;
    this.left = { frames, picture: unseen ? null : (panel.cloneNode(true) as HTMLElement) };
    this.settle();
    // Holds the page's length, so a shorter one does not move the scroll position.
    under.style.height = `${base.height}px`;
  }

  /** Called once the next panel is in the document, before it is painted. */
  arrive(panel: HTMLElement): void {
    const left = this.left;
    const stage = this.stage;
    const under = this.under;
    const over = this.over;
    this.left = null;
    if (!left || !stage || !under || !over) return;
    const first = this.phase === "picked";
    const outline = isOutline(panel);
    this.phase = outline ? "filling" : "still";
    // jsdom and the oldest web views have no animations: the page is simply there.
    if (typeof panel.animate !== "function") return this.settle();
    if (document.documentElement.dataset.motion === "reduce") {
      this.play(panel, [{ opacity: 0 }, { opacity: 1 }], REDUCED_MS, 0, "linear");
      this.finishAfterRuns();
      return;
    }

    const base = stage.getBoundingClientRect();
    const cards = cardsOf(panel);
    this.started = performance.now();
    stage.setAttribute("data-changing", "");
    // The cards' own entrance would start over once the attribute above goes.
    stage.setAttribute("data-changed", "");

    const free = [...left.frames];
    for (const card of cards) {
      if ("bare" in card.dataset) continue;
      const rect = card.getBoundingClientRect();
      const box: Box = {
        left: rect.left - base.left,
        top: rect.top - base.top,
        width: rect.width,
        height: rect.height,
      };
      const frame: Frame = { box, shell: card.cloneNode(false) as HTMLElement };
      const ghost = this.lay(under, frame);
      this.moving.push({ frame, ghost });
      const partner = partnerOf(
        free.map((entry) => entry.box),
        box,
      );
      const from = free[partner];
      if (from) {
        free.splice(partner, 1);
        this.play(ghost, [px(from.box), px(box)], MOVE_MS);
      } else this.play(ghost, [{ opacity: 0 }, { opacity: 1 }], IN_MS, WAIT_MS);
    }
    for (const frame of free)
      this.play(this.lay(under, frame), [{ opacity: 1 }, { opacity: 0 }], OUT_MS, 0, "linear");

    if (left.picture) {
      const { picture } = left;
      picture.inert = true;
      // A name used twice, and a page two of which would be found.
      for (const element of [picture, ...picture.querySelectorAll("[data-dashboard-view]")])
        element.removeAttribute("data-dashboard-view");
      over.append(picture);
      this.play(picture, [{ opacity: 1 }, { opacity: 0 }], OUT_MS, 0, "linear");
    }

    const parts: Element[][] = cards.map((card) => [...card.children]);
    parts.push([...panel.querySelectorAll("[data-soft-part]")]);
    if (cards.length === 0) parts.push([...panel.children]);
    parts.forEach((elements, index) => {
      const delay = (outline ? OUTLINE_WAIT_MS : WAIT_MS) + Math.min(index, MAX_STEPS) * STEP_MS;
      for (const element of elements)
        this.play(
          element,
          [
            { opacity: 0, transform: "translateY(4px)" },
            { opacity: 1, transform: "none" },
          ],
          IN_MS,
          delay,
        );
    });
    // A control both views have stands still.
    const heading = [...document.querySelectorAll("[data-soft-title], [data-soft-control]")];
    if (first)
      for (const element of heading.filter((one) => !this.shared.has(one)))
        this.play(element, [{ opacity: 0 }, { opacity: 1 }], IN_MS, WAIT_MS);
    this.finishAfterRuns();
  }

  /** Ends whatever is running where it was going. */
  settle(): void {
    for (const run of this.runs) run.cancel();
    this.runs = [];
    this.moving = [];
    const under = this.under;
    under?.replaceChildren();
    if (under) under.style.height = "";
    this.over?.replaceChildren();
    this.stage?.removeAttribute("data-changing");
  }

  private lay(layer: HTMLElement, { box, shell }: Frame): HTMLElement {
    const ghost = shell.cloneNode(false) as HTMLElement;
    Object.assign(ghost.style, {
      position: "absolute",
      boxSizing: "border-box",
      contain: "strict",
      ...px(box),
    });
    layer.append(ghost);
    return ghost;
  }

  private play(
    element: Element,
    frames: Keyframe[],
    duration: number,
    delay = 0,
    easing = EASE,
  ): void {
    this.runs.push(element.animate(frames, { duration, delay, easing, fill: "both" }));
  }

  private finishAfterRuns(): void {
    const { runs } = this;
    void Promise.all(runs.map((run) => run.finished)).then(
      () => {
        if (this.runs === runs) this.settle();
      },
      // Cancelled by the change that came after it, which settled the page itself.
      () => undefined,
    );
  }
}
