import { render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useMotionStore } from "@/stores/motion-store";
import { useNavMarker } from "./use-nav-marker";

const trips: { onfinish: (() => void) | null; cancel: () => void }[] = [];
const animate = vi.fn(() => {
  const trip = { onfinish: null, cancel: vi.fn() };
  trips.push(trip);
  return trip;
});

function Column({ at }: { at: string | null }) {
  const nav = useRef<HTMLElement>(null);
  useNavMarker(nav, at ?? "/");
  return (
    <nav ref={nav}>
      {["/chat", "/rooms"].map((href) => (
        <a key={href} href={href} aria-current={at === href ? "page" : undefined}>
          {href}
        </a>
      ))}
    </nav>
  );
}

const marker = (container: HTMLElement) => container.querySelector(".bg-nav-active");

beforeEach(() => {
  trips.length = 0;
  animate.mockClear();
  HTMLElement.prototype.animate = animate as never;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement,
  ) {
    const top = this.getAttribute("href") === "/rooms" ? 40 : 0;
    return { top, left: 0, width: 200, height: 32 } as DOMRect;
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  Reflect.deleteProperty(HTMLElement.prototype, "animate");
  useMotionStore.setState({ motion: "system" });
});

it("carries the fill to the row that was opened, and leaves once it arrives", () => {
  const { container, rerender } = render(<Column at="/chat" />);
  expect(animate).not.toHaveBeenCalled();
  rerender(<Column at="/rooms" />);
  expect(marker(container)).toBeInTheDocument();
  expect(animate.mock.calls[0]).toEqual([
    [expect.objectContaining({ transform: "translate(0px, -40px)" }), expect.anything()],
    expect.anything(),
  ]);
  trips[0]!.onfinish?.();
  expect(marker(container)).toBeNull();
});

it("drops a trip that another click overtakes", () => {
  const { container, rerender } = render(<Column at="/chat" />);
  rerender(<Column at="/rooms" />);
  rerender(<Column at={null} />);
  expect(trips[0]!.cancel).toHaveBeenCalled();
  expect(marker(container)).toBeNull();
});

it("does not travel for somebody who asked for less motion", () => {
  useMotionStore.setState({ motion: "reduce" });
  const { rerender } = render(<Column at="/chat" />);
  rerender(<Column at="/rooms" />);
  expect(animate).not.toHaveBeenCalled();
});
