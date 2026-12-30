import { expect, it, vi } from "vitest";

import { flashMessage } from "./flash-message";

it("lights the message up for a moment, and does nothing for one not on screen", () => {
  vi.useFakeTimers();
  document.body.innerHTML = '<div data-message-id="m-1"></div>';
  const row = document.body.firstElementChild!;
  flashMessage("gone");
  expect(row).not.toHaveAttribute("data-flashed");
  flashMessage("m-1");
  expect(row).toHaveAttribute("data-flashed");
  vi.runAllTimers();
  expect(row).not.toHaveAttribute("data-flashed");
  vi.useRealTimers();
});
