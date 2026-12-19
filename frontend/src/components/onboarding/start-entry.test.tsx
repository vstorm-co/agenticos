import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { useAuthStore } from "@/stores/auth-store";
import { useOnboardingLocationStore } from "@/stores/onboarding-location-store";
import { startLocationKey } from "@/lib/onboarding/start-location";
import { StartEntry } from "./start-entry";
const env = vi.hoisted(() => ({
  completed: false,
  automatic: true,
  entry: "",
  flow: "",
  resume: false,
  activity: false,
  ready: false,
  dismissed: false,
  pending: false,
  orgPending: false,
  noOrg: false,
  inCompany: false,
  failed: false,
  replace: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () =>
    new URLSearchParams(
      `${env.automatic ? "welcome=1" : ""}&entry=${env.entry}${env.resume ? "&start-step=member.context&workspace=org" : ""}${env.flow ? `&flow=${env.flow}` : ""}`,
    ),
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ replace: env.replace }) }));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({
    data:
      env.noOrg || env.failed
        ? undefined
        : {
            organization_id: "org",
            completed: env.completed,
            dismissed: env.dismissed,
            has_result: false,
            has_activity: env.activity,
            agents: env.ready ? [{ id: "agent" }] : [],
          },
    error: env.failed ? new Error("Onboarding unavailable") : null,
    isLoading: env.pending,
    waitingForScope: env.noOrg,
  }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({
    isPending: env.orgPending,
    data: env.noOrg ? [] : [{ is_personal: !env.inCompany }],
  }),
}));
vi.mock("./start-hub", () => ({
  StartHub: ({ invitation }: { invitation?: ReactNode }) => (
    <>
      {invitation}
      <h1>Workspace setup</h1>
    </>
  ),
}));
vi.mock("@/components/orgs/accept-staged-invitation", () => ({
  AcceptStagedInvitation: ({ presentation }: { presentation: string }) => (
    <aside>Staged invitation {presentation}</aside>
  ),
}));
vi.mock("@/components/orgs/received-invitations", () => ({
  ReceivedInvitations: ({ presentation }: { presentation: string }) => (
    <aside>Received invitations {presentation}</aside>
  ),
}));
beforeEach(() => {
  useAuthStore.setState({ user: null });
  useOnboardingLocationStore.setState({ startLocations: {} });
  window.history.replaceState({}, "", "/onboarding");
  env.completed = false;
  Object.assign(env, {
    automatic: true,
    entry: "",
    flow: "",
    resume: false,
    activity: false,
    ready: false,
    dismissed: false,
    pending: false,
    orgPending: false,
    noOrg: false,
    inCompany: false,
    failed: false,
  });
  env.replace.mockReset();
});
it.each(["activity", "ready", "dismissed"] as const)(
  "takes an automatic welcome to chat for %s",
  async (reason) => {
    env[reason] = true;
    render(<StartEntry />);
    await waitFor(() => expect(env.replace).toHaveBeenCalledWith("/chat"));
    expect(screen.queryByRole("heading", { name: "Workspace setup" })).not.toBeInTheDocument();
  },
);
it("keeps manually opened setup available to existing users", () => {
  env.automatic = false;
  env.activity = true;
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
  expect(env.replace).not.toHaveBeenCalled();
});
it("waits for the check before deciding", () => {
  env.pending = true;
  render(<StartEntry />);
  expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  expect(env.replace).not.toHaveBeenCalled();
});
it("allows an administrator without any organization to create one", () => {
  env.noOrg = true;
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
});

it.each(["account", "joined"])(
  "opens a fresh %s entry straight on its conversation, with no screen before it",
  (entry) => {
    env.entry = entry;
    env.ready = true;
    render(<StartEntry />);
    expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
    expect(screen.getAllByRole("heading")).toHaveLength(1);
    expect(env.replace).not.toHaveBeenCalled();
  },
);
it("keeps new-account onboarding before workspace activity checks", () => {
  env.entry = "account";
  env.ready = true;
  env.activity = true;
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
  expect(env.replace).not.toHaveBeenCalled();
});
it("hands a fresh entry's staged invitation to the conversation, without the received list", () => {
  env.entry = "account";
  env.flow = "0123456789abcdef0123456789abcdef";
  render(<StartEntry />);
  expect(screen.getByText("Staged invitation inline")).toBeVisible();
  expect(screen.queryByText("Received invitations inline")).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
});

