import { beforeEach, describe, expect, it } from "vitest";

import { useRoomLayoutStore } from "./room-layout-store";

beforeEach(() => {
  localStorage.clear();
  useRoomLayoutStore.setState({ listWidth: null, threadWidth: null });
});

describe("the widths a reader keeps for a room", () => {
  it("keeps the list's and the thread's apart, and forgets each on its own", () => {
    useRoomLayoutStore.getState().setListWidth(320);
    useRoomLayoutStore.getState().setThreadWidth(500);
    expect(useRoomLayoutStore.getState()).toMatchObject({ listWidth: 320, threadWidth: 500 });
    useRoomLayoutStore.getState().setListWidth(null);
    expect(useRoomLayoutStore.getState()).toMatchObject({ listWidth: null, threadWidth: 500 });
  });

  it("falls back to the default for a stored width that is not a number", async () => {
    localStorage.setItem(
      "room-layout",
      JSON.stringify({ state: { listWidth: "wide", threadWidth: 480 }, version: 0 }),
    );
    await useRoomLayoutStore.persist.rehydrate();
    expect(useRoomLayoutStore.getState()).toMatchObject({ listWidth: null, threadWidth: 480 });
  });
});
