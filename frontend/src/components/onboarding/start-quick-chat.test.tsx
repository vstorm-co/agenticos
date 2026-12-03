import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AgentTurn, ConversationFrame, Dock, useConversation } from "./start-quick-chat";
import { StartTypedMessage } from "./start-typed-message";

vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => false }));

const QUESTION = "What should we call your organization?";

function Setup() {
  const conversation = useConversation(false);
  return (
    <ConversationFrame title="Setup" progress={null} conversation={conversation} history={null}>
      <AgentTurn>
        <StartTypedMessage message={QUESTION} />
      </AgentTurn>
      <Dock>
        <button type="button">Northwind</button>
      </Dock>
    </ConversationFrame>
  );
}

describe("ConversationFrame", () => {
  it("brings the answers in only once the agent's question is written", async () => {
    render(<Setup />);

    // The question is on its way, letter by letter: nothing to answer yet.
    expect(screen.queryByRole("button", { name: "Northwind" })).not.toBeInTheDocument();

    await waitFor(
      () => expect(screen.getByRole("button", { name: "Northwind" })).toBeInTheDocument(),
      {
        timeout: 4000,
      },
    );
    // By then the whole question has been typed.
    expect(screen.getAllByText(QUESTION)).toHaveLength(2);
  });
});