it("offers received invitations inline when no staged flow exists", () => {
  env.entry = "account";
  render(<StartEntry />);
  expect(screen.getByText("Received invitations inline")).toBeVisible();
  expect(screen.queryByText("Staged invitation inline")).not.toBeInTheDocument();
});

it("does not ask somebody who has just joined from an invitation to prove a mailbox", () => {
  env.entry = "joined";
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
  expect(screen.queryByText("Received invitations inline")).not.toBeInTheDocument();
});

it("does not ask somebody whom sign-up placed in the company to prove a mailbox", () => {
  env.entry = "account";
  env.inCompany = true;
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
  expect(screen.queryByText("Received invitations inline")).not.toBeInTheDocument();
});

it("does not offer the deployment's administrator the received invitations", () => {
  env.entry = "account";
  useAuthStore.setState({
    user: {
      id: "admin",
      email: "admin@example.com",
      is_active: true,
      is_app_admin: true,
      created_at: "2026-01-01T00:00:00Z",
    },
  });
  render(<StartEntry />);
  expect(screen.queryByText("Received invitations inline")).not.toBeInTheDocument();
});

it("resumes a fresh-entry step in its conversation", () => {
  env.entry = "account";
  env.resume = true;
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
});
it("keeps an explicitly resumed walkthrough open", () => {
  env.resume = true;
  env.ready = true;
  render(<StartEntry />);
  expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
});

it("keeps a resumed step's layout while data loads without exposing form controls", () => {
  env.pending = true;
  env.resume = true;
  render(<StartEntry />);
  // The wizard's old member steps resume as the member's conversation.
  expect(screen.getByRole("status")).toHaveAttribute("data-onboarding-skeleton", "member");
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it.each(["pending", "orgPending"] as const)(
  "preserves the resumed layout on a direct link while %s",
  (pending) => {
    env.automatic = false;
    env.resume = true;
    env[pending] = true;
    render(<StartEntry />);
    expect(screen.getByRole("status")).toHaveAttribute("data-onboarding-skeleton", "member");
    expect(screen.queryByRole("heading", { name: "Workspace setup" })).not.toBeInTheDocument();
  },
);

it("remembers a safe current step without entry metadata and clears it after completion", async () => {
  env.automatic = false;
  env.entry = "joined";
  env.resume = true;
  useAuthStore.setState({
    user: {
      id: "user",
      email: "user@example.com",
      is_active: true,
      created_at: "2026-01-01T00:00:00Z",
    },
  });
  const view = render(<StartEntry />);
  await waitFor(() =>
    expect(
      useOnboardingLocationStore.getState().startLocations[startLocationKey("user", "org")],
    ).toBe("/onboarding?start-step=member.context&workspace=org"),
  );
  env.completed = true;
  view.rerender(<StartEntry />);
  await waitFor(() =>
    expect(
      useOnboardingLocationStore.getState().startLocations[startLocationKey("user", "org")],
    ).toBeUndefined(),
  );
});

it("restores the administrator's subscription loading view", async () => {
  const { startLoadingView } = await import("./start-skeleton");
  expect(startLoadingView("admin.subscriptions", null)).toBe("subscriptions");
});

it.each(["member.subscriptions", "member.welcome", "member.role", "preferences.language"])(
  "restores a member's step as their conversation: %s",
  async (step) => {
    const { startLoadingView } = await import("./start-skeleton");
    expect(startLoadingView(step, null)).toBe("member");
  },
);

it.each(["account", "joined"])(
  "delegates a failed fresh %s read to the hub's error flow",
  (entry) => {
    env.entry = entry;
    env.failed = true;
    render(<StartEntry />);
    expect(screen.getByRole("heading", { name: "Workspace setup" })).toBeVisible();
    expect(env.replace).not.toHaveBeenCalled();
  },
);
