import { useRef } from "react";
import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useMotionStore } from "@/stores/motion-store";
import { readingAnchor, useChatViewport } from "./use-chat-viewport";
import { useChatReadingStore } from "@/stores/chat-reading-store";
import type { ChatMessage } from "@/types";
import { QuestionTurnCard } from "@/components/chat/question-turn-card";

let resized: (() => void) | undefined;
const observe = vi.fn();
let bodyHeight = 1200;
let dockSize = 144;
let questionTop = 1260;
const old: ChatMessage = {
  id: "old",
  role: "assistant",
  content: "History",
  timestamp: new Date(),
};
const sent: ChatMessage = {
  id: "sent",
  clientMessageId: "sent",
  role: "user",
  content: "New question",
  timestamp: new Date(),
};
function Harness({
  mainChat = false,
  messages = [old],
  sentTurnId,
  conversationId = "c",
  mounted = true,
  onChoose,
  pending,
  anchorSent,
}: {
  mainChat?: boolean;
  messages?: ChatMessage[];
  sentTurnId?: string;
  anchorSent?: boolean;
  conversationId?: string | null;
  mounted?: boolean;
  onChoose?: () => void;
  pending?: boolean;
}) {
  const scroller = useRef<HTMLDivElement>(null),
    content = useRef<HTMLDivElement>(null),
    spacer = useRef<HTMLDivElement>(null),
    dock = useRef<HTMLDivElement>(null);
  const { bindScroller, behind, jumpToLatest, readFrom } = useChatViewport({
    conversationId,
    messages,
    sentTurnId,
    anchorSent,
    mainChat,
    empty: messages.length === 0,
    scroller,
    content,
    spacer,
    dock,
  });
  if (!mounted) return <div>Loading transcript</div>;
  return (
    <>
      <div ref={bindScroller} data-testid="scroll">
        <div ref={content} data-testid="content">
          <div data-message-id="old" data-chat-message-key="old">
            <button>History control</button>
          </div>
          {messages.some((message) => message.id === "sent") && (
            <div data-message-id="sent" data-chat-message-key="sent">
              New question
            </div>
          )}
          {pending !== undefined ? (
            pending && (
              <QuestionTurnCard
                calls={[]}
                interaction={{
                  id: "live-question",
                  messageId: "reply",
                  toolCallIds: [],
                  questions: [
                    { question: "Which format?", options: [{ label: "Short" }], allowCustom: true },
                  ],
                  submitting: false,
                  disabled: false,
                  onAnswer: onChoose ?? (() => {}),
                }}
              />
            )
          ) : (
            <div data-question-pending data-chat-anchor="question">
              <div role="group" tabIndex={-1}>
                Question
                <button onClick={onChoose}>Short</button>
              </div>
            </div>
          )}
          <div ref={spacer} data-testid="space" />
        </div>
      </div>
      <div ref={dock} data-testid="dock">
        <input aria-label="Composer" />
      </div>
      <button data-testid="latest" data-behind={behind} onClick={jumpToLatest}>
        Latest
      </button>
      <button
        data-testid="from-old"
        onClick={() => readFrom(document.querySelector<HTMLElement>('[data-message-id="old"]')!)}
      />
    </>
  );
}
/** Put the question in view by a native scroll gesture, without a product Reveal command. */
function readQuestion(view: ReturnType<typeof render>) {
  const card = view.container.querySelector<HTMLElement>("[data-question-pending]");
  if (!card) return;
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = questionTop - 24;
  fireEvent.wheel(scrolling, { deltaY: -1 });
  fireEvent.scroll(scrolling);
  card.querySelector<HTMLElement>('[role="group"]')?.focus({ preventScroll: true });
}

it("keeps the collapsed preview visible when a long partial answer shrinks", () => {
  bodyHeight = 3200;
  const view = render(<Harness />);
  const scroller = view.getByTestId("scroll");
  const button = document.createElement("button");
  button.setAttribute("data-partial-toggle", "");
  button.setAttribute("aria-expanded", "true");
  view.getByTestId("content").prepend(button);
  button.getBoundingClientRect = () =>
    new DOMRect(0, bodyHeight - 80 - scroller.scrollTop, 100, 30);
  const before = button.getBoundingClientRect().top;
  fireEvent.click(button);
  bodyHeight = 1200;
  button.setAttribute("aria-expanded", "false");
  act(() => resized?.());
  expect(button.getBoundingClientRect().top).toBe(before);
  expect(view.getByTestId("space").style.height).toBe("0px");
});

it("keeps the dock on the transcript rail when the scrollbar takes up space", () => {
  const view = render(<Harness />);
  const scroller = view.getByTestId("scroll");
  const dock = view.getByTestId("dock");
  Object.defineProperties(scroller, {
    offsetWidth: { configurable: true, value: 800 },
    clientWidth: { configurable: true, value: 784 },
  });

  act(() => resized?.());

  expect(dock.style.getPropertyValue("--chat-scroll-gutter")).toBe("8px");
  expect(observe).toHaveBeenCalledWith(scroller, { box: "border-box" });
  expect(scroller.style.getPropertyValue("--chat-dock-height")).toBe("144px");
  dockSize = 185;
  act(() => resized?.());
  expect(scroller.style.getPropertyValue("--chat-dock-height")).toBe("185px");
  expect(scroller.style.paddingBottom).toBe("185px");
});

