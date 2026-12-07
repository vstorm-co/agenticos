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

export function documentKey(doc: PanelDocument): string {
  return doc.kind === "answer" ? `answer:${doc.messageId}` : `draft:${doc.card.id}`;
}

interface DocumentPanelState {
  doc: PanelDocument | null;
  /** The documents of the conversation, as tabs; the open one is `doc`. */
  tabs: PanelDocument[];
  open: (doc: PanelDocument) => void;
  close: () => void;
}

export const useDocumentPanelStore = create<DocumentPanelState>()((set) => ({
  doc: null,
  tabs: [],
  open: (doc) =>
    set((state) => ({
      doc,
      tabs: state.tabs.some((tab) => documentKey(tab) === documentKey(doc))
        ? state.tabs.map((tab) => (documentKey(tab) === documentKey(doc) ? doc : tab))
        : [...state.tabs, doc],
    })),
  close: () => set({ doc: null, tabs: [] }),
}));
