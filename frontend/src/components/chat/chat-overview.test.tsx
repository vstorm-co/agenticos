import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import type { ChatMessage } from "@/types";
import type { Agent } from "@/types/agents";
import { AgentPanelButton } from "./agent-panel-button";
import { ChatOverview } from "./chat-overview";
import { ChatPanelRail } from "./chat-panel-rail";
import { useConversationSources } from "./use-conversation-sources";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";

const { extractSources } = vi.hoisted(() => ({ extractSources: vi.fn() }));
vi.mock("@/lib/chat-sources", async (original) => ({
  ...(await original<typeof import("@/lib/chat-sources")>()),
  extractSources,
}));

const page = (index: number) => ({
  index,
  type: "web",
  title: `Page ${index}`,
  url: `https://site${index}.example/article`,
});
const answer = (id: string): ChatMessage => ({
  id,
  role: "assistant",
  content: "Done",
  timestamp: new Date(0),
});

function Panel() {
  return <output>{useRequiredChatWorkspace().activePanel}</output>;
}
function Chat({
  messages,
  children,
  room,
}: {
  messages: ChatMessage[];
  children: ReactNode;
  room?: boolean;
}) {
  return (
    <ChatWorkspaceProvider
      shared
      room={room}
      sources={useConversationSources(messages)}
      environmentPanels={["browser", "desktop"]}
    >
      {children}
    </ChatWorkspaceProvider>
  );
}
function show(messages: ChatMessage[], agent?: Partial<Agent>) {
  return render(
    <Chat messages={messages}>
      <Panel />
      <AgentPanelButton agentId="b">Open Rhea</AgentPanelButton>
      <ChatOverview
        agents={agent ? [agent as Agent, { ...agent, id: "b", name: "Rhea" } as Agent] : []}
        agentId={agent?.id}
        cost="$0.36"
      >
        <p>What the room keeps</p>
      </ChatOverview>
    </Chat>,
  );
}

beforeEach(() => {
  useSourcesPanelStore.getState().close();
  extractSources.mockReset().mockReturnValue([]);
});

it("says who answers, with the model and the cost, and opens the computer", async () => {
  show([], {
    id: "a",
    slug: "scout",
    name: "Scout",
    published_model: { label: "GPT-5", model: "gpt-5", provider: "openai" } as never,
  });
  expect(screen.getByRole("heading", { name: "Scout" })).toBeVisible();
  expect(screen.getByText("GPT-5")).toBeVisible();
  expect(screen.getByText("$0.36")).toBeVisible();
  expect(screen.getByText("What the room keeps")).toBeVisible();
  expect(screen.queryByRole("region", { name: "Sources" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Desktop" }));
  expect(screen.getByRole("status")).toHaveTextContent("desktop");
});

it("turns to the agent whose face was clicked, until the panel closes", async () => {
  show([], { id: "a", slug: "scout", name: "Scout" });
  const face = screen.getByRole("button", { name: "Open Rhea" });
  await userEvent.click(face);
  expect(screen.getByRole("heading", { name: "Rhea" })).toBeVisible();
  expect(face).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(face);
  expect(screen.getByRole("heading", { name: "Scout" })).toBeVisible();
  expect(face).toHaveAttribute("aria-expanded", "false");
});

it("leaves a face alone where no panel stands beside the chat", () => {
  render(<AgentPanelButton agentId="b">Rhea</AgentPanelButton>);
  expect(screen.queryByRole("button")).toBeNull();
});

it("lists the latest sources of finished answers, and opens one or all of them", async () => {
  extractSources.mockReturnValue([1, 2, 3, 4, 5].map(page));
  const first = answer("m-1");
  const view = show([first, { ...answer("m-2"), isStreaming: true }]);
  expect(extractSources).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("button", { name: /Page 5/ })).toHaveTextContent("site5.example");
  expect(screen.queryByRole("button", { name: /Page 1/ })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /Page 2/ }));
  expect(useSourcesPanelStore.getState().sources).toEqual([page(2)]);
  await userEvent.click(screen.getByRole("button", { name: "All 5 sources" }));
  expect(useSourcesPanelStore.getState().sources).toHaveLength(5);
  // A finished answer is read once.
  view.unmount();
  show([first]);
  expect(extractSources).toHaveBeenCalledTimes(1);
});

it("keeps everything beside the chat one icon away, and says which one is open", async () => {
  extractSources.mockReturnValue([page(1)]);
  render(
    <Chat messages={[answer("rail")]} room>
      <Panel />
      <ChatPanelRail active="files" />
    </Chat>,
  );
  const rail = screen.getByRole("navigation", { name: "Workspace" });
  expect(within(rail).getByRole("button", { name: "Files" })).toHaveAttribute(
    "aria-current",
    "true",
  );
  await userEvent.click(within(rail).getByRole("button", { name: "Tasks" }));
  expect(screen.getByRole("status")).toHaveTextContent("tasks");
  await userEvent.click(within(rail).getByRole("button", { name: "Desktop" }));
  expect(screen.getByRole("status")).toHaveTextContent("desktop");
  await userEvent.click(within(rail).getByRole("button", { name: "Files" }));
  expect(screen.getByRole("status")).toHaveTextContent("files");
  await userEvent.click(within(rail).getByRole("button", { name: "Sources" }));
  expect(useSourcesPanelStore.getState().sources).toEqual([page(1)]);
  expect(screen.getByRole("status")).toBeEmptyDOMElement();
});

it("draws no icons where there is one place to be, or no panel of its own", () => {
  const { container, rerender } = render(
    <ChatWorkspaceProvider shared>
      <ChatPanelRail active="files" />
    </ChatWorkspaceProvider>,
  );
  expect(container).toBeEmptyDOMElement();
  rerender(<ChatPanelRail active="files" />);
  expect(container).toBeEmptyDOMElement();
});
