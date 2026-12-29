"use client";

import { z } from "zod";
import { create } from "zustand";
import { persist } from "zustand/middleware";

const saved = z.object({
  listWidth: z.number().finite().nullable().catch(null),
  threadWidth: z.number().finite().nullable().catch(null),
});

interface RoomLayoutState extends z.infer<typeof saved> {
  setListWidth: (width: number | null) => void;
  setThreadWidth: (width: number | null) => void;
}

/**
 * How wide this reader keeps the room list and a thread, in pixels. Null is the
 * default width. Kept in the browser: it fits one screen, not the person.
 */
export const useRoomLayoutStore = create<RoomLayoutState>()(
  persist(
    (set) => ({
      listWidth: null,
      threadWidth: null,
      setListWidth: (listWidth) => set({ listWidth }),
      setThreadWidth: (threadWidth) => set({ threadWidth }),
    }),
    {
      name: "room-layout",
      merge: (stored, state) => ({ ...state, ...saved.safeParse(stored).data }),
    },
  ),
);
