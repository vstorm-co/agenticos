import { isSwapping } from "@/lib/page-swap";

const PLACEHOLDER = '[aria-busy="true"], .skeleton';

const stoodIn = (node: Node) =>
  node instanceof HTMLElement &&
  (node.matches(PLACEHOLDER) || node.querySelector(PLACEHOLDER) !== null);

/** The parts of a new block that ripen one after another, from the top. */
function partsOf(node: HTMLElement): HTMLElement[] {
  // A table row keeps its line: only what stands in its cells is new.
  if (node.matches("tr")) return [...node.children].filter((cell) => cell instanceof HTMLElement);
  return [node];
}

const STEP_MS = 26;
const LAST_STEP = 9;

/**
 * Lets what replaces a skeleton rise out of it instead of cutting in.
 *
 * One watcher for the whole page, so no list or card has to ask for it: when a
 * placeholder leaves and something else takes its place in the same parent, that
 * starts at the skeleton's own dimness, out of focus, and sharpens into the
 * text - the topmost first. Nothing moves and
 * nothing waits - the content is there, and clickable, from its first frame.
 */
export function settleSkeletons(page: HTMLElement): () => void {
  const watch = new MutationObserver((changes) => {
    if (document.documentElement.dataset.motion === "reduce" || isSwapping()) return;
    const replaced = new Set<Node>();
    for (const change of changes)
      if ([...change.removedNodes].some(stoodIn)) replaced.add(change.target);
    if (replaced.size === 0) return;
    let step = 0;
    for (const change of changes) {
      if (!replaced.has(change.target)) continue;
      for (const node of change.addedNodes) {
        if (!(node instanceof HTMLElement) || stoodIn(node)) continue;
        for (const part of partsOf(node))
          part.animate?.(
            [
              { opacity: 0.35, filter: "blur(3px)" },
              { opacity: 1, filter: "blur(0)" },
            ],
            {
              duration: 240,
              delay: Math.min(step, LAST_STEP) * STEP_MS,
              easing: "ease-out",
              fill: "backwards",
            },
          );
        step += 1;
      }
    }
  });
  watch.observe(page, { childList: true, subtree: true });
  return () => watch.disconnect();
}