beforeEach(() => {
  // Where the conversation ends up; how it travels there has tests of its own.
  useMotionStore.setState({ motion: "reduce" });
  observe.mockClear();
  bodyHeight = 1200;
  dockSize = 144;
  questionTop = 1260;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe = observe;
      disconnect() {}
    },
  );
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    return this.dataset.testid === "scroll" ? 600 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    return this.dataset.testid === "dock" ? dockSize : Number.parseFloat(this.style.height) || 0;
  });
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function (
    this: HTMLElement,
  ) {
    return (
      bodyHeight +
      (Number.parseFloat(this.style.paddingBottom) || 0) +
      (Number.parseFloat(
        document.querySelector<HTMLElement>('[data-testid="space"]')?.style.height ?? "0",
      ) || 0)
    );
  });
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement,
  ) {
    const top = document.querySelector<HTMLElement>('[data-testid="scroll"]')?.scrollTop ?? 0;
    if (this.dataset.testid === "content")
      return new DOMRect(
        0,
        -top,
        600,
        bodyHeight +
          (Number.parseFloat(
            document.querySelector<HTMLElement>('[data-testid="space"]')?.style.height ?? "0",
          ) || 0),
      );
    if (this.dataset.messageId === "old") return new DOMRect(0, -top, 600, 600);
    if (this.dataset.messageId === "sent") return new DOMRect(0, 1200 - top, 600, 60);
    if (this.dataset.chatAnchor)
      return new DOMRect(0, questionTop - top, 600, Math.max(0, bodyHeight - questionTop));
    return new DOMRect(0, 0, 600, 600);
  });
});
afterEach(() => {
  useMotionStore.setState({ motion: "system" });
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("follows growth at the bottom using one resize policy, including dock changes", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.scrollTop).toBe(744);
  bodyHeight += 200;
  dockSize += 40;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(984);
  expect(scrolling.style.paddingBottom).toBe("184px");
});
it("starts the reader at a line above what they see, and stays there as the room grows", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.scrollTop).toBe(744);
  fireEvent.click(view.getByTestId("from-old"));
  expect(scrolling.scrollTop).toBeLessThanOrEqual(0);
  const reading = scrolling.scrollTop;
  bodyHeight += 200;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(reading);
  // The line is in view now, so asking again moves nothing.
  fireEvent.click(view.getByTestId("from-old"));
  expect(scrolling.scrollTop).toBe(reading);
});
it("keeps the transcript still behind the floating editor until an explicit jump", () => {
  const view = render(<Harness mainChat />);
  const scrolling = view.getByTestId("scroll");
  const rest = scrolling.scrollTop;
  scrolling.setAttribute("data-keyboard-underlay", "");
  dockSize += 6;
  Object.defineProperty(scrolling, "clientHeight", { value: 300 });
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(rest);
  expect(view.getByTestId("latest")).toHaveAttribute("data-behind", "false");
  bodyHeight += 50;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(rest);
  expect(view.getByTestId("latest")).toHaveAttribute("data-behind", "true");
  fireEvent.click(view.getByTestId("latest"));
  expect(scrolling.scrollTop).toBe(rest + 356);
  expect(view.getByTestId("latest")).toHaveAttribute("data-behind", "false");
});

it("does not move a reader when a question appears, changes step or submits", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.wheel(scrolling, { deltaY: -10 });
  fireEvent.scroll(scrolling);
  for (const height of [1500, 1600, 1300]) {
    bodyHeight = height;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(200);
  }
});
it("keeps an explicitly sent message anchored through question and receipt resizing", () => {
  const view = render(<Harness />);
  bodyHeight = 1300;
  view.rerender(<Harness messages={[old, sent]} sentTurnId="sent" />);
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.scrollTop).toBe(1176);
  for (const height of [1540, 1500, 1380]) {
    bodyHeight = height;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(1176);
  }
});
it("does not follow incoming content after the reader opens a historical disclosure", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.pointerDown(view.getByText("History control"));
  fireEvent.click(view.getByText("History control"));
  bodyHeight += 400;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
});
it("allows a reader to focus a question without native focus scrolling", () => {
  const focus = vi.spyOn(HTMLElement.prototype, "focus");
  const view = render(<Harness messages={[old, sent]} />);
  readQuestion(view);
  expect(view.getByTestId("scroll").scrollTop).toBe(1236);
  expect(focus).toHaveBeenCalledWith({ preventScroll: true });
});

