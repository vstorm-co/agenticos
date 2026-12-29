import { isSwapping } from "@/lib/page-swap";

const PLACEHOLDER = '[aria-busy="true"], .skeleton';

const stoodIn = (node: Node) =>
  node instanceof HTMLElement &&
  (node.matches(PLACEHOLDER) || node.querySelector(PLACEHOLDER) !== null);

/**
 * Lets what replaces a skeleton rise out of it instead of cutting in.
 *
 * One watcher for the whole page, so no list or card has to ask for it: when a
 * placeholder leaves and something else takes its place in the same parent, that
 * starts at the skeleton's own dimness and comes up to full. Nothing moves and
 * nothing waits - the content is there, and clickable, from its first frame.
 */
export function settleSkeletons(page: HTMLElement): () => void {
  const watch = new MutationObserver((changes) => {
    if (document.documentElement.dataset.motion === "reduce" || isSwapping()) return;
    const replaced = new Set<Node>();
    for (const change of changes)
      if ([...change.removedNodes].some(stoodIn)) replaced.add(change.target);
    if (replaced.size === 0) return;
    for (const change of changes) {
      if (!replaced.has(change.target)) continue;
      for (const node of change.addedNodes)
        if (node instanceof HTMLElement && !stoodIn(node))
          node.animate?.([{ opacity: 0.35 }, { opacity: 1 }], {
            duration: 180,
            easing: "ease-out",
          });
    }
  });
  watch.observe(page, { childList: true, subtree: true });
  return () => watch.disconnect();
}
