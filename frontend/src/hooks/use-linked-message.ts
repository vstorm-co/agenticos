"use client";

import { useEffect } from "react";

import { jumpToMessage } from "@/lib/jump-to-message";
import { setUrlParam } from "@/lib/utils";

/** How long a linked message is waited for while the chat loads, before giving up. */
const WAIT_MS = 15_000;

/**
 * Goes to the message a link names - `?message=` beside `?id=`, as a mention's
 * notice opens the chat (#3746) - once the transcript has drawn it, then drops
 * the parameter so a later reload lands where the reader left off.
 */
export function useLinkedMessage(messageId: string | null): void {
  useEffect(() => {
    if (!messageId) return;
    const settle = () => {
      observer.disconnect();
      window.clearTimeout(timer);
      setUrlParam("message", null);
    };
    const observer = new MutationObserver(() => {
      if (jumpToMessage(messageId)) settle();
    });
    const timer = window.setTimeout(settle, WAIT_MS);
    if (jumpToMessage(messageId)) {
      settle();
      return;
    }
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      window.clearTimeout(timer);
    };
  }, [messageId]);
}