it("starts an empty chat at its welcome and follows after the first message", () => {
  const view = render(<Harness messages={[]} />);
  expect(view.getByTestId("scroll").scrollTop).toBe(0);
  view.rerender(<Harness messages={[old]} />);
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(744);
});
it("brings a room's sent message to the newest, with no space left under it (#3902)", () => {
  const view = render(<Harness anchorSent={false} />);
  const scrolling = view.getByTestId("scroll");
  const space = view.getByTestId("space");
  // Reading back up when the message goes.
  fireEvent.wheel(scrolling, { deltaY: -200 });
  scrolling.scrollTop = 300;
  fireEvent.scroll(scrolling);

  bodyHeight = 1300;
  view.rerender(<Harness messages={[old, sent]} sentTurnId="sent" anchorSent={false} />);
  expect(space.style.height).toBe("0px");
  expect(scrolling.scrollTop).toBe(scrolling.scrollHeight - scrolling.clientHeight);

  // An agent's answer under it is followed at the bottom, as a person's is.
  bodyHeight = 1500;
  act(() => resized?.());
  expect(space.style.height).toBe("0px");
  expect(scrolling.scrollTop).toBe(scrolling.scrollHeight - scrolling.clientHeight);
});
it("opens a room at its newest message, not at a sent one it remembers", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" anchorSent={false} />);
  expect(view.getByTestId("space").style.height).toBe("0px");
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.scrollTop).toBe(scrolling.scrollHeight - scrolling.clientHeight);
});
it("keeps the sent turn reachable while reading history through save and resize", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" conversationId={null} />);
  const scrolling = view.getByTestId("scroll");
  const space = view.getByTestId("space");
  expect(space.style.height).toBe("332px");
  fireEvent.scroll(scrolling);
  fireEvent.wheel(scrolling, { deltaY: -176 });
  scrolling.scrollTop = 1000;
  fireEvent.scroll(scrolling);
  view.rerender(<Harness messages={[old, sent]} sentTurnId="sent" conversationId="saved" />);
  expect(scrolling.scrollTop).toBe(1000);
  bodyHeight += 40;
  dockSize += 20;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1000);
  expect(space.style.height).toBe("272px");
  scrolling.scrollTop = scrolling.scrollHeight - scrolling.clientHeight;
  fireEvent.scroll(scrolling);
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1176);
  expect(space.style.height).toBe("272px");
  bodyHeight = 2000;
  act(() => resized?.());
  bodyHeight += 100;
  act(() => resized?.());
  expect(space.style.height).toBe("0px");
  expect(scrolling.scrollTop).toBe(scrolling.scrollHeight - scrolling.clientHeight);
});

it("uses up the spare space without pulling a reader out of history", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.scroll(scrolling);
  bodyHeight += 40;
  act(() => resized?.());
  expect(view.getByTestId("space").style.height).toBe("292px");
  bodyHeight += 500;
  act(() => resized?.());
  expect(view.getByTestId("space").style.height).toBe("0px");
  expect(scrolling.scrollTop).toBe(200);
});

it("keeps the anchor across first-save identity and hands following back when the answer fills the viewport", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" conversationId={null} />);
  expect(view.getByTestId("scroll").scrollTop).toBe(1176);
  view.rerender(<Harness messages={[old, sent]} sentTurnId="sent" conversationId="saved" />);
  expect(view.getByTestId("scroll").scrollTop).toBe(1176);
  bodyHeight = 2000;
  act(() => resized?.());
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(1544);
});
it.each(["ArrowUp", "PageUp", "Home", "Enter", " "])(
  "honors keyboard reading intent from %s",
  (key) => {
    const view = render(<Harness />);
    const scrolling = view.getByTestId("scroll");
    scrolling.scrollTop = 200;
    fireEvent.keyDown(view.getByText("History control"), { key });
    bodyHeight += 300;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(200);
  },
);
it("stays at the start of a long answer for whoever turned following off", () => {
  useChatReadingStore.getState().set({ followAnswers: false });
  bodyHeight = 1200;
  const view = render(<Harness />);
  view.rerender(<Harness messages={[old, sent]} sentTurnId="sent" />);
  const scroller = view.getByTestId("scroll");
  bodyHeight = 3200;
  act(() => resized?.());
  const start = scroller.scrollTop;
  bodyHeight = 4200;
  act(() => resized?.());
  expect(scroller.scrollTop).toBe(start);
  useChatReadingStore.getState().set({ followAnswers: true });
});

it("lets touch readers move up and resume following at the bottom", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  fireEvent.scroll(scrolling); // The programmatic initial position is not reader intent.
  fireEvent.touchStart(scrolling, { touches: [{ clientY: 100 }] });
  scrolling.scrollTop = 200;
  fireEvent.touchMove(scrolling, { touches: [{ clientY: 150 }] });
  fireEvent.scroll(scrolling);
  bodyHeight += 200;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
  scrolling.scrollTop = bodyHeight + 144 - 600;
  fireEvent.scroll(scrolling);
  bodyHeight += 200;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1144);
});
it("ignores aborted touches and non-scrolling keys without releasing following", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  fireEvent.touchStart(scrolling, { touches: [] });
  fireEvent.touchMove(scrolling, { touches: [] });
  fireEvent.touchStart(scrolling, { touches: [{ clientY: 150 }] });
  fireEvent.touchMove(scrolling, { touches: [{ clientY: 100 }] });
  fireEvent.wheel(scrolling, { deltaY: 10 });
  fireEvent.keyDown(scrolling, { key: "Tab" });
  fireEvent.keyDown(scrolling, { key: "Enter" });
  fireEvent.pointerDown(scrolling);
  fireEvent.pointerUp(window);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(844);
});
it("leaves a detached anchor alone and ignores a question that has already settled", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.wheel(scrolling, { deltaY: -1 });
  view.container.querySelector("[data-message-id]")?.remove();
  view.container.querySelector("[data-question-pending]")?.remove();
  act(() => resized?.());
  readQuestion(view);
  expect(scrolling.scrollTop).toBe(200);
});
it("releases an explicitly sent anchor whose message was removed", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" />);
  view.container.querySelector('[data-message-id="sent"]')?.remove();
  expect(() => act(() => resized?.())).not.toThrow();
});
it("does not require attached DOM while a transcript is still loading", () => {
  function Loading() {
    const absent = useRef<HTMLDivElement>(null);
    useChatViewport({
      conversationId: "loading",
      messages: [sent],
      sentTurnId: "sent",
      empty: false,
      scroller: absent,
      content: absent,
      spacer: absent,
      dock: absent,
    });
    return null;
  }
  expect(() => render(<Loading />)).not.toThrow();
});

