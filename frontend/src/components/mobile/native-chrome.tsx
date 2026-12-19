"use client";

import { useEffect } from "react";

import { dismissKeyboardOnDrag, SCROLL_TOP_EVENT, scrollToTop } from "@/lib/mobile/chrome";

/**
 * The iPhone app's gestures, answered by the console (`lib/mobile/chrome.ts`):
 * a tap on the status bar scrolls what is on screen back to the top, and a
 * drag across the page puts the keyboard away.
 */
export function NativeChrome() {
  useEffect(() => {
    window.addEventListener(SCROLL_TOP_EVENT, scrollToTop);
    const stopDismissing = dismissKeyboardOnDrag();
    return () => {
      window.removeEventListener(SCROLL_TOP_EVENT, scrollToTop);
      stopDismissing();
    };
  }, []);
  return null;
}
