import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useViewing } from "./use-table-viewers";
import { useLiveFeedStore } from "@/stores";

beforeEach(() => useLiveFeedStore.setState({ viewing: null }));

describe("useViewing", () => {
  it("tells the socket where this page is, follows it, and forgets it when the page goes", () => {
    const { rerender, unmount } = renderHook(
      ({ recordId }: { recordId: string | null }) =>
        useViewing({ tableId: "t-1", recordId, columnId: null }),
      { initialProps: { recordId: null as string | null } },
    );
    expect(useLiveFeedStore.getState().viewing).toEqual({
      tableId: "t-1",
      recordId: null,
      columnId: null,
    });

    rerender({ recordId: "r-1" });
    expect(useLiveFeedStore.getState().viewing?.recordId).toBe("r-1");

    unmount();
    expect(useLiveFeedStore.getState().viewing).toBeNull();
  });

  it("leaves another page's place alone when it goes", () => {
    const { unmount } = renderHook(() =>
      useViewing({ tableId: "t-1", recordId: null, columnId: null }),
    );
    const other = { tableId: "t-2", recordId: null, columnId: null };
    useLiveFeedStore.getState().setViewing(other);

    unmount();

    expect(useLiveFeedStore.getState().viewing).toBe(other);
  });
});