it("tracks the visible message rather than an offscreen question when content is inserted below the reader", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.wheel(scrolling, { deltaY: -1 });
  questionTop += 300;
  bodyHeight += 300;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
});

it("restores the reading anchor when layout clamps scrolling before resize delivery", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.wheel(scrolling, { deltaY: -1 });
  bodyHeight -= 400;
  scrolling.scrollTop = 150;
  fireEvent.scroll(scrolling);
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
});
it("restores a locked reading anchor immediately when layout clamps the scrollbar", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.click(view.getByText("History control"));
  bodyHeight -= 400;
  scrolling.scrollTop = 150;
  fireEvent.scroll(scrolling);
  expect(scrolling.scrollTop).toBe(200);
  // Browsers can acknowledge the restored position more than once.
  fireEvent.scroll(scrolling);
  fireEvent.scroll(scrolling);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
});
it("allows Tab focus to scroll away from a locked reading anchor", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.click(view.getByText("History control"));
  fireEvent.keyDown(view.getByText("History control"), { key: "Tab" });
  scrolling.scrollTop = 250;
  fireEvent.scroll(scrolling);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(250);
});
it("anchors the question being answered when preceding work also remains visible", () => {
  questionTop = 400;
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  const earlier = view.container.querySelector<HTMLElement>('[data-message-id="old"]')!;
  Object.defineProperty(earlier, "getBoundingClientRect", {
    value: () => new DOMRect(0, 100 - scrolling.scrollTop, 600, 60),
  });
  scrolling.scrollTop = 0;
  fireEvent.wheel(scrolling, { deltaY: -1 });
  fireEvent.click(view.getByText("Short"));
  questionTop += 8;
  bodyHeight += 8;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(8);
});

it("treats a scrollbar move upward as reading and leaves unrelated pointer events alone", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  fireEvent.scroll(scrolling);
  scrolling.scrollTop = 200;
  fireEvent.scroll(scrolling);
  fireEvent.pointerDown(view.getByTestId("content"));
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
});
it("preserves the chosen anchor after focus scrolling and control activation", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.click(view.getByText("History control"));
  scrolling.scrollTop = 150;
  fireEvent.scroll(scrolling);
  expect(scrolling.scrollTop).toBe(150);
  fireEvent.click(view.getByText("History control"));
  expect(scrolling.scrollTop).toBe(200);
});
it("releases the reader lock for a real wheel gesture", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.click(view.getByText("History control"));
  fireEvent.wheel(scrolling, { deltaY: 20 });
  scrolling.scrollTop = 230;
  fireEvent.scroll(scrolling);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(230);
});

it("pauses following while a reader selects transcript text", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.pointerDown(view.container.querySelector('[data-message-id="old"]')!);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
});
it("goes on following after a press on plain text that selected nothing", async () => {
  const frame = () => act(() => new Promise<void>((done) => requestAnimationFrame(() => done())));
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  fireEvent.pointerDown(view.container.querySelector('[data-message-id="old"]')!);
  fireEvent.pointerUp(window);
  await frame();
  bodyHeight += 100;
  act(() => resized?.());
  fireEvent.pointerDown(view.getByText("History control"));
  fireEvent.pointerUp(window);
  await frame();
  const followed = scrolling.scrollTop;
  expect(followed).toBe(bodyHeight + dockSize - 600);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(followed);
});
it.each(["pointercancel", "touchmove"])(
  "does not follow again on an unrelated release after a touch pan (%s)",
  (method) => {
    const view = render(<Harness />);
    const scrolling = view.getByTestId("scroll");
    const text = view.container.querySelector('[data-message-id="old"]')!;
    fireEvent.touchStart(text, { touches: [{ clientY: 100 }] });
    fireEvent.pointerDown(text);
    if (method === "pointercancel") fireEvent.pointerCancel(window);
    fireEvent.touchMove(text, { touches: [{ clientY: 150 }] });
    scrolling.scrollTop = 200;
    fireEvent.scroll(scrolling);
    fireEvent.pointerUp(window);
    bodyHeight += 100;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(200);
  },
);
it("releases the lock when the margin beside the transcript is wheeled", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.style.overflowY = "auto";
  fireEvent.click(view.getByText("History control"));
  fireEvent.wheel(scrolling, { deltaY: -100 });
  scrolling.scrollTop = 300;
  fireEvent.scroll(scrolling);
  dockSize = 185;
  act(() => resized?.());
  expect(scrolling.style.paddingBottom).toBe("185px");
  expect(scrolling.scrollTop).toBe(300);
});
it("stays with a press that selected text", () => {
  vi.spyOn(window, "getSelection").mockReturnValue({ isCollapsed: false } as Selection);
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  const before = scrolling.scrollTop;
  fireEvent.pointerDown(view.container.querySelector('[data-message-id="old"]')!);
  fireEvent.pointerUp(window);
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(before);
});
it("keeps the reader's own scrolling while a streaming answer grows under it", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.wheel(scrolling, { deltaY: -100 });
  fireEvent.scroll(scrolling);
  bodyHeight += 40;
  fireEvent.wheel(scrolling, { deltaY: 100 });
  scrolling.scrollTop = 300;
  fireEvent.scroll(scrolling);
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(300);
});
it.each(["wheel", "touch", "End"])(
  "follows again on a downward %s already at the end",
  (method) => {
    const view = render(<Harness />);
    const scrolling = view.getByTestId("scroll");
    fireEvent.click(view.getByText("History control"));
    if (method === "wheel") fireEvent.wheel(scrolling, { deltaY: 80 });
    else if (method === "touch") {
      fireEvent.touchStart(scrolling, { touches: [{ clientY: 150 }] });
      fireEvent.touchMove(scrolling, { touches: [{ clientY: 100 }] });
    } else fireEvent.keyDown(scrolling, { key: method });
    bodyHeight += 100;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(bodyHeight + dockSize - 600);
  },
);
it("keeps following while a code block or a wide table is wheeled inside the answer", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  const code = document.createElement("pre");
  code.style.overflowY = "auto";
  view.container.querySelector('[data-message-id="old"]')!.append(code);
  code.scrollTop = 50;
  fireEvent.wheel(code, { deltaY: -20 });
  fireEvent.wheel(scrolling, { deltaX: 40, deltaY: -2 });
  bodyHeight += 100;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(bodyHeight + dockSize - 600);
});
it.each(["ArrowDown", "PageDown", "End"])(
  "allows intentional keyboard scroll with %s after using a question",
  (key) => {
    const view = render(<Harness />);
    const scrolling = view.getByTestId("scroll");
    scrolling.scrollTop = 200;
    fireEvent.click(view.getByText("History control"));
    fireEvent.keyDown(scrolling, { key });
    scrolling.scrollTop = 250;
    fireEvent.scroll(scrolling);
    bodyHeight += 100;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(250);
  },
);

