"use client";

import { useEffect } from "react";

import { prefersReducedMotion } from "@/lib/motion";

/** The CSS variable the console's shell takes its height from. */
export const APP_HEIGHT = "--app-height";
/** The visual viewport may pan without scrolling the layout viewport. */
export const APP_TOP = "--app-top";
const KEYBOARD_TRANSITION_MS = 1000;
/**
 * How the iOS keyboard leaves, from its own frames. The delay covers the long frame
 * that lays the chat out: without it the composer is first seen partway down, ahead
 * of the keyboard and hidden behind it.
 */
const KEYBOARD_LEAVES: KeyframeAnimationOptions = {
  delay: 40,
  duration: 500,
  easing: "cubic-bezier(0.38, 0.7, 0.125, 1)",
  fill: "backwards",
};
// Below this, a form's fixed title and actions can consume all the space
// for its fields. Safari's layout viewport stays tall behind the keyboard.
const SHORT_VIEWPORT_HEIGHT = 540;
/** Set on `<html>` while somebody types on a touch keyboard. */
export const TYPING = "data-typing";

/** Whether focus landed somewhere a touch keyboard opens for. */
function opensAKeyboard(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable || target instanceof HTMLTextAreaElement) return true;
  return (
    target instanceof HTMLInputElement &&
    !["checkbox", "radio", "button", "submit", "range", "color", "file"].includes(target.type)
  );
}

/** Reveal the field and its controls using an existing internal scroller only. */
function revealWithinShell(field: HTMLElement, viewportTop: number, height: number): void {
  const anchor = field.closest<HTMLElement>("[data-keyboard-anchor]") ?? field;
  for (
    let parent = anchor.parentElement;
    parent && parent !== document.body;
    parent = parent.parentElement
  ) {
    if (
      parent.scrollHeight <= parent.clientHeight ||
      !["auto", "scroll"].includes(getComputedStyle(parent).overflowY)
    )
      continue;
    const container = parent.getBoundingClientRect();
    const bounds = anchor.getBoundingClientRect();
    const start = Math.max(container.top, viewportTop);
    const end = Math.min(container.bottom, viewportTop + height);
    // Keep the focus ring and some context above the keyboard in a sheet.
    const inset = parent.matches('[data-mobile-presentation="sheet"]')
      ? Math.min(16, Math.max(0, (end - start - bounds.height) / 2))
      : 0;
    const top = start + inset;
    const bottom = end - inset;
    // An oversized editor still owns caret scrolling. Do not drag its enclosing
    // page back and forth trying to fit a rectangle that cannot fit.
    if (bounds.height > bottom - top) return;
    if (bounds.top < top) parent.scrollTop += bounds.top - top;
    else if (bounds.bottom > bottom) parent.scrollTop += bounds.bottom - bottom;
    return;
  }
}

/**
 * Lay the chat out once, as `arrange` leaves it, and slide what moved from where it
 * was. An animated `translate` runs outside the page's own thread, so the slide
 * holds its pace while the page is still busy laying itself out. Measured at the
 * foot: the composer also grows at the top, by the Inbox row that comes back.
 */
function slide(moving: (Element | null | undefined)[], arrange: () => void): Animation[] {
  const elements = moving.filter((element) => element instanceof HTMLElement);
  const before = elements.map((element) => element.getBoundingClientRect().bottom);
  arrange();
  if (prefersReducedMotion()) return [];
  const travel = elements.map(
    (element, index) => before[index]! - element.getBoundingClientRect().bottom,
  );
  return elements.flatMap((element, index) =>
    Math.abs(travel[index]!) < 1
      ? []
      : [element.animate({ translate: [`0 ${travel[index]}px`, "0 0"] }, KEYBOARD_LEAVES)],
  );
}

/**
 * Make room for a phone's on-screen keyboard the way a messaging app does (#2066).
 *
 * **The shell is as tall as what can be seen.** Chrome on Android shrinks the
 * layout for the keyboard, which `interactive-widget` in the viewport asks for,
 * but Safari on iOS does not: the keyboard slides over the composer and Safari
 * scrolls the whole page up to reveal the field, header and all. The visual
 * viewport is the one measure every browser agrees on, so the shell's height
 * follows it, and the page that reveal scrolled is put back. Zoom is not a
 * keyboard: the height is measured in layout pixels, so pinching in leaves the
 * shell as tall as the window.
 *
 * **The tab bar steps aside while typing.** Left up, it sits on top of the
 * keyboard and takes a fifth of what is left of the screen; `data-typing` on
 * `<html>` is what the bar and the room kept for it read. When a press is what
 * ends the typing, the bar waits for that press: back between the press and its
 * release it moves the page, and the button under the finger never gets its click.
 */
