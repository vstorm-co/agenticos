import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NO_TEAMS_POST, TeamsPostField } from "./teams-post-field";
import type { TeamsConversation } from "@/types/channels";

const conversations = vi.hoisted(() => ({ value: [] as TeamsConversation[] }));
const asked = vi.hoisted(() => ({ agentId: undefined as string | null | undefined }));
vi.mock("@/hooks/use-channel-bots", () => ({
  useTeamsConversations: (agentId: string | null) => {
    asked.agentId = agentId;
    return { data: conversations.value };
  },
}));

function field(value: string, props: Partial<Parameters<typeof TeamsPostField>[0]> = {}) {
  return render(
    <TeamsPostField
      value={value}
      onChange={vi.fn()}
      agentId="agent-1"
      isCreator
      runsAsCreator={false}
      {...props}
    />,
  );
}

function conversation(overrides: Partial<TeamsConversation>): TeamsConversation {
  return {
    id: "c1",
    bot_id: "b1",
    name: "General",
    conversation_type: "channel",
    last_activity_at: "2026-10-16T00:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  conversations.value = [];
});

describe("TeamsPostField (#1985)", () => {
  it("is not drawn where there is nowhere to post", () => {
    const { container } = field(NO_TEAMS_POST);
    expect(container).toBeEmptyDOMElement();
  });

  it("names the chosen channel", () => {
    conversations.value = [conversation({ id: "c1", name: "Releases" })];
    field("c1");
    expect(asked.agentId).toBe("agent-1");
    expect(screen.getByText("Releases")).toBeInTheDocument();
  });

  it.each([
    ["channel", "A Teams channel"],
    ["groupChat", "A Teams group chat"],
  ] as const)("names an unnamed %s by what it is", (kind, label) => {
    conversations.value = [conversation({ id: "c2", name: null, conversation_type: kind })];
    field("c2");
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("offers a group chat to the routine's creator alone, keeping one already chosen (#3854)", () => {
    conversations.value = [
      conversation({ id: "chan", name: "Releases" }),
      conversation({ id: "chat", name: "Launch crew", conversation_type: "groupChat" }),
    ];
    const { unmount } = field("chan", { isCreator: false });
    expect(screen.queryByText("Launch crew")).toBeNull();
    unmount();

    field("chat", { isCreator: false });
    expect(screen.getByText("Launch crew")).toBeInTheDocument();
  });

  it("keeps a target the list no longer offers, so posting there can be stopped", () => {
    // Another agent's bot, or a chat the reader is not in: the lookup leaves it out.
    field("gone");
    expect(screen.getByText("The conversation set before")).toBeInTheDocument();
  });

  it("warns that an answer run as the creator carries their access into the chat", () => {
    conversations.value = [conversation({ id: "c1" })];
    const { unmount } = field("c1", { runsAsCreator: true });
    expect(screen.getByText(/The routine runs as you/)).toBeInTheDocument();
    unmount();

    field("c1");
    expect(screen.getByText(/posted as a new message by the agent's bot/)).toBeInTheDocument();
  });
});