it("opens another conversation at its history rather than reusing the previous sent anchor", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" conversationId="first" />);
  expect(view.getByTestId("scroll").scrollTop).toBe(1176);
  // Its question was answered long ago: nothing is on its way under it.
  view.rerender(<Harness messages={[sent, old]} sentTurnId="sent" conversationId="second" />);
  expect(view.getByTestId("scroll").scrollTop).toBe(844);
  bodyHeight = 1200;
  view.rerender(<Harness messages={[old]} sentTurnId="sent" conversationId="second" />);
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(744);
});

it.each(["wheel", "touch", "PageDown", "End", "scrollbar"])(
  "releases a sent-turn anchor for deliberate downward %s scrolling",
  (method) => {
    bodyHeight = 1300;
    const view = render(<Harness messages={[old, sent]} sentTurnId="sent" />);
    const scrolling = view.getByTestId("scroll");
    // The answer grew before the browser delivers the next ResizeObserver callback.
    bodyHeight = 2000;
    if (method === "wheel") fireEvent.wheel(scrolling, { deltaY: 80 });
    else if (method === "touch") {
      fireEvent.touchStart(scrolling, { touches: [{ clientY: 150 }] });
      fireEvent.touchMove(scrolling, { touches: [{ clientY: 100 }] });
    } else if (method === "scrollbar") fireEvent.pointerDown(scrolling);
    else fireEvent.keyDown(scrolling, { key: method });
    scrolling.scrollTop += 80;
    fireEvent.scroll(scrolling);
    const chosen = scrolling.scrollTop;
    bodyHeight += 100;
    act(() => resized?.());
    expect(scrolling.scrollTop).toBe(chosen);
  },
);

it("attaches the viewport when a suspended transcript mounts after the conversation", () => {
  const view = render(<Harness mounted={false} />);
  expect(view.queryByTestId("scroll")).toBeNull();
  view.rerender(<Harness />);
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.style.paddingBottom).toBe("144px");
  expect(scrolling.scrollTop).toBe(744);
  readQuestion(view);
  expect(scrolling.scrollTop).toBe(questionTop - 24);
  expect(view.getByRole("group")).toHaveFocus();
});

it("finishes a released pointer without a click and restores deferred dock measurements", () => {
  vi.useFakeTimers();
  try {
    const view = render(<Harness />);
    const scrolling = view.getByTestId("scroll");
    scrolling.scrollTop = 200;
    fireEvent.pointerDown(view.getByText("History control"));
    dockSize = 184;
    act(() => resized?.());
    expect(scrolling.style.paddingBottom).toBe("144px");
    fireEvent.pointerUp(window);
    act(() => vi.advanceTimersByTime(20));
    expect(scrolling.style.paddingBottom).toBe("184px");
    expect(scrolling.scrollTop).toBe(200);
  } finally {
    vi.useRealTimers();
  }
});

it("cancels a native pointer gesture without leaving the viewport frozen", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  scrolling.scrollTop = 200;
  fireEvent.scroll(scrolling);
  fireEvent.pointerDown(view.getByText("Short"));
  fireEvent.pointerCancel(window);
  expect(scrolling.scrollTop).toBe(200);
  dockSize = 180;
  act(() => resized?.());
  expect(scrolling.style.paddingBottom).toBe("180px");
});

