"use client";

import { createContext, useContext } from "react";

/**
 * Whose words a message's text is, so its look can say so (#3959).
 *
 * People's words are bubbles - the reader's own in a soft grey, a teammate's on
 * white - and an agent's answer is set straight on the page, as Claude and Codex
 * set theirs: a long answer, a table, a list, reads as the page and not as a
 * coloured block. Given by `MessageItem` and read by the text of its turn,
 * wherever in the turn it is drawn. A surface that gives none - the hosted page -
 * keeps its own look: the answer on the page and the question on a grey panel.
 */
export type BubbleVoice =
  | { kind: "agent" }
  | { kind: "self" }
  | { kind: "person" }
  // A room's people write straight on the page too, as the agents there do (#3902).
  | { kind: "room" };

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
