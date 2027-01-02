import { beforeEach, describe, expect, it } from "vitest";

import { useConversationPendingStore } from "./conversation-pending-store";

describe("useConversationPendingStore", () => {
  beforeEach(() => {
    useConversationPendingStore.getState().reset();
  });

  it("hides a chat while its delete waits, and shows it again on unhide", () => {
    const store = useConversationPendingStore.getState();
    store.hide("c-1");
    store.hide("c-2");
    expect(useConversationPendingStore.getState().deleting).toEqual({ "c-1": true, "c-2": true });

    useConversationPendingStore.getState().unhide("c-1");
    expect(useConversationPendingStore.getState().deleting).toEqual({ "c-2": true });
  });

  it("leaves the state untouched when unhiding a chat that was not hidden", () => {
    useConversationPendingStore.getState().hide("c-1");
    const before = useConversationPendingStore.getState();

    before.unhide("c-9");

    expect(useConversationPendingStore.getState()).toBe(before);
  });

  it("forgets every hidden chat on reset", () => {
    useConversationPendingStore.getState().hide("c-1");

    useConversationPendingStore.getState().reset();

    expect(useConversationPendingStore.getState().deleting).toEqual({});
  });
});
