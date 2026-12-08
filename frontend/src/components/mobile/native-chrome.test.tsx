import { render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import * as chrome from "@/lib/mobile/chrome";
import { NativeChrome } from "./native-chrome";

afterEach(() => vi.restoreAllMocks());

it("answers the status bar's tap until it unmounts", () => {
  const scroll = vi.spyOn(chrome, "scrollToTop").mockImplementation(() => {});
  const stop = vi.fn();
  vi.spyOn(chrome, "dismissKeyboardOnDrag").mockReturnValue(stop);
  const { unmount } = render(<NativeChrome />);

  window.dispatchEvent(new Event(chrome.SCROLL_TOP_EVENT));
  expect(scroll).toHaveBeenCalledTimes(1);

  unmount();
  window.dispatchEvent(new Event(chrome.SCROLL_TOP_EVENT));
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(stop).toHaveBeenCalled();
});
