"use client";

import { create } from "zustand";

import type { SourceItem } from "@/lib/chat-sources";
import type { DraftCard } from "@/lib/drafts";

/** What the document panel shows: an agent's answer read as a page, or a draft. */
export type PanelDocument =
  | {
      kind: "answer";
      messageId: string;
      title: string;
      markdown: string;
      sources: readonly SourceItem[];
    }
  | { kind: "draft"; card: DraftCard };

/**
 * Wide enough for the panel to sit next to the conversation rather than over
 * it: below this a document opens when it is asked for, never by itself.
 */
export const BESIDE_THE_CHAT = "(min-width: 1024px)";

export function documentKey(doc: PanelDocument): string {
  return doc.kind === "answer" ? `answer:${doc.messageId}` : `draft:${doc.card.id}`;
}

interface DocumentPanelState {
  doc: PanelDocument | null;
  /** The documents of the conversation, as tabs; the open one is `doc`. */
  tabs: PanelDocument[];
  open: (doc: PanelDocument) => void;
  /** Add a tab without taking the reader away from the one they are reading. */
  keep: (doc: PanelDocument) => void;
  close: () => void;
}

function withTab(tabs: PanelDocument[], doc: PanelDocument): PanelDocument[] {
  return tabs.some((tab) => documentKey(tab) === documentKey(doc))
    ? tabs.map((tab) => (documentKey(tab) === documentKey(doc) ? doc : tab))
    : [...tabs, doc];
}

export const useDocumentPanelStore = create<DocumentPanelState>()((set) => ({
  doc: null,
  tabs: [],
  open: (doc) => set((state) => ({ doc, tabs: withTab(state.tabs, doc) })),
  keep: (doc) => set((state) => ({ doc: state.doc ?? doc, tabs: withTab(state.tabs, doc) })),
  close: () => set({ doc: null, tabs: [] }),
}));
