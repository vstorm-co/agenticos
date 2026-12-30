import { prefersReducedMotion } from "@/lib/motion";

/** Fast away, long to settle: what moves is where it is going almost at once. */
const EASE = "cubic-bezier(0.22, 1, 0.36, 1)";
const SETTLE_MS = 460;
const COMPOSER_MS = 560;
/** How far under its place a message starts. */
const RISE = "translateY(18px)";
/** A message that lands later than this was not the one just sent. */
const LAUNCH_MS = 2000;

let sent: { text: string; at: number } | null = null;
let composer: { top: number; at: number } | null = null;

const recent = (at: number) => performance.now() - at <= LAUNCH_MS && !prefersReducedMotion();

/** Remember what is being sent, and where the composer stood as it was. */
export function launchMessage(text: string, box: Element | null | undefined): void {
  const at = performance.now();
  sent = { text, at };
  composer = box ? { top: box.getBoundingClientRect().top, at } : null;
}

/**
 * Let the message just sent rise into its place as it appears.
 *
 * The conversation carries it up from the composer by scrolling, so the message
 * itself only settles. Its row fades and only what is inside the row moves: the
 * conversation measures the row to know where to scroll.
 */
export function landMessage(
  text: string,
  row: HTMLElement,
  body: HTMLElement,
): (() => void) | undefined {
  if (sent?.text !== text) return undefined;
  const { at } = sent;
  sent = null;
  if (!recent(at)) return undefined;
  const runs = [
    row.animate?.([{ opacity: 0 }, { opacity: 1 }], {
      duration: SETTLE_MS / 2,
      easing: "ease-out",
    }),
    body.animate?.([{ transform: RISE }, { transform: "none" }], {
      duration: SETTLE_MS,
      easing: EASE,
    }),
  ];
  return () => runs.forEach((run) => run?.cancel());
}

/** Take the composer from the middle of a new chat to its foot, where it stays. */
export function glideComposer(box: HTMLElement): void {
  if (composer === null) return;
  const { top, at } = composer;
  composer = null;
  const from = top - box.getBoundingClientRect().top;
  if (!recent(at) || Math.abs(from) < 1) return;
  box.animate?.([{ transform: `translateY(${from}px)` }, { transform: "none" }], {
    duration: COMPOSER_MS,
    easing: EASE,
  });
}