it.each(["unmount", "conversation"])(
  "cancels the pending pointer release frame on %s",
  (change) => {
    vi.useFakeTimers();
    try {
      const cancel = vi.spyOn(window, "cancelAnimationFrame");
      const view = render(<Harness />);
      const scrolling = view.getByTestId("scroll");
      scrolling.scrollTop = 200;
      fireEvent.pointerDown(view.getByText("History control"));
      fireEvent.pointerUp(window);
      if (change === "unmount") view.unmount();
      else view.rerender(<Harness conversationId="other" />);
      expect(cancel).toHaveBeenCalled();
      const top = scrolling.scrollTop;
      act(() => vi.advanceTimersByTime(20));
      expect(scrolling.scrollTop).toBe(top);
    } finally {
      vi.useRealTimers();
    }
  },
);

it("does not jump to the bottom when a live question card first appears", () => {
  questionTop = 1200;
  const view = render(<Harness pending={false} />);
  const scrolling = view.getByTestId("scroll");
  const editor = view.getByRole("textbox", { name: "Composer" });
  editor.focus();
  expect(scrolling.scrollTop).toBe(744);
  bodyHeight += 550;
  view.rerender(<Harness pending />);
  expect(view.getByRole("group", { name: "Question from the assistant" })).toBeInTheDocument();
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(744);
  expect(editor).toHaveFocus();
  bodyHeight += 100;
  view.rerender(<Harness pending messages={[{ ...old, runWaitingFor: "answer" }]} />);
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(744);
  readQuestion(view);
  expect(scrolling.scrollTop).toBe(questionTop - 24);
  expect(view.getByRole("group", { name: "Question from the assistant" })).toHaveFocus();
});

it("keeps the sent turn stable when a large question exhausts its reserved space", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[old, sent]} sentTurnId="sent" pending={false} />);
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.scrollTop).toBe(1176);
  bodyHeight = 2000;
  view.rerender(<Harness messages={[old, sent]} sentTurnId="sent" pending />);
  act(() => resized?.());
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1176);
});

it("opens a saved pending question at the bottom and follows ordinary later content", () => {
  bodyHeight = 1800;
  const view = render(<Harness pending />);
  expect(view.getByTestId("scroll").scrollTop).toBe(1344);
  bodyHeight += 100;
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(1444);
});

it("preserves an intentional reader position when a real pending card is inserted", () => {
  const view = render(<Harness pending={false} />);
  const scrolling = view.getByTestId("scroll");
  fireEvent.wheel(scrolling, { deltaY: -10 });
  scrolling.scrollTop = 200;
  fireEvent.scroll(scrolling);
  bodyHeight += 550;
  view.rerender(<Harness pending />);
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(200);
  // Following can be resumed by deliberately scrolling back to the bottom.
  fireEvent.wheel(scrolling, { deltaY: 10 });
  scrolling.scrollTop = bodyHeight + dockSize - 600;
  fireEvent.scroll(scrolling);
  bodyHeight += 80;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(bodyHeight + dockSize - 600);
});

it("does not mistake initial HTTP transcript hydration for a live question arrival", () => {
  const view = render(<Harness pending={false} messages={[]} />);
  bodyHeight = 1800;
  view.rerender(<Harness pending messages={[old]} />);
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(1344);
});

it("says when the newest message is out of view, and goes back to it and follows", () => {
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  const latest = view.getByTestId("latest");
  expect(latest.dataset.behind).toBe("false");

  fireEvent.wheel(scrolling, { deltaY: -1 });
  scrolling.scrollTop = 0;
  fireEvent.scroll(scrolling);
  expect(latest.dataset.behind).toBe("true");

  fireEvent.click(latest);
  expect(scrolling.scrollTop).toBe(744);
  expect(latest.dataset.behind).toBe("false");

  bodyHeight = 1500;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1044);
});
it("keeps a reader's spacer when it would shrink by one rounded pixel, and shrinks it past that", () => {
  // At 150% scaling the browser snaps scrollTop to device pixels and rounds
  // scrollHeight, so one anchor asked for 204px, then 205px, then 204px - each
  // change resized the transcript and asked again, and the room shook (#3902).
  const view = render(<Harness />);
  const scrolling = view.getByTestId("scroll");
  const space = view.getByTestId("space");
  scrolling.scrollTop = 200;
  fireEvent.pointerDown(view.getByText("History control"));
  fireEvent.click(view.getByText("History control"));

  bodyHeight = 500;
  act(() => resized?.());
  expect(space.style.height).toBe("156px");

  bodyHeight = 501;
  act(() => resized?.());
  expect(space.style.height).toBe("156px");
  expect(scrolling.scrollTop).toBe(200);

  bodyHeight = 502;
  act(() => resized?.());
  expect(space.style.height).toBe("154px");
  expect(scrolling.scrollTop).toBe(200);
});

it("keeps a single animation for repeated phone resizes and stops on first touch", () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: !query.includes("reduced-motion") }));
  useMotionStore.setState({ motion: "system" });
  vi.useFakeTimers();
  try {
    const view = render(
      <Harness mainChat pending={false} messages={[{ ...old, isStreaming: true }]} />,
    );
    const scroll = view.getByTestId("scroll");
    bodyHeight += 600;
    act(() => resized?.());
    act(() => resized?.());
    expect(vi.getTimerCount()).toBe(1);
    act(() => vi.advanceTimersByTime(48));
    const top = scroll.scrollTop;
    expect(top).toBeGreaterThan(744);
    expect(top).toBeLessThan(1344);
    fireEvent.touchStart(scroll, { touches: [{ clientY: 100 }] });
    act(() => vi.advanceTimersByTime(300));
    expect(scroll.scrollTop).toBe(top);
  } finally {
    vi.useRealTimers();
  }
});

