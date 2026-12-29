import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Group } from "@/types/groups";
import { Perm, type Permission } from "@/types/permissions";
import { GroupStart, MeStart, OrgStart } from "./nothing-yet";

const state = vi.hoisted(() => ({
  held: new Set<string>(),
  agents: { agents: [] as unknown[], isLoading: false, error: null as unknown, refetch: vi.fn() },
  members: { members: [] as unknown[], isLoading: false, error: null as unknown, refetch: vi.fn() },
}));
const permissions = vi.hoisted(() => ({
  usePermissions: () => ({ can: (permission: Permission) => state.held.has(permission) }),
  useRoleLabel: () => (role: string) => role,
}));
vi.mock("@/hooks", () => ({ ...permissions, useAgents: () => state.agents }));
vi.mock("@/hooks/use-permissions", () => permissions);
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => state.agents }));
vi.mock("@/hooks/use-members", () => ({ useMembers: () => state.members }));
vi.mock("@/hooks/use-groups", () => ({ useGroupMembers: () => state.members }));
vi.mock("@/stores", () => ({
  useAuthStore: (pick: (from: { user: { id: string } }) => unknown) => pick({ user: { id: "me" } }),
}));
vi.mock("@/components/people/message-person", () => ({
  MessagePerson: ({ userId }: { userId: string }) => <button>{`Message ${userId}`}</button>,
}));
vi.mock("./start-card", () => ({ StartCard: () => <p>start card</p> }));
vi.mock("./tip-card", () => ({ TipCard: () => <p>tip card</p> }));
vi.mock("./widgets", () => ({
  WIDGET_COMPONENTS: {
    "my-day": ({ title }: { title: string }) => <p>{title}</p>,
    conversations: ({ title }: { title: string }) => <p>{title}</p>,
  },
}));

const AGENT = { id: "a1", slug: "support", name: "Support", has_avatar: false };
const PEOPLE = [
  { user_id: "me", full_name: "Me Myself", email: "me@x.io", role: "owner" },
  { user_id: "u2", full_name: "Ann Lee", email: "ann@x.io", role: "member" },
];
const GROUP = { id: "g1", name: "Finance" } as Group;
const PERIOD = { preset: "30d", from: "2026-07-07", to: "2026-08-05" } as const;

beforeEach(() => {
  state.agents.refetch.mockClear();
  state.held = new Set([Perm.agentsRun, Perm.membersManage]);
  Object.assign(state.agents, { agents: [AGENT], isLoading: false, error: null });
  Object.assign(state.members, { members: PEOPLE, isLoading: false, error: null });
});

describe("my page before my first chat", () => {
  it("says what to do first and which agents to try", () => {
    render(<MeStart period={PERIOD} />);
    expect(screen.getByText("start card")).toBeInTheDocument();
    expect(screen.getByText("tip card")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Support" })).toHaveAttribute("href", "/chat?with=a1");
  });

  it.each([
    ["while they are read", { isLoading: true }, "status"],
    ["after a failure", { error: new Error("down") }, "button"],
  ] as const)("holds the agents' place %s", (_, change, role) => {
    Object.assign(state.agents, { agents: [], ...change });
    render(<MeStart period={PERIOD} />);
    expect(screen.getByRole(role)).toBeInTheDocument();
    screen.queryByRole("button")?.click();
    expect(state.agents.refetch).toHaveBeenCalledTimes(role === "button" ? 1 : 0);
  });

  it("says there are no agents where there are none", () => {
    state.agents.agents = [];
    render(<MeStart period={PERIOD} />);
    expect(screen.getByText("No agents yet")).toBeInTheDocument();
  });
});

describe("the organization before anybody ran an agent", () => {
  it("shows what is ready, and how it starts", () => {
    render(<OrgStart orgId="o1" />);
    expect(screen.getByRole("heading", { name: "No runs yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute("href", "/chat");
    expect(screen.getByRole("link", { name: "Chat with Support" })).toHaveAttribute(
      "href",
      "/chat?with=a1",
    );
    expect(screen.getByText("Ann Lee")).toBeInTheDocument();
  });

  it("keeps its height however many agents there are", () => {
    state.agents.agents = Array.from({ length: 17 }, (_, index) => ({ ...AGENT, id: `a${index}` }));
    const { container } = render(<OrgStart orgId="o1" />);
    expect(screen.getAllByRole("link", { name: "Chat with Support" })).toHaveLength(3);
    expect(container.querySelectorAll("[aria-hidden].rounded-full").length).toBeLessThan(10);
  });

  it("offers a reader no step they may not take", () => {
    state.held = new Set();
    render(<OrgStart orgId="o1" />);
    expect(screen.queryByRole("link", { name: "New chat" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Chat with Support" })).toBeNull();
  });

  it("holds its cards while they are read, and retries each alone", () => {
    Object.assign(state.agents, { isLoading: true });
    Object.assign(state.members, { isLoading: true });
    const { unmount } = render(<OrgStart orgId="o1" />);
    expect(screen.getAllByRole("status")).toHaveLength(2);
    unmount();
    Object.assign(state.agents, { isLoading: false, error: new Error("down") });
    Object.assign(state.members, { isLoading: false, error: new Error("down") });
    render(<OrgStart orgId="o1" />);
    const retries = screen.getAllByRole("button", { name: "Try again" });
    retries.forEach((retry) => retry.click());
    expect(state.agents.refetch).toHaveBeenCalled();
    expect(state.members.refetch).toHaveBeenCalled();
  });
});

describe("a group none of whose members ran an agent", () => {
  it("lists its people, everybody but the reader to write to", () => {
    render(<GroupStart orgId="o1" group={GROUP} />);
    expect(screen.getAllByRole("link", { name: "Share an agent" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Message u2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Message me" })).toBeNull();
  });

  it("only opens the group for whoever cannot manage it", () => {
    state.held = new Set();
    render(<GroupStart orgId="o1" group={GROUP} />);
    expect(screen.queryByRole("link", { name: "Share an agent" })).toBeNull();
    expect(screen.getByRole("link", { name: "Open the group" })).toBeInTheDocument();
  });

  it("holds the people's place while they are read or after a failure", () => {
    state.members.isLoading = true;
    const { unmount } = render(<GroupStart orgId="o1" group={GROUP} />);
    expect(screen.getByRole("status")).toBeInTheDocument();
    unmount();
    Object.assign(state.members, { isLoading: false, error: new Error("down") });
    render(<GroupStart orgId="o1" group={GROUP} />);
    screen.getByRole("button", { name: "Try again" }).click();
    expect(state.members.refetch).toHaveBeenCalled();
  });
});
