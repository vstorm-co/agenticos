"use client";

import { z } from "zod";
import { create } from "zustand";
import { persist } from "zustand/middleware";

interface ChatSidebarState {
  isOpen: boolean;
  open: () => void;
  close: () => void;
  toggle: () => void;
}

export const useChatSidebarStore = create<ChatSidebarState>((set) => ({
  isOpen: false,
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
  toggle: () => set((state) => ({ isOpen: !state.isOpen })),
}));

interface ChatBandsState {
  /** Bands this reader folded by hand, by key. */
  folded: string[];
  /** Bands this reader opened by hand - a default fold they undid. */
  opened: string[];
  /** Record the reader's choice for `band`, from how it is drawn right now. */
  toggle: (band: string, foldedNow: boolean) => void;
}

/**
 * The bands that fold by default - but only on a long list, and never the
 * newest band on it. What is a week or more old is there to be found rather
 * than read past, which matters when there is a lot of it; on a short list the
 * fold hid the only threads there were, and a person with nothing from the last
 * two days opened Chats onto two headings and no conversation.
 */
export const DEFAULT_COLLAPSED_BANDS = ["week", "month", "older"];

/** How many threads make a list long enough for the older bands to fold. */
export const LONG_LIST = 20;

/**
 * Which bands of the conversation list - Unread, Favourites, Today and the rest
 * - this reader has folded or opened by hand. Kept in the browser: it is how one
 * person likes the list laid out on one screen, not something another device or
 * anybody else needs to know. A band nobody chose for follows the default.
 *
 * Version 2 starts everybody from the default once: version 1 stored the
 * default folds as if they were the reader's, so they could not give way on a
 * short list.
 */
export const useChatBandsStore = create<ChatBandsState>()(
  persist(
    (set) => ({
      folded: [],
      opened: [],
      toggle: (band, foldedNow) =>
        set((state) => ({
          folded: foldedNow
            ? state.folded.filter((key) => key !== band)
            : [...state.folded.filter((key) => key !== band), band],
          opened: foldedNow
            ? [...state.opened.filter((key) => key !== band), band]
            : state.opened.filter((key) => key !== band),
        })),
    }),
    {
      name: "chat-collapsed-bands",
      version: 2,
      migrate: () => ({ folded: [], opened: [] }),
    },
  ),
);

export const ROOM_ORDERS = ["name", "unread", "mentions", "reverse"] as const;
export const POSITIONS = ["above", "below", "hidden"] as const;
export const ROOM_FILTERS = ["all", "open", "private"] as const;
const layoutSchema = z.object({
  agents: z.enum(POSITIONS).optional(),
  shared: z.boolean().optional(),
  days: z.boolean().optional(),
  people: z.enum(POSITIONS).optional(),
  roomOrder: z.enum(ROOM_ORDERS).optional(),
  roomFilter: z.enum(ROOM_FILTERS).optional(),
});
export type ChatListLayout = z.infer<typeof layoutSchema>;

export function readChatLayout(saved: unknown): ChatListLayout {
  return layoutSchema.safeParse(saved).data ?? {};
}

interface ChatListPreferences {
  layoutByUser: Record<string, ChatListLayout>;
  setLayout: (userId: string, layout: ChatListLayout | null) => void;
  groupedByUser: Record<string, boolean>;
  /** Who folded the conversation list to its rail (false) or opened it again (true). */
  expandedByUser: Record<string, boolean>;
  setGrouped: (userId: string, grouped: boolean) => void;
  setExpanded: (userId: string, expanded: boolean) => void;
}

/**
 * Account-scoped, so sharing a browser never carries another person's list choice.
 *
 * The list starts open, as the console's own sidebar folds already and the
 * conversations are how a person finds their way back to one. Folding it to its
 * rail is remembered until they open it again.
 */
export const useChatListPreferencesStore = create<ChatListPreferences>()(
  persist(
    (set) => ({
      layoutByUser: {},
      setLayout: (userId, layout) =>
        set((state) => {
          const layoutByUser = { ...state.layoutByUser };
          if (layout) layoutByUser[userId] = layout;
          else delete layoutByUser[userId];
          return { layoutByUser };
        }),
      groupedByUser: {},
      expandedByUser: {},
      setGrouped: (userId, grouped) =>
        set((state) => ({
          groupedByUser: { ...state.groupedByUser, [userId]: grouped },
        })),
      setExpanded: (userId, expanded) =>
        set((state) => ({
          expandedByUser: { ...state.expandedByUser, [userId]: expanded },
        })),
    }),
    {
      name: "chat-list-preferences",
      partialize: (state) => ({
        layoutByUser: state.layoutByUser,
        groupedByUser: state.groupedByUser,
        expandedByUser: state.expandedByUser,
      }),
    },
  ),
);