it("stops a pending animation when a scrollbar gesture moves the reader into history", () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: !query.includes("reduced-motion") }));
  useMotionStore.setState({ motion: "system" });
  vi.useFakeTimers();
  try {
    const view = render(
      <Harness mainChat pending={false} messages={[{ ...old, isStreaming: true }]} />,
    );
    const scroll = view.getByTestId("scroll");
    bodyHeight += 300;
    act(() => resized?.());
    fireEvent.pointerDown(scroll);
    scroll.scrollTop = 100;
    fireEvent.scroll(scroll);
    fireEvent.pointerUp(window);
    act(() => vi.advanceTimersByTime(150));
    expect(scroll.scrollTop).toBe(100);
  } finally {
    vi.useRealTimers();
  }
});

it("follows a growing phone answer until the reader scrolls away, then jumps back", () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: !query.includes("reduced-motion") }));
  useMotionStore.setState({ motion: "system" });
  vi.useFakeTimers();
  try {
    bodyHeight = 1300;
    const view = render(<Harness mainChat pending={false} />);
    const live = { ...old, id: "agent", isStreaming: true };
    view.rerender(
      <Harness mainChat pending={false} messages={[old, sent, live]} sentTurnId="sent" />,
    );
    const scroll = view.getByTestId("scroll");
    act(() => vi.advanceTimersByTime(1000));
    bodyHeight = 2000;
    act(() => resized?.());
    bodyHeight = 2300;
    act(() => resized?.());
    act(() => vi.advanceTimersByTime(65));
    expect(scroll.scrollTop).toBeGreaterThan(1176);
    expect(scroll.scrollTop).toBeLessThan(1844);
    fireEvent.wheel(scroll, { deltaY: -10 });
    const held = scroll.scrollTop;
    bodyHeight = 2600;
    act(() => resized?.());
    act(() => vi.advanceTimersByTime(300));
    expect(scroll.scrollTop).toBe(held);
    expect(view.getByTestId("latest")).toHaveAttribute("data-behind", "true");
    fireEvent.click(view.getByTestId("latest"));
    act(() => vi.advanceTimersByTime(260));
    expect(scroll.scrollTop).toBe(2144);
  } finally {
    vi.useRealTimers();
  }
});
it("keeps a reader's position on the phone after a deliberate scroll", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  try {
    bodyHeight = 1300;
    const view = render(<Harness mainChat />);
    view.rerender(<Harness mainChat messages={[old, sent]} sentTurnId="sent" />);
    const scroll = view.getByTestId("scroll");
    expect(scroll.scrollTop).toBe(1176);
    bodyHeight = 2000;
    act(() => resized?.());
    fireEvent.wheel(scroll, { deltaY: -8 });
    bodyHeight = 2300;
    act(() => resized?.());
    expect(scroll.scrollTop).toBe(1176);
  } finally {
    vi.unstubAllGlobals();
  }
});

it("finds the visible part of a long turn without measuring every older bubble", () => {
  const history = document.createElement("div");
  const measured = vi.fn();
  const row = (y: number, height: number) => {
    const node = document.createElement("div");
    node.getBoundingClientRect = () => {
      measured();
      return new DOMRect(0, y, 300, height);
    };
    return node;
  };
  for (let index = 0; index < 512; index++) {
    const old = row((index - 512) * 100, 100);
    old.dataset.messageId = String(index);
    history.append(old);
  }
  const answer = row(0, 900);
  answer.dataset.messageId = "answer";
  const intro = row(0, 150);
  intro.dataset.chatAnchor = "intro";
  const step = row(380, 330);
  step.dataset.chatAnchor = "tool";
  const conclusion = row(860, 40);
  conclusion.dataset.chatAnchor = "conclusion";
  answer.append(intro, step, conclusion);
  const collapsed = row(0, 0);
  collapsed.dataset.messageId = "hidden";
  history.append(answer, collapsed);
  expect(readingAnchor(history, 320, 820)).toEqual({ element: step, offset: 60 });
  expect(measured.mock.calls.length).toBeLessThan(16);
  expect(readingAnchor(history, 420, 820)).toEqual({ element: step, offset: -40 });
  expect(readingAnchor(history, 720, 820)).toEqual({ element: answer, offset: -720 });
  expect(readingAnchor(history, 990, 1200)).toBeNull();
});

it("carries a sent message to the top, and gives way to a reader on the way", () => {
  useMotionStore.setState({ motion: "system" });
  vi.useFakeTimers();
  try {
    bodyHeight = 1300;
    const view = render(<Harness pending={false} />);
    const scroll = view.getByTestId("scroll");
    const before = scroll.scrollTop;
    view.rerender(<Harness pending={false} messages={[old, sent]} sentTurnId="sent" />);
    expect(scroll.scrollTop).toBe(before);
    act(() => vi.advanceTimersByTime(100));
    // The answer arriving meanwhile neither restarts the way nor jumps to its end.
    act(() => resized?.());
    expect(scroll.scrollTop).toBeGreaterThan(before);
    expect(scroll.scrollTop).toBeLessThan(1176);
    act(() => vi.advanceTimersByTime(1000));
    expect(scroll.scrollTop).toBe(1176);
  } finally {
    vi.useRealTimers();
  }
});

