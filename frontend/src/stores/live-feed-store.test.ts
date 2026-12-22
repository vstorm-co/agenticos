import { afterEach, describe, expect, it } from "vitest";

import { pollBehindFeed, useLiveFeedStore } from "./live-feed-store";

afterEach(() => useLiveFeedStore.setState({ connected: false, viewing: null }));

describe("useLiveFeedStore", () => {
  it("holds the table this tab is on, and forgets it", () => {
    const place = { tableId: "t-1", recordId: "r-1", columnId: null };

    useLiveFeedStore.getState().setViewing(place);
    expect(useLiveFeedStore.getState().viewing).toEqual(place);
    useLiveFeedStore.getState().setViewing(null);
    expect(useLiveFeedStore.getState().viewing).toBeNull();
  });
});

describe("pollBehindFeed", () => {
  it("asks at the caller's pace without the socket, and rarely while it is up", () => {
    const interval = pollBehindFeed(30_000);
    expect(interval()).toBe(30_000);
    useLiveFeedStore.getState().setConnected(true);
    expect(interval()).toBe(120_000);
    // Never more often than the caller asked for.
    expect(pollBehindFeed(300_000)()).toBe(300_000);
  });
});
