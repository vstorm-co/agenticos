import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";

// A slow destination must not keep the browser's rendering and input frozen.
const MAX_CAPTURE_MS = 140;

/** Capture just the outgoing page, at the exact position where the thumb let go.
 * Let the original control handle routing, including its locale and return target. */
export function animatePhoneBack(control: HTMLElement, release: () => void): boolean {
  const doc = control.ownerDocument;
  const root = doc.documentElement;
  if (
    !doc.startViewTransition ||
    doc.visibilityState !== "visible" ||
    root.dataset.motion === "reduce" ||
    root.hasAttribute("data-phone-pop") ||
    control.hasAttribute("data-phone-index") ||
    Object.keys(useUnsavedChangesStore.getState().sources).length > 0
  )
    return false;

  root.setAttribute("data-phone-pop", "");
  root.style.setProperty(
    "--phone-pop-start",
    root.style.getPropertyValue("--edge-back-offset") || "0px",
  );
  const transition = doc.startViewTransition(async () => {
    release();
    if (!control.isConnected) return;
    const before = doc.URL;
    control.click();
    // Next commits the new tree asynchronously. A sheet or a blocked navigation
    // should stay on the original page instead of animating it away.
    const changed = () => doc.URL !== before || !control.isConnected;
    if (changed()) return;
    await new Promise<void>((resolve) => {
      const finish = () => {
        observer.disconnect();
        clearTimeout(timeout);
        resolve();
      };
      const observer = new MutationObserver(() => {
        if (changed()) finish();
      });
      const timeout = setTimeout(finish, MAX_CAPTURE_MS);
      observer.observe(doc.body, { childList: true, subtree: true });
    });
    if (!changed()) transition.skipTransition();
  });
  // Skipping the animation rejects ready, but still invokes the update once.
  transition.ready.catch(() => undefined);
  void transition.finished.finally(() => {
    root.removeAttribute("data-phone-pop");
    root.style.removeProperty("--phone-pop-start");
  });
  return true;
}
