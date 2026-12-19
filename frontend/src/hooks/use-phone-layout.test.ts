import { act, renderHook } from "@testing-library/react";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PHONE_QUERY, usePhoneLayout } from "./use-phone-layout";

/** A media query whose answer the test changes, telling whoever listens. */
function viewport(phone: boolean) {
  const changes = new EventTarget();
  const state = { matches: phone };
  const subscribe = vi.fn(changes.addEventListener.bind(changes));
  const unsubscribe = vi.fn(changes.removeEventListener.bind(changes));
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        get matches() {
          return query === PHONE_QUERY && state.matches;
        },
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: subscribe,
        removeEventListener: unsubscribe,
        dispatchEvent: changes.dispatchEvent.bind(changes),
      }) as MediaQueryList,
  );
  return {
    subscribe,
    unsubscribe,
    resize(next: boolean) {
      state.matches = next;
      act(() => {
        changes.dispatchEvent(new Event("change"));
      });
    },
  };
}

describe("usePhoneLayout", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("says whether the window is phone-sized, and follows it as it resizes", () => {
    const screen = viewport(true);
    const { result } = renderHook(() => usePhoneLayout());
    expect(result.current).toBe(true);

    screen.resize(false);
    expect(result.current).toBe(false);
  });

  it("renders the desktop layout on the server, whatever the window will be", () => {
    viewport(true);
    function Layout() {
      return usePhoneLayout() ? "phone" : "desktop";
    }
    expect(renderToString(createElement(Layout))).toBe("desktop");
  });

  it("stops listening once nothing reads it", () => {
    const screen = viewport(false);
    const { unmount } = renderHook(() => usePhoneLayout());
    expect(screen.subscribe).toHaveBeenCalledOnce();
    const [, listener] = screen.subscribe.mock.calls[0]!;

    unmount();
    expect(screen.unsubscribe).toHaveBeenCalledWith("change", listener);
  });
});
