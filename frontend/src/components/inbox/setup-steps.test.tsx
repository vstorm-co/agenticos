import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { OnboardingReminderContext } from "@/components/settings/console-experience-provider";
import { useAuthStore, useOrgStore } from "@/stores";
import { useSetupSnoozeStore } from "@/stores/setup-snooze-store";
import { Perm } from "@/types/permissions";
import { SetupRows, useSetupSteps } from "./setup-steps";

const OWNER = [Perm.agentsRun, Perm.modelsManage, Perm.agentsEdit, Perm.membersManage] as string[];
const start = vi.hoisted(() => ({
  completed: true,
  dismissed: false,
  has_result: false,
  has_activity: false,
  agents: [] as object[],
  scopes: [] as object[],
  active_scope: null as string | null,
}));
const env = vi.hoisted(() => ({
  held: [] as string[],
  personal: false,
  profiles: [{ id: "p" }] as object[],
  connections: [] as object[],
  accounts: [] as object[],
  members: 1,
  ask: vi.fn(),
  save: vi.fn(),
  listed: [] as boolean[],
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    isLoaded: true,
    can: (permission: string) => env.held.includes(permission),
  }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ data: start, save: { mutate: env.save } }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({ activeOrg: { id: "org", is_personal: env.personal } }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: ({ enabled }: { enabled: boolean }) => {
    env.listed.push(enabled);
    return { profiles: env.profiles, loaded: enabled };
  },
}));
vi.mock("@/hooks/use-mcp-connections", () => ({
  useMcpConnections: () => ({ connections: env.connections, isLoading: false }),
}));
vi.mock("@/hooks/use-connected-accounts", () => ({
  useConnectedAccounts: () => ({ accounts: env.accounts, isLoading: false }),
}));
vi.mock("@/hooks/use-members", () => ({
  useMembers: () => ({ total: env.members, isLoading: false }),
}));
vi.mock("@/hooks/use-ask-agenticos", () => ({ useAskAgenticOS: () => env.ask }));

function Steps() {
  return <SetupRows steps={useSetupSteps()} />;
}
const titles = () => screen.queryAllByRole("listitem").map((row) => row.getAttribute("aria-label"));
const shown = () => {
  const view = render(<Steps />);
  const seen = titles();
  view.unmount();
  return seen;
};

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({
    user: { id: "u", email: "u@example.com", is_active: true, created_at: "" },
  });
  useOrgStore.setState({ activeOrgId: "org" });
  useSetupSnoozeStore.setState({ until: {} });
  Object.assign(start, {
    completed: true,
    dismissed: false,
    has_result: false,
    has_activity: false,
    scopes: [],
    active_scope: null,
  });
  Object.assign(env, {
    held: OWNER,
    personal: false,
    profiles: [{ id: "p" }],
    connections: [],
    accounts: [],
    members: 1,
    listed: [],
  });
});

it("offers only what is left, each step gone once it is done", async () => {
  expect(shown()).toEqual([
    "Give an agent its first task",
    "Connect your mail or files",
    "Invite your team",
  ]);
  Object.assign(start, { has_result: true });
  Object.assign(env, { accounts: [{}], members: 3 });
  expect(shown()).toEqual([]);
});

it("offers a missing model alone, since nothing answers without one", () => {
  env.profiles = [];
  render(<Steps />);
  expect(titles()).toEqual(["Connect an AI model"]);
  expect(screen.getByRole("link", { name: "Connect" })).toHaveAttribute("href", "/vault");
});

it("keeps to what the person's role may do, and asks for nothing else", () => {
  env.held = [Perm.agentsRun];
  env.profiles = [];
  expect(shown()).toEqual(["Give an agent its first task", "Connect your mail or files"]);
  expect(env.listed).not.toContain(true);
  env.held = [];
  expect(shown()).toEqual([]);
  Object.assign(env, { held: OWNER, profiles: [{}], personal: true });
  expect(shown()).not.toContain("Invite your team");
});

it("offers an unfinished guided setup alone, the shared stage by its name", async () => {
  Object.assign(start, {
    completed: false,
    scopes: [{ scope: "organization", applicable: true, completed: false }],
    active_scope: "organization",
  });
  const view = render(<Steps />);
  expect(titles()).toEqual(["Set up the organization"]);
  await userEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
  expect(titles()).toEqual([]);
  expect(env.save).not.toHaveBeenCalled();
  view.unmount();

  Object.assign(start, { scopes: [], active_scope: "personal" });
  useSetupSnoozeStore.setState({ until: {} });
  render(<Steps />);
  expect(titles()).toEqual(["Your personal setup"]);
  await userEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
  expect(env.save).toHaveBeenCalledExactlyOnceWith({ dismissed: true });
});

it("starts the first task in a chat, written in for the person to send", async () => {
  render(<Steps />);
  await userEvent.click(screen.getByRole("button", { name: "Start" }));
  expect(env.ask).toHaveBeenCalledWith(expect.stringContaining("moving a 25-person office"));
});

it("puts one step off for the reminder interval, in this organization only", async () => {
  render(
    <OnboardingReminderContext.Provider value={{ enabled: true, snooze_days: 3 }}>
      <Steps />
    </OnboardingReminderContext.Provider>,
  );
  await userEvent.click(screen.getAllByRole("button", { name: "Remind me in 3 days" })[2]!);
  expect(titles()).not.toContain("Invite your team");
  const [until] = Object.values(useSetupSnoozeStore.getState().until);
  expect((until! - Date.now()) / 86_400_000).toBeCloseTo(3, 2);
  act(() => useOrgStore.setState({ activeOrgId: "other" }));
  expect(titles()).toContain("Invite your team");
});

it("offers nothing with setup reminders turned off", () => {
  render(
    <OnboardingReminderContext.Provider value={{ enabled: false, snooze_days: 1 }}>
      <Steps />
    </OnboardingReminderContext.Provider>,
  );
  expect(titles()).toEqual([]);
});
