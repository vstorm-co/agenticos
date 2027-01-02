import { act, fireEvent, render, screen } from "@testing-library/react";
import { createPortal } from "react-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { LONG_PRESS_MS } from "./use-message-touch";
import { useRowPress } from "./use-row-press";

vi.mock("@/lib/mobile/haptics", () => ({ haptic: vi.fn() }));

const openMenu = vi.fn();
const openRow = vi.fn();
const choose = vi.fn();

function Row() {
  return (
    <div {...useRowPress(openMenu)}>
      <button onClick={openRow}>Row</button>
      <button aria-haspopup="menu">Options</button>
      {createPortal(<button onClick={choose}>Rename</button>, document.body)}
    </div>
  );
}

function hold(name: string) {
  const target = screen.getByRole("button", { name });
  fireEvent.touchStart(target, { touches: [{ clientX: 5, clientY: 5 }] });
  act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
  fireEvent.touchEnd(target);
  fireEvent.click(target);
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  render(<Row />);
});
afterEach(() => vi.useRealTimers());

it("opens the menu on a hold, and not the row with it", () => {
  hold("Row");
  expect(openMenu).toHaveBeenCalledOnce();
  expect(openRow).not.toHaveBeenCalled();

  // The next tap is a tap again.
  fireEvent.click(screen.getByRole("button", { name: "Row" }));
  expect(openRow).toHaveBeenCalledOnce();
});

it("takes the first choice after a hold that ended without a click", () => {
  const row = screen.getByRole("button", { name: "Row" });
  fireEvent.touchStart(row, { touches: [{ clientX: 5, clientY: 5 }] });
  act(() => vi.advanceTimersByTime(LONG_PRESS_MS));
  hold("Rename");
  expect(choose).toHaveBeenCalledOnce();
  expect(openMenu).toHaveBeenCalledOnce();
});

it("leaves the menu's own button to open it", () => {
  hold("Options");
  expect(openMenu).not.toHaveBeenCalled();
});
