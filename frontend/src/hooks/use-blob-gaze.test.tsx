import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useBlobGaze } from "./use-blob-gaze";

vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => false }));

function Face({ alive = true }: { alive?: boolean }) {
  const ref = useBlobGaze<HTMLDivElement>(alive);
  return <div ref={ref} data-testid="face" />;
}

describe("useBlobGaze", () => {
  let frames: FrameRequestCallback[];

  beforeEach(() => {
    frames = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      frames.push(callback);
      return frames.length;
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function face() {
    const { getByTestId, unmount } = render(<Face />);
    const element = getByTestId("face");
    vi.spyOn(element, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 100, y: 100, width: 56, height: 56 }),
    );
    return { element, unmount };
  }

  const gaze = (element: HTMLElement) => [
    element.style.getPropertyValue("--gaze-x"),
    element.style.getPropertyValue("--gaze-y"),
  ];

  it("looks straight ahead again once the pointer leaves the page", () => {
    const { element } = face();
    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });
    act(() => frames.shift()?.(0));
    expect(Number(element.style.getPropertyValue("--gaze-x"))).toBeCloseTo(3.2);

    fireEvent.pointerLeave(document.documentElement);
    expect(gaze(element)).toEqual(["0", "0"]);
  });

  it("does not move the eyes for a frame that lands after the pointer left", () => {
    const { element } = face();
    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });
    fireEvent.pointerLeave(document.documentElement);

    act(() => frames.shift()?.(0));
    expect(gaze(element)).toEqual(["0", "0"]);
  });

  it("watches nothing when the face is not alive", () => {
    const { getByTestId } = render(<Face alive={false} />);
    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });
    fireEvent.pointerLeave(document.documentElement);

    expect(frames).toEqual([]);
    expect(gaze(getByTestId("face"))).toEqual(["", ""]);
  });

  it("cancels the frame it asked for when the face goes away", () => {
    const cancel = vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
    const { unmount } = face();
    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });

    unmount();
    expect(cancel).toHaveBeenCalledWith(1);
  });
});