it("moves with something above a sent message that changes size on the way", () => {
  useMotionStore.setState({ motion: "system" });
  vi.useFakeTimers();
  try {
    bodyHeight = 1300;
    const view = render(<Harness pending={false} />);
    const scroll = view.getByTestId("scroll");
    view.rerender(<Harness pending={false} messages={[old, sent]} sentTurnId="sent" />);
    act(() => vi.advanceTimersByTime(100));
    const travelled = scroll.scrollTop;
    bodyHeight = 1340;
    const row = view.container.querySelector<HTMLElement>('[data-message-id="sent"]')!;
    row.getBoundingClientRect = () => new DOMRect(0, 1240 - scroll.scrollTop, 600, 60);
    act(() => resized?.());
    expect(scroll.scrollTop).toBe(travelled + 40);
    act(() => vi.advanceTimersByTime(1000));
    expect(scroll.scrollTop).toBe(1216);
  } finally {
    vi.useRealTimers();
  }
});

it("stands the first message of a chat in its place at once", () => {
  useMotionStore.setState({ motion: "system" });
  bodyHeight = 1300;
  const view = render(<Harness pending={false} messages={[]} />);
  view.rerender(<Harness pending={false} messages={[sent]} sentTurnId="sent" />);
  expect(view.getByTestId("scroll").scrollTop).toBe(0);
});

it("shows only the last screen of the way to a message sent from far above", () => {
  useMotionStore.setState({ motion: "system" });
  vi.useFakeTimers();
  try {
    bodyHeight = 1300;
    const view = render(<Harness pending={false} />);
    const scroll = view.getByTestId("scroll");
    fireEvent.wheel(scroll, { deltaY: -10 });
    scroll.scrollTop = 0;
    fireEvent.scroll(scroll);
    view.rerender(<Harness pending={false} messages={[old, sent]} sentTurnId="sent" />);
    expect(scroll.scrollTop).toBe(576);
    act(() => vi.advanceTimersByTime(100));
    fireEvent.wheel(scroll, { deltaY: -10 });
    const held = scroll.scrollTop;
    act(() => vi.advanceTimersByTime(600));
    expect(scroll.scrollTop).toBe(held);
  } finally {
    vi.useRealTimers();
  }
});

const answering: ChatMessage = { ...old, id: "reply", content: "Half", isStreaming: true };

it("puts the running turn back where sending it put it when the reader asks for the newest", () => {
  bodyHeight = 1300;
  const messages = [old, sent, answering];
  const view = render(<Harness messages={messages} sentTurnId="sent" />);
  const scrolling = view.getByTestId("scroll");
  expect(scrolling.scrollTop).toBe(1176);
  const room = view.getByTestId("space").style.height;
  fireEvent.wheel(scrolling, { deltaY: -10 });
  scrolling.scrollTop = 200;
  fireEvent.scroll(scrolling);
  vi.stubGlobal("matchMedia", () => ({ matches: true }));

  fireEvent.click(view.getByTestId("latest"));

  expect(scrolling.scrollTop).toBe(1176);
  expect(view.getByTestId("space").style.height).toBe(room);
  // And holds the question there while the answer grows into the room.
  bodyHeight += 60;
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1176);
});

it("takes the question back to the top once steps that filled the screen fold away", () => {
  bodyHeight = 1300;
  const messages = [old, sent, answering];
  const view = render(<Harness messages={messages} sentTurnId="sent" />);
  const scrolling = view.getByTestId("scroll");
  bodyHeight = 2000;
  act(() => resized?.());
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1544);
  fireEvent.wheel(scrolling, { deltaY: -10 });
  bodyHeight = 1300;
  scrolling.scrollTop = 844;
  fireEvent.wheel(scrolling, { deltaY: 10 });
  act(() => resized?.());
  expect(scrolling.scrollTop).toBe(1176);
});

it("goes to the end of an answer too long to stand under its question", () => {
  bodyHeight = 2400;
  const view = render(<Harness messages={[old, sent, answering]} />);
  const scrolling = view.getByTestId("scroll");
  fireEvent.wheel(scrolling, { deltaY: -10 });
  scrolling.scrollTop = 0;
  fireEvent.scroll(scrolling);
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  fireEvent.click(view.getByTestId("latest"));
  expect(scrolling.scrollTop).toBe(1944);
  expect(view.getByTestId("space").style.height).toBe("0px");
});

it("opens a chat that is being answered with its question at the top", () => {
  bodyHeight = 1300;
  const view = render(<Harness messages={[]} />);
  view.rerender(<Harness messages={[old, sent, answering]} />);
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(1176);
});

it("opens at the end where the last question failed", () => {
  bodyHeight = 1300;
  const failed = { ...sent, runFailed: true };
  const view = render(<Harness messages={[]} conversationId="first" />);
  view.rerender(<Harness messages={[old, failed]} conversationId="second" />);
  act(() => resized?.());
  expect(view.getByTestId("scroll").scrollTop).toBe(844);
});
