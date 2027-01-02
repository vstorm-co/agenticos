import { prefersReducedMotion } from "@/lib/motion";

/** Leaves gently and arrives gently: the message and the composer share it. */
const OPENING: KeyframeAnimationOptions = { duration: 400, easing: "ease-in-out" };
/** How far under its place a message starts. */
const RISE = "translateY(24px)";
/** A message that lands later than this was not the one just sent. */
const LAUNCH_MS = 2000;

let sent: { text: string; at: number } | null = null;
let composer: { top: number; at: number } | null = null;
let landing: (() => void) | null = null;
/** The waiting message that last left its place, and where that was. */
let waited: { text: string; left: number; top: number; at: number } | null = null;

const recent = (at: number) => performance.now() - at <= LAUNCH_MS && !prefersReducedMotion();

/** Remember what is being sent, and where the composer stood as it was. */
export function launchMessage(text: string, box: Element | null | undefined): void {
  const at = performance.now();
  sent = { text, at };
  composer = box ? { top: box.getBoundingClientRect().top, at } : null;
}

/**
 * Let the message just sent fade in at its place, rising a little as it does.
 *
 * Its row fades and only what is inside the row moves: the conversation measures
 * the row to know where to scroll. A conversation that scrolls the message to its
 * place says so with `carryMessage`, and the message then stands there at once.
 */
export function landMessage(
  text: string,
  row: HTMLElement,
  body: HTMLElement,
): (() => void) | undefined {
  const from = sent?.text === text ? sent : waited?.text === text ? waited : null;
  if (from === null) return undefined;
  const { at } = from;
  sent = null;
  waited = null;
  if (!recent(at)) return undefined;
  const runs = [
    row.animate?.([{ opacity: 0 }, { opacity: 1 }], OPENING),
    body.animate?.([{ transform: RISE }, { transform: "none" }], OPENING),
  ];
  landing = () => runs.forEach((run) => run?.cancel());
  return landing;
}

/** A message that waited its turn is leaving its place: remember where it stood. */
export function departMessage(text: string, bubble: HTMLElement): void {
  const { left, top } = bubble.getBoundingClientRect();
  waited = { text, left, top, at: performance.now() };
}

/** Move a message that waited from where it stood to the place it has now. */
export function joinMessage(text: string, bubble: HTMLElement): void {
  if (waited?.text !== text) return;
  const { left, top, at } = waited;
  waited = null;
  if (!recent(at)) return;
  const to = bubble.getBoundingClientRect();
  bubble.animate?.(
    [{ transform: `translate(${left - to.left}px, ${top - to.top}px)` }, { transform: "none" }],
    OPENING,
  );
}

/** Let the rows of a changed list slide to their new places. Returns where each stands now. */
export function glideRows(
  list: HTMLElement,
  before: ReadonlyMap<string, number>,
): Map<string, number> {
  const now = new Map<string, number>();
  for (const row of list.querySelectorAll<HTMLElement>("[data-glide]")) {
    const id = row.dataset.glide!;
    const by = (before.get(id) ?? row.offsetTop) - row.offsetTop;
    now.set(id, row.offsetTop);
    if (by !== 0 && !prefersReducedMotion())
      row.animate?.([{ transform: `translateY(${by}px)` }, { transform: "none" }], {
        ...OPENING,
        duration: 250,
      });
  }
  return now;
}

/** The conversation itself is moving the message: one motion, not two. */
export function carryMessage(): void {
  landing?.();
  landing = null;
}

/** Take the composer from the middle of a new chat to its foot, where it stays. */
export function glideComposer(box: HTMLElement): void {
  if (composer === null) return;
  const { top, at } = composer;
  composer = null;
  const from = top - box.getBoundingClientRect().top;
  if (!recent(at) || Math.abs(from) < 1) return;
  box.animate?.([{ transform: `translateY(${from}px)` }, { transform: "none" }], OPENING);
}
