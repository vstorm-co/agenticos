"use client";

import { createContext, useContext, useEffect } from "react";
import { useSearchParams } from "next/navigation";

/**
 * Whose words a message's text is, so its bubble can say so (#3959).
 *
 * Every message in the console's chat is a bubble, as in a messenger: an agent's
 * in a whisper of the colour of its face, a teammate's on white, the reader's own
 * in a soft grey, as Claude, ChatGPT and Grok draw a person's words.
 * Given by `MessageItem` and read by the bubbles of its text, wherever in the
 * turn they are drawn. A surface that gives none - the hosted page - keeps its
 * own look: the answer on the page and the question on a grey panel.
 */
export type BubbleVoice =
  | {
      kind: "agent";
      /** The agent's face colour; absent for the general assistant. */ tint?: string;
    }
  | { kind: "self" }
  | { kind: "person" };

const BubbleContext = createContext<BubbleVoice | null>(null);

export const BubbleVoiceProvider = BubbleContext.Provider;

export function useBubbleVoice(): BubbleVoice | null {
  return useContext(BubbleContext);
}

/** The classes of a person's bubble, by whose it is; the look is in chat-layout.css. */
export function personBubble(voice: BubbleVoice | null): string {
  if (voice?.kind === "self") return "chat-bubble chat-bubble-self";
  if (voice?.kind === "person") return "chat-bubble chat-bubble-person";
  return "bg-foreground/[0.07] text-foreground";
}

/**
 * An agent's bubble. Its colour, edge, corners and padding come from
 * chat-layout.css, from the agent's face colour in `--bubble-tint`, and change
 * with the look picked in `?variant=`.
 */
export const AGENT_BUBBLE = "chat-bubble chat-bubble-agent w-fit max-w-full";

/**
 * The bubble looks to compare (#3959), picked with `?variant=` on any chat page
 * and kept for the tab; `?variant=tint` goes back to the default.
 */
export const BUBBLE_VARIANTS = ["tint", "grok", "plain", "contrast", "messenger", "solid"] as const;
export type BubbleVariant = (typeof BUBBLE_VARIANTS)[number];

const VARIANT_KEY = "chat-bubble-variant";

const isVariant = (value: string | null): value is BubbleVariant =>
  value !== null && (BUBBLE_VARIANTS as readonly string[]).includes(value);

/**
 * Set the picked look on the document, so bubbles drawn in a portal - a phone's
 * message sheet - follow it too.
 */
export function useBubbleVariant(): void {
  const asked = useSearchParams().get("variant");
  useEffect(() => {
    if (isVariant(asked)) window.sessionStorage.setItem(VARIANT_KEY, asked);
    const kept = window.sessionStorage.getItem(VARIANT_KEY);
    const variant = isVariant(asked) ? asked : isVariant(kept) ? kept : "tint";
    const root = document.documentElement;
    root.dataset.bubbles = variant;
    return () => {
      delete root.dataset.bubbles;
    };
  }, [asked]);
}
