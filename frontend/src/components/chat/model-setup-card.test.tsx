import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { Perm } from "@/types/permissions";

import { ArchitectChatContext } from "./main-chat-context";
import { ModelSetupCard, Setup } from "./model-setup-card";
import { WaitingCommandContext, type WaitingCommand } from "./waiting-command";

const env = vi.hoisted(() => ({
  held: [] as string[],
  loaded: true,
  email: "owner@example.com" as string | null,
  assistant: null as { can_configure: boolean } | null,
  assistantAsked: [] as boolean[],
  agents: [] as object[],
  members: [] as object[],
  presence: new Map<string, { state: string }>(),
  connected: vi.fn(),
  refetch: vi.fn(),
  open: vi.fn(),
}));
vi.mock("@/hooks", () => ({ useAgents: () => ({ agents: env.agents, refetch: env.refetch }) }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    isLoaded: env.loaded,
    can: (permission: string) => env.held.includes(permission),
  }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ data: { support_email: env.email, organization_name: "Acme" } }),
}));
vi.mock("@/hooks/use-assistant", () => ({
  useAssistant: ({ enabled }: { enabled: boolean }) => {
    env.assistantAsked.push(enabled);
    return { assistant: enabled ? env.assistant : null };
  },
}));
vi.mock("@/hooks/use-members", () => ({
  useMembers: (org: string) => ({ members: org ? env.members : [], isLoading: false }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));
vi.mock("@/hooks/use-presence", async (original) => ({
  ...(await original<object>()),
  usePeoplePresence: () => env.presence,
}));
vi.mock("@/components/presence/use-presence-label", () => ({
  usePresenceLabel: (presence: { state: string } | null) =>
    presence?.state === "available" ? "Available" : null,
}));
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: object) => unknown) => select({ user: { id: "me" } }),
}));
vi.mock("./person-face", () => ({ PersonFace: () => <span /> }));
vi.mock("@/lib/room-activity-api", () => ({ openDirectRoom: env.open }));
vi.mock("@/components/model-source/model-source", () => ({
  ModelSource: ({ onReady }: { onReady: (profile: object, name: string) => void }) => (
    <button onClick={() => onReady({ id: "p1" }, "ChatGPT")}>connect</button>
  ),
}));
vi.mock("./waiting-command", async (original) => ({
  ...(await original<object>()),
  useChatModelConnected: () => env.connected,
}));

const start = vi.fn();
const waiting = (over: Partial<WaitingCommand> = {}): WaitingCommand => ({
  messageId: "a1",
  text: "Write the job ad.",
  startedIds: new Set(),
  starting: null,
  start,
  ...over,
});
function tree(node: ReactNode, command = waiting()) {
  return (
    <QueryClientProvider client={client}>
      <WaitingCommandContext value={command}>{node}</WaitingCommandContext>
    </QueryClientProvider>
  );
}
let client: QueryClient;
const card = <ModelSetupCard agentId="starter" messageId="a1" />;
const person = (id: string, name: string, role: string) => ({
  user_id: id,
  full_name: name,
  email: `${id}@example.com`,
  role,
  avatar_url: null,
  avatar_color: 1,
});

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient();
  env.held = [Perm.modelsManage, Perm.agentsEdit];
  env.loaded = true;
  env.email = "owner@example.com";
  env.assistant = null;
  env.assistantAsked = [];
  env.agents = [{ id: "starter", name: "AgenticOS", is_starter: true, setup_required: true }];
  env.members = [
    person("me", "Me Myself", "admin"),
    person("max", "Max Away", "owner"),
    person("ann", "Ann Free", "admin"),
    person("bob", "Bob Builder", "editor"),
  ];
  env.presence = new Map([
    ["max", { state: "offline" }],
    ["ann", { state: "available" }],
  ]);
  env.connected.mockResolvedValue(undefined);
  env.open.mockResolvedValue({ id: "room-1" });
});

it("starts the waiting command once the model somebody connected is saved", async () => {
  render(tree(card));
  expect(
    screen.getByText("Your request is waiting. You won't have to write it again."),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "connect" }));
  expect(env.connected).toHaveBeenCalledWith({ id: "p1" });
  await waitFor(() => expect(start).toHaveBeenCalledWith("ChatGPT"));
});

it("gives way to what was connected, and later to a quiet line", () => {
  const { rerender } = render(tree(card, waiting({ starting: "ChatGPT" })));
  expect(screen.getByRole("status")).toHaveTextContent(
    "ChatGPT connected Starting with your request",
  );
  rerender(tree(card, waiting({ messageId: null, startedIds: new Set(["a1"]) })));
  expect(screen.getByText("Model connected")).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});

it("offers nothing under a reply no command waits at", () => {
  render(tree(card, waiting({ messageId: "a9" })));
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByText("Model connected")).toBeNull();
});

