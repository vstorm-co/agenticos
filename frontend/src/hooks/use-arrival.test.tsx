import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ARRIVAL_CHECK_MS,
  ARRIVAL_PAUSE_MS,
  type Arrival,
  type ArrivalState,
} from "@/stores/arrivals-store";

import { useArrival, useArrivalsOver } from "./use-arrival";

function Window({ name, state }: { name: Arrival; state: ArrivalState }) {
  return useArrival(name, state) ? <p>{name}</p> : null;
}
function Last() {
  return useArrivalsOver() ? <p>over</p> : null;
}
/** Every window that could open, with what each has to say. */
function Screen({
  children,
  ...states
}: Partial<Record<Arrival, ArrivalState>> & { children?: React.ReactNode }) {
  return (
    <>
      <Window name="install" state={states.install ?? "none"} />
      <Window name="architect" state={states.architect ?? "none"} />
      <Window name="whatsNew" state={states.whatsNew ?? "none"} />
      <Window name="setup" state={states.setup ?? "none"} />
      <Last />
      {children}
    </>
  );
}
const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const shown = () =>
  screen.queryAllByText(/setup|whatsNew|architect|install|over/).map((n) => n.textContent);

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("useArrival", () => {
  it("opens one at a time, in order, each after the last one closed", async () => {
    const all = {
      setup: "ready",
      whatsNew: "ready",
      architect: "ready",
      install: "ready",
    } as const;
    const view = render(<Screen {...all} />);
    expect(shown()).toEqual([]);
    await wait(ARRIVAL_PAUSE_MS);
    expect(shown()).toEqual(["setup"]);
    view.rerender(<Screen {...all} setup="none" />);
    expect(shown()).toEqual([]);
    await wait(ARRIVAL_PAUSE_MS);
    expect(shown()).toEqual(["whatsNew"]);
    view.rerender(<Screen architect="ready" install="ready" />);
    await wait(ARRIVAL_PAUSE_MS);
    expect(shown()).toEqual(["architect", "over"]);
  });

  it("holds the later ones while an earlier one is still finding out, but not for ever", async () => {
    render(<Screen setup="checking" whatsNew="ready" />);
    await wait(ARRIVAL_CHECK_MS - 1);
    expect(shown()).toEqual([]);
    await wait(ARRIVAL_PAUSE_MS + 1);
    expect(shown()).toEqual(["whatsNew"]);
  });

  it("does not take the screen from one that is open", async () => {
    const view = render(<Screen whatsNew="ready" />);
    await wait(ARRIVAL_PAUSE_MS);
    view.rerender(<Screen whatsNew="ready" setup="ready" />);
    await wait(ARRIVAL_PAUSE_MS);
    expect(shown()).toEqual(["whatsNew"]);
  });

  it("stays open while it checks again, until it has nothing left to say", async () => {
    const view = render(<Screen setup="ready" />);
    await wait(ARRIVAL_PAUSE_MS);
    view.rerender(<Screen setup="checking" />);
    await wait(ARRIVAL_CHECK_MS * 2);
    expect(shown()).toEqual(["setup"]);
    view.rerender(<Screen />);
    expect(shown()).toEqual([]);
  });

  it("waits for a dialog somebody opened to close", async () => {
    const view = render(<Screen whatsNew="ready">{<div role="dialog" />}</Screen>);
    await wait(ARRIVAL_PAUSE_MS * 2);
    expect(shown()).toEqual([]);
    view.rerender(<Screen whatsNew="ready" />);
    await wait(0);
    expect(shown()).toEqual(["whatsNew"]);
  });

  it("says it is over once there is nothing to open", async () => {
    render(<Screen />);
    expect(shown()).toEqual([]);
    await wait(ARRIVAL_PAUSE_MS);
    expect(shown()).toEqual(["over"]);
  });
});
