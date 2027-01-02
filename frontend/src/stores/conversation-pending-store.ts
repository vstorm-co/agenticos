import { create } from "zustand";

interface ConversationPendingState {
  /** Chats deleted on this screen whose delete is still waiting out its Undo window. */
  deleting: Record<string, true>;
  hide: (id: string) => void;
  unhide: (id: string) => void;
  reset: () => void;
}

/**
 * Chats hidden from the lists while their delete can still be undone.
 *
 * The same idea as table records (`useTableViewStore`): a deleted chat leaves
 * every list at once, and the delete is sent only when the Undo window ends.
 * Hiding rather than patching the cached lists means a refetch inside the
 * window (the running-thread poll, another tab) cannot bring the row back.
 * A tenant reset (`session-reset.ts`) clears it.
 */
export const useConversationPendingStore = create<ConversationPendingState>((set) => ({
  deleting: {},
  hide: (id) => set((state) => ({ deleting: { ...state.deleting, [id]: true } })),
  unhide: (id) =>
    set((state) => {
      if (!(id in state.deleting)) return state;
      const rest = { ...state.deleting };
      delete rest[id];
      return { deleting: rest };
    }),
  reset: () => set({ deleting: {} }),
}));