it("tells nobody to connect anything until their permissions are known", () => {
  env.loaded = false;
  const { container } = render(tree(card));
  expect(container).toBeEmptyDOMElement();
});

it("sends an agent other than AgenticOS to where its model is set", () => {
  env.agents = [{ id: "architect", name: "Architect", setup_required: true }];
  render(tree(<Setup agentId="architect" />));
  expect(screen.getByRole("link", { name: /API key/ })).toHaveAttribute(
    "href",
    "/agents/architect?highlight=agent-model-picker",
  );
  expect(screen.getByRole("link", { name: /Subscription/ })).toHaveAttribute(
    "href",
    "/settings/subscriptions",
  );
});

it("in the Architect's window, asks for the organization's settings as well", () => {
  env.agents = [{ id: "architect", name: "Architect", setup_required: true }];
  const architect = (canConfigure?: boolean) =>
    tree(
      <ArchitectChatContext value>
        <Setup agentId="architect" canConfigure={canConfigure} />
      </ArchitectChatContext>,
    );
  const { rerender } = render(architect());
  expect(screen.queryByRole("link")).toBeNull();
  env.assistant = { can_configure: false };
  rerender(architect());
  expect(screen.queryByRole("link", { name: /API key/ })).toBeNull();
  env.assistant = { can_configure: true };
  rerender(architect());
  expect(screen.getByRole("link", { name: /API key/ })).toBeVisible();
  env.assistantAsked = [];
  rerender(architect(false));
  expect(screen.getByRole("link", { name: "Contact your administrator" })).toBeVisible();
  expect(env.assistantAsked.every((asked) => !asked)).toBe(true);
});

it("asks the administrator who is there, in a message the member can change", async () => {
  env.held = [Perm.membersView, Perm.roomsCreate];
  render(tree(card));
  expect(screen.getByText("Ann Free")).toBeVisible();
  expect(screen.getByText("Available")).toBeVisible();
  expect(screen.getByText(/Hi Ann,.*“Write the job ad”/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "connect" })).toBeNull();

  await userEvent.click(screen.getByRole("button", { name: "Edit text" }));
  const text = screen.getByRole("textbox");
  await userEvent.clear(text);
  await userEvent.type(text, "Ann, a model please");
  await userEvent.click(screen.getByRole("button", { name: "Send request" }));
  expect(env.open).toHaveBeenCalledWith("ann", {
    text: "Ann, a model please",
    id: "model-request:a1:ann",
  });
  expect(await screen.findByText("Request sent")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Send request" })).toBeNull();
});

it("shows why a request was not sent and keeps it to send again", async () => {
  env.held = [Perm.membersView, Perm.roomsCreate];
  env.open.mockRejectedValueOnce(new Error("Rooms are off"));
  render(tree(card));
  await userEvent.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByRole("alert")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByText("Request sent")).toBeVisible();
  expect(env.open.mock.calls[0]).toEqual(env.open.mock.calls[1]);
});

it("offers another administrator, and only administrators", async () => {
  env.held = [Perm.membersView, Perm.roomsCreate];
  render(tree(card));
  await userEvent.click(screen.getByRole("button", { name: "Somebody else" }));
  expect(screen.getByText("Max Away")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Somebody else" }));
  expect(screen.getByText("Ann Free")).toBeVisible();
});

it.each([[[Perm.membersView]], [[Perm.roomsCreate]], [[]]])(
  "leaves a role that may not write to people the contact address: %s",
  (held) => {
    env.held = held;
    render(tree(card));
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("link", { name: "Contact your administrator" })).toHaveAttribute(
      "href",
      `mailto:owner@example.com?subject=${encodeURIComponent("Please connect an AI model in Acme")}`,
    );
  },
);

it("keeps the explanation when there is no address either", () => {
  env.held = [];
  env.email = null;
  render(tree(card));
  expect(screen.getByText(/Your workspace administrator can connect AI/)).toBeVisible();
  expect(screen.queryByRole("link")).toBeNull();
});

it("starts by itself when the model arrives while the member waits", () => {
  env.held = [];
  const { rerender } = render(tree(card));
  expect(start).not.toHaveBeenCalled();
  env.agents = [{ id: "starter", name: "AgenticOS", is_starter: true, setup_required: false }];
  rerender(tree(card));
  expect(start).toHaveBeenCalledExactlyOnceWith("");
});

it("asks before starting an old command in a chat opened after the model came", async () => {
  env.held = [];
  env.agents = [{ id: "starter", name: "AgenticOS", is_starter: true, setup_required: false }];
  render(tree(card));
  expect(start).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Start my request" }));
  expect(start).toHaveBeenCalledWith("");
});

it("looks again for the model while the member waits", () => {
  vi.useFakeTimers();
  try {
    env.held = [];
    render(tree(card));
    act(() => vi.advanceTimersByTime(15_000));
    expect(env.refetch).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});
