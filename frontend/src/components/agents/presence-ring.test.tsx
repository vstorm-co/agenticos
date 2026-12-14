import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PresenceRing } from "./presence-ring";

function ring(state: Parameters<typeof PresenceRing>[0]["state"], draft = false) {
  const { container } = render(
    <PresenceRing state={state} label={`state ${state}`} color="#c7b8ff" draft={draft}>
      <span>face</span>
    </PresenceRing>,
  );
  return container.firstElementChild as HTMLElement;
}

describe("PresenceRing", () => {
  it("turns an arc of the agent's own colour while it works", () => {
    const face = ring("working");
    const arc = face.querySelector(".presence-arc") as HTMLElement;
    expect(arc).toHaveStyle({ color: "#c7b8ff" });
    expect(face).toHaveAttribute("data-presence", "working");
    expect(screen.getByText("state working")).toHaveClass("sr-only");
  });

  it("breathes amber while it waits, and ticks a finished answer", () => {
    expect(ring("waiting").querySelector(".presence-wait")).not.toBeNull();
    const done = ring("done");
    expect(done.querySelector(".presence-arc")).toBeNull();
    expect(done.querySelector(".bg-success")).not.toBeNull();
  });

  it("leaves an idle agent bare, still saying its state, and greys a draft", () => {
    const idle = ring("idle");
    expect(idle.querySelector(".presence-arc, .presence-wait, .bg-success")).toBeNull();
    expect(screen.getByText("state idle")).toBeInTheDocument();
    expect(ring("idle", true)).toHaveAttribute("data-presence", "draft");
  });
});
