"use client";

import { create } from "zustand";

interface AgenticOSAsk {
  /** Increments with every ask, so the same words asked twice are two asks. */
  id: number;
  /** Written into AgenticOS's message box for the person to send, never sent. */
  text: string;
  /** Private briefing drafts may only enter the requested new chat. */
  privateAgent?: string;
}

interface AgenticOSAskState {
  /** The last thing somewhere else in the console asked AgenticOS, or null. */
  request: AgenticOSAsk | null;
  ask: (text: string, privateAgent?: string) => void;
  /** Taken by the chat once written into its message box, so it is written once. */
  answered: (id: number) => void;
}

// Outside the state: an ask taken out of the store must not hand its id to the next one.
let asks = 0;

/**
 * Something outside the chat asking AgenticOS for platform work - "Make an agent
 * of this" under a chat message, or a suggestion to build one. These went to the
 * AI Architect until it became off by default (2026-12-10); AgenticOS has every
 * platform tool the Architect had, so the ask opens a new chat with it instead.
 */
export const useAgenticOSAskStore = create<AgenticOSAskState>((set) => ({
  request: null,
  ask: (text, privateAgent) => set({ request: { id: ++asks, text, privateAgent } }),
  answered: (id) => set((state) => (state.request?.id === id ? { request: null } : state)),
}));
