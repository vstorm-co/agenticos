import { act, fireEvent, screen } from "@testing-library/react";
import { vi } from "vitest";

interface Said {
  size?: number;
  color?: string;
  /** Where the chosen element is drawn, from the top of the frame. */
  top?: number;
  boxes?: [number, number, number, number, number][];
}

/**
 * Stands in for the page inside `HtmlEditor`, which jsdom never runs: opens the
 * private channel the way the bridge does and says what was pressed.
 */
export function connectHtmlFrame(height = 600) {
  const { port1, port2 } = new MessageChannel();
  const sent = vi.spyOn(port1, "postMessage");
  const frame = () => screen.getByTitle<HTMLIFrameElement>("Preview");
  // jsdom lays nothing out, and tools stand only beside what is in view.
  Object.defineProperty(frame(), "clientHeight", { configurable: true, value: height });
  const channel = () => frame().srcdoc.match(/data-channel="([^"]+)"/)?.[1];
  const connect = (data: string | undefined = channel(), origin = "null") =>
    fireEvent(
      window,
      new MessageEvent("message", {
        source: frame().contentWindow,
        origin,
        data,
        ports: [port1],
      }),
    );
  const say = (data: unknown) =>
    act(() => port1.onmessage?.(new MessageEvent("message", { data })));
  const pick = (
    selected: number | null,
    { size = 16, color = "rgb(18, 52, 86)", top = 30, boxes }: Said = {},
  ) =>
    say({
      selected,
      size,
      color,
      boxes: boxes ?? (selected === null ? [] : [[selected, 20, top, 200, 24]]),
    });
  return { connect, say, pick, sent, close: () => port2.close() };
}
