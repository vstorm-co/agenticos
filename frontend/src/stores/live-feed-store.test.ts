import { beforeEach, describe, expect, it } from "vitest";

import { useLiveFeedStore } from "./live-feed-store";

beforeEach(() => useLiveFeedStore.setState({ connected: false, viewing: null }));

describe("useLiveFeedStore", () => {
  it("holds the table this tab is on, and forgets it", () => {
    const place = { tableId: "t-1", recordId: "r-1", columnId: null };

    useLiveFeedStore.getState().setViewing(place);
    expect(useLiveFeedStore.getState().viewing).toEqual(place);
    useLiveFeedStore.getState().setViewing(null);
    expect(useLiveFeedStore.getState().viewing).toBeNull();
  });
});
