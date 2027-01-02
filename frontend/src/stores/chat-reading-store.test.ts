import { beforeEach, expect, it } from "vitest";

import { CHAT_READING_STORAGE_KEY, useChatReadingStore } from "./chat-reading-store";

const DEFAULTS = { textSize: "standard", enterSends: true, followAnswers: true };
const restore = async (state: object) => {
  localStorage.setItem(CHAT_READING_STORAGE_KEY, JSON.stringify({ state, version: 0 }));
  await useChatReadingStore.persist.rehydrate();
  return useChatReadingStore.getState();
};

beforeEach(() => restore({}));

it("keeps each choice across a reload", async () => {
  const chosen = { textSize: "large", enterSends: false, followAnswers: false } as const;
  useChatReadingStore.getState().set(chosen);
  await useChatReadingStore.persist.rehydrate();
  expect(useChatReadingStore.getState()).toMatchObject(chosen);
});

it("falls back to the defaults for anything it does not know", async () => {
  expect(await restore({ textSize: "huge", enterSends: "no", followAnswers: 0 })).toMatchObject(
    DEFAULTS,
  );
});
