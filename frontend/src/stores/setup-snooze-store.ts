"use client";

import { create } from "zustand";
import { persist } from "zustand/middleware";

interface SetupSnoozeState {
  /** When each setup step put off in this browser comes back, in epoch milliseconds. */
  until: Record<string, number>;
  snooze: (key: string, until: number) => void;
}

function restored(persisted: unknown): Record<string, number> {
  if (!persisted || typeof persisted !== "object" || !("until" in persisted)) return {};
  const stored = persisted.until;
  if (!stored || typeof stored !== "object") return {};
  return Object.fromEntries(
    Object.entries(stored).filter(
      (entry): entry is [string, number] => typeof entry[1] === "number",
    ),
  );
}

/** One place for the Inbox and the row over the message box, so "later" in one is later in both. */
export const useSetupSnoozeStore = create<SetupSnoozeState>()(
  persist(
    (set) => ({
      until: {},
      snooze: (key, until) => set((state) => ({ until: { ...state.until, [key]: until } })),
    }),
    {
      name: "setup-snooze",
      partialize: (state) => ({ until: state.until }),
      merge: (persisted, current) => ({ ...current, until: restored(persisted) }),
    },
  ),
);
