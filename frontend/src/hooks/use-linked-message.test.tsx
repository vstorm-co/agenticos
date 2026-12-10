import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useLinkedMessage } from "./use-linked-message";

const scrolled = vi.fn();

function message(id: string): HTMLElement {
  const node = document.createElement("div");
  node.dataset.messageId = id;
  node.scrollIntoView = scrolled;
  return node;
}

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState({}, "", "/chat?id=c-1&message=m-2");
  window.matchMedia = vi.fn(() => ({ matches: true }) as MediaQueryList);
});

afterEach(() => {
  document.body.replaceChildren();
  window.history.replaceState({}, "", "/");
  vi.useRealTimers();
});

describe("useLinkedMessage", () => {
  it("goes to the message once the transcript draws it, then drops the link", async () => {
    renderHook(() => useLinkedMessage("m-2"));
    expect(scrolled).not.toHaveBeenCalled();

    document.body.append(message("m-1"), message("m-2"));

    await vi.waitFor(() => expect(scrolled).toHaveBeenCalledTimes(1));
    expect(window.location.search).toBe("?id=c-1");
  });

  it("loads older pages until the linked message is drawn", async () => {
    const loadEarlierMessages = vi.fn(async () => {});
    const { rerender } = renderHook(
      ({ first, canLoad }) =>
        useLinkedMessage("m-2", first, canLoad ? loadEarlierMessages : undefined),
      { initialProps: { first: "m-20", canLoad: true } },
    );
    expect(loadEarlierMessages).toHaveBeenCalledTimes(1);

    rerender({ first: "m-20", canLoad: false });
    rerender({ first: "m-20", canLoad: true });
    expect(loadEarlierMessages).toHaveBeenCalledTimes(1);

    rerender({ first: "m-10", canLoad: true });
    expect(loadEarlierMessages).toHaveBeenCalledTimes(2);
    document.body.append(message("m-2"));
    rerender({ first: "m-2", canLoad: false });

    await vi.waitFor(() => expect(scrolled).toHaveBeenCalledTimes(1));
    expect(window.location.search).toBe("?id=c-1");
    expect(loadEarlierMessages).toHaveBeenCalledTimes(2);
  });

  it("goes at once to a message already on the page", () => {
    document.body.append(message("m-2"));
    renderHook(() => useLinkedMessage("m-2"));

    expect(scrolled).toHaveBeenCalledWith({ behavior: "auto", block: "center" });
    expect(window.location.search).toBe("?id=c-1");
  });

  it("gives up on a message that never comes, and leaves the chat as it is", () => {
    vi.useFakeTimers();
    renderHook(() => useLinkedMessage("m-2"));
    vi.advanceTimersByTime(15_000);

    document.body.append(message("m-2"));
    expect(scrolled).not.toHaveBeenCalled();
    expect(window.location.search).toBe("?id=c-1");
  });

  it("does nothing without a link", () => {
    renderHook(() => useLinkedMessage(null));
    document.body.append(message("m-2"));
    expect(window.location.search).toBe("?id=c-1&message=m-2");
  });
});
