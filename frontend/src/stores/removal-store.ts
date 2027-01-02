"use client";

import { create } from "zustand";

import { pageIsLeaving } from "@/lib/page-leaving";

/** How long a delete can be taken back before it is sent. */
export const REMOVAL_UNDO_MS = 4000;

/**
 * How long a deleted row stays hidden once the server has agreed.
 *
 * The list is read again in its own time, and a row shown until then would come
 * back for a moment after it was deleted.
 */
const SETTLE_MS = 3000;

/** `held` can be taken back; `sent` is with the server, its row closed up. */
export type RemovalPhase = "held" | "sent";

/** The key a conversation is deleted under, wherever it is deleted from. */
export const conversationRemoval = (id: string) => `conversation:${id}`;

interface RemovalState {
  phases: Readonly<Record<string, RemovalPhase>>;
  /**
   * Hold a delete under `key` and send it once nobody took it back. A `send` that
   * throws, or answers `false`, has deleted nothing, and the row returns.
   */
  remove: (key: string, send: () => Promise<unknown>) => void;
  undo: (key: string) => void;
  /** Send everything still held, now: the page is going away. */
  flush: () => void;
  /** Forget everything held without sending it. */
  reset: () => void;
}

const waiting = new Map<string, { timer: ReturnType<typeof setTimeout>; send: () => void }>();

/**
 * Deletes a person can still take back, by the row they are drawn on.
 *
 * Kept here rather than in the row: the row goes when its page does, and a
 * delete asked for is still wanted then. Nothing has to be put back on the
 * server, because until the time is up nothing was deleted there.
 */
export const useRemovalStore = create<RemovalState>()((set, get) => {
  const drop = (key: string) =>
    set((state) => {
      const { [key]: _gone, ...phases } = state.phases;
      return { phases };
    });
  return {
    phases: {},
    remove: (key, send) => {
      if (get().phases[key] !== undefined) return;
      const deliver = () => {
        waiting.delete(key);
        set((state) => ({ phases: { ...state.phases, [key]: "sent" } }));
        void send().then(
          (answer) => {
            if (answer === false) drop(key);
            else setTimeout(() => drop(key), SETTLE_MS);
          },
          () => drop(key),
        );
      };
      waiting.set(key, { timer: setTimeout(deliver, REMOVAL_UNDO_MS), send: deliver });
      set((state) => ({ phases: { ...state.phases, [key]: "held" } }));
    },
    undo: (key) => {
      const held = waiting.get(key);
      if (held === undefined) return;
      clearTimeout(held.timer);
      waiting.delete(key);
      drop(key);
    },
    flush: () => {
      for (const { timer, send } of [...waiting.values()]) {
        clearTimeout(timer);
        send();
      }
    },
    reset: () => {
      for (const { timer } of waiting.values()) clearTimeout(timer);
      waiting.clear();
      set({ phases: {} });
    },
  };
});

pageIsLeaving(() => useRemovalStore.getState().flush());
