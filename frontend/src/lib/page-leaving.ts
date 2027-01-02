let leaving = false;

/** Whether the page is going away, so a request made now has to outlive it. */
export function isPageLeaving(): boolean {
  return leaving;
}

/** Run `last` as the page goes away: closed, reloaded or left for another site. */
export function pageIsLeaving(last: () => void): void {
  if (typeof window === "undefined") return;
  window.addEventListener("pagehide", () => {
    leaving = true;
    last();
  });
  // The back button can bring the same page back.
  window.addEventListener("pageshow", () => {
    leaving = false;
  });
}
