import { afterEach, expect, it } from "vitest";

import { pollBehindFeed, useLiveFeedStore } from "./live-feed-store";

afterEach(() => useLiveFeedStore.setState({ connected: false }));

it("asks at the caller's pace without the socket, and rarely while it is up", () => {
  const interval = pollBehindFeed(30_000);
  expect(interval()).toBe(30_000);
  useLiveFeedStore.getState().setConnected(true);
  expect(interval()).toBe(120_000);
  // Never more often than the caller asked for.
  expect(pollBehindFeed(300_000)()).toBe(300_000);
});
