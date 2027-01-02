import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BlobbyFace } from "./blobby-face";

const face = { seed: "pebble", colorSlot: 10 };

describe("BlobbyFace", () => {
  it("draws the agents' blob in its colour, in each expression it can wear", () => {
    for (const expression of [
      "idle",
      "happy",
      "love",
      "sleepy",
      "thinking",
      "surprised",
    ] as const) {
      const { container, unmount } = render(
        <BlobbyFace face={face} expression={expression} gaze={null} size={112} />,
      );
      expect(container.querySelector("path")?.style.fill).toBe("var(--avatar-10)");
      unmount();
    }
  });

  it("looks where the shell says the cursor is, not at the page's own pointer", () => {
    const { container, rerender } = render(
      <BlobbyFace face={face} expression="idle" gaze={{ x: 900, y: 0 }} size={112} />,
    );
    const drawn = container.querySelector("svg")!;
    expect(Number(drawn.style.getPropertyValue("--gaze-x"))).toBeGreaterThan(0);
    rerender(<BlobbyFace face={face} expression="idle" gaze={null} size={112} />);
    expect(Number(drawn.style.getPropertyValue("--gaze-x"))).toBe(0);
  });
});
