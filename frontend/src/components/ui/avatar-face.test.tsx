import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { AvatarFace } from "./avatar-face";
import styles from "./avatar-face.module.css";

const motion = vi.hoisted(() => ({ reduced: false }));
vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => motion.reduced }));

/**
 * The generated face itself: the landing's blob, seeded per entity.
 *
 * Inline SVG rather than an image, and that is the whole cost of animating one:
 * a document inside an `<img>` is isolated, so no stylesheet reaches the shapes
 * and a face rendered that way can only hold still.
 */
describe("AvatarFace", () => {
  const svg = (container: HTMLElement) => container.querySelector("svg");
  /** The figure, without the disc drawn behind it. */
  const figure = (container: HTMLElement) => container.querySelector("g.mo-root")!.innerHTML;
  const disc = (container: HTMLElement) => container.querySelector("circle");

  it("renders an idle face that only moves on hover", () => {
    const { container } = render(<AvatarFace seed="u-1" />);

    expect(container.querySelector(".mo-always")).toBeNull();
    expect(container.querySelector("g.mo-root")).not.toBeNull();
    expect(container.querySelector("img")).toBeNull();
  });

  it("is decorative", () => {
    // Every one of these is drawn beside the name it stands for. A `<title>`
    // would be those words read twice, and it would put them in the DOM as text
    // where a list that already renders the name suddenly holds it twice.
    const { container } = render(<AvatarFace seed="u-1" />);

    expect(svg(container)).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector("title")).toBeNull();
  });

  it("draws the same seed the same face", () => {
    const { container: a } = render(<AvatarFace seed="u-1" />);
    const { container: b } = render(<AvatarFace seed="u-1" />);

    expect(figure(a)).toBe(figure(b));
  });

  it("draws two seeds two faces", () => {
    const { container: a } = render(<AvatarFace seed="u-1" />);
    const { container: b } = render(<AvatarFace seed="u-2" />);

    expect(figure(a)).not.toBe(figure(b));
  });

  it("draws a chosen slot in that swatch's own colour token", () => {
    // The picker shows ten fills; picking one has to colour the blob with the
    // very token the swatch is painted with, or the picker promises one colour
    // and draws another.
    const { container } = render(<AvatarFace seed="u-1" colorSlot={6} />);
    const { container: other } = render(<AvatarFace seed="u-1" colorSlot={1} />);

    expect(container.querySelector("g.mo-root path")).toHaveStyle({ fill: "var(--avatar-6)" });
    expect(figure(container)).not.toBe(figure(other));
  });

  it("sits on a disc mixed from its colour into the surface, so dark themes get no white coin", () => {
    const { container } = render(<AvatarFace seed="u-1" colorSlot={3} />);

    expect(disc(container)?.getAttribute("style")).toContain(
      "color-mix(in oklab, var(--avatar-3) 30%, var(--color-card))",
    );
  });

  it("drops the disc for a bare portrait", () => {
    const { container } = render(<AvatarFace seed="u-1" background={false} />);

    expect(disc(container)).toBeNull();
  });

  it("moves on its own and looks up while it is thinking", () => {
    // A change of pose on a creature already moving, which is what makes it read
    // as thought rather than as the one thing on screen that moves.
    const { container } = render(<AvatarFace seed="u-1" thinking />);
    const { container: idle } = render(<AvatarFace seed="u-1" />);

    expect(svg(container)).toHaveClass("mo-always");
    expect(container.querySelector("g.mo-expr")).not.toBeNull();
    expect(idle.querySelector("g.mo-expr")).toBeNull();
  });

  it.each(["thinking", "reading", "writing", "working", "waiting", "retrying", "offline"] as const)(
    "moves on its own while its run is %s",
    (mood) => {
      const { container } = render(<AvatarFace seed="u-1" mood={mood} />);
      expect(svg(container)).toHaveClass("mo-always");
    },
  );

  it("smiles once its run is done, and holds still", () => {
    const eyes = (mood?: "done") =>
      render(<AvatarFace seed="u-1" mood={mood} />).container.querySelectorAll("path[stroke]");
    expect(eyes("done").length).toBe(eyes().length + 1);
    const { container } = render(<AvatarFace seed="u-1" mood="done" />);
    expect(svg(container)).not.toHaveClass("mo-always");
  });

  it("plays how it failed only where that was seen, not on an answer read back", () => {
    const { container, rerender } = render(<AvatarFace seed="u-1" mood="failed" />);
    expect(svg(container)).not.toHaveClass(styles.seen!);

    rerender(<AvatarFace seed="u-1" mood="working" />);
    rerender(<AvatarFace seed="u-1" mood="failed" />);
    expect(svg(container)).toHaveClass(styles.seen!);
  });

  it("closes its eyes and yawns over a spent budget, and sends for a signal offline", () => {
    const paths = (mood?: "asleep" | "offline") =>
      render(<AvatarFace seed="u-1" mood={mood} />).container.querySelectorAll("path").length;
    expect(paths("asleep")).toBe(paths() + 3);
    expect(paths("offline")).toBe(paths() + 3);
  });

  it("fills the circle it is put in", () => {
    const { container } = render(<AvatarFace seed="u-1" />);

    expect(svg(container)).toHaveClass("h-full", "w-full");
  });
});

describe("a living face", () => {
  afterEach(() => {
    motion.reduced = false;
    vi.restoreAllMocks();
  });

  const place = (svg: SVGSVGElement) =>
    vi.spyOn(svg, "getBoundingClientRect").mockReturnValue({
      left: 100,
      top: 100,
      width: 56,
      height: 56,
      right: 156,
      bottom: 156,
      x: 100,
      y: 100,
      toJSON: () => ({}),
    });

  it("looks toward the pointer, no further than its eyes can go", () => {
    const frames: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      frames.push(callback);
      return frames.length;
    });
    const { container } = render(<AvatarFace seed="u-1" alive />);
    const svg = container.querySelector("svg")!;
    place(svg);

    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });
    act(() => frames.shift()?.(0));
    expect(Number(svg.style.getPropertyValue("--gaze-x"))).toBeCloseTo(3.2);
    expect(Number(svg.style.getPropertyValue("--gaze-y"))).toBeCloseTo(0);

    fireEvent.pointerMove(window, { clientX: 128, clientY: 0 });
    act(() => frames.shift()?.(0));
    expect(Number(svg.style.getPropertyValue("--gaze-y"))).toBeLessThan(0);
    expect(Number(svg.style.getPropertyValue("--gaze-y"))).toBeGreaterThanOrEqual(-2.2);
  });

  it("hops when clicked, and holds still for reduced motion", () => {
    const animate = vi.fn();
    const original = Element.prototype.animate;
    Element.prototype.animate = animate;
    onTestFinished(() => {
      Element.prototype.animate = original;
    });
    const { container, rerender } = render(<AvatarFace seed="u-1" alive />);
    fireEvent.pointerDown(container.querySelector("svg")!);
    expect(animate).toHaveBeenCalledTimes(1);

    motion.reduced = true;
    rerender(<AvatarFace seed="u-1" alive />);
    fireEvent.pointerDown(container.querySelector("svg")!);
    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });
    expect(animate).toHaveBeenCalledTimes(1);
  });

  it("is only ever the face a screen is built around: a face in a list watches nothing", () => {
    const { container } = render(<AvatarFace seed="u-1" />);
    const svg = container.querySelector("svg")!;
    fireEvent.pointerMove(window, { clientX: 2000, clientY: 128 });
    expect(svg.style.getPropertyValue("--gaze-x")).toBe("");
    fireEvent.pointerDown(svg);
  });
});
