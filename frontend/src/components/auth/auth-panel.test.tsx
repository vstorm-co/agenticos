import { readFileSync } from "node:fs";
import { join } from "node:path";

import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { AuthPanel, BEATS } from "./auth-panel";

const reduced = vi.hoisted(() => ({ value: false }));
vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => reduced.value }));

const art = messages.pages.auth.panelArt;

function beat(container: HTMLElement): string | null | undefined {
  return container.querySelector("[data-beat]")?.getAttribute("data-beat");
}

describe("AuthPanel", () => {
  afterEach(() => {
    reduced.value = false;
    vi.useRealTimers();
  });

  it("holds the finished scene, still, for somebody who asked for less motion", () => {
    reduced.value = true;
    vi.useFakeTimers();
    const { container } = render(<AuthPanel />);

    // Decoration only: the form beside it is the page's one task.
    expect(container.querySelector("aside")).toHaveAttribute("aria-hidden", "true");
    for (const line of [art.question, art.step, art.reply, art.approvalAction, art.approved]) {
      expect(screen.getByText(line)).toBeInTheDocument();
    }
    expect(screen.getByText("#support")).toBeInTheDocument();
    expect(screen.getByText(messages.pages.auth.panelTitle)).toBeInTheDocument();
    // The agent is live: the same ring its card wears in the console.
    expect(container.querySelector('[data-status-ring="live"]')).not.toBeNull();

    act(() => vi.advanceTimersByTime(BEATS.reduce((sum, ms) => sum + ms, 0)));
    expect(beat(container)).toBe(String(BEATS.length - 1));
  });

  it("plays the question, the check, the answer and the approval, then starts again", () => {
    vi.useFakeTimers();
    const { container } = render(<AuthPanel />);

    // Typed into the composer, nothing sent yet.
    expect(beat(container)).toBe("0");
    expect(screen.queryByText(art.approvalAction)).not.toBeInTheDocument();

    act(() => vi.advanceTimersByTime(BEATS[0]));
    expect(screen.getByText(art.question)).toBeInTheDocument();
    expect(container.querySelector('[data-step="done"]')).toBeNull();

    act(() => vi.advanceTimersByTime(BEATS[1]));
    expect(container.querySelector('[data-step="done"]')).not.toBeNull();

    // Each beat schedules the next once it has rendered, so time moves a beat at a time.
    act(() => vi.advanceTimersByTime(BEATS[2]));
    act(() => vi.advanceTimersByTime(BEATS[3]));
    expect(screen.getByText(art.approvalAction)).toBeInTheDocument();
    expect(container.querySelector("[data-approved]")).toBeNull();

    act(() => vi.advanceTimersByTime(BEATS[4]));
    expect(container.querySelector("[data-approved]")).not.toBeNull();

    act(() => vi.advanceTimersByTime(BEATS[5]));
    expect(beat(container)).toBe("0");
  });

  it("keeps the full brand table off the sign-in page (#955)", () => {
    // The panel's marks come from the small auth table; the 89-mark one would
    // put every brand on the sign-in page's critical path.
    const source = readFileSync(join(process.cwd(), "src/components/auth/auth-panel.tsx"), "utf8");

    expect(source).not.toMatch(/brand-icon|brand-glyphs\.generated/);
  });
});
