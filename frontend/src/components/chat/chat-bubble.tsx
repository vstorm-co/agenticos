"use client";

import { createContext, useContext } from "react";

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

/** The classes of a person's bubble, by whose it is. */
export function personBubble(voice: BubbleVoice | null): string {
  if (voice?.kind === "self") {
    return "bg-[color-mix(in_oklab,var(--color-foreground)_6%,var(--color-background))] text-foreground rounded-br-md dark:bg-[color-mix(in_oklab,var(--color-foreground)_12%,var(--color-background))]";
  }
  if (voice?.kind === "person") {
    return "bg-card text-foreground rounded-bl-md shadow-[0_1px_2px_rgba(0,0,0,0.06)] ring-1 ring-foreground/[0.04]";
  }
  return "bg-foreground/[0.07] text-foreground";
}

/**
 * An agent's bubble: its face's colour, a whisper of it over the page with a
 * hairline of it around. At a third it turned a long answer - a table, a list -
 * into one coloured block; at a tenth it still says whose turn it is.
 */
export const AGENT_BUBBLE =
  "w-fit max-w-full rounded-[1.25rem] rounded-bl-md px-3.5 py-2 sm:px-4 sm:py-2.5 bg-[color-mix(in_oklab,var(--bubble-tint)_9%,var(--color-background))] shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--bubble-tint)_22%,transparent)] dark:bg-[color-mix(in_oklab,var(--bubble-tint)_12%,var(--color-background))] dark:shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--bubble-tint)_28%,transparent)]";
