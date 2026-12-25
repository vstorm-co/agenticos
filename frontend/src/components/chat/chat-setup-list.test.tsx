import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";
import { ChatSetupList } from "./chat-setup-list";

const env = vi.hoisted(() => ({
  held: [] as string[],
  completed: true,
  hasResult: false,
  profiles: [{ id: "p" }] as object[],
  connections: [] as object[],
  members: 1,
  ask: vi.fn(),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    isLoaded: true,
    can: (permission: string) => env.held.includes(permission),
  }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ data: { completed: env.completed, has_result: env.hasResult } }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({ activeOrg: { id: "org", is_personal: false } }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: env.profiles, loaded: true }),
}));
vi.mock("@/hooks/use-mcp-connections", () => ({
  useMcpConnections: () => ({ connections: env.connections, isLoading: false }),
}));
vi.mock("@/hooks/use-connected-accounts", () => ({
  useConnectedAccounts: () => ({ accounts: [], isLoading: false }),
}));
vi.mock("@/hooks/use-members", () => ({
  useMembers: () => ({ total: env.members, isLoading: false }),
}));
vi.mock("@/hooks/use-ask-agenticos", () => ({ useAskAgenticOS: () => env.ask }));

beforeEach(() => {
  window.localStorage.clear();
  useOrgStore.setState({ activeOrgId: "org" });
  Object.assign(env, {
    held: [Perm.orgSettings, Perm.membersManage],
    completed: true,
    hasResult: false,
    profiles: [{ id: "p" }],
    connections: [],
    members: 1,
  });
  env.ask.mockClear();
});

it("lists what is left, with what is done ticked off, and starts a first task", async () => {
  render(<ChatSetupList />);
  expect(screen.getByRole("progressbar", { name: "1 of 4 done" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /Connect an AI model/ })).toBeNull();
  expect(screen.getByRole("link", { name: "Connect your mail or files" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Invite your team" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Give an agent its first task" }));
  expect(env.ask).toHaveBeenCalledWith(expect.stringContaining("moving a 25-person office"));
});

it("goes away for good once hidden, and once all of it is done", async () => {
  const { container, unmount } = render(<ChatSetupList />);
  await userEvent.click(screen.getByRole("button", { name: "Hide the list" }));
  expect(container).toBeEmptyDOMElement();
  unmount();
  expect(render(<ChatSetupList />).container).toBeEmptyDOMElement();

  window.localStorage.clear();
  Object.assign(env, { hasResult: true, connections: [{}], members: 3 });
  expect(render(<ChatSetupList />).container).toBeEmptyDOMElement();
});

it("leaves out inviting for who may not, and the whole list for who runs nothing here", () => {
  env.held = [Perm.orgSettings];
  const { unmount } = render(<ChatSetupList />);
  expect(screen.queryByRole("link", { name: "Invite your team" })).toBeNull();
  unmount();

  env.held = [Perm.membersManage];
  expect(render(<ChatSetupList />).container).toBeEmptyDOMElement();
});

it("waits for the first run to finish", () => {
  env.completed = false;
  expect(render(<ChatSetupList />).container).toBeEmptyDOMElement();
});
