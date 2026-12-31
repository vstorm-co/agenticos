import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { TurnRail, previewOf, type RailEntry } from "./turn-rail";

/**
 * The map of a conversation down the edge of it. Every assertion here is about
 * the one promise it makes: what it draws is the transcript, and clicking a
 * tick goes to the message it stands for.
 */
function entries(count: number): RailEntry[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `m-${i}`,
    preview: `question number ${i}`,
  }));
}

function rail(list: RailEntry[]) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TurnRail entries={list} />
    </NextIntlClientProvider>,
  );
}

describe("TurnRail", () => {
  it("draws one line per question, named by what was asked", () => {
    rail([...entries(3), { id: "m-3", author: "Ada", preview: "**Any news?**" }]);

    expect(screen.getAllByRole("button")).toHaveLength(4);
    expect(screen.getByRole("button", { name: "Go to: question number 1" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Go to: Ada: Any news?" })).toBeVisible();
  });

  it("stays out of sight until the pointer comes near", () => {
    rail(entries(3));
    const nav = screen.getByRole("navigation");
    vi.spyOn(nav, "getBoundingClientRect").mockReturnValue(new DOMRect(900, 300, 40, 100));
    expect(nav).toHaveClass("opacity-0");

    fireEvent.pointerMove(window, { clientX: 850, clientY: 350 });
    expect(nav).not.toHaveClass("opacity-0");
    fireEvent.pointerMove(window, { clientX: 400, clientY: 350 });
    expect(nav).toHaveClass("opacity-0");
  });

  it("stays away from a conversation too short to need a map", () => {
    const { container } = rail(entries(2));

    expect(container).toBeEmptyDOMElement();
  });

  it("scrolls the message it stands for into view", async () => {
    const anchor = document.createElement("div");
    anchor.setAttribute("data-message-id", "m-2");
    const scrollIntoView = vi.fn();
    anchor.scrollIntoView = scrollIntoView;
    document.body.append(anchor);
    rail(entries(6));

    await userEvent.click(screen.getAllByRole("button")[2]!);

    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "center" });
    anchor.remove();
  });

  it("lights the question on screen, and the one before once a question scrolls below", () => {
    let report: (records: Partial<IntersectionObserverEntry>[]) => void = () => {};
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(callback: typeof report) {
          report = callback;
        }
        observe() {}
        disconnect() {}
      },
    );
    const anchors = entries(4).map(({ id }) => {
      const anchor = document.createElement("div");
      anchor.setAttribute("data-message-id", id);
      document.body.append(anchor);
      return anchor;
    });
    rail(entries(4));
    const lit = () =>
      screen.getAllByRole("button").findIndex((line) => line.getAttribute("aria-current"));
    expect(lit()).toBe(3);

    act(() => report([{ target: anchors[2]!, isIntersecting: true }]));
    expect(lit()).toBe(2);
    const bounds = { bottom: 400 } as DOMRect;
    const left = (top: number) => ({
      target: anchors[2]!,
      isIntersecting: false,
      rootBounds: bounds,
      boundingClientRect: { top } as DOMRect,
    });
    // Gone upwards, its answer is what is being read.
    act(() => report([left(-20)]));
    expect(lit()).toBe(2);
    act(() => report([left(500), { target: document.body, isIntersecting: true }]));
    expect(lit()).toBe(1);
    anchors.forEach((anchor) => anchor.remove());
    vi.unstubAllGlobals();
  });
});

/**
 * The card is a label for a message, not a second place to read it - so what it
 * shows is the message flattened, with the markdown taken out rather than
 * rendered.
 */
describe("previewOf", () => {
  it("takes the emphasis markers out rather than showing them", () => {
    expect(previewOf("I am running on **AgenticOS**, configured by a _spec_.")).toBe(
      "I am running on AgenticOS, configured by a spec.",
    );
  });

  it("keeps a link's words and drops its address", () => {
    expect(previewOf("See [the docs](https://example.test/a/b) for more.")).toBe(
      "See the docs for more.",
    );
  });

  it("drops a code block whole, because its first line says nothing", () => {
    expect(previewOf("Here it is:\n```py\nprint(1)\n```\nand that is all.")).toBe(
      "Here it is: and that is all.",
    );
  });

  it("flattens a list into the one line the card has room for", () => {
    expect(previewOf("What I can do:\n\n* search\n* answer\n* summarise")).toBe(
      "What I can do: search answer summarise",
    );
  });

  it("leaves ordinary prose alone", () => {
    expect(previewOf("  Warsaw was rebuilt after the war.  ")).toBe(
      "Warsaw was rebuilt after the war.",
    );
  });
});
