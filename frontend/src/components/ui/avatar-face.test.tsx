import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AvatarFace } from "./avatar-face";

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

  it("fills the circle it is put in", () => {
    const { container } = render(<AvatarFace seed="u-1" />);

    expect(svg(container)).toHaveClass("h-full", "w-full");
  });
});
