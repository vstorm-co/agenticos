import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AfterWriting,
  AgentTurn,
  ConversationFrame,
  Dock,
  useConversation,
} from "./start-quick-chat";
import { StartTypedMessage } from "./start-typed-message";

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
      <Dock>
        <button type="button">Northwind</button>
      </Dock>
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
            <chat.Dock>
              <button type="button">Northwind</button>
            </chat.Dock>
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
