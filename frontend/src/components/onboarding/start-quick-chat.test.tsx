import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AfterWriting,
  AgentTurn,
  Answers,
  Composer,
  ConversationFrame,
  useConversation,
  useFollowingScroll,
} from "./start-quick-chat";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { TypedAnswer } from "./start-quick-steps";
import { StartTypedMessage } from "./start-typed-message";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));
vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => false }));

const QUESTION = "What should we call your organization?";

function Setup() {
  const conversation = useConversation(false);
  return (
    <ConversationFrame title="Setup" progress={null} conversation={conversation} history={null}>
      <AgentTurn>
        <StartTypedMessage message={QUESTION} />
        <AfterWriting>
          <p>Shown in the sidebar.</p>
        </AfterWriting>
      </AgentTurn>
      <AgentTurn continues>
        <p>The catalog</p>
      </AgentTurn>
      <Answers>
        <button type="button">Northwind</button>
      </Answers>
    </ConversationFrame>
  );
}

describe("ConversationFrame", () => {
  it("brings the hint, what follows and the answers in only once the question is written", async () => {
    render(<Setup />);

    // The question is on its way, letter by letter: nothing to answer yet.
    expect(screen.queryByRole("button", { name: "Northwind" })).not.toBeInTheDocument();
    expect(screen.queryByText("Shown in the sidebar.")).not.toBeInTheDocument();
    expect(screen.queryByText("The catalog")).not.toBeInTheDocument();

    await waitFor(
      () => expect(screen.getByRole("button", { name: "Northwind" })).toBeInTheDocument(),
      {
        timeout: 4000,
      },
    );
    // By then the whole question has been typed.
    expect(screen.getAllByText(QUESTION)).toHaveLength(2);
    expect(screen.getByText("Shown in the sidebar.")).toBeInTheDocument();
    expect(screen.getByText("The catalog")).toBeInTheDocument();
  });

  it("puts the options in the thread under the question and keeps the composer waiting", async () => {
    // The options used to replace the composer in the dock, and the dock
    // changed shape on every question.
    render(<Setup />);
    expect(screen.getByText("AgenticOS is typing…")).toBeInTheDocument();

    const option = await screen.findByRole("button", { name: "Northwind" }, { timeout: 4000 });
    expect(within(screen.getByRole("log")).getByRole("button", { name: "Northwind" })).toBe(option);
    expect(screen.getByText("Choose an answer above")).toBeInTheDocument();
  });

  it("puts a question answered in words into the dock, in place of the waiting composer", async () => {
    function Typed() {
      const conversation = useConversation(false);
      return (
        <ConversationFrame title="Setup" progress={null} conversation={conversation} history={null}>
          <AgentTurn>
            <StartTypedMessage message={QUESTION} />
          </AgentTurn>
          <Composer>
            <input aria-label="Your answer" />
          </Composer>
        </ConversationFrame>
      );
    }
    render(<Typed />);
    const input = await screen.findByRole("textbox", { name: "Your answer" }, { timeout: 4000 });
    expect(within(screen.getByRole("log")).queryByRole("textbox")).not.toBeInTheDocument();
    expect(input).toBeVisible();
  });

  it("gives the keyboard to the composer as it appears under a typed question", async () => {
    // The composer mounts once the question is written, after the step: the
    // step's own focus had already run and found nothing to focus.
    function Asked() {
      const conversation = useConversation(false);
      return (
        <ConversationFrame title="Setup" progress={null} conversation={conversation} history={null}>
          <AgentTurn>
            <StartTypedMessage message={QUESTION} />
          </AgentTurn>
          <TypedAnswer
            copy={{
              label: "Company name",
              placeholder: "Northwind",
              send: "Send",
              enter: "Enter sends",
              count: (count) => `${count}`,
              refused: (reason) => reason,
            }}
            autoComplete="organization"
            max={128}
            check={(text) => ({ ok: true, value: text })}
            save={async () => {}}
            onSent={() => {}}
            onDone={() => {}}
          />
        </ConversationFrame>
      );
    }
    render(<Asked />);
    const input = await screen.findByRole("textbox", { name: "Company name" }, { timeout: 4000 });
    expect(input).toHaveFocus();
  });

  describe("on a reloaded page", () => {
    afterEach(() => {
      vi.restoreAllMocks();
      vi.resetModules();
    });

    it("shows the question it was on whole, with its answers, instead of typing it again", async () => {
      // Every refresh replayed the turn: the agent thinking, the question typed
      // letter by letter, the dock growing in under it.
      vi.resetModules();
      const reload = { entryType: "navigation", type: "reload" } as unknown as PerformanceEntry;
      vi.spyOn(performance, "getEntriesByType").mockReturnValue([reload]);
      const chat = await import("./start-quick-chat");
      const { StartTypedMessage: Typed } = await import("./start-typed-message");
      function Reloaded({ resumed }: { resumed: boolean }) {
        const conversation = chat.useConversation(resumed);
        return (
          <chat.ConversationFrame
            title="Setup"
            progress={null}
            conversation={conversation}
            history={null}
          >
            <chat.AgentTurn>
              <Typed message={QUESTION} />
            </chat.AgentTurn>
            <chat.Answers>
              <button type="button">Northwind</button>
            </chat.Answers>
          </chat.ConversationFrame>
        );
      }

      const { unmount } = render(<Reloaded resumed />);
      expect(screen.getByRole("button", { name: "Northwind" })).toBeInTheDocument();
      expect(screen.getAllByText(QUESTION)).toHaveLength(2);
      expect(screen.getByRole("log")).toHaveAttribute("data-still");
      unmount();

      // Only the first conversation after the reload: the next page in the same
      // document - after a language or a company - continues with the agent typing.
      render(<Reloaded resumed />);
      expect(screen.queryByRole("button", { name: "Northwind" })).not.toBeInTheDocument();
      await waitFor(
        () => expect(screen.getByRole("button", { name: "Northwind" })).toBeInTheDocument(),
        { timeout: 4000 },
      );
    });
  });
});

