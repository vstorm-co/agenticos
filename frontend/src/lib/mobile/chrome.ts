/**
 * The iPhone app's own chrome around the console
 * (`mobile/src-tauri/src/chrome.rs`): the status bar, the keyboard and the
 * system's sheets drawn in the console's theme, and the two gestures an iPhone
 * app answers that a page does not - a tap on the status bar, and a drag that
 * puts the keyboard away.
 */

import { invokeShell } from "@/lib/desktop/shell";
import { prefersReducedMotion } from "@/lib/motion";
import type { Theme } from "@/stores/theme-store";

/** Sent by the app when the status bar is tapped (`NativeChromePlugin.swift`). */
export const SCROLL_TOP_EVENT = "agenticos:scroll-top";

export async function setInterfaceStyle(mode: Theme): Promise<void> {
  await invokeShell("set_interface_style", { mode });
}

function scrolls(element: Element): element is HTMLElement {
  if (!(element instanceof HTMLElement) || element.scrollHeight <= element.clientHeight)
    return false;
  const { overflowY } = getComputedStyle(element);
  return overflowY === "auto" || overflowY === "scroll";
}

/**
 * The scroller a tap on the status bar brings back to the top: the one holding
 * the middle of the screen - the page, the transcript, or an open sheet - as
 * iOS picks the scroll view on screen. The document's own scroller when no
 * box of the page scrolls.
 */
export function scrollerOnScreen(): HTMLElement | null {
  let element = document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2);
  for (; element !== null; element = element.parentElement) {
    if (scrolls(element)) return element;
  }
  const page = document.scrollingElement;
  return page instanceof HTMLElement && page.scrollTop > 0 ? page : null;
}

export function scrollToTop(): void {
  scrollerOnScreen()?.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
}

const TYPED_INTO =
  "textarea, [contenteditable]:not([contenteditable='false']), input:not([type='checkbox'], [type='radio'], [type='range'], [type='button'], [type='submit'], [type='file'], [type='color'])";

/** How far a finger moves, mostly up or down, before it counts as a drag. */
const DRAG = 24;

/**
 * Put the keyboard away when the person drags the page under it, as the
 * scroll views of iOS's own apps do (`keyboardDismissMode`). A drag that
 * starts in the field itself moves its text, so it is left alone.
 */
export function dismissKeyboardOnDrag(target: Document = document): () => void {
  let start: { x: number; y: number; field: HTMLElement } | null = null;
  const onStart = (event: TouchEvent) => {
    const field = target.activeElement;
    const touch = event.touches[0];
    start =
      field instanceof HTMLElement &&
      field.matches(TYPED_INTO) &&
      touch !== undefined &&
      !(event.target instanceof Node && field.contains(event.target))
        ? { x: touch.clientX, y: touch.clientY, field }
        : null;
  };
  const onMove = (event: TouchEvent) => {
    const touch = event.touches[0];
    if (start === null || touch === undefined) return;
    const dy = Math.abs(touch.clientY - start.y);
    if (dy < DRAG || dy < Math.abs(touch.clientX - start.x)) return;
    if (target.activeElement === start.field) start.field.blur();
    start = null;
  };
  const options = { capture: true, passive: true };
  target.addEventListener("touchstart", onStart, options);
  target.addEventListener("touchmove", onMove, options);
  return () => {
    target.removeEventListener("touchstart", onStart, options);
    target.removeEventListener("touchmove", onMove, options);
  };
}
