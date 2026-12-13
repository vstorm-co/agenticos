"use client";

import { create } from "zustand";
import type { DraftCard } from "@/lib/drafts";

/**
 * Draft fields a person corrected in this tab, by conversation, card, version and
 * field. A tool call's id is unique only within its conversation (`call_0` recurs),
 * so the conversation is part of the key. The
 * tool call keeps what the agent wrote; the card and the message's Copy both show
 * the correction, so copying the whole answer never brings the old text back.
 */
interface DraftCorrectionsState {
  texts: Record<string, string>;
  correct: (key: string, text: string) => void;
  reset: () => void;
}

export function correctionKey(
  conversationId: string,
  cardId: string,
  version: number,
  field: number,
): string {
  return `${conversationId}:${cardId}:${version}:${field}`;
}

export const useDraftCorrectionsStore = create<DraftCorrectionsState>((set) => ({
  texts: {},
  correct: (key, text) => set((state) => ({ texts: { ...state.texts, [key]: text } })),
  reset: () => set({ texts: {} }),
}));

/** The cards as they stand on screen, with this tab's corrections in place. */
export function withCorrections(
  cards: readonly DraftCard[],
  texts: Readonly<Record<string, string>>,
  conversationId: string,
): DraftCard[] {
  return cards.map((card) => ({
    ...card,
    versions: card.versions.map((version, v) => ({
      ...version,
      fields: version.fields.map((field, f) => {
        const text = texts[correctionKey(conversationId, card.id, v, f)];
        return text === undefined ? field : { ...field, text };
      }),
    })),
  }));
}
