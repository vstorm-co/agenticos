"use client";

import { createContext, useContext } from "react";

/**
 * Whose words a message's text is, so its bubble can say so (#3959).
 *
 * Every message in the console's chat is a bubble, as in a messenger: an agent's
 * in the colour of its face, a teammate's on white, the reader's own in ink.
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

/** The classes of a person's bubble, by whose it is. */
export function personBubble(voice: BubbleVoice | null): string {
  if (voice?.kind === "self") {
    return "bg-foreground text-background rounded-br-md [&_a]:text-background [&_a]:underline dark:bg-[color-mix(in_oklab,var(--color-foreground)_16%,var(--color-background))] dark:text-foreground dark:[&_a]:text-foreground";
  }
  if (voice?.kind === "person") {
    return "bg-card text-foreground rounded-bl-md shadow-[0_1px_2px_rgba(0,0,0,0.06)] ring-1 ring-foreground/[0.04]";
  }
  return "bg-foreground/[0.07] text-foreground";
}

/**
 * An agent's bubble: its face's colour, thinned over the page. A pastel at
 * full strength reads as a warning; at a third it reads as whose turn it is,
 * and in dark mode at a sixth so the text keeps its contrast.
 */
export const AGENT_BUBBLE =
  "w-fit max-w-full rounded-[1.25rem] rounded-bl-md px-3.5 py-2 sm:px-4 sm:py-2.5 bg-[color-mix(in_oklab,var(--bubble-tint)_32%,var(--color-background))] dark:bg-[color-mix(in_oklab,var(--bubble-tint)_16%,var(--color-background))]";
