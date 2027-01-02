import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useMotionStore } from "@/stores/motion-store";

import {
  carryMessage,
  departMessage,
  glideComposer,
  glideRows,
  joinMessage,
  landMessage,
  launchMessage,
} from "./send-motion";

let now = 1000;
const cancel = vi.fn();

function box(top: number) {
  const element = document.createElement("div");
  element.getBoundingClientRect = () => ({ top }) as DOMRect;
  const animate = vi.fn((_frames: Keyframe[]) => ({ cancel }));
  Object.assign(element, { animate });
  return { element, animate };
}
/** Where a message or a composer was moved from, or null when it was left alone. */
function landed(text: string) {
  const row = box(0);
  const body = box(0);
  const stop = landMessage(text, row.element, body.element);
  return { row: row.animate.mock.calls.length, body: body.animate.mock.calls.length, stop };
}
function glided(top: number) {
  const { element, animate } = box(top);
  glideComposer(element);
  return animate.mock.calls[0]?.[0][0]?.transform ?? null;
}

beforeEach(() => {
  now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
});
afterEach(() => {
  vi.restoreAllMocks();
  cancel.mockClear();
  useMotionStore.setState({ motion: "system" });
});

it("settles the message just sent, once, and lets go of it on request", () => {
  launchMessage("Hi", null);
  expect(landed("Another").row).toBe(0);
  const first = landed("Hi");
  expect([first.row, first.body]).toEqual([1, 1]);
  first.stop?.();
  expect(cancel).toHaveBeenCalledTimes(2);
  expect(landed("Hi").row).toBe(0);
});

it("leaves the message still where the conversation is what moves it", () => {
  launchMessage("Hi", null);
  landed("Hi");
  carryMessage();
  expect(cancel).toHaveBeenCalledTimes(2);
  carryMessage();
  expect(cancel).toHaveBeenCalledTimes(2);
});

it("takes the composer to its new place from where it stood, once", () => {
  launchMessage("Hi", box(300).element);
  expect(glided(700)).toBe("translateY(-400px)");
  expect(glided(700)).toBeNull();
  // It stands at the foot already in a chat that has messages.
  launchMessage("Hi", box(700).element);
  expect(glided(700)).toBeNull();
  launchMessage("Hi", undefined);
  expect(glided(700)).toBeNull();
});

it("leaves everything where it is for an old send and for reduced motion", () => {
  launchMessage("Hi", box(300).element);
  now += 5000;
  expect(landed("Hi").row).toBe(0);
  expect(glided(700)).toBeNull();
  useMotionStore.setState({ motion: "reduce" });
  launchMessage("Hi", box(300).element);
  expect(landed("Hi").row).toBe(0);
  expect(glided(700)).toBeNull();
});

/** A waiting message at a place, and where one that joined was moved from. */
function bubble(left: number, top: number) {
  const { element, animate } = box(top);
  element.getBoundingClientRect = () => ({ left, top }) as DOMRect;
  return { element, from: () => animate.mock.calls[0]?.[0][0]?.transform ?? null };
}

it("moves a message sent from the queue on from where it waited", () => {
  departMessage("Use the EU numbers", bubble(500, 640).element);
  const other = bubble(0, 0);
  joinMessage("Another", other.element);
  expect(other.from()).toBeNull();
  const place = bubble(520, 600);
  joinMessage("Use the EU numbers", place.element);
  expect(place.from()).toBe("translate(-20px, 40px)");
  const again = bubble(520, 600);
  joinMessage("Use the EU numbers", again.element);
  expect(again.from()).toBeNull();

  departMessage("Late", bubble(500, 640).element);
  now += 5000;
  const late = bubble(520, 600);
  joinMessage("Late", late.element);
  expect(late.from()).toBeNull();
});

it("lands a queued message in the conversation as one just sent", () => {
  departMessage("Next one", bubble(500, 640).element);
  expect(landed("Next one").row).toBe(1);
  expect(landed("Next one").row).toBe(0);
});

it("slides the rows left behind to their new places", () => {
  const list = document.createElement("ol");
  const row = (id: string, top: number) => {
    const element = document.createElement("li");
    element.dataset.glide = id;
    Object.defineProperty(element, "offsetTop", { value: top });
    const animate = vi.fn((_frames: Keyframe[]) => undefined);
    Object.assign(element, { animate });
    list.append(element);
    return animate;
  };
  const moved = row("a", 0);
  const fresh = row("b", 60);
  expect([...glideRows(list, new Map([["a", 60]]))]).toEqual([
    ["a", 0],
    ["b", 60],
  ]);
  expect(moved.mock.calls[0]?.[0][0]?.transform).toBe("translateY(60px)");
  expect(fresh).not.toHaveBeenCalled();
  useMotionStore.setState({ motion: "reduce" });
  glideRows(list, new Map([["a", 60]]));
  expect(moved).toHaveBeenCalledTimes(1);
});
