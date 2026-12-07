import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PresenceRing } from "./presence-ring";

describe("PresenceRing", () => {
  it("draws nothing round an idle agent and says nothing for it", () => {
    const { container } = render(
      <PresenceRing state="idle" label="Idle">
        <span>face</span>
      </PresenceRing>,
    );
    expect(container.querySelector("svg")).toBeNull();
    expect(screen.queryByText("Idle")).toBeNull();
  });

  it("turns an arc while the agent works, in the success colour", () => {
    const { container } = render(
      <PresenceRing state="working" label="Working">
        <span>face</span>
      </PresenceRing>,
    );
    const svg = container.querySelector("svg");
    expect(svg?.getAttribute("class")).toMatch(/spin/);
    expect(container.querySelector("circle")).toHaveClass("stroke-success");
    expect(screen.getByText("Working")).toHaveClass("sr-only");
  });

  it("holds a whole ring still while it waits or after it stopped", () => {
    for (const [state, stroke] of [
      ["waiting", "stroke-warning"],
      ["stopped", "stroke-destructive"],
    ] as const) {
      const { container, unmount } = render(
        <PresenceRing state={state} label={state}>
          <span>face</span>
        </PresenceRing>,
      );
      expect(container.querySelector("svg")?.getAttribute("class")).not.toMatch(/spin/);
      expect(container.querySelector("circle")).toHaveClass(stroke);
      unmount();
    }
  });

  it("marks an unopened answer with a dot instead of a ring", () => {
    const { container } = render(
      <PresenceRing state="done" label="Answer ready">
        <span>face</span>
      </PresenceRing>,
    );
    expect(container.querySelector("svg")).toBeNull();
    expect(container.querySelector(".bg-foreground")).not.toBeNull();
    expect(screen.getByText("Answer ready")).toBeInTheDocument();
  });
});
