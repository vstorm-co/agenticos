import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PresenceBadge } from "./presence-badge";

function dotOf(container: HTMLElement): Element | null {
  return container.querySelector("[data-presence] > span[aria-hidden]");
}

describe("PresenceBadge", () => {
  it("marks nothing on an idle agent and says nothing for it", () => {
    const { container } = render(
      <PresenceBadge state="idle" label="Idle">
        <span>face</span>
      </PresenceBadge>,
    );
    expect(dotOf(container)).toBeNull();
    expect(screen.queryByText("Idle")).toBeNull();
  });

  it("puts a still dot in each state's colour on the face's corner", () => {
    for (const [state, colour] of [
      ["thinking", "bg-success"],
      ["working", "bg-success"],
      ["waiting", "bg-warning"],
      ["stopped", "bg-destructive"],
      ["done", "bg-foreground"],
    ] as const) {
      const { container, unmount } = render(
        <PresenceBadge state={state} label={state}>
          <span>face</span>
        </PresenceBadge>,
      );
      const dot = dotOf(container);
      expect(dot).toHaveClass(colour);
      expect(dot?.className).not.toMatch(/animate|spin|pulse/);
      expect(screen.getByText(state)).toHaveClass("sr-only");
      unmount();
    }
  });
});
