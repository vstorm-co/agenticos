"use client";

import { create } from "zustand";
import { persist } from "zustand/middleware";

export const CHAT_READING_STORAGE_KEY = "chat-reading";

export const TEXT_SIZES = ["small", "standard", "large"] as const;
export type TextSize = (typeof TEXT_SIZES)[number];

/** What each size multiplies the chat's own text by. */
export const TEXT_SCALE: Record<TextSize, string> = {
  small: "0.9",
  standard: "1",
  large: "1.15",
};

interface ChatReading {
  textSize: TextSize;
  /** Off, Enter starts a new line and only Ctrl or Command with it sends. */
  enterSends: boolean;
  /** Off, a long answer stays at its start while the rest is written below. */
  followAnswers: boolean;
}

interface ChatReadingState extends ChatReading {
  set: (choice: Partial<ChatReading>) => void;
}

const DEFAULTS: ChatReading = { textSize: "standard", enterSends: true, followAnswers: true };

function isTextSize(value: unknown): value is TextSize {
  return TEXT_SIZES.some((size) => size === value);
}

/** How this person reads and writes in a chat, kept in this browser like the reply font. */
export const useChatReadingStore = create<ChatReadingState>()(
  persist(
    (set) => ({
      ...DEFAULTS,
      set: (choice) => set(choice),
    }),
    {
      name: CHAT_READING_STORAGE_KEY,
      partialize: ({ textSize, enterSends, followAnswers }) => ({
        textSize,
        enterSends,
        followAnswers,
      }),
      merge: (persisted: unknown, current) => {
        const saved = persisted !== null && typeof persisted === "object" ? persisted : {};
        return {
          ...current,
          textSize:
            "textSize" in saved && isTextSize(saved.textSize) ? saved.textSize : DEFAULTS.textSize,
          enterSends: !("enterSends" in saved && saved.enterSends === false),
          followAnswers: !("followAnswers" in saved && saved.followAnswers === false),
        };
      },
    },
  ),
);
