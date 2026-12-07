"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";

/**
 * How an answer is laid out, while the four candidate designs are compared.
 *
 * - `inline` - blocks sit in the text without frames; documents open beside the chat.
 * - `cards` - every block is a named card with its own actions; documents arrive as a peek.
 * - `brief` - the verdict and the numbers lead, the detail sits in tabs.
 * - `document` - a long answer reads as a document beside a short chat.
 *
 * Chosen with `?variant=` and remembered for the tab, so moving between
 * conversations - which rewrites the query string - keeps the one picked.
 */
export const CHAT_VARIANTS = ["inline", "cards", "brief", "document"] as const;
export type ChatVariant = (typeof CHAT_VARIANTS)[number];

const KEY = "agenticos.chat-variant";

function isVariant(value: string | null): value is ChatVariant {
  return value !== null && (CHAT_VARIANTS as readonly string[]).includes(value);
}

// Session storage raises no event in the tab that wrote it; every render reads
// it afresh, which is all a choice made once per tab needs.
const unsubscribed = () => () => {};

export function useChatVariant(): ChatVariant {
  const asked = useSearchParams()?.get("variant") ?? null;
  const stored = useSyncExternalStore(
    unsubscribed,
    () => window.sessionStorage.getItem(KEY),
    () => null,
  );
  useEffect(() => {
    if (isVariant(asked)) window.sessionStorage.setItem(KEY, asked);
  }, [asked]);
  if (isVariant(asked)) return asked;
  return isVariant(stored) ? stored : "inline";
}
