import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores";
import { FinishSetup } from "./finish-setup";

/**
 * What the owner's quick setup left at its defaults: the items that know when
 * they are done, the rest done once opened, all of it kept in this browser.
 */

const env = vi.hoisted(() => ({
  manages: true,
  completed: true,
  personal: false,
  requireMfa: false,
  monthlyBudget: null as string | null,
  profiles: [] as { id: string }[],
  members: 1,
}));

vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ isLoaded: true, can: () => env.manages }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ data: { completed: env.completed } }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizations: () => ({
    activeOrg: {
      id: "o1",
      is_personal: env.personal,
      require_mfa: env.requireMfa,
      monthly_budget_usd: env.monthlyBudget,
    },
  }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: env.profiles, loaded: true }),
}));
vi.mock("@/hooks/use-members", () => ({ useMembers: () => ({ total: env.members }) }));

beforeEach(() => {
  window.localStorage.clear();
  Object.assign(env, {
    manages: true,
    completed: true,
    personal: false,
    requireMfa: false,
    monthlyBudget: null,
    profiles: [],
    members: 1,
  });
  useAuthStore.setState({
    user: {
      id: "u1",
      email: "owner@example.com",
      is_active: true,
      is_app_admin: true,
      created_at: "2026-01-01T00:00:00Z",
    },
  });
});

const list = () => screen.getByRole("region", { name: "Finish setup" });
const item = (name: RegExp) => within(list()).getByRole("link", { name });

it("lists every default an application administrator may revisit, with where to change it", () => {
  render(<FinishSetup orgId="o1" />);
  expect(within(list()).getAllByRole("link")).toHaveLength(6);
  expect(item(/Connect AI/)).toHaveAttribute("href", "/vault");
  expect(item(/Invite your team/)).toHaveAttribute("href", "/orgs/o1/members");
  expect(item(/Decide who can join/)).toHaveAttribute("href", "/admin/settings?section=access");
  expect(item(/Add your branding/)).toHaveAttribute("href", "/admin/settings?section=identity");
  expect(screen.getByText("0 of 6 done")).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "0 of 6 done" })).toHaveAttribute(
    "aria-valuenow",
    "0",
  );
});

it("leaves the deployment's own settings out for an organization's administrator", () => {
  useAuthStore.setState({ user: { ...useAuthStore.getState().user!, is_app_admin: false } });
  render(<FinishSetup orgId="o1" />);
  expect(within(list()).getAllByRole("link")).toHaveLength(4);
  expect(within(list()).queryByRole("link", { name: /Decide who can join/ })).toBeNull();
});

it("knows a connected model, a second member and required two-step verification are done", () => {
  env.profiles = [{ id: "m1" }];
  env.members = 2;
  env.requireMfa = true;
  render(<FinishSetup orgId="o1" />);
  // Only what is left is listed; the finished steps are the count.
  const left = within(list()).queryByRole("link", { name: /Connect AI/ });
  expect(left).toBeNull();
  expect(within(list()).queryByRole("link", { name: /Invite your team/ })).toBeNull();
  expect(within(list()).queryByRole("link", { name: /two-step verification/ })).toBeNull();
  expect(item(/Set the monthly budget/)).toHaveAttribute("href", "/orgs/o1/members?tab=governance");
  expect(screen.getByText("3 of 6 done")).toBeVisible();
});

it("knows a monthly limit set anywhere, without its link ever opened here", () => {
  env.monthlyBudget = "50.000000";
  render(<FinishSetup orgId="o1" />);
  expect(within(list()).queryByRole("link", { name: /Set the monthly budget/ })).toBeNull();
  expect(screen.getByText("1 of 6 done")).toBeVisible();
});

it("counts a decision as made once it is opened, and remembers it in this browser", async () => {
  const user = userEvent.setup();
  const { unmount } = render(<FinishSetup orgId="o1" />);
  await user.click(item(/Set the monthly budget/));
  expect(within(list()).queryByRole("link", { name: /Set the monthly budget/ })).toBeNull();
  unmount();
  render(<FinishSetup orgId="o1" />);
  expect(within(list()).queryByRole("link", { name: /Set the monthly budget/ })).toBeNull();
  expect(screen.getByText("1 of 6 done")).toBeVisible();
});

it("stays hidden once closed, for this organization only", async () => {
  const user = userEvent.setup();
  const { unmount } = render(<FinishSetup orgId="o1" />);
  await user.click(screen.getByRole("button", { name: "Hide the list" }));
  expect(screen.queryByRole("region", { name: "Finish setup" })).toBeNull();
  unmount();
  render(<FinishSetup orgId="o1" />);
  expect(screen.queryByRole("region", { name: "Finish setup" })).toBeNull();
  render(<FinishSetup orgId="o2" />);
  expect(list()).toBeVisible();
});

it.each([
  ["what is not JSON", "{not json"],
  ["what is not an object", "7"],
  ["entries that are not item names", JSON.stringify({ opened: [1, null], hidden: "yes" })],
])("ignores %s read back from storage", (_what, stored) => {
  window.localStorage.setItem("agenticos:finish-setup:o1", stored);
  render(<FinishSetup orgId="o1" />);
  expect(screen.getByText("0 of 6 done")).toBeVisible();
});

it.each([
  ["somebody who cannot change the organization's settings", { manages: false }],
  ["a setup that is not finished", { completed: false }],
  ["a personal organization", { personal: true }],
])("is not offered to %s", (_who, change) => {
  Object.assign(env, change);
  render(<FinishSetup orgId="o1" />);
  expect(screen.queryByRole("region", { name: "Finish setup" })).toBeNull();
});

it("disappears when nothing is left", () => {
  env.profiles = [{ id: "m1" }];
  env.members = 2;
  env.requireMfa = true;
  window.localStorage.setItem(
    "agenticos:finish-setup:o1",
    JSON.stringify({ opened: ["access", "budget", "branding"], hidden: false }),
  );
  render(<FinishSetup orgId="o1" />);
  expect(screen.queryByRole("region", { name: "Finish setup" })).toBeNull();
});
