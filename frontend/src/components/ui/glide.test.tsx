import { render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Glide } from "./glide";
import { useMotionStore } from "@/stores/motion-store";

/** Rows 40 px apart, in the order they stand in. */
function stack(this: HTMLElement): DOMRect {
  const rows = [...document.querySelectorAll("[data-glide]")];
  return { top: rows.indexOf(this) * 40 } as DOMRect;
}

const list = (ids: string[]) => (
  <Glide order={ids.join()}>
    {ids.map((id) => (
      <p key={id} data-glide={id}>
        {id}
      </p>
    ))}
  </Glide>
);

describe("Glide", () => {
  const animate = vi.fn<(this: HTMLElement, frames: Keyframe[]) => Animation>();
  beforeEach(() => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(stack);
    HTMLElement.prototype.animate = animate as unknown as HTMLElement["animate"];
  });
  afterEach(() => {
    vi.restoreAllMocks();
    animate.mockReset();
    useMotionStore.setState({ motion: "system" });
  });

  const moves = () =>
    animate.mock.calls.map(([frames], at) => [
      (animate.mock.contexts[at] as HTMLElement).dataset.glide,
      frames[0]!.transform,
    ]);

  it("carries each moved row from where it stood", () => {
    const { rerender } = render(list(["a", "b", "c"]));
    rerender(list(["c", "a", "b"]));
    expect(moves()).toEqual([
      ["c", "translateY(80px)"],
      ["a", "translateY(-40px)"],
      ["b", "translateY(-40px)"],
    ]);
  });

  it("leaves a new row, and a row that stayed, where they are", () => {
    const { rerender } = render(list(["a", "b"]));
    rerender(list(["a", "b", "c"]));
    expect(animate).not.toHaveBeenCalled();
  });

  it("does not move for a render that keeps the order, or for a reader who asked for less", () => {
    const { rerender } = render(list(["a", "b"]));
    rerender(list(["a", "b"]));
    useMotionStore.setState({ motion: "reduce" });
    rerender(list(["b", "a"]));
    expect(animate).not.toHaveBeenCalled();
  });
});