describe("the anchored scroll", () => {
  function Thread({
    reply,
    turn = 1,
    smooth = false,
  }: {
    reply: number;
    turn?: number;
    smooth?: boolean;
  }) {
    const { scroller, thread } = useFollowingScroll(turn, smooth);
    return (
      <div ref={scroller} data-testid="scroller">
        <div ref={thread} data-testid="thread" data-reply={reply}>
          <p>An earlier exchange</p>
          <div data-anchor>The latest answer</div>
          <p>The question</p>
        </div>
      </div>
    );
  }
  /**
   * A 600px view whose thread holds the answer at 900px and `reply` under it,
   * scrolled by `scrolled()`, which moves everything inside the view up.
   */
  function lay(scrolled: () => number = () => 0) {
    const scrollTo = vi.fn();
    Element.prototype.scrollTo = scrollTo;
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.dataset.testid === "scroller" ? 600 : 0;
    });
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.dataset.testid === "scroller" ? 4000 : 0;
    });
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
      this: HTMLElement,
    ) {
      const room = Number.parseFloat(this.style.getPropertyValue("--follow-room")) || 0;
      if (this.dataset.testid === "scroller") return { top: 0, bottom: 600 } as DOMRect;
      const top = ("anchor" in this.dataset ? 900 : 0) - scrolled();
      const bottom =
        this.dataset.testid === "thread"
          ? 900 + Number(this.dataset.reply) + room - scrolled()
          : top;
      return { top, bottom } as DOMRect;
    });
    return scrollTo;
  }
  afterEach(() => vi.restoreAllMocks());

  it("lifts the latest answer to the top, with room under a short reply to fill the view", () => {
    const scrollTo = lay();
    render(<Thread reply={100} />);
    // 600 of view, 16 of gap above the answer, 100 of reply: 484 of room.
    expect(screen.getByTestId("thread").style.getPropertyValue("--follow-room")).toBe("484px");
    expect(scrollTo).toHaveBeenCalledWith({ top: 884, behavior: "auto" });
  });

  it("adds no room under a reply taller than the view, and shows it down to its end", () => {
    // The subscriptions opened at their start, with the way on below the fold.
    const scrollTo = lay();
    render(<Thread reply={1200} />);
    expect(screen.getByTestId("thread").style.getPropertyValue("--follow-room")).toBe("");
    // 900 + 1200 of thread, its end at the foot of the 600px view.
    expect(scrollTo).toHaveBeenCalledWith({ top: 1500, behavior: "auto" });
  });

  describe("after an answer", () => {
    let position = 0;
    let frames: Map<number, FrameRequestCallback>;
    /** Runs the frames waiting at `now` ms into the glide. */
    function frameAt(now: number) {
      const waiting = [...frames.values()];
      frames.clear();
      act(() => waiting.forEach((frame) => frame(now)));
    }
    function glide() {
      lay(() => position);
      position = 0;
      frames = new Map();
      let next = 0;
      vi.spyOn(Element.prototype, "scrollTop", "get").mockImplementation(() => position);
      vi.spyOn(Element.prototype, "scrollTop", "set").mockImplementation((top: number) => {
        position = top;
      });
      vi.spyOn(performance, "now").mockReturnValue(0);
      vi.stubGlobal("requestAnimationFrame", (frame: FrameRequestCallback) => {
        frames.set(++next, frame);
        return next;
      });
      vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
      const view = render(<Thread reply={100} smooth />);
      // The first turn lands at once; the view is then moved back to the top
      // to watch the next one travel.
      position = 0;
      view.rerender(<Thread reply={100} turn={2} smooth />);
      return view;
    }
    afterEach(() => vi.unstubAllGlobals());

    it("glides to it over 700 ms, slowly at both ends, instead of jumping", () => {
      // The browser's smooth scroll was over in a blink and read as a jump.
      glide();
      expect(position).toBe(0);
      frameAt(100);
      expect(position).toBeGreaterThan(0);
      expect(position).toBeLessThan(884 * (100 / 700));
      frameAt(350);
      expect(position).toBe(442);
      frameAt(700);
      expect(position).toBe(884);
      expect(frames.size).toBe(0);
    });

    it("carries on through the next turn instead of starting its curve again", () => {
      // An answer is sent, then saved a moment later: two turns. Restarting
      // the glide at the second slowed it down and sped it up again halfway.
      const view = glide();
      frameAt(350);
      expect(position).toBe(442);
      view.rerender(<Thread reply={100} turn={3} smooth />);
      frameAt(500);
      // Still on the first curve: 884 * ease(500 / 700).
      expect(position).toBeCloseTo(801.5, 0);
      frameAt(700);
      expect(position).toBe(884);
    });

    it("stops gliding the moment the reader scrolls", () => {
      glide();
      frameAt(200);
      const held = position;
      fireEvent.wheel(screen.getByTestId("scroller"));
      expect(frames.size).toBe(0);
      expect(position).toBe(held);
    });
  });
});

it("lets phone users answer the question immediately without a simulated typing turn", () => {
  vi.mocked(usePhoneLayout).mockReturnValue(true);
  try {
    render(<Setup />);
    expect(screen.getByRole("button", { name: "Northwind" })).toBeEnabled();
    expect(screen.queryByText("AgenticOS is typing…")).toBeNull();
  } finally {
    vi.mocked(usePhoneLayout).mockReturnValue(false);
  }
});