export function useOnScreenKeyboard(): void {
  useEffect(() => {
    const root = document.documentElement;
    const viewport = window.visualViewport;
    let frame: number | null = null;
    let settleUntil: number | null = null;
    let revealed: { field: HTMLElement; height: number; top: number } | null = null;
    const touch = window.matchMedia?.("(pointer: coarse)").matches === true;
    let restHeight = 0;
    let atRest = false;
    let underlay: HTMLElement | null = null;
    // The iOS chat takes its final height as soon as the keyboard starts to leave.
    let landing = false;
    let slides: Animation[] = [];
    const releaseUnderlay = () => {
      if (!underlay) return;
      underlay.removeAttribute("data-keyboard-underlay");
      underlay.style.removeProperty("--chat-rest-height");
      root.style.setProperty(APP_HEIGHT, "100dvh");
      underlay = null;
    };
    const resetRest = () => {
      releaseUnderlay();
      landing = false;
      restHeight = 0;
      root.style.removeProperty("--keyboard-rest-height");
      root.style.removeProperty("--keyboard-fade");
      root.removeAttribute("data-keyboard-returning");
    };
    let restTimer: ReturnType<typeof setTimeout> | undefined;
    const fit = () => {
      if (!viewport) return;
      if (underlay && !underlay.isConnected) releaseUnderlay();
      // In layout pixels: a pinch-zoom (a trackpad's on a Mac, two fingers on a
      // phone) shrinks the visual viewport by its scale, and the shell followed
      // it - the console cut off at the height of the zoomed-in fragment. A
      // keyboard shrinks it at a scale of 1, so that still makes room.
      const nativeResize = root.dataset.shell === "ios";
      // NativeKeyboardResize animates WKWebView's frame. During a lift dvh
      // can trail that frame, so the floating editor uses the window edge.
      const visibleHeight = nativeResize ? window.innerHeight : viewport.height;
      const openHeight = underlay ? visibleHeight : visibleHeight * viewport.scale;
      const layoutHeight = landing ? Math.max(openHeight, restHeight) : openHeight;
      const height = nativeResize && !underlay ? "100dvh" : `${Math.round(layoutHeight)}px`;
      if (root.style.getPropertyValue(APP_HEIGHT) !== height)
        root.style.setProperty(APP_HEIGHT, height);
      // Switch the scroll container before measuring the focused field.
      root.toggleAttribute("data-short-viewport", layoutHeight < SHORT_VIEWPORT_HEIGHT);
      // Follow both opening and interactive dismissal, even when focus
      // changes before the first frame of the keyboard animation.
      if (restHeight && !nativeResize) {
        const fade = String(Math.min(1, Math.max(0, (restHeight - layoutHeight) / 110)));
        if (root.style.getPropertyValue("--keyboard-fade") !== fade)
          root.style.setProperty("--keyboard-fade", fade);
      }
      // Safari can pan only the visual viewport, leaving scrollY at zero.
      // Move the shell into that visible rectangle instead of repeatedly trying
      // to scroll a layout viewport which has not moved. Do not follow pinch zoom.
      const offset = touch && viewport.scale === 1 && !nativeResize ? viewport.offsetTop : 0;
      const top = `${offset}px`;
      if (root.style.getPropertyValue(APP_TOP) !== top) root.style.setProperty(APP_TOP, top);
      if (viewport.scale === 1 && window.scrollY !== 0) window.scrollTo(0, 0);
      // A short viewport can also overflow the shell's own scroll containers.
      // Reveal once per focus/viewport geometry, never repeat an impossible
      // correction for a field taller than the visible area on every frame.
      const active = document.activeElement;
      // UIKit can report the destination for one frame mid-dismissal.
      const restored =
        restHeight > 0 && !root.hasAttribute(TYPING) && Math.round(openHeight) >= restHeight;
      if (restored && (!underlay || atRest)) resetRest();
      atRest = restored;
      if (
        touch &&
        viewport.scale === 1 &&
        opensAKeyboard(active) &&
        active instanceof HTMLElement &&
        // The dock is already pinned to the visible viewport. Measuring all
        // of its ancestors during every native resize forces WebKit to lay out.
        !active.closest("[data-chat-composer-region]")
      ) {
        if (
          revealed?.field !== active ||
          revealed.height !== visibleHeight ||
          revealed.top !== offset
        ) {
          revealed = { field: active, height: visibleHeight, top: offset };
          revealWithinShell(active, offset, visibleHeight);
        }
      } else revealed = null;
    };
    // Keyboard animations can report several viewport sizes per paint. Only
    // apply the latest one, avoiding repeated layout work in the same frame.
    const resized = () => {
      if (frame !== null) return;
      frame = window.requestAnimationFrame(() => {
        frame = null;
        fit();
        if (settleUntil !== null && performance.now() < settleUntil) resized();
        else settleUntil = null;
      });
    };
    // Some Safari versions update viewport geometry before delivering events.
    // Sample only during the bounded opening/closing transition, never on each
    // keystroke or for as long as an editor remains focused.
    const settle = () => {
      if (!viewport) return;
      if (root.dataset.shell === "ios" && !underlay) {
        resized();
        return;
      }
      settleUntil = performance.now() + KEYBOARD_TRANSITION_MS;
      fit();
      resized();
    };
    const focused = (event: FocusEvent) => {
      if (touch && opensAKeyboard(event.target)) {
        clearTimeout(restTimer);
        landing = false;
        slides.forEach((animation) => animation.cancel());
        slides = [];
        // The floating editor follows the native keyboard edge. Keep its
        // backdrop in place through dismissal, including a quick refocus.
        const dock =
          viewport && root.dataset.shell === "ios" && event.target instanceof HTMLElement
            ? event.target.closest("[data-floating-editor]")?.closest("[data-chat-dock]")
            : null;
        const scroller =
          dock?.parentElement?.querySelector<HTMLElement>(":scope > [data-chat-scroller]") ?? null;
        if (scroller !== underlay) {
          releaseUnderlay();
          if (scroller) {
            underlay = scroller;
            scroller.style.setProperty(
              "--chat-rest-height",
              `${scroller.getBoundingClientRect().height}px`,
            );
            scroller.setAttribute("data-keyboard-underlay", "");
          }
        }
        // Keep the original height through a field switch and through
        // dismissal. Focus can change well before the keyboard starts moving.
        root.removeAttribute("data-keyboard-returning");
        if (viewport && !restHeight) {
          const rest =
            root.dataset.shell === "ios" ? window.innerHeight : viewport.height * viewport.scale;
          restHeight = Math.round(rest);
          root.style.setProperty("--keyboard-rest-height", `${restHeight}px`);
        }
        root.setAttribute(TYPING, "");
        settle();
      }
    };
    let pressing = false;
    let left: ReturnType<typeof setTimeout> | undefined;
    const pressed = () => {
      pressing = true;
    };
    const released = () => {
      if (!pressing) return;
      pressing = false;
      // The click is dispatched after this event, in the same task.
      clearTimeout(left);
      left = setTimeout(() => {
        if (!opensAKeyboard(document.activeElement)) leave();
      });
    };
    const blurred = () => {
      if (!pressing) leave();
    };
    const leave = () => {
      if (!root.hasAttribute(TYPING)) return;
      const rest = () => {
        root.removeAttribute(TYPING);
        if (restHeight) {
          root.setAttribute("data-keyboard-returning", "");
          restTimer = setTimeout(resetRest, KEYBOARD_TRANSITION_MS);
        }
        settle();
      };
      if (!underlay || !restHeight) {
        rest();
        return;
      }
      // Following the web view up frame by frame laid the whole chat out each
      // time: the composer stood still and then jumped.
      landing = true;
      const region = underlay.parentElement?.querySelector(
        ":scope > [data-chat-dock] [data-chat-composer-region]",
      );
      slides = slide([region, underlay.firstElementChild], rest);
    };

    fit();
    viewport?.addEventListener("resize", resized);
    window.addEventListener("resize", resized);
    // iOS can reveal the old caret position after its resize event. The shell
    // already fits the keyboard then, so this late page pan must be undone too.
    viewport?.addEventListener("scroll", resized);
    window.addEventListener("scroll", resized, { passive: true });
    document.addEventListener("focusin", focused);
    document.addEventListener("focusout", blurred);
    // Touch sends these too, around the focus change and just before the click.
    document.addEventListener("mousedown", pressed, true);
    document.addEventListener("mouseup", released, true);
    document.addEventListener("dragend", released, true);
    return () => {
      clearTimeout(left);
      clearTimeout(restTimer);
      resetRest();
      window.removeEventListener("resize", resized);
      viewport?.removeEventListener("resize", resized);
      viewport?.removeEventListener("scroll", resized);
      window.removeEventListener("scroll", resized);
      if (frame !== null) window.cancelAnimationFrame(frame);
      document.removeEventListener("focusin", focused);
      document.removeEventListener("focusout", blurred);
      document.removeEventListener("mousedown", pressed, true);
      document.removeEventListener("mouseup", released, true);
      document.removeEventListener("dragend", released, true);
      root.style.removeProperty(APP_HEIGHT);
      root.style.removeProperty(APP_TOP);
      root.removeAttribute("data-short-viewport");
      root.removeAttribute(TYPING);
    };
  }, []);
}
